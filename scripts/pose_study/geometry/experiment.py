"""姿勢實驗。開發分組與合成評估分開，完全不讀取測試資料。"""

import argparse
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES
from gnm_datasets import CIRC
from gnm_measure import measure
from gnm_model import body
from gnm_observations import observe
from gnm_photos import from_mask, read_view
from gnm_predict import load_models, predict
from gnm_retake_eval import mask_key
from gnm_simulation import project, raster
from gnm_solver import Problem, volume
from pose_study.data import split_train
from pose_study.geometry.projection import GUIDE, Pose, PosedProblem, estimated
from pose_study.metrics import compare, retake_pairs, tally, write_report
from pose_study.workspace import directory

SCENES = ("guided", "limbs", "bend", "turn", "occluded")
START = 308521


def _cm(measures):
    return [100 * measures[k] for k in CIRC]


def _render(seed, scene, *, segments=False):
    """每個 seed 跨場景固定形狀、機位和解析度。旋轉用 GNM 原生函數。"""
    b = body()
    rng = np.random.default_rng(seed)
    x = np.clip(rng.normal(size=b.n) * 0.75, -2.3, 2.3)
    x[b.n_skel] *= 1.35
    v, j = b.vertices(x), b.skeleton(x)
    m, _ = measure(b, v, j)
    weight = 1000 * volume(b, v)[0]
    distance, elevation = rng.uniform(2.6, 4.2), rng.uniform(0.4, 0.6)
    sign = 1 if seed % 2 else -1
    poses = {
        "guided": GUIDE,
        "limbs": (Pose(18 + 6 * sign, 8 + 5 * sign), Pose(13, 3)),
        "bend": (Pose(30, 5, 6 * sign, -12 * sign), Pose(6, 1, 8 * sign, -14 * sign)),
        "turn": (Pose(30, 5, yaw=9 * sign), Pose(6, 1, yaw=14 * sign)),
        "occluded": (Pose(6, 5), Pose(6, 1, yaw=10 * sign)),
    }[scene]
    views, parts = [], {}
    for i, p in enumerate(poses):
        angles = b.g.world_aligned_to_bone_aligned_rotations(p.rotations(b).astype(np.float32))
        posed = b.g(identity=(x @ b.mapping).astype(np.float32), rotations=angles)
        uv = project(posed, distance, 90 * i, elevation)
        size = int(rng.integers(500, 951))
        mask = raster(uv, b.surface, size)
        view = from_mask(mask, source="synthetic")
        views.append(view)
        if segments:
            # Diagnostic only. Keep the same apparent height and pixel grid.
            for region in ("torso", "left_leg"):
                keep = np.isin(b.surface, np.unique(b.edges[region])).all(1)
                image = raster(uv, b.surface[keep], size)
                height = view.profile.height_px
                bottom = view.profile.top + height - 1
                lines = image[bottom - np.floor(np.arange(0.5, 200) / 200 * height).astype(int)]
                valid = np.flatnonzero(lines.any(1))
                span = image.shape[1] - lines.argmax(1) - lines[:, ::-1].argmax(1)
                parts[i, region] = np.interp(np.arange(200), valid, span[valid] / height)
    if segments:
        return views, m["height"], weight, poses, _cm(m), parts
    return views, m["height"], weight, poses, _cm(m)


def _fit(views, h, weight, oracle):
    dev_models = load_models(directory() / "baseline-dev.npz")
    obs = observe(*(v.profile for v in views))
    poses = {"canonical": None, "guide": GUIDE, "estimated": estimated(obs)}
    if oracle is not None:
        poses["oracle"] = oracle
    values = {}
    for mode, w in zip(MODES, [None, weight], strict=True):
        for method in ("calibrated", "geometry"):
            key = mode + "/" + method
            sizes = {}
            constraints = {}
            if method == "calibrated" and "raised" not in obs.flags:
                constraints, _ = predict(obs, h, w, models=dev_models)
                sizes["constraints"] = _cm(constraints)
            for name, angles in poses.items():
                # 'guided' has identical fixed and oracle angles.
                if name == "oracle" and angles == GUIDE:
                    sizes[name] = sizes["guide"]
                    continue
                problem = (
                    Problem(obs, h, w, constraints)
                    if angles is None
                    else PosedProblem(obs, h, w, constraints, angles)
                )
                try:
                    obs.validate_pair()
                    fit = problem.solve()
                    sizes[name] = _cm(fit.measurements)
                except ValueError:
                    sizes[name] = [np.nan] * 3
            values[key] = sizes
    return values, obs.flags


def _synthetic(job):
    views, h, weight, poses, y = _render(*job)
    return (*_fit(views, h, weight, poses), y)


def _development(job):
    front, side, height, weight = job
    views = [read_view(p, "mask") for p in (front, side)]
    return (*_fit(views, height / 100, weight, None), tuple(mask_key(v.mask) for v in views))


def summarize(runs, ids, y, trials=()):
    out = {"flags": tally(flag for _, flags, _ in runs for flag in flags)}
    for key, variants in runs[0][0].items():
        names = [name for name in variants if name != "canonical"]
        estimates = {
            name: np.asarray([r[0][key].get(name, [np.nan] * 3) for r in runs])
            for name in ["canonical", *names]
        }
        base = estimates["canonical"]
        out[key] = {}
        for name in names:
            pred = estimates[name]
            result = compare(ids, y, base, pred, trials)
            valid = np.isfinite(pred + base).all(1)
            if valid.any():
                from gnm_benchmark import _people_mean

                delta = np.abs(pred[valid] - base[valid])
                result["mean_mesh_change_cm"] = float(
                    _people_mean(delta.mean(1), ids[valid]).mean()
                )
            out[key][name] = result
            if "metrics" in result:
                hit = result["metrics"]["pass_pct"]
                mae = result["metrics"]["macro_mae_cm"]
                print(
                    key,
                    name,
                    f"{hit['baseline']:.2f} → {hit['candidate']:.2f}%, "
                    f"{mae['baseline']:.3f} → {mae['candidate']:.3f} cm",
                    flush=True,
                )
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", choices=("development", "simulation"))
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--count", type=int, default=64, help="各合成場景的相同身形數")
    args = p.parse_args()
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        if args.source == "development":
            rows, ids, dev = split_train()
            cases = [r for i, r in enumerate(rows) if dev[i]]
            y = np.asarray([[r.target[k] for k in CIRC] for r in cases])
            jobs = ((r.front, r.side, r.height, r.weight) for r in cases)
            runs = list(tqdm(pool.imap(_development, jobs), total=len(cases), mininterval=30))
            trials, skipped = retake_pairs(cases, [r[2] for r in runs])
            report = summarize(runs, ids[dev], y, trials)
            report["retake_skipped"] = skipped
            write_report(directory() / "poses-dev.json", report)
        else:
            report = {"seed": START, "count": args.count, "weight": "1000 × volume (m³)"}
            for scene in SCENES:
                jobs = [(START + i, scene) for i in range(args.count)]
                runs = list(tqdm(pool.imap(_synthetic, jobs), total=len(jobs), desc=scene))
                report[scene] = summarize(runs, np.arange(args.count), [r[2] for r in runs])
                write_report(directory() / f"poses-sim-{args.count}.json", report)


if __name__ == "__main__":
    main()
