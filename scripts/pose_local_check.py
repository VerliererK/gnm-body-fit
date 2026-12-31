"""用本機 CSV 配對比較凍結的研究版與原版。僅回傳按人等權的彙總結果。"""

import argparse
import csv
import json
import os
from dataclasses import replace
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES
from gnm_datasets import CIRC
from gnm_local_eval import LEVELS, matched_tapes, read_cohort, write_report
from gnm_photos import read_view
from gnm_retake_eval import mask_key
from pose_nomo_check import METHODS, Outcome, infer
from pose_study import estimator, freeze
from pose_study.metrics import _comparison, compare, retake_pairs, tally


def capture(job):
    """No participant identifier, tape values or tape levels enter reconstruction."""
    front, side, height, weight = job
    views, keys = [], []
    for path in (front, side):
        try:
            view = read_view(path)
        except (OSError, ValueError):
            # Keep a failed attempt in its original position. It can never
            # contribute to a successful accuracy or retake comparison.
            keys.append(object())
        else:
            views.append(view)
            keys.append(mask_key(view.mask))
    result = {"keys": tuple(keys)}
    for mode, mass in zip(MODES, (None, weight), strict=True):
        if mode == "height_weight" and mass is None:
            continue
        result[mode] = [
            infer(views, height, partial(method, weight_kg=mass))
            if len(views) == 2
            else Outcome({}, failure="image")
            for method in METHODS.values()
        ]
    return result


def at_levels(rows, runs, ids, truth, pred):
    """Compare the same two finished meshes at each recorded tape height."""
    levels = np.asarray([[row.target.get(k, np.nan) for k in LEVELS] for row in rows])
    measured = np.full_like(pred, np.nan)
    for i in np.flatnonzero(np.isfinite(levels).any(1) & np.isfinite(pred).all((1, 2))):
        for j, run in enumerate(runs[i]):
            measured[i, j] = matched_tapes({"shape": run.shape, "bounds": run.bounds}, levels[i])
    result = {}
    for i, site in enumerate(CIRC):
        requested = np.isfinite(levels[:, i])
        if not requested.any():
            continue
        built = requested & np.isfinite(pred[:, :, i]).all(1)
        valid = built & np.isfinite(measured[:, :, i]).all(1)
        item = {
            "requested_pairs": int(requested.sum()),
            "failed_fits": int((requested & ~built).sum()),
            "outside_torso": int((built & ~valid).sum()),
            "scored_pairs": int(valid.sum()),
            "people": len(np.unique(ids[valid])),
        }
        if valid.any():
            for name, values in (("automatic", pred), ("measured_height", measured)):
                errors = abs(values[valid, :, i] - truth[valid, i, None])
                item[name + "_mae_cm"] = _comparison(*errors.T, ids[valid])
        result[site] = item
    return result


def summarize(rows, results, sites, mode):
    ids = np.array([r.subject for r in rows])
    truth = np.array([[r.target[k] for k in sites] for r in rows])
    runs = [r[mode] for r in results]
    pred = np.array([[[o.cm.get(k, np.nan) for k in sites] for o in pair] for pair in runs], float)
    stats = compare(ids, truth, pred[:, 0], pred[:, 1])
    for i, label in enumerate(METHODS):
        stats[label + "_notes"] = {
            "failures": tally(pair[i].failure for pair in runs),
            "fallbacks": tally(pair[i].fallback for pair in runs),
        }
    # Group identical capture conditions for matching only. Each participant
    # still gets one vote. Independent tape readings may differ on a retake.
    groups = [replace(r, subject=f"{r.height}/{r.weight}/{r.subject}") for r in rows]
    trials, stats["unmatched"] = retake_pairs(groups, [r["keys"] for r in results])
    if len(trials):
        unlabeled = np.full(truth.shape, np.nan)
        stats["retakes"] = compare(ids, unlabeled, pred[:, 0], pred[:, 1], trials)["retakes"]
    stats["at_measured_heights"] = at_levels(rows, runs, ids, truth, pred)
    return stats


def report(rows, results, waist_key):
    sites = ("chest", waist_key, "hip")
    out = {"sites": sites, "all": {"height": summarize(rows, results, sites, "height")}}
    paired = [(r, v) for r, v in zip(rows, results, strict=True) if r.weight is not None]
    if paired:
        selected, predictions = zip(*paired, strict=True)
        out["paired"] = {m: summarize(selected, predictions, sites, m) for m in MODES}
    return out


def evaluate(path, waist_key, workers):
    manifest = freeze.verify()
    rows = read_cohort(path, waist_key)
    jobs = ((r.front, r.side, r.height, r.weight) for r in rows)
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        results = list(tqdm(pool.imap(capture, jobs), total=len(rows), desc="雙照配對"))
        data = report(rows, results, waist_key)
    data.update(
        manifest_sha256=manifest,
        candidate_sha256=estimator.load("full").digest,
        research_only=True,
        unit="cm",
        subject_weighted=True,
    )
    if freeze.verify() != manifest:
        raise ValueError("評估期間的凍結檔已變動。")
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("--waist", choices=("natural", "reference"), default="natural")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--name", help="指定時才儲存彙總檔，拒絕同名覆寫。")
    args = p.parse_args()
    if args.workers < 1:
        p.error("--workers 須為正整數。")
    os.umask(0o077)
    try:
        key = "natural_waist" if args.waist == "natural" else "waist"
        summary = evaluate(args.csv, key, args.workers)
        if args.name:
            print(write_report(summary, "pose_" + args.name))
        else:
            print(json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, OSError, csv.Error, RuntimeError) as exc:
        p.error(str(exc))
