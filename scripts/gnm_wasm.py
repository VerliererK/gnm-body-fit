"""以公開剪影比較 Python 與 WASM 的網格生成、量測及完整擬合。"""

import argparse
import io
import json
import platform
import shutil
import subprocess
import time
from datetime import datetime
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_example import SAMPLE, public_file
from gnm_measure import measure, torso_bounds, torso_profile
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_wasm_assets import TARGET, WASM, build, sha256, write_calibration, write_json, write_model
from gnm_wasm_parity import (
    OTHER_CM,
    PRIMARY_CM,
    check_pairs,
    references,
    simulation_cases,
    write_cases,
    write_pairs,
)
from gnm_weights import BODY

LIMIT_MM = 0.003  # Pointwise 3D displacement, derived from test_identity_map's 3e-6 m.
WARMUP = 5
REPEATS = 30


def project(b, x):
    vertices, joints = b.vertices(x), b.skeleton(x)
    floor = vertices[:, 1].min()
    vertices[:, 1] -= floor
    joints[:, 1] -= floor
    return vertices, joints


def fixtures(b, folder, *, extended=False):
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
    calibration = folder / "calibration.bin"
    write_calibration(calibration)
    inputs = {
        "schema": 2,
        "coefficients_sha256": sha256(calibration),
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
        "pairs": write_pairs(folder, views, info, extended=extended),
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


def path_error(points, path):
    """Largest distance from a vertex of one tape to the other closed polygon."""
    segment = np.roll(path, -1, axis=0) - path
    diff = points[:, None, :] - path
    length2 = np.sum(segment**2, axis=-1)
    along = np.sum(diff * segment, axis=-1) / np.maximum(length2, 1e-24)
    distance = np.linalg.norm(diff - segment * np.clip(along, 0, 1)[..., None], axis=-1)
    return float(distance.min(axis=1).max())


def check_tapes(b, coords, measured):
    v = len(b.base)
    values, tapes = measure(b, coords[:v], coords[v:])
    bounds = torso_bounds(b, coords[v:], values["crotch_height"], tapes["hip"].path[0, 1])
    if measured["values"].keys() != values.keys() or measured["paths"].keys() != tapes.keys():
        raise ValueError("WASM 尺寸或量測線欄位不符。")
    delta = {key: float(abs(measured["values"][key] - val) * 1000) for key, val in values.items()}
    np.testing.assert_allclose(measured["bounds"], bounds, rtol=0, atol=LIMIT_MM / 1000)
    for row, baseline in zip(
        measured["torso"], torso_profile(b, coords[:v], coords[v:], values, tapes), strict=True
    ):
        if row["height_cm"] != baseline["height_cm"]:
            raise ValueError("水平皮尺高度不符。")
        for k in ("girth_cm", "width_cm", "depth_cm"):
            np.testing.assert_allclose(row[k], baseline[k], atol=LIMIT_MM / 10, rtol=0)
        # The exported Python XZ paths are quantized to one micrometre.
        actual_xz = np.asarray(row["path_xz_m"])
        expected_xz = np.asarray(baseline["path_xz_m"])
        distance = 1000 * max(
            path_error(actual_xz, expected_xz), path_error(expected_xz, actual_xz)
        )
        if not np.isfinite(distance) or distance > LIMIT_MM:
            raise ValueError(f"水平皮尺路徑偏差 {distance:.6g} mm。")
    if not all(np.isfinite(d) and d <= LIMIT_MM for d in delta.values()):
        raise ValueError(f"WASM 尺寸不符，差值 (mm) {delta}")
    for key, tape in tapes.items():
        points = np.asarray(measured["paths"][key])
        # Hulls can start at different vertices and omit collinear points.
        if (
            points.ndim != 2
            or points.shape[1] != 3
            or len(points) < 3
            or not np.isfinite(points).all()
        ):
            raise ValueError(f"{key} 量測線無效。")
        length = np.linalg.norm(points - np.roll(points, 1, axis=0), axis=1).sum()
        np.testing.assert_allclose(length, values[key], atol=LIMIT_MM / 1000, rtol=0)
        distance = 1000 * max(path_error(points, tape.path), path_error(tape.path, points))
        if distance > LIMIT_MM:
            raise ValueError(f"{key} 量測路徑最大偏差 {distance:.6g} mm。")
    return delta


def compare(b, reference, actual, measured=None):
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
        if measured is not None:
            cases[name]["wasm_measurement_abs_mm"] = check_tapes(b, expected, measured[name])
            cases[name]["measure_ms"] = measured[name]["time_ms"]
    return cases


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


def run_engine(engine, folder, warmup, repeats):
    runner = Path(__file__).with_suffix(".mjs")
    process = subprocess.run(
        ["node", runner, folder, engine, str(warmup), str(repeats)],
        check=True,
        stdout=subprocess.PIPE,
    )
    return json.loads(process.stdout)


def evaluate(engine, folder, b, reference, pair_refs):
    path = folder / "mesh.bin"
    stats = run_engine(engine, folder, WARMUP, REPEATS)
    stats.update(summarize(stats.pop("times_ms")))
    actual = read_mesh(path, {**reference, **pair_refs[1]})
    stats["cases"] = compare(b, reference, actual, stats.pop("measured"))
    stats["fits"] = check_pairs(b, pair_refs, actual, stats.pop("pairs"))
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
    fits = list(stats["fits"].values())
    stats["fit"] = {
        **summarize([fit["fit_ms"] for fit in fits]),
        "max_primary_cm": max(fit["max_primary_cm"] for fit in fits),
        "max_all_cm": max(fit["max_all_cm"] for fit in fits),
    }
    print(
        f"  {len(fits)} 次擬合   median {stats['fit']['median_ms']:.3f} ms"
        f"   三圍最大差 {stats['fit']['max_primary_cm']:.6g} cm"
        f"   全部最大差 {stats['fit']['max_all_cm']:.6g} cm"
    )
    return stats


def stress_test(folder, b, inputs, count, seed):
    """Replay synthetic pairs in small batches without retaining gigabytes of meshes."""
    results = {}
    manifest = {
        "parameters": {},
        "coefficients_sha256": inputs["coefficients_sha256"],
        "model_sha256": inputs["model_sha256"],
    }
    with TemporaryDirectory(dir=folder) as tmp:
        scratch = Path(tmp)
        for name in ("gnm_mesh.wasm", "model.bin", "calibration.bin"):
            shutil.copyfile(folder / name, scratch / name)
        for batch in batched(range(seed, seed + count), 4):
            pairs = write_cases(scratch, simulation_cases(batch))
            write_json(scratch / "parameters.json", {**manifest, "pairs": pairs})
            refs = references(scratch, pairs)
            stats = run_engine("node", scratch, 0, 0)
            mesh = read_mesh(scratch / "mesh.bin", {"faces": b.faces, **refs[1]})
            np.testing.assert_array_equal(mesh["faces"], b.faces)
            results.update(check_pairs(b, refs, mesh, stats["pairs"]))
            del refs, mesh, stats
            print(
                f"模擬身形 {batch[-1] - seed + 1}/{count}，累計 {len(results)} 次擬合", flush=True
            )
    write_json(folder / "stress_fits.json", results)
    fits = results.values()
    return {
        "seed": seed,
        "count": count,
        "fits": len(results),
        "different_steps": sum(v["steps"] != v["python_steps"] for v in fits),
        "max_primary_cm": max(v["max_primary_cm"] for v in fits),
        "max_all_cm": max(v["max_all_cm"] for v in fits),
        "max_projection_px": max(max(v["projection_px"].values()) for v in fits),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="另以現有 Chromium 執行同一份 WASM")
    parser.add_argument("--simd", action="store_true", help="啟用 WASM simd128，預設使用純量版")
    parser.add_argument(
        "--extended", action="store_true", help="另驗證第二組剪影、鏡像、模擬拍攝及純幾何模式"
    )
    parser.add_argument(
        "--stress", type=int, default=0, metavar="N", help="另用 Node.js 分批驗證 N 種模擬身形"
    )
    parser.add_argument("--seed", type=int, default=791071, help="模擬身形起始 seed")
    args = parser.parse_args()
    if args.stress < 0 or args.seed < 0:
        parser.error("--stress 和 --seed 請使用非負整數。")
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
        inputs, reference = fixtures(b, folder, extended=args.extended)
        pair_refs = references(folder, inputs["pairs"])
        timings = summarize(python_timing(b, inputs["parameters"]))
        sizes = {p.name: p.stat().st_size for p in folder.iterdir()}
        sizes["mesh.mjs"] = (WASM / "mesh.mjs").stat().st_size
        print(f"Python   median {timings['median_ms']:.3f} ms   p95 {timings['p95_ms']:.3f} ms")
        variant = "simd128" if args.simd else "scalar"
        print(
            f"WASM {variant} {sizes['gnm_mesh.wasm']:,} bytes   model {sizes['model.bin']:,} bytes"
        )
        report = {
            "schema": 2,
            "extended": args.extended,
            "target": TARGET,
            "simd128": args.simd,
            "machine": platform.machine(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
            "model_sha256": inputs["model_sha256"],
            "parameters_sha256": sha256(folder / "parameters.json"),
            "reference_sha256": sha256(folder / "reference.npz"),
            "fit_reference_sha256": sha256(folder / "fit_reference.npz"),
            "coefficients_sha256": inputs["coefficients_sha256"],
            "masks_sha256": sha256(folder / "masks.bin"),
            "wasm_sha256": sha256(folder / "gnm_mesh.wasm"),
            "sizes_bytes": sizes,
            "parameters": b.n,
            "vertices": len(b.base),
            "joints": len(b.joints),
            "triangles": len(b.faces),
            "limit_mm": LIMIT_MM,
            "primary_limit_cm": PRIMARY_CM,
            "other_limit_cm": OTHER_CM,
            "warmup": WARMUP,
            "repeats": REPEATS,
            "python_projection": timings,
            "node": evaluate("node", folder, b, reference, pair_refs),
        }
        if args.browser:
            report["chromium"] = evaluate("chromium", folder, b, reference, pair_refs)
            report["same_mesh_bytes"] = (
                report["node"]["mesh_sha256"] == report["chromium"]["mesh_sha256"]
            )
        if args.stress:
            report["stress"] = stress_test(folder, b, inputs, args.stress, args.seed)
            print(f"批次驗證通過 {report['stress']}")
        write_json(folder / "report.json", report)
        folder.rename(dest)
    print(f"比對通過，結果在 {dest / 'report.json'}")


if __name__ == "__main__":
    main()
