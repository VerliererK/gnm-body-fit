"""固定身形改變相機仰俯。用未訓練的 GNM 身形和 NOMO 掃描配準驗證。"""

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

import gnm_alignment_eval as alignment
import gnm_camera_eval as camera
import gnm_perspective as lens
from gnm_benchmark import _interval, _people_mean
from gnm_datasets import CIRC, DATA
from gnm_measure import measure
from gnm_model import body
from gnm_nomo import FITS, MEASURES, archive, entries, get_files, load_mesh
from gnm_paths import output_dir
from gnm_perspective_train import draw
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_rendered import files as rendered
from gnm_simulation import pose, project, raster
from gnm_solver import volume

SEED = 4521831
COUNT = 128
DEV_SEED = 87954
SKIP = 1376
VERSION = "vertical perspective, paired full mesh, v1"
KEYS = (
    *CIRC,
    "natural_waist",
    "thigh",
    "calf",
    "bicep",
    "forearm",
    "arm_length",
    "shoulder_width",
    "crotch_height",
)
MODES = ("height", "height_weight")
# Horizontal distance (m), front and side elevation (degrees), both aimed at mid-stature.
CAMERAS = {
    "level": (3.5, 0, 0),
    "near": (2.0, 0, 0),
    "mild": (3.5, 10, 10),
    "above18": (3.5, 18, 18),
    "above27": (3.5, 27, 27),
    "above36": (2.5, 36, 36),
    "front_only": (3.5, 27, 0),
    "side_only": (3.5, 0, 27),
    "below": (2.0, -18, -18),
    "above_near": (2.0, 18, 18),
}


def provenance():
    if lens.load_detector() is None:
        raise RuntimeError("請先核對透視權重。")
    return {
        "protocol": VERSION,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "detector_sha256": lens.EXPECTED_SHA256,
        "review": [lens.HIGH, lens.LOW, lens.SINGLE_HIGH, lens.SINGLE_LOW],
        "strength": lens.STRENGTH,
        "min_height_px": lens.MIN_PX,
    }


def select(records, exclude, count):
    """Exclude the 96 development scans and earlier controlled camera experiments."""
    keys = sorted(r[1] for r in records)
    if len(keys) != 4132 or len(set(keys)) != len(keys):
        raise ValueError("掃描網格清單異常。")
    order = np.random.default_rng(DEV_SEED).permutation(len(keys))
    skipped = {keys[i] for i in order[:SKIP]}
    skipped.update(row[1] for row in camera.selection(records, exclude, camera.COUNT))
    skipped.update(alignment.select_scans(records, exclude, alignment.COUNT))
    rng = np.random.default_rng(SEED)
    selected = []
    for label in MEASURES:
        pool = [
            r
            for r in records
            if r[0] == label and r[1] not in skipped and Path(r[1]).stem not in exclude
        ]
        ids = rng.choice(len(pool), size=COUNT, replace=False)
        selected.extend(pool[i] for i in ids[:count])
    return selected


def reading(result):
    return np.array([100.0 * result.fit.measurements[k] for k in KEYS])


def estimate(front, side, height, weight):
    """Exactly two views. Failed alternative fits leave the original in place."""
    requested = lens.suggested(front.profile, side.profile)
    try:
        original = reconstruct(front, side, height, weight)
    except ValueError:
        return {"status": "rejected"}
    before = reading(original)
    status = "no_signal"
    direction = requested.direction if requested else None
    current = original
    if direction:
        try:
            current = reconstruct(front, side, height, weight, perspective=True)
        except ValueError:
            status = "alternative_failed"
        else:
            status = "applied" if current.perspective else "unavailable"
    return {
        "status": status,
        "direction": direction,
        "before": before,
        "after": reading(current),
        "warned": bool(original.fit.flags),
    }


def views(f, s, faces, height, mass=None):
    captures = {}

    def image(index, dist, angle):
        k = (index, dist, angle)
        if k not in captures:
            v = (f, s)[index]
            z = 0.5 + np.tan(np.deg2rad(angle)) * dist / np.ptp(v[:, 1])
            uv = project(v, dist, 90 * index, z)
            captures[k] = from_mask(raster(uv, faces, 720))
        return captures[k]

    out = {}
    for name, (d, a, b) in CAMERAS.items():
        front = image(0, d, a)
        side = image(1, d, b)
        r = {MODES[0]: estimate(front, side, height, None)}
        if mass is not None:
            r[MODES[1]] = estimate(front, side, height, mass)
        out[name] = r
    return out


def scan(job):
    archive_path, k, h = job
    v, faces = load_mesh(archive(archive_path).read(k))
    return views(v, v, faces, h)


def numerical(seed):
    rng = np.random.default_rng(seed)
    b = body()
    p = draw(rng, b)
    v = b.vertices(p)
    f = pose(b, p, rng.uniform(23.0, 37.0), rng.uniform(3.0, 8.0))
    s = pose(b, p, rng.uniform(3.0, 12.0), rng.uniform(0.0, 4.0))
    mass = 1000.0 * volume(b, v)[0]
    cases = views(f, s, b.surface, 100.0 * np.ptp(v[:, 1]), mass)
    truth, _ = measure(b, v, b.skeleton(p))
    return cases, np.array([100.0 * truth[k] for k in KEYS])


