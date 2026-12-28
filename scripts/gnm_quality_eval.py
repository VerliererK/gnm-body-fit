"""驗證輸入複核提示及同一人選照。先完成網格推論，再用掃描標註計分。"""

import argparse
import hashlib
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _cases, _interval, _people_mean
from gnm_capture_check import check_alignment
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_retake_eval import CALIBRATION, POSE, mask_key, match
from gnm_weight_check import REVIEW_CM, compare_meshes

MODES = ("height", "recorded", "minus_8kg", "plus_8kg", "lb_as_kg")
KG_PER_LB = 0.45359237


def _estimate(job, *, crossed=False):
    """Receives neither subject IDs nor tape targets. No per-person choice of thresholds."""
    front, side, height, weight = job
    a, b = read_view(front, "mask"), read_view(side, "mask")
    out = {"alignment": check_alignment(a.profile, b.profile)}
    blank = None
    masses = (None, weight, weight - 8, weight + 8, weight / KG_PER_LB)
    for name, mass in zip(MODES, masses, strict=True):
        if crossed and name not in MODES[:2]:
            break
        if mass is not None and not 20 <= mass <= 300:
            out[name] = "out_of_range"
            continue
        try:
            result = reconstruct(a, b, height, mass)
        except ValueError:
            out[name] = "rejected"
            continue
        values = result.fit.measurements
        flags = set(result.fit.flags)
        row = {
            "cm": [100.0 * float(values[k]) for k in CIRC],
            "pose_or_shape": bool(flags & (POSE | CALIBRATION)),
            "bmi": "weight" in flags,
            "review": None,
        }
        if name == "height":
            blank = values
        elif blank is not None:
            check = compare_meshes(values, blank)
            row["review"] = check["review"]
            row["change"] = check["mean_absolute_change_cm"]
        if name in MODES[:2] and result.capture_score is not None:
            row["score"] = result.capture_score
        out[name] = row
    return (mask_key(a.mask), mask_key(b.mask)), out


def _crossed_estimate(job):
    return _estimate(job, crossed=True)


def infer(rows, workers, split):
    jobs = ((r.front, r.side, r.height, r.weight) for r in rows)
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        runs = pool.imap(_estimate, jobs, chunksize=2)
        return list(tqdm(runs, total=len(rows), desc=split, mininterval=30))


def infer_crossed(rows, runs, workers, split):
    """For each block infer (second front, first side) then (first front, second side)."""
    pairs, _ = match(rows, (key for key, out in runs))
    jobs = (
        (front, side, a.height, a.weight)
        for a, b in pairs
        for front, side in ((b.front, a.side), (a.front, b.side))
    )
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        results = pool.imap(_crossed_estimate, jobs, chunksize=2)
        return list(tqdm(results, total=2 * len(pairs), desc=split + " mixed", mininterval=30))


def _percent(values, subjects):
    per_person = 100 * _people_mean(np.asarray(values, float), subjects)
    return {"pct": float(per_person.mean()), "ci95_pct": _interval(per_person)}


def _subset(ids, prediction, reference, blank):
    """Compute conditional errors within the group, weighting every included person once."""
    error = abs(prediction - reference)
    loss = _people_mean(error.mean(axis=1), ids)
    contrast = _people_mean(abs(blank - reference).mean(axis=1), ids) - loss
    return {
        "people": len(loss),
        "pairs": len(ids),
        "mae_cm": float(loss.mean()),
        "mae_ci95_cm": _interval(loss),
        "any_above_5cm": _percent(error.max(axis=1) > 5, ids),
        "reduction_vs_blank_cm": float(contrast.mean()),
        "reduction_ci95_cm": _interval(contrast),
    }


