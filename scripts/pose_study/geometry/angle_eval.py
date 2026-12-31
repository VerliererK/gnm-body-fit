"""偏轉角估測與側面外輪廓，純幾何擬合的對照。"""

import argparse
from functools import lru_cache
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_observations import observe
from gnm_solver import Problem
from pose_study.contours import pack
from pose_study.geometry.angles import infer
from pose_study.geometry.experiment import SCENES, START, _cm, _render
from pose_study.geometry.projection import Pose, PosedProblem, projection
from pose_study.metrics import compare, write_report
from pose_study.workspace import directory


@lru_cache(maxsize=1)
def models():
    with np.load(directory() / "angles.npz", allow_pickle=False) as data:
        return dict(data)


def estimate_angles(obs):
    p = np.stack([pack(obs.front), pack(obs.side)])[None]
    arm, leg, _, side_arm, side_leg, yaw = infer(p, models())[0]
    return (
        Pose(arm.clip(4, 48), leg.clip(-1, 14)),
        Pose(side_arm.clip(4, 18), side_leg.clip(0, 8), yaw=yaw.clip(0, 22)),
    )


def _run(job):
    views, h, mass, poses, y = _render(*job)
    obs = observe(*(v.profile for v in views))
    calibrated = estimate_angles(obs)
    error = [
        calibrated[0].arm - poses[0].arm,
        calibrated[0].leg - poses[0].leg,
        calibrated[1].yaw - abs(poses[1].yaw),
    ]
    sizes = {}
    for key in ("canonical", "estimated", "oracle"):
        if key == "canonical":
            problem = Problem(obs, h, mass)
        else:
            angles = poses if key == "oracle" else calibrated
            problem = PosedProblem(obs, h, mass, {}, angles)
            problem.projections[1] = projection(angles[1], envelope=True)
        try:
            obs.validate_pair()
            sizes[key] = _cm(problem.solve().measurements)
        except ValueError:
            sizes[key] = [np.nan] * 3
    return y, error, sizes


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--count", type=int, default=64)
    args = p.parse_args()
    out = {"count": args.count, "start": START}
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for scene in SCENES:
            jobs = [(START + j, scene) for j in range(args.count)]
            results = list(tqdm(pool.imap(_run, jobs), total=len(jobs), mininterval=30, desc=scene))
            y, error, values = zip(*results, strict=True)
            out[scene] = {"arm_leg_abs_yaw_mae_degrees": np.abs(error).mean(0).tolist()}
            for key in ["estimated", "oracle"]:
                summary = compare(
                    np.arange(len(y)), y, [v["canonical"] for v in values], [v[key] for v in values]
                )
                out[scene][key] = summary
                print(scene, key, summary["metrics"]["pass_pct"], flush=True)
            write_report(directory() / f"estimated-angles-{args.count}.json", out)


if __name__ == "__main__":
    main()
