"""逐對已知真值時，這一組模型的任意凸組合能達到多少？不參與推論。"""

import argparse

import numpy as np
from scipy.optimize import linprog
from threadpoolctl import threadpool_limits

from gnm_benchmark import _people_mean
from pose_study.metrics import write_report
from pose_study.recipes import SELECTED
from pose_study.validation import aggregate
from pose_study.workspace import directory


def feasible(error, tolerance=3.0):
    """All sites share the same non-negative weights. Check only ambiguous cases by LP."""
    possible = ((error.min(1) <= tolerance) & (error.max(1) >= -tolerance)).all(1)
    discrete = (abs(error).max(-1) <= tolerance).any(1)
    feasible = discrete.copy()
    _, n, sites = error.shape
    for row in np.flatnonzero(possible & ~discrete):
        a = error[row].T
        # Minimize the maximum absolute residual. This LP always has a
        # feasible point, even when several models give identical answers
        # and a direct feasibility test at 3 cm is numerically degenerate.
        lp = linprog(
            np.r_[np.zeros(n), 1.0],
            A_ub=np.column_stack([np.vstack([a, -a]), -np.ones(2 * sites)]),
            b_ub=np.zeros(2 * sites),
            A_eq=np.r_[np.ones(n), 0][None],
            b_eq=np.ones(1),
            bounds=(0.0, None),
            method="highs",
        )
        if not lp.success:
            raise ValueError(lp.message)
        feasible[row] = lp.fun <= tolerance
    return discrete, feasible, possible


def run(cv):
    splits = [f"fold-{i}" for i in range(4)] if cv else ["dev"]
    d = aggregate(splits)
    all_valid = d["rect_valid"][:, 0].all(0) & np.isfinite(d["raw"][:, 0]).all((0, 2))
    outputs = {f"{k}_{i}": d[k][i, 0, :, :3] for k in ("raw", "fixed") for i in (0, 1)}
    outputs.update(
        {tag: d[tag][0, :, :3] for tag in ("aligned-0", "aligned-1", "aligned-b-1", "fixed-1")}
    )
    y, ids = d["y"][all_valid, :3], d["ids"][all_valid]
    results = {
        "people": len(np.unique(ids)),
        "usable_pairs": len(ids),
        "attempted_pairs": len(all_valid),
    }

    def rate(mask):
        return float(100.0 * _people_mean(mask, ids).mean())

    hw = ["fixed_1", *SELECTED[1].members]
    h = ["fixed_0", *SELECTED[0].members]
    eight = list(outputs)
    outputs["swap-1"] = d["swap-1"][0, :, :3]
    for key, names in (("hw", hw), ("both", hw + h), ("eight", eight), ("all", list(outputs))):
        v = np.stack([outputs[k][all_valid] for k in names], axis=1)
        error = v - y[:, None]
        discrete, convex, independent = feasible(error)
        results[key] = {
            "models": names,
            "one_member_pct": rate(discrete),
            "convex_pct": rate(convex),
            "independent_weights_pct": rate(independent),
        }
        print(key, results[key], flush=True)
    write_report(
        directory() / ("tight-headroom-cv.json" if cv else "tight-headroom-dev.json"), results
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cv", action="store_true")
    with threadpool_limits(limits=1):
        run(**vars(parser.parse_args()))
