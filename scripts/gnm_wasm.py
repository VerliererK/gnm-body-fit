"""以經驗證的公開 BodyM 範例，在本機比對 Python 與 WASM 的固定姿勢網格。"""

import argparse
import hashlib
import io
import json
import platform
import shutil
import struct
import subprocess
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_example import SAMPLE, public_file
from gnm_measure import measure
from gnm_model import body
from gnm_paths import ROOT, output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_weights import BODY

WASM = ROOT / "wasm"
TARGET = "wasm32-unknown-unknown"
LIMIT_MM = 0.003  # Pointwise 3D displacement, derived from test_identity_map's 3e-6 m.
WARMUP = 5
REPEATS = 30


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
    with path.open("wb") as dst:
        dst.write(struct.pack("<4s5I", b"GNM4", 1, b.n, len(b.base), len(b.joints), len(b.faces)))
        for array, dtype in (
            (b.base, "<f4"),
            (b.jac_v, "<f4"),
            (b.joints, "<f8"),
            (b.jac_j, "<f8"),
            (b.faces, "<u2"),
        ):
            np.ascontiguousarray(array, dtype=dtype).tofile(dst)


def project(b, x):
    vertices, joints = b.vertices(x), b.skeleton(x)
    floor = vertices[:, 1].min()
    vertices[:, 1] -= floor
    joints[:, 1] -= floor
    return vertices, joints


def fixtures(b, folder):
    info = json.loads(public_file(SAMPLE, "sample.json"))
    views = [read_view(io.BytesIO(public_file(SAMPLE, f))) for f in ("front.png", "side.png")]
    parameters, reference = {}, {"faces": b.faces}
    for name, weight in (("bodym", info["weight_kg"]), ("bodym_height", None)):
        result = reconstruct(*views, info["height_cm"], weight)
        fit = result.fit
        parameters[name] = fit.x.tolist()
        reference[name] = np.vstack((fit.vertices, fit.joints))
    # Exercise a non-fitted template and all directions independently of BodyM.
    for name, x in (
        ("zero", np.zeros(b.n)),
        ("synthetic", np.random.default_rng(2026).normal(0, 0.37, b.n)),
    ):
        parameters[name] = x.tolist()
        reference[name] = np.vstack(project(b, x))
    model = folder / "model.bin"
    write_model(model, b)
    inputs = {
        "schema": 1,
        "model_sha256": sha256(model),
        "gnm_sha256": BODY.sha256,
        "calibration_sha256": result.calibration_sha256,
        "bodym": {
            "photo_id": info["photo_id"],
            "height_cm": info["height_cm"],
            "weight_kg": info["weight_kg"],
            "license": info["license"],
        },
        "pose": "bind (A)",
        "units": "m",
        "up": "+Y",
        "forward": "+Z",
        "skeletal_modes": b.n_skel,
        "joint_names": list(b.g.joint_names),
        "parameters": parameters,
    }
    write_json(folder / "parameters.json", inputs)
    np.savez(folder / "reference.npz", **reference)
    return inputs, reference


def python_timing(b, parameters):
    xs = [np.asarray(x) for x in parameters.values()]
    times = []
    for i in range(WARMUP + REPEATS):
        x = xs[i % len(xs)]
        start = time.perf_counter()
        project(b, x)
        times.append((time.perf_counter() - start) * 1000)
    return times[WARMUP:]


def summarize(times):
    return {"median_ms": float(np.median(times)), "p95_ms": float(np.percentile(times, 95))}


def errors(actual, expected):
    if (
        actual.shape != expected.shape
        or not np.isfinite(actual).all()
        or not np.isfinite(expected).all()
    ):
        raise ValueError("網格陣列形狀不相符或包含非有限座標。")
    mm = np.linalg.norm(actual - expected, axis=1) * 1000
    return {
        "max_mm": float(mm.max()),
        "rms_mm": float(np.sqrt(np.mean(mm**2))),
        "p95_mm": float(np.percentile(mm, 95)),
        "worst_index": int(mm.argmax()),
    }


def compare(b, reference, actual):
    if not np.array_equal(reference["faces"], actual["faces"]):
        raise ValueError("三角形的索引或順序不同。")
    cases = {}
    v = len(b.base)
    for name, expected in reference.items():
        if name == "faces":
            continue
        coords = actual[name]
        vertices = errors(coords[:v], expected[:v])
        joints = errors(coords[v:], expected[v:])
        height_delta = float(abs(np.ptp(coords[:v, 1]) - np.ptp(expected[:v, 1])) * 1000)
        floor = float(coords[:v, 1].min() * 1000)
        if max(vertices["max_mm"], joints["max_mm"], height_delta, abs(floor)) > LIMIT_MM:
            raise ValueError(
                f"{name} 超過 {LIMIT_MM} mm，{vertices=} {joints=} {height_delta=} {floor=}"
            )
        # Both sides use the existing Python measurement code as a downstream check.
        before, _ = measure(b, expected[:v], expected[v:])
        after, _ = measure(b, coords[:v], coords[v:])
        cases[name] = {
            "vertices": vertices,
            "joints": joints,
            "height_delta_mm": height_delta,
            "floor_mm": floor,
            "python_measurement_abs_mm": {
                k: abs(after[k] - val) * 1000 for k, val in before.items()
            },
        }
    return cases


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


