"""以 NOMO 原始掃描檢驗相同高度的截面，另分開檢驗 TC² 的腰圍選位。

沿用 gnm_nomo_scans 的原始投影和閉合截面判定。只輸出彙總數值。
Yan, Wirta & Kämäräinen (2020), doi:10.1007/s00138-019-01054-4. Scientific research only.
"""

import argparse
from multiprocessing import Pool

import numpy as np
import trimesh
from threadpoolctl import threadpool_limits
from tqdm import tqdm

import gnm_nomo_scans as scans
from gnm_datasets import DATA
from gnm_measure import torso_at, torso_bounds
from gnm_model import body
from gnm_pipeline import reconstruct as baseline
from pose_study.estimator import reconstruct as candidate
from pose_study.freeze import verify
from pose_study.metrics import _comparison, tally, write_report
from pose_study.workspace import directory

METHODS = ("baseline", "candidate")


def sections(mesh, fits, h):
    surfaces = [trimesh.Trimesh(f.vertices, body().surface, process=False) for f in fits]
    results = {}
    for kind, ratios in scans.LEVELS.items():
        rows = []
        found = 0
        for ratio in ratios:
            level = h * ratio / 100.0
            actual = scans.observed(mesh, level, kind, raw=True)
            if actual is None:
                continue
            found += 1
            pair = [scans.observed(m, level, kind, raw=False) for m in surfaces]
            if all(x is not None for x in pair):
                rows.append([scans.deltas(actual, x) for x in pair])
        avg = np.mean(np.abs(rows), axis=0) if rows else None
        results[kind] = (found, len(rows), avg)
    return results


def ruler(fit):
    bounds = torso_bounds(
        body(), fit.joints, fit.measurements["crotch_height"], fit.tapes["hip"].path[0, 1]
    )
    return bounds, fit.x, {key: fit.measurements[key] for key in ("waist", "natural_waist")}


def reconstruct_scan(job):
    path, group, name, h = job
    mesh = scans.surface(scans.meshes(path, group).read(name))
    result = {"success": [False, False], "fallbacks": [None, None]}
    try:
        views = scans.silhouettes(mesh)
    except ValueError:
        return result
    fits = []
    for i, method in enumerate((baseline, candidate)):
        try:
            model = method(*views, h)
        except ValueError:
            continue
        result["success"][i] = True
        result["fallbacks"][i] = model.fallback if i else (None if model.constraints else "raised")
        fits.append(model.fit)
    if len(fits) == 2:
        result["sections"] = sections(mesh, fits, h)
        result["rulers"] = [ruler(f) for f in fits]
    return result


def waist(group, pairs):
    """Only after both fits are complete, read the scanner's landmark and measurement."""
    key = list(scans.MEASURES[group])[1]
    errors = []
    b = body()
    for (_, _, truth, waist_cm), result in pairs:
        at = waist_cm / 100
        if not all(lo <= at <= hi for (lo, hi), _, _ in result["rulers"]):
            continue
        pair = []
        for _, x, named in result["rulers"]:
            v = b.vertices(x)
            v[:, 1] -= v[:, 1].min()
            measured = torso_at(b, v, at).area
            pair.append(abs(100 * np.array([named[key], measured]) - truth[key]))
        errors.append(pair)
    out = {"height_label": scans.WAIST_HEIGHT[group], "site": key, "people": len(errors)}
    if errors:
        ids = np.arange(len(errors))
        for j, label in enumerate(("named_cm", "at_label_height_cm")):
            out[label] = _comparison(*np.asarray(errors)[:, :, j].T, ids)
        for j, label in enumerate(METHODS):
            out[label + "_height_effect_cm"] = _comparison(*np.asarray(errors)[:, j].T, ids)
    return out


def summary(rows, results):
    good = [r for r in results if "sections" in r]
    out = {"attempted": len(rows), "paired": len(good)}
    for i, label in enumerate(METHODS):
        out[label] = {
            "success": sum(r["success"][i] for r in results),
            "fallbacks": tally(r["fallbacks"][i] for r in results),
        }
    for kind, ratios in scans.LEVELS.items():
        measures = [result["sections"][kind] for result in good]
        values = [avg for _, count, avg in measures if count]
        stats = {
            "ratios": ratios,
            "people": len(values),
            "raw_closed": sum(row[0] for row in measures),
            "paired_sections": sum(row[1] for row in measures),
        }
        if values:
            for i, name in enumerate(scans.DIMS):
                stats[name] = _comparison(*np.asarray(values)[:, :, i].T, np.arange(len(values)))
        out[kind] = stats
    for group in scans.SIZES:
        pairs = [
            (row, r)
            for (g, row), r in zip(rows, results, strict=True)
            if g == group and "rulers" in r
        ]
        out[group] = waist(group, pairs)
    return out


def run(workers):
    manifest = verify()
    path = scans.get_archive(DATA / "nomo400", False)
    rows = [(g, row) for g in scans.SIZES for row in scans.samples(path, g)]
    jobs = [(path, g, name, h) for g, (name, h, _, _) in rows]
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        results = list(tqdm(pool.imap(reconstruct_scan, jobs), total=len(jobs), mininterval=45))
        out = summary(rows, results)
    out.update(manifest_sha256=manifest, archive_sha256=scans.SHA256, mode="height")
    if manifest != verify():
        raise ValueError("凍結檔已變動。")
    write_report(directory() / "scan-sections.json", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=2)
    run(p.parse_args().workers)
