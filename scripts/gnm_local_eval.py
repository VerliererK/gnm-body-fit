"""用自己的研究樣本驗證。皮尺標註只供建模結束後評分，不寫入模型。"""

import argparse
import csv
import hashlib
import json
import math
import re
from datetime import datetime
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import CIRC, MEASURES, MODES, _infer, _interval, _people_mean, stats, summarize
from gnm_datasets import Sample
from gnm_measure import GIRTHS, torso_at
from gnm_model import body
from gnm_paths import output_dir
from gnm_pipeline import validate_inputs
from gnm_predict import MODEL_PATH

REQUIRED = ("subject", "front", "side", "height_cm", "chest_cm", "waist_cm", "hip_cm")
OPTIONAL = tuple(k for k in GIRTHS if k not in (*CIRC, "natural_waist"))
LEVELS = tuple(k + "_height_cm" for k in CIRC)


def _positive(row, key):
    try:
        value = float(row[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{key} 請填數值。") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{key} 須為正數。")
    return value


def _photo(folder, value):
    if not value:
        raise ValueError("需要正面照和側面照。")
    path = folder / value
    if not path.is_file():
        raise ValueError("找不到照片，請檢查相對於 CSV 所在目錄的路徑。")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").digest()
    return path, digest


def read_cohort(path, waist_key):
    """One row per pair. Keep repeated captures grouped by anonymous study ID."""
    if waist_key not in ("waist", "natural_waist"):
        raise ValueError("腰圍定義無效。")
    rows = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or any(k not in reader.fieldnames for k in REQUIRED):
            raise ValueError("CSV 需要欄位 " + ", ".join(REQUIRED))
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("CSV 有重複欄位。")
        for row in reader:
            try:
                identity = (row["subject"] or "").strip()
                if not identity:
                    raise ValueError("請填寫匿名 subject 代號。")
                height = _positive(row, "height_cm")
                weight = (
                    _positive(row, "weight_kg") if (row.get("weight_kg") or "").strip() else None
                )
                validate_inputs(height, weight)
                target = {
                    "chest": _positive(row, "chest_cm"),
                    waist_key: _positive(row, "waist_cm"),
                    "hip": _positive(row, "hip_cm"),
                }
                for k in OPTIONAL:
                    if (row.get(k + "_cm") or "").strip():
                        target[k] = _positive(row, k + "_cm")
                previous = height
                for key in LEVELS:
                    if (row.get(key) or "").strip():
                        level = _positive(row, key)
                        if level >= previous:
                            raise ValueError("離地高度須符合身高 > 胸 > 腰 > 臀。")
                        previous = target[key] = level
                front, first = _photo(path.parent, row["front"])
                side, second = _photo(path.parent, row["side"])
                if (first, second) in seen:
                    raise ValueError("這組照片已在前面使用，請移除重複列。")
                seen.add((first, second))
                rows.append(Sample(identity, front, side, height, weight, target))
            except ValueError as exc:
                raise ValueError(f"CSV 第 {reader.line_num} 行有誤。{exc}") from exc
    if not rows:
        raise ValueError("CSV 沒有資料。")
    return rows


def jobs(rows, geometry):
    # Use the exact inference path of the public datasets. Nothing from the
    # reference columns or subject identifier is passed to a worker.
    for r in rows:
        yield r.front, r.side, r.height, r.weight, geometry


def matched_tapes(run, levels):
    """Evaluate the fixed shape, without refitting, at the measured heights."""
    b = body()
    vertices = b.vertices(run["shape"])
    vertices[:, 1] -= vertices[:, 1].min()
    bottom, top = run["bounds"]
    return [
        100 * torso_at(b, vertices, cm / 100).area if bottom <= cm / 100 <= top else np.nan
        for cm in levels
    ]


def score_levels(rows, results, keys):
    """Compare automatic and measured locations on exactly the same pairs."""
    evaluated = []
    with threadpool_limits(limits=1, user_api="blas"):
        for row, runs in zip(rows, results, strict=True):
            if not any(k in row.target for k in LEVELS):
                continue
            levels = [row.target.get(k, np.nan) for k in LEVELS]
            tapes = [matched_tapes(run, levels) for run in runs] if isinstance(runs, list) else []
            evaluated.append((row, runs, tapes))
    report = {}
    for population, modes in (("all", ("height",)), ("paired", MODES)):
        group = [r for r in evaluated if population == "all" or r[0].weight is not None]
        if not group:
            continue
        by_location = {}
        for idx, (level_key, auto_key) in enumerate(zip(LEVELS, keys, strict=True)):
            subset = [r for r in group if level_key in r[0].target]
            if not subset:
                continue
            valid = [
                (r, runs, values)
                for r, runs, values in subset
                if values and all(np.isfinite(v[idx]) for v in values[: len(modes)])
            ]
            failures = sum(not v for _, _, v in subset)
            item = {
                "requested_pairs": len(subset),
                "failed_fits": failures,
                "outside_torso": len(subset) - len(valid) - failures,
                "scored_pairs": len(valid),
                "automatic_key": auto_key,
            }
            if valid:
                ids = np.asarray([row.subject for row, _, _ in valid])
                target = np.asarray([row.target[auto_key] for row, _, _ in valid])
                for i, mode in enumerate(modes):
                    automatic = np.asarray(
                        [runs[i]["cm"][MEASURES.index(auto_key)] for _, runs, _ in valid]
                    )
                    fixed = np.asarray([v[i][idx] for _, _, v in valid])
                    diff = _people_mean(abs(automatic - target) - abs(fixed - target), ids)
                    item[mode] = {
                        "automatic": stats(automatic - target, ids),
                        "measured_height": stats(fixed - target, ids),
                        "mae_reduction_cm": float(diff.mean()),
                        "reduction_ci95_cm": _interval(diff),
                    }
            by_location[CIRC[idx]] = item
        report[population] = by_location
    return report


def evaluate(rows, results, waist_key, geometry=False):
    """All height-only and matched height-vs-weight populations are distinct."""
    keys = ("chest", waist_key, "hip")
    paired = [(row, run) for row, run in zip(rows, results, strict=True) if row.weight is not None]
    report = {
        "unit": "cm",
        "subject_weighted": True,
        "primary_keys": keys,
        "model_sha256": None if geometry else hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "all": summarize(rows, results, modes=("height",), primary_keys=keys),
    }
    if paired:
        report["paired"] = summarize(*zip(*paired, strict=True), modes=MODES, primary_keys=keys)
    if any(any(k in row.target for k in LEVELS) for row in rows):
        report["at_measured_heights"] = score_levels(rows, results, keys)
    return report


def write_report(summary, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
        raise ValueError("輸出名稱可使用 1–80 個英文字母、數字、底線或連字號。")
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / f"local_{name}.json"
    data = json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2)
    with dest.open("x", encoding="utf-8") as stream:
        stream.write(data + "\n")
    return dest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path, help="每組正、側面照片一列。同一人重拍請用相同匿名代號。")
    p.add_argument(
        "--waist",
        choices=["natural", "reference"],
        default="natural",
        help="預設腰圍量最細處。reference 比對下腹部參考截面。",
    )
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--geometry-only", action="store_true")
    p.add_argument("--name", default=datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    args = p.parse_args()
    if args.workers < 1:
        p.error("--workers 須大於 0")
    waist_key = "natural_waist" if args.waist == "natural" else "waist"
    try:
        rows = read_cohort(args.csv, waist_key)
        with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
            include_shape = any(any(k in row.target for k in LEVELS) for row in rows)
            runs = pool.imap(
                partial(_infer, include_shape=include_shape), jobs(rows, args.geometry_only)
            )
            results = list(tqdm(runs, total=len(rows), desc="真人驗證"))
        report = evaluate(rows, results, waist_key, args.geometry_only)
        dest = write_report(report, args.name)
    except (ValueError, RuntimeError, OSError, csv.Error) as exc:
        p.error(str(exc))
    for group in ("all", "paired"):
        if group not in report:
            continue
        item = report[group]
        print(group, item["success"], "/", item["pairs"])
        for mode in MODES:
            if mode in item:
                print(mode, "三圍 MAE", round(item[mode]["primary"]["macro_mae_cm"], 2), "cm")
    for group, levels in report.get("at_measured_heights", {}).items():
        for key, item in levels.items():
            print(group, key, "同高度可比", item["scored_pairs"], "/", item["requested_pairs"])
            for mode in MODES:
                if mode in item:
                    print(
                        mode,
                        "自動選位 MAE",
                        round(item[mode]["automatic"]["mae"], 2),
                        "cm，同高度 MAE",
                        round(item[mode]["measured_height"]["mae"], 2),
                        "cm",
                    )
    print(dest)
    if report["all"]["success"] == 0:
        p.error("所有樣本均失敗，請檢查報告所列原因。")


if __name__ == "__main__":
    main()
