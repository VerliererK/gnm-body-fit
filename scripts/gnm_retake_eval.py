"""同一人兩次正側剪影交叉配對。每次建模只用兩張，分開評估輸出變化和準確度。"""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES, _cases, _interval, _people_mean, weighted_quantile
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

# Each direction starts from an actual pair. Indices 2 and 3 swap just one image.
PAIRING = ((0, 0), (1, 1), (1, 0), (0, 1))
DIRECTIONS = ((0, 2, 3, 1), (1, 3, 2, 0))
CHANGES = ("front", "side", "both")
# Pre-existing warnings. No thresholds estimated on the test cohorts.
POSE = {"arms", "raised", "stance", "side_gap", "side_pose", "order"}
CALIBRATION = {"shape", "unstable"}
EDGE = {"front_cropped", "side_cropped", "front_edges", "side_edges"}


def mask_key(mask):
    """Discard padding. Treat exact horizontal reflections as the same observation."""
    rows = np.flatnonzero(mask.any(1))
    cols = np.flatnonzero(mask.any(0))
    crop = mask[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1]
    digest = hashlib.sha256(str(crop.shape).encode())
    digest.update(min(np.packbits(crop).tobytes(), np.packbits(crop[:, ::-1]).tobytes()))
    return digest.digest()


def fingerprints(views):
    return tuple(mask_key(read_view(p, "mask").mask) for p in views)


def match(samples, keys):
    """Greedy, file-order, no repeat of any selected view within a subject."""
    groups = defaultdict(list)
    for row, (front, side) in zip(samples, keys, strict=True):
        groups[row.subject].append((row, front, side))
    trials = []
    remaining = Counter()
    for items in groups.values():
        used = set()
        pending = None
        for item in items:
            row, front, side = item
            if front in used or side in used:
                remaining["reused"] += 1
                continue
            used.update((front, side))
            if pending is None:
                pending = row
            else:
                if (row.height, row.weight) != (pending.height, pending.weight):
                    raise ValueError("同一人的身高體重紀錄不一致。")
                trials.append((pending, row))
                pending = None
        if pending is not None:
            remaining["unpaired"] += 1
    return trials, dict(remaining)


def infer_trial(job):
    """No subject ID, group label or tape measurement is given to the fitter."""
    fronts, sides, height, weight = job
    try:
        front, side = ([read_view(path, "mask") for path in paths] for paths in (fronts, sides))
        results, flags = [], []
        for mass in (None, weight):
            sizes, alerts = [], []
            for i, j in PAIRING:
                fit = reconstruct(front[i], side[j], height, mass).fit
                sizes.append([100 * fit.measurements[k] for k in CIRC])
                alerts.append(set(fit.flags))
            results.append(sizes)
            flags.append(alerts)
        return np.asarray(results), flags
    except ValueError as exc:
        return str(exc)


def _metric(values, ids):
    return dict(zip(CIRC, (float(_people_mean(v, ids).mean()) for v in values.T), strict=True))


def comparison(y, ids, pred):
    """pred is an N × 4 × 3 array in reference, front, side, both order."""
    error = np.abs(pred - y[:, None])
    start = _people_mean(error[:, 0].mean(axis=1), ids)
    out = {
        "people": len(start),
        "starts": len(ids),
        "baseline_mae_cm": float(start.mean()),
        "baseline_by_site_cm": _metric(error[:, 0], ids),
    }
    _, group, count = np.unique(ids, return_inverse=True, return_counts=True)
    for k, key in enumerate(CHANGES, 1):
        change = abs(pred[:, k] - pred[:, 0])
        per_case = change.mean(axis=1)
        delta = _people_mean(per_case, ids)
        after = _people_mean(error[:, k].mean(axis=1), ids)
        reduction = start - after
        out[key] = {
            "mean_change_cm": float(delta.mean()),
            "change_ci95_cm": _interval(delta),
            "p90_change_cm": weighted_quantile(per_case, 1 / count[group], 0.90),
            "change_by_site_cm": _metric(change, ids),
            "mae_cm": float(after.mean()),
            "mae_by_site_cm": _metric(error[:, k], ids),
            "reduction_cm": float(reduction.mean()),
            "reduction_ci95_cm": _interval(reduction),
            "people_improved_pct": float(np.mean(reduction > 1e-9) * 100),
        }
    side_minus_front = (abs(pred[:, 2] - pred[:, 0]) - abs(pred[:, 1] - pred[:, 0])).mean(axis=1)
    contrast = _people_mean(side_minus_front, ids)
    out["side_minus_front_change_cm"] = float(contrast.mean())
    out["contrast_ci95_cm"] = _interval(contrast)
    return out


