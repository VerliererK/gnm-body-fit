"""只對開發剪影施加的壓力測試，獨立於訓練變換。"""

import numpy as np
from scipy.ndimage import gaussian_filter1d

from pose_study.training.noise import camera

STRESS = ("perspective", "edges")
SEED = 672931


def perturb(profiles, kind, rng):
    """固定測試條件與強度，各對影像獨立抽樣。"""
    out = profiles.copy()
    n = (len(out), 1)
    sign = rng.choice([-1, 1], size=n)
    theta = sign * np.radians(rng.uniform(8, 22, size=n))
    ratio = rng.uniform(0.5, 0.95, size=n)
    for i in range(2):
        p = out[:, i]
        if kind == "perspective":
            t = theta + rng.normal(0, 0.032, size=n)
            q = ratio * np.sin(t) * np.cos(t)
            p = camera(p, q, np.cos(t), 0, 0, 1, rng.normal(0, 0.035, size=n))
        if kind == "edges":
            p = camera(
                p,
                0,
                1,
                rng.normal(0, 0.016, size=n),
                rng.normal(0, 0.012, size=n),
                np.exp(rng.normal(0, 0.018, size=n)),
                0,
            )
            texture = gaussian_filter1d(rng.normal(size=p[:, 0].shape), 6, axis=-1)
            edge = rng.normal(0, 0.0034, size=n) + 0.017 * texture
            p[:, 0] = np.maximum(p[:, 0] + edge, 0.008)
            p[:, 1] = np.maximum(p[:, 1] + edge * p[:, 4], p[:, 0])
            p[:, 2] = np.maximum(p[:, 2] + edge, p[:, 1])
        out[:, i] = p
    return out


def conditions(data, valid):
    """逐組產生，避免把不同條件混入同一次評分。"""
    p, f = data["profiles"][valid], data["facing"][valid]
    yield "clean", p, f
    for i, key in enumerate(STRESS):
        yield key, perturb(p, key, np.random.default_rng(SEED + i)), f
