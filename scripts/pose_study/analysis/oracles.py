"""開發集資訊量診斷。額外掃描標註在此只當作假想輸入，與候選及正式評估隔離。"""

import numpy as np
from scipy.linalg import solve
from threadpoolctl import threadpool_limits

from pose_study.analysis.diagnostics import scores
from pose_study.data import load
from pose_study.metrics import write_report
from pose_study.workspace import directory


def triangular(x):
    i, j = np.triu_indices(x.shape[1])
    return (x.T[i] * x.T[j]).T * np.where(i == j, 1.0, np.sqrt(2))


def ridge(features, y, ids, dev, scale, penalty, log=False):
    x = features[~dev].astype(np.float32)
    response = np.log(y / scale[:, None]) if log else y / scale[:, None]
    centre = response[~dev].mean(0)
    t = (response[~dev] - centre).astype(np.float32)
    base = np.bincount(ids[~dev])[ids[~dev]].astype(np.float32) ** -0.8
    wt = base

    def invert(p):
        p = p + centre
        return (np.exp(p) if log else p) * scale[:, None]

    for i in range(3):
        wz = x * (wt / wt.mean())[:, None]
        gram = x.T @ wz
        gram.flat[:: len(gram) + 1] += penalty
        coef = solve(gram, wz.T @ t, assume_a="pos")
        if i != 2:
            residual = (invert(features @ coef) - y)[~dev, :3]
            wt = base / np.sqrt(1 + (residual**2).mean(1) / 9).astype(np.float32)
    return invert(features @ coef)


def regress(data, extra):
    h, w, y, dev, ids = [data[key] for key in ("h", "w", "y", "dev", "ids")]
    x = np.log(np.column_stack((h, w, extra)))
    z = (x - x[~dev].mean(0)) / x[~dev].std(0)
    features = np.column_stack([np.ones(len(x)), z, triangular(z) * 0.15])
    pred = ridge(features, y[:, :3], ids, dev, h / 170, 1.0, log=True)
    return scores(y[dev, :3], pred[dev], ids[dev])


def main():
    data = load()
    dev = data["dev"]
    ids = data["ids"][dev]
    y = data["y"][dev, :3]
    p = data["base"][dev, 1, :3]
    e = p - y
    out = {
        "height_weight_only": regress(data, np.empty((len(dev), 0))),
        "with_true_auxiliary": regress(data, data["y"][:, 3:]),
        "clean": scores(y, p, ids),
        "all_share_true_error": scores(y, p - e.mean(1, keepdims=True), ids),
        "optimal_common_shift": scores(y, p - (e.min(1) + e.max(1))[:, None] * 0.5, ids),
        "error_correlation": np.corrcoef(e.T).tolist(),
    }
    for k, key in enumerate(("chest", "waist", "hip")):
        adjusted = p.copy()
        adjusted[:, k] = y[:, k]
        out["perfect_" + key] = scores(y, adjusted, ids)
    write_report(directory() / "oracles-dev.json", out)
    for key, score in out.items():
        if "pass_pct" in score:
            print(key, *(round(score[m], 3) for m in ("pass_pct", "large_pct", "macro_mae_cm")))


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        main()
