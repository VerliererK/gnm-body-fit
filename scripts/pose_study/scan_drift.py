"""凍結後的獨立相機檢查。用 NOMO-3d-400 掃描重投影，僅比較同一形狀的三圍漂移。

Yan, Wirta & Kämäräinen (2020), doi:10.1007/s00138-019-01054-4.
For scientific research only. Meshes and renders stay in memory.
"""

import argparse
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import DATA
from gnm_nomo_scans import SIZES, get_archive, meshes, samples, surface
from gnm_photos import from_mask
from gnm_simulation import project, raster
from pose_study.evaluate import arm, failure
from pose_study.freeze import verify
from pose_study.metrics import _comparison, tally, write_report
from pose_study.workspace import directory

# Same camera distance, original raw surface and resolution in every view.
CAMERAS = {"level": (0, 0, 0), "down": (15, 0, 0), "up": (-15, 0, 0), "turn": (0, 7, 12)}


def pair(mesh, spec):
    dist = 2.2
    pitch, front, side = spec
    v = np.asarray(mesh.vertices)
    elevation = 0.5 + np.tan(np.radians(pitch)) * dist / np.ptp(v[:, 1])
    faces = np.vstack((mesh.faces, mesh.faces[:, ::-1]))
    return [
        from_mask(raster(project(v, dist, yaw, elevation), faces, 720))
        for yaw in (front, 90 + side)
    ]


def scan(job):
    path, group, name, h = job
    mesh = surface(meshes(path, group).read(name))
    result = {}
    for key, spec in CAMERAS.items():
        try:
            views = pair(mesh, spec)
        except ValueError:
            result[key] = [failure("掃描投影失敗。") for _ in range(2)]
            continue
        result[key] = [arm(*views, h, None, "full", reference) for reference in (True, False)]
    return result


def run(workers):
    manifest = verify()
    path = get_archive(DATA / "nomo400", False)
    # The source group is only for archive access. Only stature is passed
    # with the two views. No other labels are needed for the drift analysis.
    jobs = [(path, g, k, h) for g in SIZES for k, h, *_ in samples(path, g)]
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        results = list(tqdm(pool.imap(scan, jobs), total=len(jobs), mininterval=45))

    def array(key):
        return np.array([[r.cm for r in case[key]] for case in results])

    ref = array("level")
    out = {
        "source": "NOMO-3d-400",
        "mode": "height",
        "attempted": len(jobs),
        "manifest_sha256": manifest,
        "distance_m": 2.2,
        "cameras_deg": CAMERAS,
    }
    for key in CAMERAS:
        values = array(key)
        stats = {}
        for i, label in enumerate(("baseline", "candidate")):
            stats[label] = {
                "successful": int(np.isfinite(values[:, i]).all(1).sum()),
                "failures": tally(r[key][i].error for r in results),
                "fallbacks": tally(r[key][i].fallback for r in results),
            }
        valid = np.isfinite(ref + values).all((1, 2))
        stats["paired_people"] = int(valid.sum())
        if key != "level" and valid.any():
            gap = abs(ref[valid] - values[valid])
            for name, x in [
                ("mean_abs_change_cm", gap.mean(2)),
                ("any_change_gt3_pct", 100.0 * (gap.max(2) > 3.0)),
            ]:
                stats[name] = _comparison(x[:, 0], x[:, 1], np.flatnonzero(valid))
        out[key] = stats
    if manifest != verify():
        raise ValueError("凍結檔已變動。")
    write_report(directory() / "scan-drift.json", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=2)
    run(p.parse_args().workers)
