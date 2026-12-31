"""僅限開發診斷。在建模器內代入三圍標註，量化 GNM 能否表示目標。"""

import argparse
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import CIRC
from gnm_features import TARGETS
from gnm_measure import measure
from gnm_model import body
from gnm_observations import observe
from gnm_solver import fit
from pose_study.contours import unpack
from pose_study.data import load
from pose_study.metrics import compare, tally, write_report
from pose_study.workspace import directory


def evaluate(job):
    profile, facing, h, w, original, reference = job
    obs = observe(*(unpack(v, f) for v, f in zip(profile, facing, strict=True)))
    constraints = dict(zip(TARGETS, original / 100, strict=True))
    constraints.update(zip(CIRC, reference[:3] / 100, strict=True))
    try:
        obs.validate_pair()
        result = fit(obs, h / 100, w, constraints)
    except ValueError:
        return [np.nan] * 3, ["failure"]
    b = body()
    actual, _ = measure(b, b.vertices(result.x), b.skeleton(result.x))
    return [actual[k] * 100 for k in CIRC], result.flags


def main(workers):
    d = load()
    dev = d["dev"]
    profiles, facing, h, w, original, truth, ids = (
        d[k][dev] for k in ("profiles", "facing", "h", "w", "base", "y", "ids")
    )
    jobs = zip(profiles, facing, h, w, original[:, 1], truth, strict=True)
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        runs = list(tqdm(pool.imap(evaluate, jobs, chunksize=4), total=len(h), mininterval=45))
    report = compare(ids, truth[:, :3], original[:, 1, :3], [r[0] for r in runs])
    report["flags"] = tally(k for _, flags in runs for k in flags)
    report["warning"] = "診斷限定。baseline 是校正約束，candidate 代入開發集真值再重新量測網格。"
    print(report["metrics"]["pass_pct"])
    write_report(directory() / "representability.json", report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=1)
    main(p.parse_args().workers)
