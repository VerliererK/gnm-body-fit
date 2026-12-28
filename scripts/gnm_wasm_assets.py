"""Build the public WASM assets. Never read user inputs, fits or study reports."""

import hashlib
import json
import shutil
import struct
import subprocess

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


def write_model(path, b):
    """Pack the projected basis once. No example parameters or fitted geometry."""
    if not np.array_equal(b.base, b.base.astype("<f4")):
        raise ValueError("GNM 模板頂點無法無損轉為 float32。")
    if not 0 <= b.faces.min() <= b.faces.max() < len(b.base) <= 65536:
        raise ValueError("GNM 三角形頂點索引超出範圍。")
    skin = int(b.skin.sum())
    if not b.skin[:skin].all():
        raise ValueError("GNM 皮膚頂點未連續排列，無法使用目前的模型格式。")
    with path.open("wb") as dst:
        dst.write(
            struct.pack(
                "<4s11I",
                b"GNM4",
                2,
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
            (b.jac_v, "<f4"),
            (b.joints, "<f8"),
            (b.jac_j, "<f8"),
            ([b.jid[k] for k in JOINTS], "<u2"),
            (b.crotch, "<u2"),
            ([0, 0, 0], "<u2"),  # align 3D data to 8 bytes
            *((b.edges[k], "<u2") for k in REGIONS),
            (b.faces, "<u2"),
        ):
            np.ascontiguousarray(array, dtype=dtype).tofile(dst)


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
