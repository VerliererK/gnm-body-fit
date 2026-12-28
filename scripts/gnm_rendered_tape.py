"""NOMO 的 SMPL 渲染雙照對原掃描尺寸。依檔名配對同一人的標註，兩種腰圍分開評分。"""

import argparse
import hashlib
import io
import json
import zipfile
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _infer, summarize
from gnm_datasets import DATA, Sample
from gnm_nomo import AUX, DOI, LABELS, MEASURES, get_files, value
from gnm_paths import output_dir
from gnm_photos import FIXED, MATTING
from gnm_predict import MODEL_PATH
from gnm_rendered import CONDITIONS, files, paths


def cohorts(directory, records, limit=None):
    """Only held-out renders. Never use a neighboring ID to replace missing data."""
    root = directory / "rgb"
    groups = {g: {c: [] for c in CONDITIONS} for g in MEASURES}
    with zipfile.ZipFile(directory / LABELS) as archive:
        for key, dev in records:
            if dev:
                continue
            group = key.split("_", 1)[0]
            if limit and len(groups[group]["silh"]) >= limit:
                continue
            row = loadmat(
                io.BytesIO(archive.read(f"bodymeasurement_mat/{group}/{key}.mat")),
                simplify_cells=True,
            )["s"]
            target = {
                k: value(row, col)
                for k, col in (MEASURES[group] | AUX).items()
                if k != "crotch_height"
            }
            target["leg-length"] = value(row, AUX["crotch_height"])
            height = value(row, "Head_Top_Height")
            for condition in CONDITIONS:
                groups[group][condition].append(
                    Sample(key, *paths(root, key, condition), height, None, target)
                )
    return groups


def matched(groups, predictions):
    """Same complete subset across all backgrounds, same subject ordering."""
    summary = {}
    for g, inputs in groups.items():
        keys = tuple(MEASURES[g])
        results = predictions[g]
        group = summary[g] = {}
        valid = np.array(
            [
                all(isinstance(rows[i], list) for rows in results.values())
                for i in range(len(inputs["silh"]))
            ]
        )
        for mode, rows in inputs.items():
            scores = summarize(rows, results[mode], modes=("height",), primary_keys=keys)
            group[mode] = scores
            if not valid.all():
                usable = [
                    r if ok else "unpaired" for r, ok in zip(results[mode], valid, strict=True)
                ]
                scores["paired_primary"] = (
                    summarize(rows, usable, modes=("height",), primary_keys=keys)
                    .get("height", {})
                    .get("primary")
                )
            else:
                scores["paired_primary"] = scores.get("height", {}).get("primary")
        group["keys"] = keys
        group["paired_success"] = int(valid.sum())
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int, help="每組前 N 個樣本的 smoke 測試。")
    p.add_argument("--download", action="store_true", help="下載渲染子集與對應的掃描標註。")
    p.add_argument("--fixed", action="store_true", help="對照 960 px、固定門檻 0.35、引導濾波。")
    p.add_argument("--geometry-only", action="store_true")
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        p.error("--limit、--workers 須為正整數。")
    directory = args.data / "nomo"
    get_files(directory, args.download, labels_only=True)
    records = files(directory / "rgb", args.download)
    samples = cohorts(directory, records, args.limit)
    config = FIXED if args.fixed else MATTING
    infer = partial(_infer, matting=config)
    results = {g: {} for g in samples}
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for g, inputs in samples.items():
            for mode, rows in inputs.items():
                jobs = ((r.front, r.side, r.height, None, args.geometry_only) for r in rows)
                results[g][mode] = list(
                    tqdm(
                        pool.imap(infer, jobs), total=len(rows), desc=f"{g} {mode}", mininterval=20
                    )
                )
    report = matched(samples, results)
    report.update(
        source=DOI,
        input="SMPL renders paired by filename with tailor records",
        height="Head_Top_Height",
        weight=None,
        matting=config,
        unit="cm",
        model_sha256=None
        if args.geometry_only
        else hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    )
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    suffix = "_geometry" if args.geometry_only else ""
    suffix += "_fixed" if args.fixed else ""
    suffix += "_smoke" if args.limit else ""
    dest = out / f"rendered_tape{suffix}.json"
    dest.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    print(dest)
    for group in samples:
        for key in CONDITIONS:
            print(group, key, report[group][key]["paired_primary"])


if __name__ == "__main__":
    main()
