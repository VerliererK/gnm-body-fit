"""BodyM train 兩種身高欄位。額外掃描尺寸只在這個診斷中可見。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import _people_mean
from gnm_predict import regress
from gnm_train import train
from pose_study.analysis.diagnostics import scores
from pose_study.analysis.offset import regression
from pose_study.data import load, partition, split_train
from pose_study.metrics import write_report
from pose_study.workspace import directory, read, stage


def measurements(d):
    rows, ids, dev = split_train()
    np.testing.assert_array_equal(ids, d["ids"])
    np.testing.assert_array_equal(dev, d["dev"])
    return np.array([[r.target[k] for k in ("height", "shoulder-to-crotch")] for r in rows])


def diagnostic(d, other):
    ids, h, w, y, v = [d[k] for k in ("ids", "h", "w", "y", "dev")]
    gap = other[:, 0] - h
    people, first = np.unique(ids[v], return_index=True)
    outcome = {
        "people": len(people),
        "gap_abs_median_cm": float(np.median(abs(gap[v][first]))),
        "gap_median_cm": float(np.median(gap[v][first])),
        "note": "Only the reported height and optional weight enter ordinary inference.",
    }

    # Regress a mass proxy from every available body measurement. The scan
    # alone does not identify body composition or any weighing error.
    def body_features(t):
        z = np.log(t)
        z = z - z[~v].mean(0)
        i, j = np.triu_indices(z.shape[1])
        return np.column_stack([z, z[:, i] * z[:, j]])

    for name, t in [("recorded", np.column_stack([y, h])), ("scan", np.column_stack([y, other]))]:
        x = body_features(t)
        fit = regression(x[~v], x[v], np.log(w[~v, None] / 70.0) * 40.0, ids[~v], penalty=100.0)
        implied = 70.0 * np.exp(fit[:, 0] / 40.0)
        absolute = abs(implied - w[v])
        outcome[name + "_mass_proxy"] = {
            "mae_kg": float(_people_mean(absolute, ids[v]).mean()),
            "gt_5kg_pct": float(100 * _people_mean(absolute > 5, ids[v]).mean()),
        }
    delta = np.abs(gap[v])
    for mode, name in enumerate(("h", "hw")):
        base = d["base"][v, mode, :3]
        result = {}
        for lo, hi in ((0, 0.5), (0.5, 1.0), (1.0, 2.0), (2.0, 3.0), (3.0, np.inf)):
            k = (delta >= lo) & (delta < hi)
            result[f"[{lo},{hi})"] = scores(y[v, :3][k], base[k], ids[v][k])
        # Calibrate sensitivity using held-out predictions, not a regression
        # against the development set's own errors.
        train_x = []
        train_y = []
        train_ids = []
        for j in range(4):
            split = f"fold-{j}"
            _, val = partition(ids, split)
            hold = read(stage(split) / "baselines.npz")
            np.testing.assert_array_equal(hold["ids"], ids[val])
            error = hold["y"][:, :3] - hold["raw"][mode, 0, :, :3]
            ok = np.isfinite(error).all(1)
            train_x.append(gap[val][ok, None])
            train_y.append(error[ok])
            train_ids.append(ids[val][ok])
        a, b, who = map(np.concatenate, (train_x, train_y, train_ids))
        x = d["x"].astype(np.float32)
        # Estimate the gap from images with the same density/scale features as
        # the original model. The baseline training helper has 12 output sites.
        truth = np.repeat(gap[:, None], 12, axis=1)
        prior = train(
            x[~v],
            ids[~v],
            h[~v],
            w[~v] if mode else None,
            truth[~v],
            np.zeros((~v).sum(), int),
            48,
            700.0,
        )
        predicted = regress(x[v], h[v], w[v] if mode else None, prior)[:, 0]
        result["gap_prediction_mae_cm"] = float(
            _people_mean(abs(predicted - gap[v]), ids[v]).mean()
        )
        neutral = np.median(gap[~v][np.unique(ids[~v], return_index=True)[1]])
        result["gap_median_mae_cm"] = float(_people_mean(abs(neutral - gap[v]), ids[v]).mean())
        for key, adjustment in [
            ("unchanged", None),
            ("oracle_gap", gap[v]),
            ("predicted_gap", predicted),
        ]:
            pred = (
                base
                if adjustment is None
                else base + regression(a, adjustment[:, None], b, who, penalty=250.0)
            )
            result[key] = scores(y[v, :3], pred, ids[v])
            print(name, key, result[key]["pass_pct"], result[key]["large_pct"], flush=True)
        outcome[name] = result
    return outcome


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        data = load()
        write_report(directory() / "stature-dev.json", diagnostic(data, measurements(data)))
