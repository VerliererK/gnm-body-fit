"""合成遮擋消融。只診斷幾何流程，分區剪影是日常輸入沒有的額外資訊。"""

import argparse
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_observations import observe
from pose_study.geometry.experiment import START, _cm, _render
from pose_study.geometry.projection import PosedProblem, projection
from pose_study.metrics import compare, write_report
from pose_study.workspace import directory


def _fit(job):
    views, h, weight, poses, y, parts = _render(*job, segments=True)
    obs = observe(*(v.profile for v in views))
    values = {}
    for method in ("oracle", "leg", "side", "both", "envelope"):
        problem = PosedProblem(obs, h, weight, {}, poses)
        if method == "envelope":
            problem.projections[1] = projection(poses[1], envelope=True)
        if method in ("leg", "side", "both"):
            profile = []
            for name, i, region, rows, target, sigma in problem.profile:
                if method == "both" or (i == 1 and (method == "side" or region == "left_leg")):
                    target = parts[i, region][np.floor((rows + 0.5) * 200).astype(int)]
                profile.append((name, i, region, rows, target, sigma))
            problem.profile = profile
        try:
            obs.validate_pair()
            values[method] = _cm(problem.solve().measurements)
        except ValueError:
            values[method] = [np.nan] * 3
    return y, values


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--count", type=int, default=64)
    p.add_argument("--workers", type=int, default=1)
    args = p.parse_args()
    report = {"start": START, "count": args.count}
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for scene in ("turn", "occluded"):
            jobs = [(START + j, scene) for j in range(args.count)]
            runs = list(tqdm(pool.imap(_fit, jobs), total=len(jobs), desc=scene, mininterval=20))
            y, values = zip(*runs, strict=True)
            reference = [v["oracle"] for v in values]
            report[scene] = {}
            for name in ("leg", "side", "both", "envelope"):
                result = compare(np.arange(len(y)), y, reference, [v[name] for v in values])
                report[scene][name] = result
                print(
                    scene,
                    name,
                    result["metrics"]["pass_pct"],
                    result["metrics"]["macro_mae_cm"],
                    flush=True,
                )
            write_report(directory() / f"occlusion-{args.count}.json", report)


if __name__ == "__main__":
    main()
