"""重拍的正、側照單獨替換診斷。僅用原有兩組重拍，不提供額外照片給推論。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import MODES
from pose_study import data, estimator
from pose_study.metrics import _comparison, write_report
from pose_study.validation import profile_predictions
from pose_study.workspace import directory


def effects(pairs):
    """依序為 F0S0、F0S1、F1S0、F1S1，單位 cm。"""
    a, b, c, d = pairs
    front = (abs(a - c) + abs(b - d)) * 0.5
    side = (abs(a - b) + abs(c - d)) * 0.5
    return {
        "front_cm": front.mean(-1),
        "side_cm": side.mean(-1),
        "original_pair_change_cm": abs(a - d).mean(-1),
        "interaction_contrast_cm": abs((a - c) - (b - d)).mean(-1),
    }


def stability(ids, y, first, second):
    """配對完整時，依人平均。原始、交叉和兩次取平均的結果只作診斷。"""
    keep = np.isfinite(first + second).all((0, 2))
    out = {"attempted": len(ids), "complete": int(keep.sum()), "people": len(np.unique(ids[keep]))}

    def stats(v):
        x = v[:, keep]
        diff = effects(x)

        def hits(p):
            return 100.0 * (abs(p - y[keep]).max(-1) <= 3.0)

        diff["pass_original_pct"] = hits(x[[0, 3]]).mean(0)
        diff["pass_crossed_pct"] = hits(x[[1, 2]]).mean(0)
        diff["pass_average_pct"] = hits(x[[0, 3]].mean(0))
        diff["pass_four_combinations_pct"] = hits(x.mean(0))
        return diff

    a, b = stats(first), stats(second)
    for key, v in a.items():
        out[key] = _comparison(v, b[key], ids[keep])
    for name, result in (("baseline", a), ("candidate", b)):
        out[name + "_side_minus_front_cm"] = _comparison(
            result["front_cm"], result["side_cm"], ids[keep]
        )
    return out


def run():
    d = data.load()
    model = estimator.load("dev")
    trials = d["trials"]
    i, j = trials[d["dev"][trials[:, 0]]].T
    for key in ("ids", "h", "w", "y"):
        np.testing.assert_array_equal(d[key][i], d[key][j])
    pred = []
    for f, s in ((i, i), (i, j), (j, i), (j, j)):
        p, o = [np.stack([d[k][f, 0], d[k][s, 1]], axis=1) for k in ("profiles", "facing")]
        pred.append(profile_predictions(model, p, o, d["h"][f], d["w"][f]))
    grid = np.stack(pred)
    out = {"candidate_sha256": model.digest}
    for k, name in enumerate(MODES):
        out[name] = stability(d["ids"][i], d["y"][i, :3], grid[:, 0, k], grid[:, 1, k])
    write_report(directory() / "tight-views-dev.json", out)


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        run()
