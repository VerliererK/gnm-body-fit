"""訓練用剪影變換。保留原始量測，改變取景、相機與分割邊緣。"""

import numpy as np
from scipy.ndimage import gaussian_filter1d

from gnm_photos import LEVELS
from pose_study.contours import sample


def camera(p, q, cosine, top, foot, scale, roll):
    """重取樣後的輪廓。仰俯用正中矢狀平面，roll 近似為中心線偏斜。"""
    new = LEVELS * (1 + top + foot) - foot
    # Forward vertical coordinates u = t(1-q/2)/(1-q(t-1/2)).
    t = new * (1 + 0.5 * q) / (1 - 0.5 * q + new * q)
    mag = (1 - q**2 / 4) / ((1 - q * (t - 0.5)) * cosine)
    mag *= scale / (1 + top + foot)
    grid = t * 200 - 0.5
    out = np.empty_like(p)
    for k in range(4):
        out[:, k] = sample(p[:, k], grid) * mag
    out[:, 3] += (t - 0.62) * roll
    out[:, 3] -= np.median(out[:, 3, 105:150], axis=-1, keepdims=True)
    out[:, 4] = np.take_along_axis(p[:, 4], np.rint(grid).astype(int).clip(0, 199), axis=1)
    return out


def random_profile(profiles, facing, seed, amount=1.0, yaw=0.0):
    """Simulate camera and contour changes. These parameters aren't human labels."""
    rng = np.random.default_rng(seed)
    n = len(profiles), 1

    def normal():
        return rng.normal(size=n)

    angle = np.clip(0.195 * normal(), -0.44, 0.44) * amount
    distance = rng.uniform(0.48, 1.0, size=n)
    zoom = 0.010 * normal()
    noise = 0.0017 * normal()
    theta = rng.uniform(0.05, 0.33, n) * (rng.random(n) < yaw)
    out = np.empty_like(profiles)
    direction = facing.copy()
    qs = []
    for view in range(2):
        src = profiles[:, view].copy()
        if view == 1 and yaw:
            # Side-view broadening proxy. Forearms and shins often project
            # in front of the middle run, the head much less so.
            fspan = profiles[:, 0, 2]
            visible = np.interp(
                LEVELS, [0, 0.2, 0.47, 0.59, 0.73, 0.82, 1], [0.4, 0.8, 0.65, 0.45, 0.9, 0.5, 0.05]
            )
            extra = np.hypot(src[:, 0] * np.cos(theta), fspan * np.sin(theta)) - src[:, 0]
            src[:, :3] += (visible * extra.clip(0, 0.07))[:, None]
        a = np.clip(angle + 0.053 * normal() * amount, -0.5, 0.5)
        q = distance * np.cos(a) * np.sin(a)
        corrected = camera(
            src,
            q,
            np.cos(a),
            0.009 * amount * normal(),
            0.010 * amount * normal(),
            np.exp(amount * (zoom + 0.011 * normal())),
            0.02 * normal() * amount,
        )
        corrected[:, 3] += (
            0.004 * amount * gaussian_filter1d(rng.normal(size=corrected[:, 3].shape), 4, axis=1)
        )
        delta = amount * (
            noise
            + 0.0016 * normal()
            + 0.010
            * gaussian_filter1d(rng.normal(size=corrected[:, 0].shape), rng.uniform(3, 12), axis=1)
        )
        corrected[:, 0] = np.maximum(0.006, corrected[:, 0] + delta)
        corrected[:, 1] = np.maximum(corrected[:, 0], corrected[:, 1] + delta * corrected[:, 4])
        corrected[:, 2] = np.maximum(corrected[:, 1], corrected[:, 2] + delta)
        out[:, view] = corrected
        qs.append(q)
    return out, direction, np.column_stack(qs)
