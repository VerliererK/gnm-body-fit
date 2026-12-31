"""NOMO 補充診斷。在同一離地高度分開核對截面寬深與正規化形狀。

Yan, Wirta & Kämäräinen (2020), doi:10.1007/s00138-019-01054-4.
Scientific research only. Keep all individual sections in memory.
"""

import argparse
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import QhullError
from scipy.special import ellipe
from threadpoolctl import threadpool_limits
from tqdm import tqdm

import gnm_nomo_scans as scans
from gnm_benchmark import _interval, _people_mean
from gnm_datasets import DATA
from gnm_model import body
from gnm_pipeline import reconstruct as baseline
from gnm_texel_sections import centroid, rings_at
from pose_study.estimator import reconstruct as candidate
from pose_study.freeze import sha256, verify
from pose_study.metrics import _comparison, tally, write_report
from pose_study.workspace import directory

METHODS = {"baseline": baseline, "candidate": candidate}
RATIOS = scans.LEVELS["torso"]


def outline(mesh, level, raw):
    """Return ordered hull vertices in cm, with the frozen scan section rules."""
    y = mesh.vertices[:, 1]
    try:
        rings = rings_at(mesh, (level - y.min()) / np.ptp(y))
    except (ValueError, QhullError):
        return None
    if not rings:
        return None
    if raw:
        if len(rings) != 3:
            return None
        left, right = sorted(centroid(r)[0] for r in rings[1:])
        if not left < centroid(rings[0])[0] < right:
            return None
    hull = rings[0]
    points = 100 * hull.points[hull.vertices]
    if abs(perimeter(points) - 100 * hull.area) > 1e-8:
        raise ArithmeticError("截面周長不符。")
    return points


def ellipse(span):
    """Complete elliptic integral of the second kind, with full diameters in cm."""
    minor, major = sorted(span)
    return float(2 * major * ellipe(1 - (minor / major) ** 2))


def perimeter(points, span=None):
    edges = np.roll(points, -1, axis=0) - points
    if span is not None:
        edges = edges * (span / np.ptp(points, axis=0))
    return float(np.linalg.norm(edges, axis=1).sum())


def contrasts(actual, fitted, visible):
    """Cross the two scales with the two unit-box outlines. No refit or prediction."""
    raw = np.ptp(actual, axis=0)
    target = perimeter(actual)
    errors = {
        "ellipse_profile": ellipse(visible) - target,
        "ellipse_scan": ellipse(raw) - target,
        "profile_width": visible[0] - raw[0],
        "profile_depth": visible[1] - raw[1],
    }
    for name, poly in zip(METHODS, fitted, strict=True):
        spans = np.ptp(poly, axis=0)
        full = perimeter(poly) - target
        known_spans = perimeter(poly, raw) - target
        known_outline = perimeter(actual, spans) - target
        errors.update(
            {
                name: full,
                name + "_width": spans[0] - raw[0],
                name + "_depth": spans[1] - raw[1],
                name + "_scan_width": perimeter(poly, [raw[0], spans[1]]) - target,
                name + "_scan_depth": perimeter(poly, [spans[0], raw[1]]) - target,
                name + "_scan_spans": known_spans,
                name + "_scan_outline": known_outline,
                name + "_interaction": full - known_spans - known_outline,
            }
        )
    return errors


def reconstruct(views, height):
    models, failures, fallbacks = [], [], []
    for method in METHODS.values():
        try:
            result = method(*views, height)
        except ValueError:
            models.append(None)
            failures.append("fit")
            fallbacks.append(None)
            continue
        models.append(trimesh.Trimesh(result.fit.vertices, body().surface, process=False))
        failures.append(None)
        fallbacks.append(getattr(result, "fallback", None) if result.constraints else "raised")
    return models, failures, fallbacks