def read_mesh(path, reference):
    """Transport from JS: u16 triangle indices, then f64 XYZ arrays in case order."""
    actual = {}
    with path.open("rb") as src:
        for name, expected in reference.items():
            dtype = "<u2" if name == "faces" else "<f8"
            values = np.fromfile(src, dtype=dtype, count=expected.size)
            actual[name] = values.reshape(expected.shape)
        if src.read(1):
            raise ValueError("WASM 網格含有多餘資料。")
    return actual


def evaluate(engine, folder, b, reference):
    path = folder / "mesh.bin"
    runner = Path(__file__).with_suffix(".mjs")
    process = subprocess.run(
        ["node", runner, folder, engine, str(WARMUP), str(REPEATS)],
        check=True,
        stdout=subprocess.PIPE,
    )
    stats = json.loads(process.stdout)
    stats.update(summarize(stats.pop("times_ms")))
    actual = read_mesh(path, reference)
    stats["cases"] = compare(b, reference, actual)
    stats["faces_equal"] = True
    stats["mesh_sha256"] = sha256(path)
    np.savez(folder / f"{engine}.npz", **actual)
    path.unlink()
    print(f"{stats['runtime']}   median {stats['median_ms']:.3f} ms   p95 {stats['p95_ms']:.3f} ms")
    for name, case in stats["cases"].items():
        print(
            f"  {name:14} 最大位移 (mm)  頂點 {case['vertices']['max_mm']:.6g}"
            f"  關節 {case['joints']['max_mm']:.6g}  身高差 {case['height_delta_mm']:.6g}"
        )
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="另以現有 Chromium 執行同一份 WASM")
    parser.add_argument("--simd", action="store_true", help="啟用 WASM simd128，預設使用純量版")
    args = parser.parse_args()
    missing = [tool for tool in ("cargo", "rustc", "node") if shutil.which(tool) is None]
    if missing:
        parser.error(f"請先將 {', '.join(missing)} 加入 PATH，詳見 wasm/README.md。")
    root = output_dir("evaluation") / "wasm"
    root.mkdir(exist_ok=True)
    dest = root / datetime.now().strftime("mesh_%Y%m%d_%H%M%S_%f")
    with TemporaryDirectory(dir=root) as tmp, threadpool_limits(limits=1, user_api="blas"):
        folder = Path(tmp) / "run"
        folder.mkdir()
        build(folder, simd=args.simd)
        b = body()
        inputs, reference = fixtures(b, folder)
        timings = summarize(python_timing(b, inputs["parameters"]))
        sizes = {p.name: p.stat().st_size for p in folder.iterdir()}
        sizes["mesh.mjs"] = (WASM / "mesh.mjs").stat().st_size
        print(f"Python   median {timings['median_ms']:.3f} ms   p95 {timings['p95_ms']:.3f} ms")
        variant = "simd128" if args.simd else "scalar"
        print(
            f"WASM {variant} {sizes['gnm_mesh.wasm']:,} bytes   model {sizes['model.bin']:,} bytes"
        )
        report = {
            "schema": 1,
            "target": TARGET,
            "simd128": args.simd,
            "machine": platform.machine(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
            "model_sha256": inputs["model_sha256"],
            "parameters_sha256": sha256(folder / "parameters.json"),
            "reference_sha256": sha256(folder / "reference.npz"),
            "wasm_sha256": sha256(folder / "gnm_mesh.wasm"),
            "sizes_bytes": sizes,
            "parameters": b.n,
            "vertices": len(b.base),
            "joints": len(b.joints),
            "triangles": len(b.faces),
            "limit_mm": LIMIT_MM,
            "warmup": WARMUP,
            "repeats": REPEATS,
            "python_projection": timings,
            "node": evaluate("node", folder, b, reference),
        }
        if args.browser:
            report["chromium"] = evaluate("chromium", folder, b, reference)
            report["same_mesh_bytes"] = (
                report["node"]["mesh_sha256"] == report["chromium"]["mesh_sha256"]
            )
        write_json(folder / "report.json", report)
        folder.rename(dest)
    print(f"比對通過，結果在 {dest / 'report.json'}")


if __name__ == "__main__":
    main()
