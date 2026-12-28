"""若一律接受側面補縫建議會如何？Texel Part 1 看尺寸，Part 2 看重拍。

此為編輯功能的探索性壓力測試，與未編輯的主要驗證分開。沒有人工判斷裂縫真假。
"""

import argparse
import hashlib
import json
from itertools import combinations
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval, _people_mean
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_side_gaps import MAX_WIDTH, MIN_ROWS, preview_mask, side_gaps
from gnm_texel import SHA256, SOURCE, get_archive, paired_frames, selected_files
from gnm_texel_repeat import ARCHIVE, HEIGHT, trials

MODES = ("original", "edited")


def evaluate_pair(front, side, height):
    """No labels, ranges, recording sequence or clothing metadata in this step."""
    ranges = side_gaps(side)
    views = [side]
    if ranges:
        views.append(from_mask(preview_mask(side, ranges), "edited"))
    result = {"proposed": bool(ranges)}
    for key, v in zip(MODES[: len(views)], views, strict=True):
        try:
            fit = reconstruct(front, v, height).fit
            result[key] = [100 * fit.measurements[k] for k in CIRC]
        except ValueError:
            result[key] = None
    if not ranges:
        result["edited"] = result["original"]
    return result


def matched(pairs):
    entries = [(s, r) for s, rows in pairs.items() for r in rows]
    valid = [(s, r) for s, r in entries if all(r[k] is not None for k in MODES)]
    if not valid:
        raise ValueError("沒有共同完成的建模結果。")
    ids = np.asarray([s for s, r in valid])
    x, y = (np.asarray([r[k] for s, r in valid]) for k in MODES)
    diff = y - x
    return {
        "people": len(pairs),
        "pairs": len(entries),
        "proposals": sum(r["proposed"] for s, r in entries),
        "success": {k: sum(r[k] is not None for s, r in entries) for k in MODES},
        "matched_pairs": len(valid),
        "matched_people": len(np.unique(ids)),
        "edited_minus_original_cm": {
            key: float(_people_mean(col, ids).mean()) for key, col in zip(CIRC, diff.T, strict=True)
        },
        "mean_absolute_change_cm": float(_people_mean(abs(diff).mean(1), ids).mean()),
    }


def paired_scores(people):
    if not people:
        raise ValueError("沒有可比較的人員。")
    losses = np.asarray(people)
    if losses.shape != (len(people), 2, 3) or not np.isfinite(losses).all() or np.min(losses) < 0:
        raise ValueError("配對差異須為兩組非負三圍差。")
    avg = losses.mean(2)
    reduction = avg[:, 0] - avg[:, 1]
    return {
        "people": len(people),
        **{
            k: {
                "mean_cm": float(avg[:, i].mean()),
                "by_site_cm": dict(zip(CIRC, losses[:, i].mean(0).tolist(), strict=True)),
            }
            for i, k in enumerate(MODES)
        },
        "mean_reduction_cm": float(reduction.mean()),
        "ci95_cm": _interval(reduction),
        "smaller": int(np.sum(reduction > 1e-9)),
        "larger": int(np.sum(reduction < -1e-9)),
    }


def accuracy(samples):
    pairs = {}
    by_person = {}
    for row, views in samples:
        result = evaluate_pair(*views, row.height)
        pairs.setdefault(row.subject, []).append(result)
        if any(result[k] is None for k in MODES):
            continue
        ref = np.array([row.target[k] for k in CIRC])
        errors = abs(np.asarray([result[k] for k in MODES]) - ref)
        by_person.setdefault(row.subject, []).append(errors)
    return {
        **matched(pairs),
        "mae": paired_scores([np.mean(v, axis=0) for v in by_person.values()]),
    }


def stability(pairs):
    losses = []
    count = 0
    for results in pairs.values():
        # Never drop a bad repeat only on one side of the comparison.
        valid = [r for r in results if all(r[k] is not None for k in MODES)]
        changes = [
            [abs(np.asarray(a[k]) - np.asarray(b[k])) for k in MODES]
            for a, b in combinations(valid, 2)
        ]
        if changes:
            count += len(changes)
            losses.append(np.mean(changes, axis=0))
    out = matched(pairs)
    out["comparisons"] = count
    out["repeat_change"] = paired_scores(losses) if losses else None
    return out


def repeats(groups):
    buckets = {}
    for ident, g in tqdm(groups.items(), desc="Side gaps", mininterval=30):
        kinds = {v[0] for v in g.values()}
        if len(kinds) != 1 or len(g) != 5:
            raise ValueError("Texel 重拍或服裝分組不完整。")
        bucket = buckets.setdefault(kinds.pop(), {})
        bucket[ident] = [evaluate_pair(*views, HEIGHT) for kind, views, n in g.values()]
    return {k: stability(rows) for k, rows in buckets.items()}


def report(samples, groups):
    return {
        "source": SOURCE,
        "license": "CC BY-NC 4.0",
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "archive_sha256": {"part1": SHA256, "part2": ARCHIVE["sha256"]},
        "protocol": "Exploratory, all proposed side edits accepted. Same two binary views. No depth values, weight or manual decisions.",
        "max_gap_width_fraction": MAX_WIDTH,
        "min_row_fraction": MIN_ROWS,
        "part1": {"reference": "Portal MX", "height": "m12", **accuracy(samples)},
        "part2": {
            "normalized_height_cm": HEIGHT,
            "reference_girths": False,
            "groups": repeats(groups),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="依非商用研究授權取得 Texel Part 1 和 Part 2。"
    )
    parser.add_argument("--limit", type=int, help="快速測試。只取各資料集前 N 人，另存 smoke。")
    args = parser.parse_args()
    if args.limit is not None and args.limit not in range(1, 11):
        parser.error("--limit 須為 1 至 10 人。")
    folder = args.data / "texel"
    p = selected_files(get_archive(folder, args.download))
    num = 2 * args.limit if args.limit else None
    rows = [
        (r, [read_view(a, "mask"), read_view(b, "mask")])
        for r, a, b in list(paired_frames(p))[:num]
    ]
    groups = trials(get_archive(folder, args.download, **ARCHIVE), args.limit)
    with threadpool_limits(limits=1, user_api="blas"):
        study = report(rows, groups)
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("gap_smoke.json" if args.limit else "gap.json")
    dest.write_text(json.dumps(study, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(dest)
    print("Part 1 MAE reduction", study["part1"]["mae"]["mean_reduction_cm"])
    for name, row in study["part2"]["groups"].items():
        q = row["repeat_change"]
        print(name, "change reduction", q and q["mean_reduction_cm"])


if __name__ == "__main__":
    main()
