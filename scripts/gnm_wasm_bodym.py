"""在本機 BodyM 測試剪影上逐項比對 Python 和 WASM，不讀參考圍度。"""

import argparse
import csv
import hashlib
import json
import platform
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_info, threadpool_limits

from gnm_capture_eval import SPLITS, rows
from gnm_datasets import DATA
from gnm_model import body
from gnm_paths import ROOT, output_dir
from gnm_photos import read_image, segment
from gnm_pipeline import validate_inputs
from gnm_wasm import read_mesh, run_engine
from gnm_wasm_assets import WASM, build, sha256, write_calibration, write_json, write_model
from gnm_wasm_parity import (
    OTHER_CM,
    PRIMARY_CM,
    PROJECTION_PX,
    check_pairs,
    references,
    write_cases,
)

METRICS = (
    "max_primary_cm",
    "max_all_cm",
    "max_vertex_mm",
    "max_joint_mm",
    "max_feature_error",
    "max_target_error_m",
    "max_parameter_error",
    "max_camera_error",
)


def records(directory, split):
    """Only use height, weight and the two masks. Number cases in map order."""
    folder = directory / split
    with (folder / "hwg_metadata.csv").open(encoding="utf-8-sig", newline="") as f:
        meta = {
            r["subject_id"]: (float(r["height_cm"]), float(r["weight_kg"]))
            for r in csv.DictReader(f)
        }
    for i, (person, front, side) in enumerate(rows(folder), 1):
        height, weight = meta[person]
        validate_inputs(height, weight)
        yield f"{split}_{i:04}", (front, side), height, weight


def cases(batch):
    for name, paths, height, weight in batch:
        masks = [np.asarray(segment(read_image(p), "mask")[0]) >= 128 for p in paths]
        yield name, masks, height, weight


def fingerprint(entries):
    """One digest for the whole input sequence, including the order and metadata."""
    h = hashlib.sha256()
    for name, paths, height, weight in entries:
        h.update(json.dumps([name, height, weight]).encode())
        for path in paths:
            h.update(sha256(path).encode())
    return h.hexdigest()


def configuration(entries, scratch, simd, batch_size):
    scripts = ROOT / "scripts"
    files = [*sorted(scripts.glob("gnm_*.py")), scripts / "gnm_wasm.mjs", WASM / "mesh.mjs"]
    return {
        "schema": 1,
        "pairs": len(entries),
        "batch_size": batch_size,
        "first": entries[0][0],
        "last": entries[-1][0],
        "inputs_sha256": fingerprint(entries),
        "code_sha256": hashlib.sha256("".join(map(sha256, files)).encode()).hexdigest(),
        "model_sha256": sha256(scratch / "model.bin"),
        "coefficients_sha256": sha256(scratch / "calibration.bin"),
        "wasm_sha256": sha256(scratch / "gnm_mesh.wasm"),
        "simd128": simd,
        "machine": platform.machine(),
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "blas": [
            {k: lib.get(k) for k in ("internal_api", "version", "architecture", "num_threads")}
            for lib in threadpool_info()
            if lib["user_api"] == "blas"
        ],
        "primary_limit_cm": PRIMARY_CM,
        "other_limit_cm": OTHER_CM,
        "projection_limit_px": PROJECTION_PX,
    }


def single(sample, key):
    return {**sample, "fits": {key: sample["fits"][key]}}


def compare_batch(b, scratch, config, batch):
    pairs = write_cases(scratch, cases(batch))
    manifest = {k: config[k] for k in ("model_sha256", "coefficients_sha256")}
    write_json(scratch / "parameters.json", {**manifest, "parameters": {}, "pairs": pairs})
    # Both processes read the exact same mask file. Only Node writes mesh.bin.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(run_engine, "node", scratch, 0, 0)
        samples, coords = references(scratch, pairs, save=False)
        result = pending.result()["pairs"]
    mesh = read_mesh(scratch / "mesh.bin", {"faces": b.faces, **coords})
    np.testing.assert_array_equal(mesh["faces"], b.faces)
    if result.keys() != samples.keys():
        raise ValueError("輸入組數與 WASM 結果不一致。")
    fits = {}
    for name, ref in samples.items():
        if result[name]["fits"].keys() != ref["fits"].keys():
            raise ValueError(f"{name} 擬合次數不一致。")
        for key in ref["fits"]:
            # A failing projection or warning should not hide later mismatches.
            baseline = ({name: single(ref, key)}, coords)
            observed = {name: single(result[name], key)}
            try:
                fit = check_pairs(b, baseline, mesh, observed)[key]
            except (AssertionError, ValueError) as exc:
                reason = str(exc).strip() or type(exc).__name__
                fits[key] = {"error": reason.splitlines()[0]}
            else:
                fits[key] = {
                    k: fit[k]
                    for k in ("abs_cm", "projection_px", "steps", "python_steps", *METRICS)
                }
    return fits


