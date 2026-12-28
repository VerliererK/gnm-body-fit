"""獨立掃描投影與 GNM 投影的側面站姿提示驗證，測試正對與偏斜角度。"""

import argparse
import json
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval
from gnm_camera_eval import COUNT as CAMERA_COUNT
from gnm_camera_eval import screen, selection
from gnm_capture_check import MIN_EXCESS, check_alignment
from gnm_datasets import DATA
from gnm_model import body
from gnm_nomo import DOI, FITS, MEASURES, archive, entries, get_files, load_mesh
from gnm_observations import view_flags
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_rendered import files as rendered_files
from gnm_simulation import pose, raster

SEED = 775013
COUNT = 256
ANGLES = (0, 5, 10, 15, 20)


def select_scans(records, exclude, count):
    """Disjoint from the NOMO RGB study and the fixed camera sweep."""
    old = selection(records, exclude, CAMERA_COUNT)
    skip = set(exclude) | {Path(row[1]).stem for row in old}
    rng = np.random.default_rng(SEED)
    scans = []
    for group in MEASURES:
        choices = [key for g, key, h, y in records if g == group and Path(key).stem not in skip]
        scans.extend(rng.choice(choices, size=count, replace=False).tolist())
    return scans


def test_angles(front, side, faces, camera):
    def view(vertices, angle, config):
        distance, lens, roll, pixels = config
        uv = screen(vertices, distance, lens, angle, roll)
        return from_mask(raster(uv, faces, pixels)).profile

    f_config, s_config, front_angle, base_side = camera
    f = view(front, front_angle, f_config)
    hits = []
    for theta in ANGLES:
        pair = []
        for sign in (-1, 1) if theta else (1,):
            s = view(side, base_side + sign * theta, s_config)
            flags = view_flags(s, "side")
            pair.append(
                [check_alignment(f, s), bool({"side_pose", "side_gap"}.intersection(flags))]
            )
        hits.append(np.mean(pair, axis=0))
    return np.array(hits)


def _scan(job):
    path, key = job
    v, f = load_mesh(archive(path).read(key))
    camera = (3.5, 0.50, 0.0, 800)
    return test_angles(v, v, f, (camera, camera, 0.0, 90.0))


def _simulation(seed):
    """Different frontal and lateral poses, including small roll and tilted cameras."""
    b = body()
    rng = np.random.default_rng(seed)
    x = np.clip(rng.normal(size=b.n) * 0.8, -2.3, 2.3)
    x[0] *= 1.12
    x[b.n_skel] *= 1.4
    f = pose(b, x, rng.uniform(23, 37), rng.uniform(3, 9))
    s = pose(b, x, rng.uniform(3, 13), rng.uniform(0, 4))
    distance = rng.uniform(2.5, 4.5)
    lens = rng.uniform(0.35, 0.65)
    roll = rng.uniform(-2.5, 2.5)

    def config():
        return (
            distance * rng.uniform(0.96, 1.04),
            lens + rng.uniform(-0.025, 0.025),
            roll + rng.uniform(-0.6, 0.6),
            int(rng.integers(420, 961)),
        )

    return test_angles(
        f,
        s,
        b.surface,
        (config(), config(), rng.uniform(-5, 5), rng.choice([-90, 90])),
    )


def summary(items):
    values = np.array(items)
    if values.shape != (len(items), len(ANGLES), 2) or not len(items):
        raise ValueError("測試角度與回傳結果不符。")
    if not np.isfinite(values).all() or not ((values >= 0) & (values <= 1)).all():
        raise ValueError("站姿提示統計不是有效的比例。")
    out = {}
    for i, angle in enumerate(ANGLES):
        out[str(angle)] = {
            "pairs": len(values) * (1 if angle == 0 else 2),
            "alert_pct": float(values[:, i, 0].mean() * 100),
            "alert_ci95_pct": _interval(values[:, i, 0] * 100),
            "torso_alert_pct": float(values[:, i, 1].mean() * 100),
        }
    return {"bodies": len(values), "angles": out}


def run(folder, count, workers, download):
    get_files(folder, download)
    excluded = {k for k, _ in rendered_files(folder / "rgb", download)}
    scans = select_scans(entries(folder, None), excluded, count)
    out = {
        "source": DOI,
        "seed": SEED,
        "min_excess": MIN_EXCESS,
        "protocol": (
            "Lower-leg alignment review. Side yaw in degrees relative to nominal profile. "
            "Average signs, then weight each body once. NOMO CAESAR fixed scan pose, "
            "3.5 m, half stature lens. GNM with separate poses, 2.5-4.5 m and small "
            "independent camera deviations. No human photo yaw or measurement targets."
        ),
    }
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        jobs = ((folder / FITS, key) for key in scans)
        for name, fn, inputs in (
            ("nomo", _scan, jobs),
            ("gnm", _simulation, range(SEED, SEED + len(scans))),
        ):
            runs = pool.imap(fn, inputs, chunksize=2)
            out[name] = summary(list(tqdm(runs, total=len(scans), desc=name, mininterval=30)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--download", action="store_true", help="限依原條款進行 NOMO 科學研究。")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and not 1 <= args.limit <= COUNT):
        p.error(f"--workers 須為正整數。--limit 為 1–{COUNT}。")
    result = run(args.data / "nomo", args.limit or COUNT, args.workers, args.download)
    output = output_dir("evaluation") / "photo"
    output.mkdir(exist_ok=True)
    dest = output / ("alignment_smoke.json" if args.limit else "alignment.json")
    with TemporaryDirectory(dir=output) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        staged.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
