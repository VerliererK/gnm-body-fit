"""凍結後的補充檢查。NOMO 同一份掃描換鏡位，並對照 TC² 的量測和原始截面。

Yan, Wirta & Kämäräinen (2020), doi:10.1007/s00138-019-01054-4.
Scientific research only. Never write individual geometry, labels or predictions.
"""

import argparse
from dataclasses import dataclass
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

import gnm_nomo_scans as scans
from gnm_benchmark import _interval
from gnm_datasets import CIRC, DATA
from gnm_measure import measure, torso_at
from gnm_model import body
from gnm_pipeline import reconstruct as baseline
from pose_study import freeze
from pose_study.estimator import reconstruct as candidate
from pose_study.metrics import _accuracy, _comparison, compare, tally, write_report
from pose_study.scan_drift import CAMERAS, pair
from pose_study.scan_sections import ruler
from pose_study.workspace import directory

METHODS = {"baseline": baseline, "candidate": candidate}


@dataclass
class Outcome:
    cm: dict
    bounds: tuple | None = None
    shape: np.ndarray | None = None
    failure: str | None = None
    fallback: str | None = None


def infer(views, height, method):
    try:
        result = method(*views, height)
    except ValueError:
        return Outcome({}, failure="fit")
    fit = result.fit
    measurements, _ = measure(body(), fit.vertices, fit.joints)
    cm = {}
    for key in (*CIRC, "natural_waist"):
        value = measurements[key]
        if not (0 < value and abs(value - fit.measurements[key]) < 1e-9):
            raise ArithmeticError("三圍回量不一致。")
        cm[key] = 100 * value
    bounds, shape, _ = ruler(fit)
    fallback = getattr(result, "fallback", None) if result.constraints else "raised"
    return Outcome(cm, bounds, shape, fallback=fallback)


def scan(job):
    # The worker receives only the scan location and stature. The two models
    # always produce both waist definitions, regardless of the TC² label schema.
    path, group, name, height = job
    mesh = scans.surface(scans.meshes(path, group).read(name))
    results = {}
    for scene, camera in CAMERAS.items():
        try:
            views = pair(mesh, camera)
        except ValueError:
            results[scene] = [Outcome({}, failure="projection") for _ in METHODS]
            continue
        results[scene] = [infer(views, height, method) for method in METHODS.values()]
    return results


def camera_effect(truth, level, changed):
    """Within-person change in each method's error, then a paired comparison."""
    good = np.isfinite(truth).all(1) & np.isfinite(level + changed).all((1, 2))
    out = {"paired_people": int(good.sum())}
    if good.any():
        scores = []
        for images in (level, changed):
            scores.append([_accuracy(truth[good], m) for m in images[good].transpose(1, 0, 2)])
        for key in ("pass_pct", "large_pct", "macro_mae_cm"):
            change = [scores[1][i][key] - scores[0][i][key] for i in range(2)]
            out[key] = _comparison(*change, np.flatnonzero(good))
    return out


def accuracy(rows, results, group):
    sites = tuple(scans.MEASURES[group])
    truth = np.array([[ref[k] for k in sites] for _, _, ref, _ in rows])
    people = np.arange(len(rows))
    preds = {
        scene: np.array([[[o.cm.get(k, np.nan) for k in sites] for o in r[scene]] for r in results])
        for scene in CAMERAS
    }
    out = {"sites": sites, "scanner_fields": scans.MEASURES[group]}
    for scene, pred in preds.items():
        stats = compare(people, truth, pred[:, 0], pred[:, 1])
        for i, label in enumerate(METHODS):
            stats[label + "_notes"] = {
                "failures": tally(r[scene][i].failure for r in results),
                "fallbacks": tally(r[scene][i].fallback for r in results),
            }
        if scene != "level":
            stats["change_from_level"] = camera_effect(truth, preds["level"], pred)
        out[scene] = stats
    return out


def waist_evidence(errors):
    """Common observations only. Each row compares two meshes and one raw surface."""
    if not errors:
        return {"paired_people": 0}
    # All three distances are absolute. Opposite signs can cancel in the final error.
    named, fixed, raw = map(np.array, zip(*errors, strict=True))
    ids = np.arange(len(raw))
    output = {
        "paired_people": len(ids),
        "raw_vs_tc2_mae_cm": float(abs(raw).mean()),
        "raw_vs_tc2_ci95_cm": _interval(abs(raw)),
        "raw_vs_tc2_bias_cm": float(raw.mean()),
        "named_vs_tc2_cm": _comparison(*abs(named).T, ids),
        "fixed_vs_tc2_cm": _comparison(*abs(fixed).T, ids),
        "fixed_vs_raw_cm": _comparison(*abs(fixed - raw[:, None]).T, ids),
    }
    for j, label in enumerate(METHODS):
        output[label + "_height_effect_cm"] = _comparison(abs(named[:, j]), abs(fixed[:, j]), ids)
    return output


def waist_control(path, rows, results, group):
    """After fitting, cut both horizontal meshes and the raw scan at TC² waist height."""
    site = tuple(scans.MEASURES[group])[1]
    b = body()
    errors = []
    closed = 0
    for (name, _, ref, waist_cm), result in zip(rows, results, strict=True):
        level = waist_cm / 100
        mesh = scans.surface(scans.meshes(path, group).read(name))
        raw = scans.observed(mesh, level, "torso", raw=True)
        if raw is None:
            continue
        closed += 1
        models = result["level"]
        if not all(m.bounds and m.bounds[0] <= level <= m.bounds[1] for m in models):
            continue
        named, fixed = [], []
        for m in models:
            vertices = b.vertices(m.shape)
            vertices[:, 1] -= vertices[:, 1].min()
            named.append(m.cm[site] - ref[site])
            fixed.append(100 * torso_at(b, vertices, level).area - ref[site])
        errors.append((named, fixed, 100 * raw[0] - ref[site]))
    return {
        "height_field": scans.WAIST_HEIGHT[group],
        "attempted": len(rows),
        "raw_closed": closed,
        **waist_evidence(errors),
    }


def run(workers):
    manifest = freeze.verify()
    path = scans.get_archive(DATA / "nomo400", False)
    out = {
        "manifest_sha256": manifest,
        "supplement_after_formal_evaluation": True,
        "supplement_sha256": freeze.sha256(Path(__file__)),
        "source": scans.DOI,
        "archive_sha256": scans.SHA256,
        "mode": "height",
        "cameras_deg": CAMERAS,
        "distance_m": 2.2,
        "pixels": 720,
    }
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        for group in scans.SIZES:
            rows = list(scans.samples(path, group))
            jobs = [(path, group, name, h) for name, h, _, _ in rows]
            results = list(tqdm(pool.imap(scan, jobs), total=len(rows), desc=group, mininterval=45))
            out[group] = accuracy(rows, results, group)
            out[group]["level_waist_control"] = waist_control(path, rows, results, group)
    if manifest != freeze.verify():
        raise ValueError("評估期間的凍結檔已變動。")
    write_report(directory() / "supplement-nomo.json", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=2)
    run(p.parse_args().workers)