def one_scan(job):
    path, group, name, height, waist = job
    mesh = scans.surface(scans.meshes(path, group).read(name))
    try:
        views = scans.silhouettes(mesh)
    except ValueError:
        return ["projection"] * 2, [None] * 2, {}
    # Fitters see only the two 3.5 m projections and stature in cm. No waist height.
    fitted, failures, fallbacks = reconstruct(views, height)
    rows = {}
    for key, level_cm in [*(("torso", height * r) for r in RATIOS), ("waist", waist)]:
        level = level_cm / 100
        actual = outline(mesh, level, True)
        if actual is None:
            continue
        polys = [outline(m, level, False) if m is not None else None for m in fitted]
        errors = None
        if all(p is not None for p in polys):
            visible = [height * v.profile.at(v.profile.width, level_cm / height) for v in views]
            errors = contrasts(actual, polys, visible)
        rows.setdefault(key, []).append(errors)
    return failures, fallbacks, rows


def summarize(runs, key):
    records, ids = [], []
    count = 0
    for i, (_, _, rows) in enumerate(runs):
        for row in rows.get(key, []):
            count += 1
            if row is not None:
                records.append(row)
                ids.append(i)
    ids = np.array(ids)
    result = {
        "people": len(np.unique(ids)),
        "planned": len(runs) * (len(RATIOS) if key == "torso" else 1),
        "raw_closed": count,
        "paired": len(records),
    }
    if not records:
        return result
    values = {tag: np.array([row[tag] for row in records]) for tag in records[0]}
    result["errors"] = {}
    for name, signed in values.items():
        per_person = _people_mean(abs(signed), ids)
        result["errors"][name] = {
            "mae_cm": float(per_person.mean()),
            "mae_ci95_cm": _interval(per_person),
            "bias_cm": float(_people_mean(signed, ids).mean()),
            "over_3_pct": float(100 * _people_mean(abs(signed) > 3, ids).mean()),
            "over_5_pct": float(100 * _people_mean(abs(signed) > 5, ids).mean()),
        }
    result["mae_changes_cm"] = {}
    comparisons = [("ellipse_profile", "ellipse_scan"), ("baseline", "candidate")]
    for name in METHODS:
        comparisons.extend(
            (name, name + suffix)
            for suffix in ("_scan_width", "_scan_depth", "_scan_spans", "_scan_outline")
        )
    for a, b in comparisons:
        result["mae_changes_cm"][b + "_minus_" + a] = _comparison(
            abs(values[a]), abs(values[b]), ids
        )
    return result


def run(workers):
    manifest = verify()
    path = scans.get_archive(DATA / "nomo400", False)
    jobs = [
        (path, g, n, h, waist) for g in scans.SIZES for n, h, _, waist in scans.samples(path, g)
    ]
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        runs = list(tqdm(pool.imap(one_scan, jobs), total=len(jobs), mininterval=45))
    out = {
        "manifest_sha256": manifest,
        "supplement_sha256": sha256(Path(__file__)),
        "supplement_after_formal_evaluation": True,
        "source": scans.DOI,
        "archive_sha256": scans.SHA256,
        "height_only": True,
        "people": len(jobs),
        "torso_heights": RATIOS,
        "reference": "convex horizontal perimeter of a closed raw torso section in cm",
        "waist_height": scans.WAIST_HEIGHT,
        "weighting": "mean within person, then equal weight per person",
        "torso": summarize(runs, "torso"),
        "waist": summarize(runs, "waist"),
        "waist_by_schema": {
            group: summarize(
                [r for job, r in zip(jobs, runs, strict=True) if job[1] == group], "waist"
            )
            for group in scans.SIZES
        },
    }
    for i, method in enumerate(METHODS):
        out[method] = {
            "success": sum(not failures[i] for failures, _, _ in runs),
            "failures": tally(failures[i] for failures, _, _ in runs),
            "fallbacks": tally(fallbacks[i] for _, fallbacks, _ in runs),
        }
    if verify() != manifest:
        raise ValueError("評估期間凍結檔已變動。")
    write_report(directory() / "supplement-sections.json", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=2)
    run(p.parse_args().workers)
