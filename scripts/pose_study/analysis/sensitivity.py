"""BodyM train 的開發集。對同人重拍、人工截斷與人工變動身高／體重，檢查共同誤差。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import MODES, _interval, _people_mean
from pose_study import data, estimator
from pose_study.analysis.diagnostics import scores
from pose_study.metrics import write_report
from pose_study.training.noise import camera
from pose_study.validation import profile_predictions
from pose_study.workspace import directory


def cropping(y, ids, original, cut, trials):
    """Natural edge contact may correlate with other changes. Report paired observations too."""
    result = {
        key: scores(y[sel], original[sel], ids[sel])
        for key, sel in (("side_contact", cut), ("no_side_contact", ~cut))
    }
    i, j = trials[(cut[trials].sum(1) == 1) & np.isfinite(original[trials]).all((1, 2))].T
    a = np.where(cut[i], j, i)
    b = np.where(cut[i], i, j)
    if len(a):
        result["discordant"] = {
            "trials": len(i),
            "people": len(np.unique(ids[i])),
            "no_contact": scores(y[a], original[a], ids[a]),
            "contact": scores(y[b], original[b], ids[b]),
        }
        errors = abs(original - y)
        for key, x in (("mae_cm", errors.mean(1)), ("pass_pct", 100.0 * (errors.max(1) <= 3))):
            diff = _people_mean(x[b] - x[a], ids[a])
            result["discordant"][key] = {"delta": float(diff.mean()), "ci95": _interval(diff)}
    return result


def scenario(ids, y, a, b, sel):
    valid = sel & np.isfinite(a).all(1) & np.isfinite(b).all(1)
    out = scores(y[valid], b[valid], ids[valid])
    out["attempted_pairs"] = int(sel.sum())
    delta = _people_mean(abs(a[valid] - b[valid]).mean(1), ids[valid])
    out["change_cm"] = float(delta.mean())
    return out


def main():
    d = data.load()
    v = d["dev"]
    y, ids, p, f, h, w, flags = [
        d[k][v] for k in ("y", "ids", "profiles", "facing", "h", "w", "flags")
    ]
    y = y[:, :3]
    trials = d["trials"]
    trials = np.searchsorted(np.flatnonzero(v), trials[v[trials[:, 0]]])
    clear = ~flags[:, 5:7].any(1)
    model = estimator.load("dev")
    cache = {}
    base = profile_predictions(model, p, f, h, w, cache=cache)
    report = {"candidate_sha256": model.digest}
    for mode, label in enumerate(MODES):
        report[label] = {
            key: cropping(y, ids, arr[mode], flags[:, 6], trials)
            for key, arr in zip(("baseline", "candidate"), base, strict=True)
        }

    def check(name, altered, sel, modes=(0, 1)):
        for mode in modes:
            log = []
            for k, key in enumerate(("baseline", "candidate")):
                stat = scenario(ids, y, base[k][mode], altered[k][mode], sel)
                report[MODES[mode]][key][name] = stat
                log.extend(stat[m] for m in ("pass_pct", "large_pct", "macro_mae_cm", "change_cm"))
            print(name, mode, np.round(log, 3), flush=True)

    all_pairs = np.ones(len(h), bool)
    check("unaltered", base, all_pairs)
    for delta in (-5, -2, 2, 5):
        altered = profile_predictions(model, p, f, h, w + delta, cache=cache)
        for i in range(2):
            np.testing.assert_array_equal(altered[i][0], base[i][0])
        check(f"weight_{delta:+d}_kg", altered, all_pairs, (1,))
    for percent in (-30, -20, 20, 30):
        altered = profile_predictions(model, p, f, h, w * (1 + percent * 0.01), cache=cache)
        for i in range(2):
            np.testing.assert_array_equal(altered[i][0], base[i][0])
        check(f"weight_{percent:+d}_pct", altered, all_pairs, (1,))
    for delta in (-2, 2):
        check(
            f"height_{delta:+d}_cm",
            profile_predictions(model, p, f, h + delta, w, cache=cache),
            all_pairs,
        )
    check("clear", base, clear)
    for head, feet in ((0.03, 0.0), (0.07, 0.0), (0.0, 0.03), (0.0, 0.06)):
        partial = p.copy()
        partial[:, 1] = camera(p[:, 1], np.zeros((len(h), 1)), 1.0, -head, -feet, 1.0, 0.0)
        key = f"side_head_{head:.2f}_feet_{feet:.2f}"
        check(key, profile_predictions(model, partial, f, h, w), clear)
    write_report(directory() / "tight-sensitivity-dev.json", report)


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        main()
