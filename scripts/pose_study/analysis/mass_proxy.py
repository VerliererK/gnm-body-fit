"""估計身形對應的典型體重。真值與推估的差距只用作開發集資訊診斷。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import _people_mean
from gnm_features import TARGETS
from pose_study.analysis.diagnostics import scores
from pose_study.analysis.offset import regression
from pose_study.data import load, partition
from pose_study.metrics import compare, write_report
from pose_study.recipes import SELECTED
from pose_study.validation import combined, estimates
from pose_study.workspace import directory, read, stage


def frame(measurements, h):
    # Dimensionless first and second order terms, including stature.
    s = np.log(measurements / h[:, None])
    v = np.column_stack([np.log(h / 170.0), s])
    centre = np.log(np.r_[1.0, np.array([95, 85, 99, 55, 36, 31, 26, 22, 16, 60, 80, 40]) / 170.0])
    i, j = np.triu_indices(len(centre))
    z = v - centre
    return np.column_stack([z, z[:, i] * z[:, j]])


def reported_gaps(rows, train):
    """Use only after inference. Differences are not evidence of a recording error."""
    if {r.subject for r in train} & {r.subject for r in rows}:
        raise ValueError("體重診斷的訓練與評分受試者不得重疊。")

    def design(records):
        h = np.array([r.height for r in records])
        w = np.array([r.weight for r in records])
        y = np.array([[r.target[k] for k in TARGETS] for r in records])
        return frame(y, h), w, 70.0 * (h / 170.0) ** 3

    a, w, s = design(train)
    b, observed, scale = design(rows)
    ids = np.unique([r.subject for r in train], return_inverse=True)[1]
    z = regression(a, b, 40.0 * np.log(w / s)[:, None], ids, penalty=80.0)
    return {
        "stature_gap_cm": np.asarray([r.target["height"] - r.height for r in rows]),
        "typical_mass_gap_kg": scale * np.exp(z[:, 0] / 40.0) - observed,
    }


def collect(data, split):
    train, val = partition(data["ids"], split)
    b = estimates(split)
    ids, h, w, y = [data[k][val] for k in ("ids", "h", "w", "y")]
    np.testing.assert_array_equal(ids, b["ids"])
    height, study = [combined(b, mode, spec)[0][0] for mode, spec in enumerate(SELECTED)]
    valid = np.isfinite(study).all(1) & np.isfinite(height).all(1)
    scale = 70.0 * (h / 170.0) ** 3
    a = data["h"][train]
    wt = 40.0 * np.log(data["w"][train] / (70.0 * (a / 170.0) ** 3))
    train_x = frame(data["y"][train], a)

    def typical(measures):
        x = frame(measures, h)
        z = regression(train_x, x, wt[:, None], data["ids"][train], penalty=80.0)
        return scale * np.exp(z[:, 0] / 40.0)

    # Only the last call uses the held-out measurements.
    h_gap = typical(height) - w
    hw_gap = typical(study) - w
    true_gap = typical(y) - w
    signal = np.column_stack([h_gap, hw_gap, h, np.log(w), np.log(height / study), b["cues"][0]])
    return {
        "ids": ids[valid],
        "target": y[valid, :3],
        "p": study[valid, :3],
        "w": w[valid],
        "signals": signal[valid],
        "gap": true_gap[valid],
    }


def main():
    data = load()
    cases = [collect(data, f"fold-{i}") for i in range(4)]
    train = {k: np.concatenate([d[k] for d in cases]) for k in cases[0]}
    dev = collect(data, "dev")
    ids, y, p, gap = [dev[k] for k in ("ids", "target", "p", "gap")]
    if set(ids) & set(train["ids"]) or len(p) != data["dev"].sum():
        raise ValueError("開發組和外推預測不符。")
    trials = read(stage("dev") / "baselines.npz")["trials"]

    def mean(a):
        return float(_people_mean(a, ids).mean())

    result = {
        "original": scores(y, p, ids, trials),
        "mass_proxy_mae_kg": mean(abs(gap)),
        "by_absolute_gap": {},
        "adjustments": {},
    }
    for a, b in ((0.0, 1.0), (1.0, 2.0), (2.0, 3.0), (3.0, 5.0), (5.0, np.inf)):
        use = (abs(gap) >= a) & (abs(gap) < b)
        result["by_absolute_gap"][str(a)] = scores(y[use], p[use], ids[use])

    def design(g, w):
        rel = g / w
        return np.column_stack([g, rel, rel * abs(rel)])

    a = design(train["gap"], train["w"])
    target = train["target"] - train["p"]

    def compare_gap(name, estimate):
        features = design(estimate, dev["w"])
        shift = regression(a, features, target, train["ids"], penalty=100.0)
        pred = p + shift
        result["adjustments"][name] = scores(y, pred, ids, trials) | {
            "gap_mae_kg": mean(abs(estimate - gap)),
            "mean_abs_shift_cm": mean(abs(shift).mean(1)),
            "paired": compare(ids, y, p, pred, trials),
        }

    compare_gap("from_scan_diagnostic", gap)
    for count, name in ((1, "from_h"), (2, "from_both"), (train["signals"].shape[1], "from_all")):
        expected = regression(
            train["signals"][:, :count],
            dev["signals"][:, :count],
            train["gap"][:, None],
            train["ids"],
            penalty=120.0,
        )
        compare_gap(name, expected[:, 0])
    print("calculated using training shapes", result["mass_proxy_mae_kg"])
    print(
        "by gap",
        [(k, v["people"], round(v["pass_pct"], 2)) for k, v in result["by_absolute_gap"].items()],
    )
    for name, values in result["adjustments"].items():
        print(
            name,
            np.round(
                [
                    values[k]
                    for k in ("pass_pct", "large_pct", "macro_mae_cm", "retake", "gap_mae_kg")
                ],
                3,
            ),
        )
    write_report(directory() / "tight-mass-proxy-dev.json", result)


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        main()
