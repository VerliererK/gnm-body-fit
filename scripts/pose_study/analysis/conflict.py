"""在同一批雙照比較不同程度的體重降權。所有擾動都在 BodyM train 內。"""

import numpy as np
from threadpoolctl import threadpool_limits

from pose_study import data, estimator
from pose_study.analysis.diagnostics import scores
from pose_study.contours import correct
from pose_study.metrics import compare, write_report
from pose_study.recipes import SELECTED
from pose_study.validation import aggregate, fallback, observations, regression_batch
from pose_study.workspace import directory

RULES = {
    "original": ((0.08, 0.13), (0.10, 0.15)),
    "strict": ((0.055, 0.095), (0.06, 0.10)),
    "moderate": ((0.04, 0.08), (0.035, 0.075)),
    "relaxed": ((0.03, 0.07), (0.0, 0.04)),
    "strong": ((0.015, 0.055), (-0.10, -0.06)),
}


def alternatives(h, hw, cues):
    yield "none", hw, np.zeros_like(hw[..., :1])
    for key, (scale, view) in RULES.items():
        adjusted, share = estimator.reconcile(h, hw, cues, limits=scale, view_limits=view)
        yield key, adjusted, share


def summary(d, values, raw, valid, paired=False):
    ids = d["ids"]
    y = d["y"][:, :3]
    trials = d["trials"]
    out = {}
    for key, p, share in values:
        pred = fallback(raw, p, valid)[:, :3]
        row = scores(y, pred, ids, trials)
        used = valid & np.isfinite(pred).all(1)
        row["ignored"] = int((share[used] == 1.0).sum())
        row["discounted"] = int(((share[used] > 0.0) & (share[used] < 1.0)).sum())
        if key == "none":
            baseline = pred
        elif paired:
            row["paired"] = compare(ids, y, baseline, pred, trials)
        out[key] = row
    return out


def conditions(splits):
    d = aggregate(splits)
    h, hw = [estimator.combine(d["fixed"][mode], d, rule) for mode, rule in enumerate(SELECTED)]
    return {
        str(key): summary(
            d,
            alternatives(h[i], hw[i], d["cues"][i]),
            d["raw"][1, i],
            d["rect_valid"][:, i].all(0),
            i == 0,
        )
        for i, key in enumerate(d["keys"])
    }


def shifted():
    d = data.load()
    v = d["dev"]
    p, f, h, w = [d[k][v] for k in ("profiles", "facing", "h", "w")]
    dev = aggregate(["dev"])
    np.testing.assert_array_equal(dev["ids"], d["ids"][v])
    model = estimator.load("dev")
    fixed = correct(p, model.params["camera"])
    obs = observations(fixed, f)
    control = observations(p, f)
    base = regression_batch(obs, h, w, model.baseline)
    unweighted = estimator.branch(model.params, 0, base[0], fixed, f, h, None)
    out = {}
    for delta in (0, -2, 2, -5, 5, -0.20, 0.20):
        mass = w + delta if abs(delta) >= 1 else w * (1 + delta)
        hw = regression_batch(obs, h, mass, model.baseline)[1]
        raw = regression_batch(control, h, mass, model.baseline)[1]
        estimate = estimator.branch(model.params, 1, hw, fixed, f, h, mass)
        cues = estimator.scale_cues(fixed, h, mass)
        valid = np.isfinite(hw + base[0]).all(1)
        out[str(delta)] = summary(dev, alternatives(unweighted, estimate, cues), raw, valid)
    return out


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        out = {
            "dev": conditions(["dev"]),
            "cv": conditions([f"fold-{i}" for i in range(4)]),
            "input_shift": shifted(),
            "rules": RULES,
        }
        write_report(directory() / "tight-conflict.json", out)
