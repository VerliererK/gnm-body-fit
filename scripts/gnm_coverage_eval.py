"""重現頭腳遺漏提醒。各人第一對未碰上下邊界的剪影，人工刪除一端。"""

import argparse
import hashlib
import json
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES, _cases, _interval
from gnm_coverage import (
    ORDER,
    coverage_flags,
    detector_settings,
    load_detector,
)
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

ENDS = {"head": (4, 8, 12), "feet": (4, 6, 10)}
BOUNDARIES = ("straight", "irregular")
MODERATE = {"head": 8, "feet": 6}
PROTOCOL = "First BodyM pair per person clear of top and bottom edges. Single-view foreground truncation v1."


def truncated(view, end, percent, boundary):
    """Cut the foreground but leave the image margins intact. Hold the other view fixed."""
    p = view.profile
    is_top = end == "head"
    h = p.height_px
    y = p.top + (percent / 100 if is_top else 1 - percent / 100) * h
    if boundary == "irregular":
        # A different sum of harmonics from the random curves used in training.
        u = 2 * np.pi * np.arange(view.mask.shape[1]) / h
        y += h * (
            0.009 * np.cos(7 * u + 1.3)
            + 0.003 * np.sin(16 * u - 0.8)
            + 0.002 * np.cos(4 * u + 0.55)
        )
    elif boundary != "straight":
        raise ValueError("未知的缺損邊界。")
    rows = np.arange(view.mask.shape[0])[:, None]
    partial = view.mask & ((rows >= y) if is_top else (rows <= y))
    return from_mask(partial)


def inspect_pair(paths):
    edge, alerts = [], []
    for name, path in zip(("front", "side"), paths, strict=True):
        view = read_view(path, "mask")
        p = view.profile
        edge.append("cropped" in p.flags)
        alerts.extend(coverage_flags(view, name))
    return edge, alerts


def predict(pair, height, weight):
    predictions = []
    for mass in (None, weight):
        try:
            fit = reconstruct(*pair, height, mass).fit
        except ValueError:
            return None
        predictions.append([100 * fit.measurements[k] for k in CIRC])
    return np.array(predictions)


def experiment(job):
    """Inputs have no reference measurements, identities or demographic labels."""
    front, side, height, weight = job
    pair = (read_view(front, "mask"), read_view(side, "mask"))
    original = predict(pair, height, weight)
    trials = {}
    for key in ORDER:
        view, end = key.split("_")
        i = int(view == "side")
        for percent in ENDS[end]:
            for boundary in BOUNDARIES:
                k = key, percent, boundary
                trial = list(pair)
                try:
                    trial[i] = truncated(pair[i], end, percent, boundary)
                except ValueError:
                    trials[k] = None
                    continue
                alerted = key in coverage_flags(trial[i], view)
                effect = predict(trial, height, weight) if percent == MODERATE[end] else None
                trials[k] = alerted, effect
    return original, trials


def choices(rows, observed):
    """Selection depends only on order and top/bottom edge contact, not alert scores."""
    first = {}
    for row, (edge, _) in zip(rows, observed, strict=True):
        if not any(edge):
            first.setdefault(row.subject, row)
    return list(first.values())


def paired_scores(predictions):
    """[person, original/partial/reference, input mode, girth]. All inputs paired."""
    original, partial, target = np.stack(predictions).transpose(1, 0, 2, 3)
    out = {"matched_people": len(predictions)}
    for i, mode in enumerate(MODES):
        base = np.abs(original[:, i] - target[:, i]).mean(axis=1)
        altered = np.abs(partial[:, i] - target[:, i]).mean(axis=1)
        change = partial[:, i] - original[:, i]
        out[mode] = {
            "original_mae_cm": float(base.mean()),
            "truncated_mae_cm": float(altered.mean()),
            "mae_increase_ci95_cm": _interval(altered - base),
            "mean_absolute_change_cm": float(np.abs(change).mean()),
            "mean_change_cm": dict(zip(CIRC, change.mean(axis=0).tolist(), strict=True)),
            "worse_people": int(np.sum(altered > base)),
        }
    return out


def summarize(rows, observed, selected, runs):
    report = {
        "people": len({r.subject for r in rows}),
        "pairs": len(rows),
        "touching_pairs": sum(any(edge) for edge, _ in observed),
        "original_alert_pairs": sum(bool(alerts) for _, alerts in observed),
        "original_alert_people": len(
            {r.subject for r, (_, a) in zip(rows, observed, strict=True) if a}
        ),
        "selected_people": len(selected),
        "ends": {},
    }
    for key in ORDER:
        view, end = key.split("_")
        i = int(view == "side")
        part = report["ends"][key] = {
            "touching_views": sum(edge[i] for edge, _ in observed),
            "original_alerts": sum(key in alerts for _, alerts in observed),
            "by_percent": {},
        }
        for pct in ENDS[end]:
            rates = part["by_percent"][str(pct)] = {}
            for boundary in BOUNDARIES:
                outcomes = []
                changes = []
                for row, (original, trials) in zip(selected, runs, strict=True):
                    t = trials[key, pct, boundary]
                    if t is None:
                        continue
                    outcomes.append(t[0])
                    if t[1] is not None and original is not None:
                        target = np.array([row.target[k] for k in CIRC])
                        if np.isfinite(target).all():
                            changes.append(
                                [original, t[1], np.broadcast_to(target, original.shape)]
                            )
                rates[boundary] = {"valid_views": len(outcomes), "alerted": sum(outcomes)}
                if changes:
                    rates[boundary].update(paired_scores(changes))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int, help="各組前 N 對，另存 smoke。")
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--workers、--limit 需為正整數。")
    if load_detector() is None:
        parser.error("請先放入已驗證的頭腳提醒權重。")
    report = {
        "protocol": PROTOCOL,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        **detector_settings(),
        "comparison_percent": MODERATE,
    }
    with threadpool_limits(limits=1), Pool(args.workers) as pool:
        for split in ("testA", "testB"):
            rows = list(_cases(split, args.data))[: args.limit]
            jobs = [(r.front, r.side) for r in rows]
            observed = list(
                tqdm(
                    pool.imap(inspect_pair, jobs, chunksize=4),
                    total=len(jobs),
                    desc=split,
                    mininterval=25,
                )
            )
            selected = choices(rows, observed)
            jobs = [(r.front, r.side, r.height, r.weight) for r in selected]
            print(
                split,
                len(selected),
                "eligible",
                sum(bool(a) for _, a in observed),
                "original alerts",
                flush=True,
            )
            runs = list(
                tqdm(
                    pool.imap(experiment, jobs),
                    total=len(jobs),
                    desc=split + " partial",
                    mininterval=25,
                )
            )
            report[split] = summarize(rows, observed, selected, runs)
    directory = output_dir("evaluation") / "photo"
    directory.mkdir(exist_ok=True)
    dest = directory / ("coverage_smoke.json" if args.limit else "coverage.json")
    with TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        stage.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