def _mode_summary(rows, predictions, mode, min_people):
    valid = []
    failed = Counter()
    for r, entry in zip(rows, predictions, strict=True):
        current, blank = entry[mode], entry["height"]
        if isinstance(current, str):
            failed[current] += 1
        elif isinstance(blank, str):
            failed["no_reference_fit"] += 1
        else:
            valid.append((r, current, blank))
    result = {"excluded": dict(failed), "eligible": len(valid)}
    if not valid:
        return result
    ids = np.array([r.subject for r, a, b in valid])
    y = np.array([[r.target[k] for k in CIRC] for r, a, b in valid])
    current = np.asarray([a["cm"] for r, a, b in valid])
    blank = np.asarray([b["cm"] for r, a, b in valid])
    if not np.isfinite([y, current, blank]).all():
        raise ValueError("需要完整三圍。")
    result["all"] = _subset(ids, current, y, blank)
    if mode != "height":
        review = np.asarray([a["review"] for r, a, b in valid], bool)
        bmi = np.asarray([a["bmi"] for r, a, b in valid], bool)
        pose = np.asarray([a["pose_or_shape"] for r, a, b in valid], bool)
        change = [a["change"] for r, a, b in valid]
        result.update(
            review_pairs=int(review.sum()),
            review_rate=_percent(review, ids),
            bmi_rate=_percent(bmi, ids),
            either_rate=_percent(review | bmi, ids),
            new_without_pose_or_shape=_percent(review & ~pose, ids),
            average_change_cm=float(_people_mean(change, ids).mean()),
        )
        for key, keep in (("review", review), ("unmarked", ~review)):
            if len(set(ids[keep])) >= min_people:
                result[key] = _subset(ids[keep], current[keep], y[keep], blank[keep])
    return result


def selection_summary(trials, mode):
    """Compare one capture per disjoint block with random choice in expectation.

    Tied scores use the two losses with equal probability. Report a per-person
    bootstrap CI on paired differences. A lower score is always preferred.
    """
    ids, losses, flags, scores = [], [], [], []
    for left, original, replacement in trials:
        pair = [original[mode], replacement[mode]]
        if not all(isinstance(item, dict) and "score" in item for item in pair):
            continue
        ref = np.asarray([left.target[k] for k in CIRC])
        ids.append(left.subject)
        losses.append([np.abs(item["cm"] - ref).mean() for item in pair])
        flags.append([item["pose_or_shape"] for item in pair])
        scores.append([item["score"] for item in pair])
    result = {"trials": len(trials), "scored": len(ids)}
    if not ids:
        return result
    ids = np.asarray(ids)
    losses = np.asarray(losses)
    random_case = losses.mean(axis=1)
    random_person = _people_mean(random_case, ids)
    result["people"] = len(random_person)
    result["random_mae_cm"] = float(random_person.mean())
    result["first_mae_cm"] = float(_people_mean(losses[:, 0], ids).mean())
    result["second_mae_cm"] = float(_people_mean(losses[:, 1], ids).mean())
    binary = None
    for name, criteria in (("pose_or_shape", flags), ("disagreement", scores)):
        a, b = np.asarray(criteria, float).T
        picked = np.where(a < b, losses[:, 0], np.where(b < a, losses[:, 1], random_case))
        after = _people_mean(picked, ids)
        gain = random_person - after
        result[name] = {
            "decided": int(np.sum(a != b)),
            "mae_cm": float(after.mean()),
            "reduction_cm": float(gain.mean()),
            "reduction_ci95_cm": _interval(gain),
            "people_better_pct": float(np.mean(gain > 1e-9) * 100),
            "people_worse_pct": float(np.mean(gain < -1e-9) * 100),
        }
        if binary is None:
            binary = after
        else:
            result[name]["reduction_vs_alerts_cm"] = float((binary - after).mean())
            result[name]["vs_alerts_ci95_cm"] = _interval(binary - after)
    return result


