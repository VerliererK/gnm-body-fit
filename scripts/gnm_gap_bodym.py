"""只看 BodyM 會出現側面補縫建議的剪影，量化一律接受的影響。

保留原資料集的分割，逐張檢查。先決定有無建議，再建模，最後才讀參考值。
該資料沒有標示空隙真假，無法評估使用者核對原圖後的實際效果。
"""

import argparse
import hashlib
import json
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES, _cases, stats
from gnm_datasets import CIRC, DATA
from gnm_gap_eval import MODES as EDIT_MODES
from gnm_gap_eval import matched, paired_scores
from gnm_paths import output_dir
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_side_gaps import MAX_WIDTH, MIN_ROWS, preview_mask, side_gaps


def infer(job):
    """Do not load a label or a subject ID in the worker."""
    front, side, height, weight = job
    original = read_view(side, "mask")
    ranges = side_gaps(original)
    if not ranges:
        return None
    a = read_view(front, "mask")
    edited = from_mask(preview_mask(original, ranges), "edited")
    result = {}
    for key, mass in zip(MODES, (None, weight), strict=True):
        row = result[key] = {"proposed": True}
        for name, b in zip(EDIT_MODES, (original, edited), strict=True):
            try:
                actual = reconstruct(a, b, height, mass).fit.measurements
                row[name] = [100 * actual[k] for k in CIRC]
            except ValueError:
                row[name] = None
    return result


def summarize(rows, predictions):
    groups = {key: defaultdict(list) for key in MODES}
    abs_error = {key: defaultdict(list) for key in MODES}
    magnitudes = {key: [] for key in MODES}
    ids = []
    affected = []
    successful = {key: dict.fromkeys(EDIT_MODES, 0) for key in MODES}
    for row, result in zip(rows, predictions, strict=True):
        if result is None:
            continue
        affected.append(row.subject)
        for key in MODES:
            for version in EDIT_MODES:
                successful[key][version] += result[key][version] is not None
        if any(result[key][version] is None for key in MODES for version in EDIT_MODES):
            continue
        target = np.array([row.target[k] for k in CIRC])
        if not np.isfinite(target).all():
            continue
        ids.append(row.subject)
        for key in MODES:
            trial = result[key]
            groups[key][row.subject].append(trial)
            prediction = np.array([trial[k] for k in EDIT_MODES])
            abs_error[key][row.subject].append(abs(prediction - target))
            magnitudes[key].append(float(abs(prediction[1] - prediction[0]).mean()))
    summary = {
        "people": len({r.subject for r in rows}),
        "pairs": len(rows),
        "proposals": len(affected),
        "affected_people": len(set(affected)),
        "success": successful,
        "matched_pairs": len(ids),
        "matched_people": len(set(ids)),
    }
    if ids:
        for key in MODES:
            impacts = matched(groups[key])
            summary[key] = {
                "mae": paired_scores(
                    [np.mean(values, axis=0) for values in abs_error[key].values()]
                ),
                "edited_minus_original_cm": impacts["edited_minus_original_cm"],
                "absolute_change_cm": stats(np.asarray(magnitudes[key]), np.asarray(ids)),
            }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int, help="每組只用前 N 對剪影，另存 smoke。")
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--limit、--workers 須為正整數。")
    report = {
        "protocol": "BodyM. All side edits accepted. Only proposals with four valid fits. Subject weighted.",
        "max_gap_width_fraction": MAX_WIDTH,
        "min_row_fraction": MIN_ROWS,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    }
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for split in ("testA", "testB"):
            rows = list(_cases(split, args.data))[: args.limit]
            jobs = [(r.front, r.side, r.height, r.weight) for r in rows]
            preds = tqdm(
                pool.imap(infer, jobs, chunksize=4), total=len(rows), desc=split, mininterval=20
            )
            group = report[split] = summarize(rows, preds)
            print(split, group["proposals"], "proposed,", group["matched_pairs"], "matched")
            for key in MODES:
                if key in group:
                    print(key, group[key]["mae"])
    directory = output_dir("evaluation") / "photo"
    directory.mkdir(exist_ok=True)
    dest = directory / ("gap_bodym_smoke.json" if args.limit else "gap_bodym.json")
    with TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        stage.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
