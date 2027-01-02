"""Build the public WASM assets. Never read user inputs, fits or study reports."""

import hashlib
import json
import shutil
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from gnm_paths import ROOT
from gnm_predict import MODEL_PATH, VARIANTS, load_calibration

WASM = ROOT / "wasm"
TARGET = "wasm32-unknown-unknown"
JOINTS = (
    "hips",
    "spine_1",
    "spine_3",
    "neck",
    "head",
    "right_arm",
    "left_arm",
    "left_elbow",
    "left_hand",
    "left_leg",
    "left_knee",
    "left_foot",
)
REGIONS = ("torso", "neck", "left_leg", "left_arm")


def sha256(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def write_model(path, b, *, fp16=False):
    """Pack the projected basis once. No example parameters or fitted geometry."""
    if not np.array_equal(b.base, b.base.astype("<f4")):
        raise ValueError("GNM 模板頂點無法無損轉為 float32。")
    if not 0 <= b.faces.min() <= b.faces.max() < len(b.base) <= 65536:
        raise ValueError("GNM 三角形頂點索引超出範圍。")
    skin = int(b.skin.sum())
    if not b.skin[:skin].all():
        raise ValueError("GNM 皮膚頂點未連續排列，無法使用目前的模型格式。")
    if fp16:
        jac_v = np.ascontiguousarray(b.jac_v, dtype="<f2")
        if not np.isfinite(jac_v).all():
            raise ValueError("GNM 形變基底轉為 float16 後出現非有限值。")
        version, jac_dtype = 3, "<f2"
    else:
        jac_v = b.jac_v
        version, jac_dtype = 2, "<f4"
    with path.open("wb") as dst:
        dst.write(
            struct.pack(
                "<4s11I",
                b"GNM4",
                version,
                b.n,
                len(b.base),
                len(b.joints),
                len(b.faces),
                skin,
                len(b.crotch),
                *(len(b.edges[k]) for k in REGIONS),
            )
        )
        for array, dtype in (
            (b.base, "<f4"),
            (jac_v, jac_dtype),
            (b.joints, "<f8"),
            (b.jac_j, "<f8"),
            ([b.jid[k] for k in JOINTS], "<u2"),
            (b.crotch, "<u2"),
            ([0, 0, 0], "<u2"),  # align 3D data to 8 bytes
            *((b.edges[k], "<u2") for k in REGIONS),
            (b.faces, "<u2"),
        ):
            np.ascontiguousarray(array, dtype=dtype).tofile(dst)


def write_onnx_fp16(src, dst, *, source_name=None, source_sha256=None):
    """Fold BatchNormalization via ORT_ENABLE_BASIC and store large float32 weights as float16."""
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto, helper, numpy_helper

    src = Path(src)
    dst = Path(dst)
    with TemporaryDirectory(dir=dst.parent) as tmp:
        folded = Path(tmp) / "folded.onnx"
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        opts.intra_op_num_threads = 1
        opts.optimized_model_filepath = str(folded)
        ort.InferenceSession(str(src), sess_options=opts, providers=["CPUExecutionProvider"])

        model = onnx.load(str(folded))
        graph = model.graph
        used = (
            {item.name for item in graph.input}
            | {item.name for item in graph.output}
            | {init.name for init in graph.initializer}
            | {name for node in graph.node for name in (*node.input, *node.output)}
        )

        new_inits = []
        cast_nodes = []
        converted = set()
        f16_max = float(np.finfo(np.float16).max)
        for init in graph.initializer:
            arr = numpy_helper.to_array(init)
            if (
                arr.dtype == np.float32
                and arr.size >= 64
                and np.isfinite(arr).all()
                and float(np.max(np.abs(arr))) <= f16_max
            ):
                f16 = arr.astype(np.float16)
                if np.isfinite(f16).all():
                    qname = f"{init.name}_f16"
                    suffix = 1
                    while qname in used:
                        qname = f"{init.name}_f16_{suffix}"
                        suffix += 1
                    used.add(qname)
                    new_inits.append(numpy_helper.from_array(f16, name=qname))
                    cast_nodes.append(
                        helper.make_node("Cast", [qname], [init.name], to=TensorProto.FLOAT)
                    )
                    converted.add(init.name)
                    continue
            new_inits.append(init)

        del graph.initializer[:]
        graph.initializer.extend(new_inits)
        old_nodes = list(graph.node)
        del graph.node[:]
        graph.node.extend(cast_nodes)
        graph.node.extend(old_nodes)
        if converted:
            kept_inputs = [inp for inp in graph.input if inp.name not in converted]
            del graph.input[:]
            graph.input.extend(kept_inputs)

        source_clause = ""
        if source_name and source_sha256:
            source_clause = f" Upstream: {source_name} (SHA-256: {source_sha256})."
        elif source_name:
            source_clause = f" Upstream: {source_name}."
        elif source_sha256:
            source_clause = f" Upstream SHA-256: {source_sha256}."
        notice = (
            "Modified by VerliererK/gnm-body-fit (scripts/gnm_wasm_assets.py:write_onnx_fp16)."
            f"{source_clause} Changes: applied ONNX Runtime ORT_ENABLE_BASIC graph optimization "
            "(folding BatchNormalization and converting Constant nodes to initializers) and "
            "converted float32 initializers with >= 64 elements within finite IEEE-754 float16 "
            "range to float16 with Cast(to=FLOAT) nodes for FP32 inference."
        )
        model.doc_string = f"{model.doc_string}\n\n{notice}" if model.doc_string else notice
        updates = {
            "modified_by": "VerliererK/gnm-body-fit",
            "modification_notice": notice,
        }
        if source_name:
            updates["upstream_source"] = source_name
        if source_sha256:
            updates["upstream_sha256"] = source_sha256
        meta = {prop.key: prop.value for prop in model.metadata_props}
        meta.update(updates)
        del model.metadata_props[:]
        for key, value in meta.items():
            entry = model.metadata_props.add()
            entry.key = key
            entry.value = value

        onnx.checker.check_model(model)
        staged = Path(tmp) / dst.name
        onnx.save(model, str(staged))
        staged.replace(dst)


def build(folder, *, simd):
    target = WASM / "target"
    if simd:
        target /= "simd128"
    feature = "+simd128" if simd else "-simd128"
    subprocess.run(
        [
            "cargo",
            "rustc",
            "--locked",
            "--offline",
            "--release",
            "--target",
            TARGET,
            "--target-dir",
            target,
            "--",
            f"-Ctarget-feature={feature}",
        ],
        cwd=WASM,
        check=True,
    )
    shutil.copyfile(target / TARGET / "release" / "gnm_mesh.wasm", folder / "gnm_mesh.wasm")


def write_calibration(path):
    """Pack BodyM v3 in a deterministic order shared with predict.rs."""
    models, _ = load_calibration(MODEL_PATH)
    with path.open("wb") as dst:
        dst.write(struct.pack("<4s7I", b"BMV3", 1, 1367, 236, 48, 26, 12, 3))
        for branch, n, rank in (("full", 1367, 48), ("compact", 236, 26)):
            k = rank + 3
            design = 4 + n + k * (k + 1) // 2
            for meta in ("h", "hw"):
                for variant in VARIANTS:
                    model = models[f"{meta}_{branch}_{variant}"]
                    if model["coef"].shape != (design, 12) or model["pca"].shape != (n, rank):
                        raise ValueError("BodyM 校正基底與 WASM 不相容。")
                    for key in (
                        "compact",
                        "clip",
                        "threshold",
                        "mean",
                        "std",
                        "meta_mean",
                        "meta_std",
                        "pca",
                        "offset",
                        "coef",
                    ):
                        values = model[key]
                        packed = values.astype("<f4")
                        if not np.isfinite(packed).all() or not np.array_equal(packed, values):
                            raise ValueError(f"{key} 無法無損轉為 float32。")
                        packed.tofile(dst)
        if dst.tell() != 32 + 692784 * 4:
            raise ValueError("BodyM 校正資料長度有誤。")