def summarize(results):
    passed = [v for v in results.values() if "error" not in v]
    errors = {k: v["error"] for k, v in results.items() if "error" in v}
    summary = {"total": len(results), "passed": len(passed), "failures": errors}
    if passed:
        summary.update({k: max(v[k] for v in passed) for k in METRICS})
        summary.update(
            different_steps=sum(v["steps"] != v["python_steps"] for v in passed),
            max_projection_px=max(max(v["projection_px"].values()) for v in passed),
            max_abs_cm={k: max(v["abs_cm"][k] for v in passed) for k in passed[0]["abs_cm"]},
        )
    return summary


def atomic_json(path, data):
    partial = path.with_suffix(".partial")
    write_json(partial, data)
    partial.replace(path)


def evaluate(b, scratch, dest, config, entries):
    manifest = dest / "config.json"
    if manifest.exists():
        if config != json.loads(manifest.read_text()):
            raise ValueError("輸入、程式、環境或批次設定已改變，請改用新的輸出目錄。")
    else:
        atomic_json(manifest, config)
    results = {}
    for index, batch in enumerate(batched(entries, config["batch_size"])):
        path = dest / f"batch_{index:05}.json"
        if path.exists():
            records = json.loads(path.read_text())
        else:
            records = compare_batch(b, scratch, config, batch)
            atomic_json(path, records)
        expected = {f"fit_{row[0]}_{mode}" for row in batch for mode in ("hw", "h")}
        if records.keys() != expected:
            raise ValueError(f"{path.name} 缺少案例或出現未預期的案例。")
        results.update(records)
        errors = sum("error" in v for v in results.values())
        print(f"{len(results)}/{2 * len(entries)} 次擬合，{errors} 次未通過", flush=True)
    report = {
        "summary": summarize(results),
        "splits": {
            s: summarize({k: v for k, v in results.items() if k.startswith(f"fit_{s}_")})
            for s in SPLITS
            if any(k.startswith(f"fit_{s}_") for k in results)
        },
    }
    atomic_json(dest / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--split", choices=SPLITS, help="預設依序比對 testA 和 testB")
    parser.add_argument("--first", type=int, default=1, help="起始對數，從 1 算起")
    parser.add_argument("--limit", type=int, help="只跑指定對數")
    parser.add_argument("--batch-size", type=int, default=12, help="每批剪影對數，1–16")
    parser.add_argument("--simd", action="store_true")
    parser.add_argument("--resume", type=Path, help="繼續同一個輸出目錄的比對")
    args = parser.parse_args()
    if (
        not 1 <= args.batch_size <= 16
        or args.first < 1
        or (args.limit is not None and args.limit < 1)
    ):
        parser.error("--batch-size 須在 1–16，--first 和 --limit 須為正整數。")
    splits = [args.split] if args.split else SPLITS
    entries = [r for s in splits for r in records(args.data, s)][args.first - 1 :]
    if not entries or (args.limit and len(entries) < args.limit):
        parser.error("指定的剪影範圍超出資料集。")
    entries = entries[: args.limit]
    root = output_dir("evaluation") / "wasm"
    root.mkdir(exist_ok=True)
    if args.resume:
        dest = args.resume.resolve()
        if dest.parent != root.resolve() or not (dest / "config.json").is_file():
            parser.error("請指定 outputs/evaluation/wasm/ 下已有設定的 BodyM 比對目錄。")
    else:
        dest = root / f"bodym_{datetime.now():%Y%m%d_%H%M%S_%f}"
        dest.mkdir(mode=0o700)
    print(dest, flush=True)
    with TemporaryDirectory(dir=root) as tmp, threadpool_limits(limits=1, user_api="blas"):
        scratch = Path(tmp)
        build(scratch, simd=args.simd)
        b = body()
        write_model(scratch / "model.bin", b)
        write_calibration(scratch / "calibration.bin")
        config = configuration(entries, scratch, args.simd, args.batch_size)
        report = evaluate(b, scratch, dest, config, entries)
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    if report["summary"]["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
