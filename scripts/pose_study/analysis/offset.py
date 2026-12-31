"""跨人預測共同偏移。外加真值的一律為隔離的資訊診斷，正式建模不讀取此模組。"""

import numpy as np
from scipy.linalg import solve
from threadpoolctl import threadpool_limits

from gnm_benchmark import _people_mean
from gnm_features import TARGETS
from pose_study.analysis.diagnostics import scores
from pose_study.metrics import write_report
from pose_study.recipes import SELECTED
from pose_study.validation import combined, estimates
from pose_study.workspace import directory


def regression(a, b, target, ids, penalty=25.0):
    m = a.mean(0)
    std = a.std(0).clip(0.00001)

    def matrix(x):
        z = ((x - m) / std).clip(-4.0, 4.0)
        return np.column_stack([np.ones(len(x)) * 8, z])

    x, v = matrix(a), matrix(b)
    w = 1 / np.bincount(ids)[ids]
    w0 = w / w.mean()
    wt = w0
    for _ in range(3):
        gram = x.T @ (x * wt[:, None])
        gram.flat[:: len(gram) + 1] += penalty
        beta = solve(gram, x.T @ (target * wt[:, None]), assume_a="pos")
        wt = w0 / np.sqrt(1.0 + np.mean(((x @ beta - target) / 3.0) ** 2, axis=1))
    return v @ beta


def collect(split):
    d = estimates(split)
    valid = d["rect_valid"][:, 0].all(0) & np.isfinite(d["raw"][:, 0]).all((0, 2))
    pred = combined(d, 1, SELECTED[1])[0][0]
    vectors = [d[tag][0] - pred for tag in ("aligned-0", "aligned-1", "aligned-b-1", "fixed-1")]
    features = np.column_stack(
        [
            pred,
            d["cues"][0],
            *vectors,
            d["fixed"][0, 0] - pred,
            d["fixed"][1, 0] - pred,
            d["raw"][1, 0] - pred,
        ]
    )
    return d["ids"][valid], d["y"][valid], pred[valid], features[valid]


def main():
    folds = [collect(f"fold-{j}") for j in range(4)]
    ids, y, ref, x = map(np.concatenate, zip(*folds, strict=True))
    who, actual, base, v = collect("dev")
    if set(ids) & set(who):
        raise ValueError("預測共同偏移的訓練與評估必須按人獨立。")
    e = y - ref
    obs = actual - base
    trial = {}

    def report(key, delta):
        out = scores(actual[:, :3], base[:, :3] + delta, who)
        trial[key] = out
        print(key, *[round(out[k], 3) for k in ("pass_pct", "large_pct", "macro_mae_cm")])

    def center(a):
        return (a[:, :3].max(1, keepdims=True) + a[:, :3].min(1, keepdims=True)) * 0.5

    def mse(a):
        return _people_mean((a[:, 0]) ** 2, who).mean()

    report("raw", 0.0)
    report("true_shift", center(obs))
    for alpha in (30.0, 300.0, 3000.0):
        trial[f"penalty_{alpha}"] = {}
        for label, key in (
            (center(e), "center"),
            (e[:, :3].mean(1, keepdims=True), "mean"),
            (e[:, :3], "three"),
        ):
            pred = regression(x, v, label, ids, alpha)
            report(f"{key}_{alpha}", pred)
            if key == "center":
                trial[f"penalty_{alpha}"]["rmse_center_cm"] = float(
                    np.sqrt(mse(pred - center(obs)))
                )
                trial[f"penalty_{alpha}"]["r2_zero"] = float(
                    1.0 - mse(pred - center(obs)) / mse(center(obs))
                )
    for ix, key in [
        (list(range(3, 12)), "auxiliary"),
        ([3], "thigh"),
        ([4], "calf"),
        ([5], "bicep"),
        ([0], "chest"),
        ([1], "waist"),
        ([2], "hip"),
        ([0, 1], "chest_waist"),
        ([0, 2], "chest_hip"),
        ([1, 2], "waist_hip"),
    ]:
        pred = regression(e[:, ix], obs[:, ix], e[:, :3], ids)
        for k in ix:
            if k < 3:
                pred[:, k] = obs[:, k]
        report("additional_truth_" + key, pred)
    write_report(
        directory() / "tight-offset-dev.json",
        {
            "diagnostic_only": True,
            "training_people": len(np.unique(ids)),
            "auxiliary": list(TARGETS[3:]),
            "results": trial,
        },
    )


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        main()