def summarize(trials, runs, min_people=10):
    valid = [(pair, run) for pair, run in zip(trials, runs, strict=True) if isinstance(run, tuple)]
    out = {
        "trials": len(trials),
        "complete_trials": len(valid),
        "failures": dict(Counter(run for run in runs if isinstance(run, str))),
    }
    if not valid:
        return out
    ids = np.repeat([a.subject for (a, _), _run in valid], 2)
    reference = []
    for (a, b), _run in valid:
        if a.subject != b.subject or any(a.target[k] != b.target[k] for k in CIRC):
            raise ValueError("同一人的掃描標註不一致。")
        reference.extend([[a.target[k] for k in CIRC]] * 2)
    y = np.asarray(reference)
    values = np.stack([run[0] for pair, run in valid])
    if values.shape != (len(valid), len(MODES), 4, len(CIRC)):
        raise ValueError("交叉配對的重建數不正確。")
    if not (np.isfinite(y).all() and np.isfinite(values).all()):
        raise ValueError("配對與標註需要完整的三圍。")
    for index, mode in enumerate(MODES):
        pred = values[:, index][:, DIRECTIONS].reshape(-1, 4, len(CIRC))
        alerts = [run[1][index][i] for pair, run in valid for i in (0, 1)]
        # Classify the starting pair only. Never select on a measurement, an
        # improvement or whether the replacement photo also produced a warning.
        groups = {
            "all": np.ones(len(ids), bool),
            "no_warning": np.array([not flags for flags in alerts]),
            "any_warning": np.array([bool(flags) for flags in alerts]),
            "boundary_only": np.array([bool(f) and f <= EDGE for f in alerts]),
            "pose_or_calibration": np.array([bool(f & (POSE | CALIBRATION)) for f in alerts]),
            "pose": np.array([bool(f & POSE) for f in alerts]),
            "calibration": np.array([bool(f & CALIBRATION) for f in alerts]),
        }
        out[mode] = {}
        for name, keep in groups.items():
            if len(set(ids[keep])) >= min_people:
                out[mode][name] = comparison(y[keep], ids[keep], pred[keep])
    return out


def evaluate(split, data, workers, limit):
    rows = list(_cases(split, data))
    views = ((row.front, row.side) for row in rows)
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        keys = pool.imap(fingerprints, views, chunksize=8)
        trials, skipped = match(rows, tqdm(keys, total=len(rows), desc=split, mininterval=20))
        selected = trials[:limit]
        jobs = (((a.front, b.front), (a.side, b.side), a.height, a.weight) for a, b in selected)
        runs = list(
            tqdm(pool.imap(infer_trial, jobs), total=len(selected), desc=split, mininterval=30)
        )
    result = summarize(selected, runs)
    result.update(
        split=split,
        source_pairs=len(rows),
        source_people=len({r.subject for r in rows}),
        matched_people=len({a.subject for a, _ in trials}),
        matched_trials=len(trials),
        skipped=skipped,
        model_sha256=hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        subject_weighted=True,
        protocol=(
            "BodyM distinct silhouettes, greedy disjoint two-pair blocks per person in CSV "
            "order. Symmetric crossover of front and side. Both original pairs used as "
            "starts. Subgroups use starting flags only and require at least 10 people."
        ),
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--splits", nargs="+", choices=("testA", "testB"), default=["testB", "testA"]
    )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--workers、--limit 須為正整數。")
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    for split in args.splits:
        report = evaluate(split, args.data, args.workers, args.limit)
        dest = folder / f"retake_{split}{'_smoke' if args.limit else ''}.json"
        with TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp) / dest.name
            path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            )
            path.replace(dest)
        print(dest, report["complete_trials"], "/", report["trials"], flush=True)
        if not report["complete_trials"]:
            parser.error("未取得完整的交叉配對結果。")


if __name__ == "__main__":
    main()
