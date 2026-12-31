"""已知重新取樣的垂直位移，檢查學到的取樣座標會補償多少。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import MODES
from pose_study.analysis.diagnostics import scores
from pose_study.metrics import write_report
from pose_study.sequence import coordinates, predict_sequence, register, standardize
from pose_study.workspace import directory, read, stage

SITES = (47, 55, 66)


def move(x, offset):
    """Offsets vanish at the tips. Positive and negative shifts have equal weight."""
    levels = np.arange(len(x[0]))
    window = np.interp(levels, [0, 12, 78, 95], [0.0, 1.0, 1.0, 0.0])
    which = [0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 1, 1, 0, 1]
    where = levels[:, None] + window[:, None] * np.array(offset)[None, which]
    left = np.floor(where).astype(int).clip(0, len(levels) - 2)
    fraction = (where - left).astype(x.dtype)
    a = np.arange(x.shape[-1])[None]
    return x[:, left, a] * (1.0 - fraction) + x[:, left + 1, a] * fraction


def mean(values, ids):
    _, group, n = np.unique(ids, return_inverse=True, return_counts=True)
    return np.tensordot(1.0 / n[group] / len(n), values, axes=([0], [0]))


def diagnose(mode):
    root = stage("dev")
    model = read(root / f"aligned-{mode}/model.npz")
    val = read(root / f"holdout-rect-{mode}.npz")
    train = read(root / f"inputs-rect-{mode}-0.npz")
    train_ids = read(root / "train.npz")["ids"]
    ids, t = val["ids"], read(root / "baselines.npz")["trials"]
    if set(train_ids) & set(ids):
        raise ValueError("資料重疊。")
    x, m, s = (val[k][0] for k in ("x", "m", "s"))
    z, b = standardize(x, m, model)
    grid = coordinates(model, z, b)
    centre = np.arange(96)[None, :, None]
    training_grid = coordinates(model, *standardize(train["x"], train["m"], model))
    mean_grid = mean(training_grid, train_ids)
    mean_grid = mean_grid.reshape(1, 96, 2).astype(z.dtype)
    no_warp = {k: v for k, v in model.items() if not k.startswith("warp.")}
    out = {
        "grid_levels": list(SITES),
        "input_fraction": [(0.025 + 0.01 * i) for i in SITES],
        "minimum_spacing": float(np.min(np.diff(grid, axis=1))),
    }

    def evaluate(use):
        a = z if use is None else register(model, z, b, use)
        raw = a * model["std"] + model["mean"]
        p = predict_sequence(no_warp, raw, m, s)
        return scores(val["y"][:, :3], p[:, :3], ids, t)

    out["none"] = evaluate(None)
    out["constant"] = evaluate(mean_grid)
    out["per_image"] = evaluate(grid)
    out["abs_shift"] = mean(abs(grid - centre)[:, SITES, :], ids).tolist()
    out["std_between_images"] = np.sqrt(
        mean((grid[:, SITES, :] - mean(grid[:, SITES, :], ids)) ** 2, ids)
    ).tolist()
    for view in (0, 1):
        errors = []
        cross = []
        for step in (-1.5, 1.5):
            offsets = [0.0, 0.0]
            offsets[view] = step
            changed = move(x, offsets)
            z1, b1 = standardize(changed, m, model)
            target = coordinates(model, z1, b1)
            # For t in the interior the altered tensor reads from t + step.
            # A system compensating perfectly would move its grid by -step.
            delta = (target - grid)[:, SITES]
            errors.append(delta[:, :, view] + step)
            cross.append(delta[:, :, 1 - view])
        out[f"view_{view}"] = {
            "input_shift": 1.5,
            "mean_absolute_remaining": [
                float(v) for v in mean(np.mean(abs(np.stack(errors)), 0), ids)
            ],
            "mean_absolute_other_view": [
                float(v) for v in mean(np.mean(abs(np.stack(cross)), 0), ids)
            ],
        }
    return out


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        report = {label: diagnose(mode) for mode, label in enumerate(MODES)}
        write_report(directory() / "tight-locations-dev.json", report)
