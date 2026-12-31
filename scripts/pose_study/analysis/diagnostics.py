"""開發集分析。影像的重複性與個人間誤差，含不能作為單次輸入的跨重拍診斷。"""

import numpy as np

from gnm_benchmark import MODES, _people_mean
from gnm_datasets import CIRC
from pose_study.data import load
from pose_study.metrics import repeated_error, write_report
from pose_study.workspace import directory


def scores(y, pred, ids, trials=()):
    valid = np.isfinite(pred).all(1) & np.isfinite(y).all(1)
    _, group, counts = np.unique(ids[valid], return_inverse=True, return_counts=True)
    weight = 1 / (len(counts) * counts[group])
    error = abs(y[valid] - pred[valid])
    worst = error.max(1)
    result = {
        "people": len(counts),
        "pairs": int(valid.sum()),
        "pass_pct": float(100 * weight @ (worst <= 3)),
        "large_pct": float(100 * weight @ (worst > 5)),
        "macro_mae_cm": float(weight @ error.mean(1)),
        "mae_cm": (weight @ error).tolist(),
        "bias_cm": (weight @ (pred[valid] - y[valid])).tolist(),
    }
    if len(trials):
        i, j = trials[valid[trials].all(1)].T
        gap = abs(pred[i] - pred[j])
        result["retake"] = float(_people_mean(gap.mean(1), ids[i]).mean())
    return result


def summarize(data, prediction):
    ids, y, dev = data["ids"], data["y"][:, :3], data["dev"]
    trials = data["trials"]
    trials = trials[dev[trials[:, 0]]]
    trials = trials[np.isfinite(prediction[trials]).all((1, 2))]
    i, j = trials.T
    out = {
        "clean": scores(y[dev], prediction[dev], ids[dev]),
        "both_repeats": scores(y[trials.ravel()], prediction[trials.ravel()], ids[trials.ravel()]),
        "two_pair_average_diagnostic": scores(y[i], prediction[trials].mean(1), ids[i]),
    }
    out["trials"] = len(i)
    out["retake_cm"] = float(
        _people_mean(abs(prediction[i] - prediction[j]).mean(1), ids[i]).mean()
    )
    errors = prediction - y
    out.update(repeated_error(ids, errors, trials))
    out["miss"] = {}
    take = dev & np.isfinite(prediction).all(1)
    err = abs(errors[take]) > 3
    group = ids[take]
    for k, site in enumerate(CIRC):
        out["miss"][site] = {
            "any_pct": float(100 * _people_mean(err[:, k], group).mean()),
            "only_pct": float(100 * _people_mean(err[:, k] & (err.sum(1) == 1), group).mean()),
        }
    arm, leg, *_ = data["pose"].T
    flags = data["flags"]
    for key, mask in {
        "arm_gap": ~flags[:, 0],
        "arm_merged": flags[:, 0],
        "pose_warnings": np.any(flags[:, :5], axis=1),
        "arm_20_40": (arm >= 20) & (arm <= 40),
        "arm_outside": (arm < 20) | (arm > 40),
        "leg_2_8": (leg >= 2) & (leg <= 8),
        "leg_outside": (leg < 2) | (leg > 8),
        "bmi_30_plus": data["w"] >= 30 * (data["h"] / 100) ** 2,
        "bmi_below_30": data["w"] < 30 * (data["h"] / 100) ** 2,
    }.items():
        sel = take & mask
        if len(np.unique(ids[sel])) >= 10:
            out[key] = scores(y[sel], prediction[sel], ids[sel])
    return out


if __name__ == "__main__":
    data = load()
    report = {mode: summarize(data, data["base"][:, k, :3]) for k, mode in enumerate(MODES)}
    write_report(directory() / "diagnostics-dev.json", report)
