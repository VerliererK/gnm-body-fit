"""標準化剪影與兩視角的透視修正。只讀單次拍攝的觀測。"""

import numpy as np

from gnm_perspective import Warp, features
from gnm_photos import LEVELS, Profile


def pack(profile):
    return np.stack([profile.width, profile.total, profile.span, profile.centre, profile.count])


def unpack(data, facing):
    """訓練與診斷用的歸一化觀測。已捨棄像素座標，不能作照片疊圖。"""
    width, total, span, centre, count = data
    return Profile(
        width,
        span,
        total,
        centre,
        np.maximum(total - width, 0.0),
        count.astype(int),
        0,
        0,
        0.0,
        int(facing),
        (),
    )


def sample(values, x):
    x = x.clip(0, values.shape[1] - 1.000001)
    j = x.astype(int)
    r = np.arange(len(values))[:, None]
    return values[r, j] * (j + 1 - x) + values[r, j + 1] * (x - j)


def cues(profiles):
    """Reuse the production width bands. Estimate a separate perspective for each view."""
    return np.column_stack([features(profiles[:, i, [0, 2, 1], :], i == 1) for i in (0, 1)])


def design(x, model):
    z = ((x - model["mean"]) / model["std"]).clip(-4.5, 4.5)
    pc = model["pc"]
    recon = (z @ pc) @ pc.T
    z = recon + (z - recon).clip(-1.0, 1.0)
    sub = z @ pc
    i, j = np.triu_indices(sub.shape[1])
    quadratic = (sub.T[i] * sub.T[j]).T * np.where(i == j, 1.0, np.sqrt(2.0))
    return np.column_stack([np.full(len(z), 10.0), z, quadratic * model["interaction"]])


def regression(x, model):
    return design(x, model) @ model["coef"] + model["offset"]


def perspective(profiles, model):
    """Suppress small tilts. The nuisance parameter q combines pitch and distance."""
    q = regression(cues(profiles), model).clip(-0.33, 0.33)
    return q * np.clip((abs(q) - 0.025) / 0.070, 0, 1)


def correct(profiles, model):
    return rectify(profiles, perspective(profiles, model))


def rectify(profiles, adjusted):
    """Vectorized equivalent of Warp.rectify at the 200 profile levels."""
    out = np.empty_like(profiles)
    for i in range(2):
        q = adjusted[:, i, None]
        grid, mag = Warp(np.cos(q / 0.77), q).to_photo(LEVELS)
        for k in range(4):
            out[:, i, k] = sample(profiles[:, i, k], grid * 200 - 0.5) / mag
        out[:, i, 3] -= np.median(out[:, i, 3, 105:150], axis=-1, keepdims=True)
        out[:, i, 4] = np.take_along_axis(
            profiles[:, i, 4], np.floor(grid * 200).astype(int).clip(0, 199), axis=1
        )
    return out