def compare(before, after, labels, ids=None):
    """Paired loss, bootstrap resampling people. No error from a failed pair."""
    first, second, ref = (np.asarray(v, dtype=float) for v in (before, after, labels))
    if first.ndim != 2 or first.shape != second.shape or ref.shape != first.shape:
        raise ValueError("兩版擬合和對照陣列不相符。")
    names = np.arange(len(first)) if ids is None else np.asarray(ids)
    complete = np.isfinite(ref).all(axis=1)
    if len(names) != len(first) or not np.isfinite([first, second]).all():
        raise ValueError("缺少建模結果或對照 ID。")
    if not complete.any():
        return None

    def reduce(x):
        return _people_mean(x[complete], names[complete])

    a, b = (abs(z - ref) for z in (first, second))
    u, v = reduce(a.mean(1)), reduce(b.mean(1))
    d = u - v
    return {
        "people": len(d),
        "pairs": int(complete.sum()),
        "original_mae_cm": float(u.mean()),
        "optional_mae_cm": float(v.mean()),
        "original_sites_cm": [float(reduce(col).mean()) for col in a.T],
        "optional_sites_cm": [float(reduce(col).mean()) for col in b.T],
        "gain_cm": float(d.mean()),
        "ci95_cm": _interval(d),
        "better": int(np.sum(d > 1.0e-9)),
        "worse": int(np.sum(d < -1.0e-9)),
        "unchanged": int(np.sum(abs(d) <= 1.0e-9)),
    }


def counts(rows):
    return {
        "requested": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "alerts": dict(Counter(r["direction"] for r in rows if r.get("direction"))),
    }


def summarize(outcomes, nomo=None):
    if nomo is not None:
        sims = None
        series = outcomes
        if len(series) != len(nomo):
            raise ValueError("NOMO 推論筆數異常。")
    else:
        series, sims = zip(*outcomes, strict=True)
        sims = np.stack(sims)
    report = {}
    for key in CAMERAS:
        report[key] = {}
        for mode in MODES[:1] if nomo is not None else MODES:
            rows = [r[key][mode] for r in series]
            summary = counts(rows)
            report[key][mode] = summary
            valid = [
                i
                for i, d in enumerate(rows)
                if d["status"] != "rejected" and series[i]["level"][mode]["status"] != "rejected"
            ]
            summary["valid"] = len(valid)
            if not valid:
                continue
            a, b = [np.stack([rows[i][stage] for i in valid]) for stage in ("before", "after")]
            level = np.stack([series[i]["level"][mode]["before"] for i in valid])
            summary["change_from_level_cm"] = compare(a[:, :3], b[:, :3], level[:, :3])
            if sims is not None:
                for part, cols in (
                    ("girths", slice(0, 3)),
                    ("limbs", slice(4, 8)),
                    ("lengths", slice(8, None)),
                ):
                    summary[part] = compare(a[:, cols], b[:, cols], sims[valid, cols])
            else:
                for group, sites in MEASURES.items():
                    keep = [j for j, i in enumerate(valid) if nomo[i][0] == group]
                    if not keep:
                        continue
                    y = np.array([[nomo[valid[j]][3][k] for k in sites] for j in keep])
                    c = [KEYS.index(k) for k in sites]
                    summary[group] = compare(a[keep][:, c], b[keep][:, c], y)
    return report


def run(root, mode, workers, limit=None):
    count = COUNT if limit is None else limit
    records = None
    if mode == "gnm":
        jobs = range(SEED, SEED + count)
        fn = numerical
    else:
        folder = root / "nomo"
        get_files(folder, False)
        records = select(entries(folder, None), {k for k, _ in rendered(folder / "rgb")}, count)
        jobs = [(folder / FITS, k, h) for _, k, h, _ in records]
        fn = scan
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        rows = list(tqdm(pool.imap(fn, jobs), desc=mode, total=len(jobs), mininterval=60))
    return {
        **provenance(),
        "cohort": mode,
        "seed": SEED,
        "bodies": len(rows),
        "cameras": CAMERAS,
        "results": summarize(rows, records),
    }


def write(out, name, limit):
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / ("perspective_" + name + ("_smoke" if limit else "") + ".json")
    with TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / dest.name
        path.write_text(json.dumps(out, indent=2, allow_nan=False) + "\n")
        path.replace(dest)
    print(dest, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--cohort", nargs="+", choices=["gnm", "nomo"], default=["gnm", "nomo"])
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and not 1 <= args.limit <= COUNT):
        parser.error(f"workers 須為正整數，limit 為 1 到 {COUNT}。")
    for mode in args.cohort:
        write(run(args.data, mode, args.workers, args.limit), mode, args.limit)


if __name__ == "__main__":
    main()
