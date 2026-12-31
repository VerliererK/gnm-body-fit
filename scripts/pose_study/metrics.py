"""每位受試者權重相等。只對兩臂都成功且標註完整的影像做配對比較。"""

import json
from collections import Counter

import numpy as np

from gnm_benchmark import _interval, _people_mean
from gnm_datasets import CIRC
from gnm_retake_eval import match


def write_report(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    print(path, flush=True)


def _comparison(a, b, ids):
    base = _people_mean(a, ids)
    study = _people_mean(b, ids)
    change = study - base
    return {
        "baseline": float(base.mean()),
        "candidate": float(study.mean()),
        "candidate_ci95": _interval(study),
        "delta": float(change.mean()),
        "paired_ci95": _interval(change),
        "people_up": int((change > 0).sum()),
        "people_down": int((change < 0).sum()),
    }


def _accuracy(y, pred):
    error = np.abs(pred - y)
    worst = error.max(axis=1)
    return {
        "pass_pct": 100.0 * (worst <= 3.0),
        "large_pct": 100.0 * (worst > 5.0),
        "macro_mae_cm": error.mean(axis=1),
        **{k + "_mae_cm": v for k, v in zip(CIRC, error.T, strict=True)},
        **{k + "_miss_pct": 100.0 * (v > 3) for k, v in zip(CIRC, error.T, strict=True)},
    }


def retake_pairs(rows, keys):
    """先照原順序配對，含失敗影像。成功率不影響選擇哪些重拍。"""
    index = {id(row): i for i, row in enumerate(rows)}
    trials, remaining = match(rows, keys)
    return np.array([[index[id(a)], index[id(b)]] for a, b in trials], int).reshape(
        -1, 2
    ), remaining


def repeated_error(ids, errors, trials):
    """Split the two-shot mean square into the cross product and the difference term."""
    i, j = trials.T

    def mean(v):
        return float(_people_mean(v, ids[i]).mean())

    results = {}
    for k, site in enumerate(CIRC):
        a, b = errors[i, k], errors[j, k]
        mse = mean((a * a + b * b) / 2.0)
        results[site] = {
            "paired_rmse_cm": float(np.sqrt(mse)),
            "shared_mse_fraction": mean(a * b) / mse if mse else None,
            "change_over_6_pct": 100.0 * mean(abs(a - b) > 6),
            "opposite_miss_pct": 100.0 * mean(((a > 3) & (b < -3)) | ((a < -3) & (b > 3))),
            "both_miss_same_sign_pct": 100.0 * mean(((a > 3) & (b > 3)) | ((a < -3) & (b < -3))),
        }
    return results


def repeated_outcomes(ids, errors, trials):
    """Same person and fixed ground truth. Neither pair contributes to the other's fit."""
    a, b = errors[trials].transpose(1, 0, 2)
    left, right = (np.max(abs(e), axis=1) <= 3.0 for e in (a, b))
    persistent = ((abs(a) > 3.0) & (abs(b) > 3.0) & (a * b > 0.0)).any(1)
    divergent = (abs(a - b) > 6.0).any(1)
    masks = {
        "both_pass": left & right,
        "one_pass": left ^ right,
        "both_miss": ~(left | right),
        "same_site_and_sign_miss": persistent,
        "any_change_over_6": divergent,
    }
    return {
        key + "_pct": float(100.0 * _people_mean(mask, ids[trials[:, 0]]).mean())
        for key, mask in masks.items()
    }


def compare(ids, y, baseline, candidate, trials=()):
    """N×3，單位為 cm，失敗時三欄均填 NaN。重拍不需要標註。"""
    ids, y, a, b = map(np.asarray, (ids, y, baseline, candidate))
    ok_a, ok_b, labels = [np.isfinite(x).all(axis=1) for x in (a, b, y)]
    both = ok_a & ok_b
    valid = both & labels

    def counts(mask):
        return {"people": len(np.unique(ids[mask])), "pairs": int(mask.sum())}

    out = {
        "attempted": counts(np.ones(len(ids), bool)),
        "baseline_success": counts(ok_a),
        "candidate_success": counts(ok_b),
        "only_baseline": counts(ok_a & ~ok_b),
        "only_candidate": counts(ok_b & ~ok_a),
        "labels": counts(labels),
        "paired": counts(valid),
    }
    if labels.any():
        # A failed reconstruction can never count as a pass.
        passes = [100.0 * (np.abs(x[labels] - y[labels]).max(1) <= 3.0) for x in (a, b)]
        out["failure_as_miss_pct"] = _comparison(*passes, ids[labels])
    if valid.any():
        scores = [_accuracy(y[valid], pred[valid]) for pred in (a, b)]
        out["metrics"] = {
            key: _comparison(scores[0][key], scores[1][key], ids[valid]) for key in scores[0]
        }
    if len(trials):
        trials = np.asarray(trials)
        i, j = trials[both[trials].all(1)].T
        out["retakes"] = {
            "attempted": len(trials),
            "attempted_people": len(np.unique(ids[trials[:, 0]])),
            "baseline_complete": int(ok_a[trials].all(1).sum()),
            "candidate_complete": int(ok_b[trials].all(1).sum()),
            "paired_trials": len(i),
            "people": len(np.unique(ids[i])),
        }
        if len(i):
            gaps = [np.abs(pred[i] - pred[j]) for pred in (a, b)]
            out["retakes"]["mean_abs_change_cm"] = _comparison(
                gaps[0].mean(1), gaps[1].mean(1), ids[i]
            )
            out["retakes"]["sites_cm"] = {
                name: _comparison(gaps[0][:, k], gaps[1][:, k], ids[i])
                for k, name in enumerate(CIRC)
            }
        scored = trials[valid[trials].all(1)]
        if len(scored):
            out["retakes"]["paired_labeled_trials"] = len(scored)
            out["retakes"]["paired_labeled_people"] = len(np.unique(ids[scored[:, 0]]))
            out["retakes"]["errors"] = {
                key: repeated_error(ids, p - y, scored)
                for key, p in (("baseline", a), ("candidate", b))
            }
            out["retakes"]["outcomes"] = {
                key: repeated_outcomes(ids, p - y, scored)
                for key, p in (("baseline", a), ("candidate", b))
            }
    return out


def tally(values):
    return dict(Counter(v for v in values if v))