def selection_trials(rows, runs, mixed):
    """Make pairs by image content, excluding reflections and repeat crops."""
    pairs, skipped = match(rows, (key for key, out in runs))
    if len(mixed) != 2 * len(pairs):
        raise ValueError("交叉配對的筆數不符。")
    lookup = {id(row): run for row, run in zip(rows, runs, strict=True)}
    cases = {"both": [], "front": [], "side": []}
    for index, (a, b) in enumerate(pairs):
        if a.subject != b.subject or any(a.target[k] != b.target[k] for k in CIRC):
            raise ValueError("交叉配對的掃描標註不一致。")
        (af, aside), first = lookup[id(a)]
        (bf, bside), second = lookup[id(b)]
        (k1, new_front), (k2, new_side) = mixed[2 * index : 2 * index + 2]
        if k1 != (bf, aside) or k2 != (af, bside):
            raise ValueError("交叉配對的剪影與原剪影不符。")
        cases["both"].append((a, first, second))
        cases["front"].extend(((a, first, new_front), (b, second, new_side)))
        cases["side"].extend(((a, first, new_side), (b, second, new_front)))
    return cases, skipped


def alignment_summary(rows, outcomes, cases, min_people):
    """Do not assume there is a true angle label in BodyM.

    Keep all starts with the advisory, even if the replacement triggers it too.
    Estimate effect of changing viewed image before ranking any estimates.
    """
    ids = np.asarray([r.subject for r in rows])
    flag = np.asarray([v["alignment"] for v in outcomes], bool)
    result = {
        "advised_pairs": int(flag.sum()),
        "advised_rate": _percent(flag, ids),
        "changes": {},
    }
    for name in ("front", "side"):
        advised = [(r, a, b) for r, a, b in cases[name] if a["alignment"]]
        result["changes"][name] = {"advised": len(advised)}
        for mode in MODES[:2]:
            starts = []
            losses = []
            for r, a, b in advised:
                if isinstance(a[mode], str) or isinstance(b[mode], str):
                    continue
                target = np.asarray([r.target[k] for k in CIRC])
                losses.append([abs(item[mode]["cm"] - target).mean() for item in (a, b)])
                starts.append(r.subject)
            if len(set(starts)) >= min_people:
                before, after = (_people_mean(values, starts) for values in np.asarray(losses).T)
                result["changes"][name][mode] = {
                    "people": len(before),
                    "starts": len(starts),
                    "before_cm": float(before.mean()),
                    "after_cm": float(after.mean()),
                    "reduction_cm": float((before - after).mean()),
                    "reduction_ci95_cm": _interval(before - after),
                    "people_better_pct": float(np.mean(before - after > 1e-9) * 100),
                }
    return result


def summarize(split, rows, runs, mixed, min_people=10):
    if not rows or len(rows) != len(runs):
        raise ValueError("樣本和推論筆數不符。")
    cases, skipped = selection_trials(rows, runs, mixed)
    outcomes = [out for key, out in runs]
    return {
        "split": split,
        "pairs": len(rows),
        "people": len({r.subject for r in rows}),
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "review_threshold_cm": REVIEW_CM,
        "protocol": (
            "Compare weighted and blank final mesh girths on identical views. "
            "Flag mean absolute change > 5 cm. BodyM measurements only for scoring. "
            "The pounds scenario passes recorded kg / 0.45359237 to the kg field. "
            "Do not count input rejections as detections. All rates and errors "
            "are person-balanced within the stated group. Selection compares "
            "disjoint two-capture blocks with random choice in expectation. "
            "Front and side each use both directions of a crossover in these blocks. "
            "Disagreement = max of normalized ensemble spread and median normalized "
            "PCA residual. Ties split equally. Pairs without both scores are excluded."
        ),
        "inputs": {name: _mode_summary(rows, outcomes, name, min_people) for name in MODES},
        "skipped": skipped,
        "alignment": alignment_summary(rows, outcomes, cases, min_people),
        "selection": {
            change: {name: selection_summary(trials, name) for name in MODES[:2]}
            for change, trials in cases.items()
        },
    }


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
        rows = list(_cases(split, args.data))[: args.limit]
        runs = infer(rows, args.workers, split)
        mixed = infer_crossed(rows, runs, args.workers, split)
        result = summarize(split, rows, runs, mixed)
        dest = folder / f"quality_{split}{'_smoke' if args.limit else ''}.json"
        with TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp) / "quality.json"
            stage.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
            stage.replace(dest)
        print(dest)


if __name__ == "__main__":
    main()
