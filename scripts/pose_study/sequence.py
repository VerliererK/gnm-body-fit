"""垂直輪廓模型的共用預處理與 NumPy 推論。無需 PyTorch。"""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import expit


def transverse(p, h, w):
    if w is not None:
        return np.sqrt(w / 70.0 * (170.0 / h) ** 3)
    f, s = p[:, 0, 1], p[:, 1, 1]
    return (
        0.38 * f[:, 97:155].mean(1) / 0.28
        + 0.37 * s[:, 90:153].mean(1) / 0.14
        + 0.25 * f[:, 31:74].mean(1) / 0.135
    ).clip(0.50, 2.0)


def channels(profiles, facing, h, w):
    """Original image and scale cues, with the two orientations standardized independently."""
    p = np.asarray(profiles, dtype=np.float32)
    h = h.astype(np.float32)
    r = transverse(p, h, None if w is None else w.astype(np.float32))
    fw, ft, fs, fm, fc = p[:, 0].transpose(1, 0, 2)
    sw, st, ss, sm, sc = p[:, 1].transpose(1, 0, 2)
    toe = sm[:, 1:7].mean(1) - sm[:, 13:22].mean(1)
    chin = sm[:, 174:181].mean(1) - sm[:, 161:168].mean(1)
    direction = np.where(
        abs(toe) > 0.016, np.sign(toe), np.where(abs(chin) > 0.011, np.sign(chin), facing[:, 1])
    )
    sagittal = sm * direction.astype(np.float32)[:, None]
    x = (
        np.stack(
            [
                ft,
                fw,
                fs,
                st,
                sw,
                ss,
                sagittal,
                abs(fm),
                ft - fw,
                fs - ft,
                sw / 2 + sagittal,
                sw / 2 - sagittal,
            ],
            axis=1,
        )
        / r[:, None, None]
    )
    x = np.concatenate([x, np.stack([fc, sc], axis=1).clip(0, 4)], axis=1)
    x = gaussian_filter1d(x, 1.2, axis=2)[:, :, 4:196]
    values = x.reshape(len(p), x.shape[1], 96, 2).mean(3)
    meta = np.column_stack([np.log(h / 170.0), np.log(r)])
    scale = np.tile((h / 170.0)[:, None], (1, 12))
    scale[:, :9] *= r[:, None]
    return np.ascontiguousarray(values.transpose(0, 2, 1)), meta, scale


def design(m):
    return np.column_stack([np.ones(len(m)), m, m**2, m[:, 0] * m[:, 1]]).astype(np.float32)


def standardize(x, m, model):
    x = ((x - model["mean"]) / model["std"]).clip(-5.0, 5.0)
    m = ((m - model["m_mean"]) / model["m_std"]).clip(-5.0, 5.0)
    return x, m


def strided(x, kernel):
    """Neighbouring windows with stride 2. Edge padding matches the training network."""
    pad = (kernel - 2) // 2
    a = np.pad(x, ((0, 0), (pad, pad), (0, 0)), mode="edge")
    return np.concatenate([a[:, j : j + x.shape[1] : 2] for j in range(kernel)], axis=2)


def coordinates(model, x, m):
    """The two observation grids are monotonic and share only their endpoints."""
    z = x
    for i in range(3):
        layer = f"warp.layers.{i}.proj"
        patch = strided(z, 6 if i == 0 else 4)
        meta = np.broadcast_to(m[:, None], (*patch.shape[:2], m.shape[-1]))
        a = np.concatenate([patch, meta], axis=-1)
        v = a @ model[layer + ".weight"].T + model[layer + ".bias"]
        z = v * expit(v)
    v = np.column_stack([z.reshape(len(z), -1), m])
    offset = v @ model["warp.offset.weight"].T + model["warp.offset.bias"]
    knots = 3.45 * np.tanh(offset.reshape(len(x), 2, -1))
    coord = (knots @ model["warp.basis"]).transpose(0, 2, 1)
    return np.arange(x.shape[1], dtype=x.dtype)[None, :, None] + coord


def register(model, x, m, grid=None):
    """Move each view on its own increasing grid, without mixing widths."""
    if grid is None:
        grid = coordinates(model, x, m)
    index = grid[:, :, model["warp.view"]]
    left = np.floor(index).astype(np.intp).clip(0, x.shape[1] - 2)
    fraction = index - left.astype(x.dtype)
    a = x * model["std"] + model["mean"]
    raw = (
        np.take_along_axis(a, left, axis=1) * (1.0 - fraction)
        + np.take_along_axis(a, left + 1, axis=1) * fraction
    )
    return ((raw - model["mean"]) / model["std"]).clip(-5.0, 5.0)


def _outputs(model, x, m):
    x, m = standardize(x, m, model)
    if "warp.basis" in model:
        x = register(model, x, m)

    def affine(x, k):
        return x @ model[k + ".weight"].T + model[k + ".bias"]

    for i in range(int(model["blocks"])):
        n = x.shape[1] // 2
        patch = strided(x, int(model["kernel"]))
        inp = np.concatenate([patch, np.broadcast_to(m[:, None], (len(x), n, m.shape[1]))], axis=-1)
        v = affine(inp, f"seq.{i}.proj")
        x = v * expit(v)
    read = np.column_stack([x.reshape(len(x), -1), 3 * m])
    a = affine(read, "dense")
    y = affine(a * expit(a), "head") + affine(read, "skip")
    return y, design(m) @ model["trend"]


def predict_sequence(model, x, m, scale):
    y, trend = _outputs(model, x, m)
    return (y * model["unit"] + trend) * scale
