"""訓練用擾動及已知尺寸的 GNM 形狀。所有剪影只在記憶體內用數值運算產生。"""

from dataclasses import replace

import numpy as np
from scipy import ndimage

from gnm_features import TARGETS, descriptors
from gnm_measure import measure
from gnm_model import body
from gnm_observations import observe
from gnm_photos import LEVELS, from_mask
from gnm_simulation import pose, project, raster
from gnm_solver import volume

# A separate seed range from the validation experiment in gnm_simulation.
TRAIN_SEED = 45240
SYNTHETIC_COUNT = 2048


def _perturb(profile, rng, tilt, scale, strength):
    """An image-plane projective warp, plus small mask and stature errors."""
    # Transform vertical coordinates by a homography fixing the two ends.
    # The local horizontal magnification is sqrt(dy'/dy) for a tilted plane.
    a, b = rng.standard_normal(2) * strength * np.array([0.010, 0.008])
    q = np.exp(tilt + rng.normal() * 0.024 * strength)
    y = LEVELS * (1 + a + b) - a
    grid = y / (q + (1 - q) * y)
    mag = np.sqrt(q) / (1 + (q - 1) * grid) / (1 + a + b)
    mag *= np.exp(scale + rng.normal() * 0.011 * strength)
    offset = strength * (
        rng.normal() * 0.0018 + 0.0028 * np.interp(grid, np.linspace(0, 1, 8), rng.normal(size=8))
    )

    def warp(values):
        return np.interp(grid, LEVELS, values) * mag

    count = profile.count[np.clip(np.floor(grid * 200).astype(int), 0, 199)]
    span = np.maximum(0.02, warp(profile.span) + offset)
    width = np.maximum(0.02, warp(profile.width) + offset)
    total = np.maximum(0.02, warp(profile.total) + offset * count)
    centre = warp(profile.centre) + strength * rng.normal() * 0.018 * (grid - 0.635)
    return replace(
        profile,
        width=width,
        span=span,
        total=total,
        arms=np.maximum(total - width, 0),
        centre=centre,
        count=count,
    )


def perturb_pair(pair, seed, strength=1.0):
    rng = np.random.default_rng(seed)
    tilt, scale = rng.standard_normal(2) * strength * np.array([0.085, 0.009])
    return [_perturb(profile, rng, tilt, scale, strength) for profile in pair]


def training_pair(pair, idx, variant):
    """Three different training warps for the same two observed profiles."""
    if variant == "standard":
        return perturb_pair(pair, idx + 10000)
    if variant == "tilt":
        rng = np.random.default_rng(idx + 50000)
        tilt, scale = rng.uniform(-0.29, 0.29), rng.normal() * 0.011
        return [_perturb(p, rng, tilt, scale, 1.0) for p in pair]
    if variant != "oblique":
        raise ValueError("未知的訓練擾動類型。")
    rng = np.random.default_rng(idx + 40000)
    tilt, scale = rng.normal() * 0.14, rng.normal() * 0.011
    f, s = [_perturb(profile, rng, tilt, scale, 1.15) for profile in pair]
    # A proxy for side-view broadening at small yaw angles. Keep the
    # original scan labels and retain gaps between the visible components.
    if rng.random() < 0.27:
        yaw = rng.uniform(0.1, 0.3)
        extent = np.hypot(s.width * np.cos(yaw), f.span * np.sin(yaw))
        arm = np.interp(LEVELS, [0, 0.25, 0.6, 0.75, 0.86, 1], [0.2, 0.36, 0.4, 0.85, 0.1, 0.1])
        extra = np.maximum(0, extent - s.width) * arm
        s = replace(s, span=s.span + extra, total=s.total + extra, width=s.width + extra)
    # The facing estimate can be unreliable if the silhouette misses the toes.
    if rng.random() < 0.22:
        s = replace(s, facing=-s.facing)
    return f, s


def simulated_training_row(seed):
    """Randomize body, camera, pose, image size and segmentation at training time."""
    rng = np.random.default_rng(seed)
    b = body()
    for _ in range(30):
        x = np.clip(rng.normal(size=b.n) * rng.uniform(0.55, 0.95), -2.55, 2.55)
        x[0] = np.clip(rng.normal(scale=1.05), -2.3, 2.3)
        x[b.n_skel] = np.clip(rng.normal(scale=1.2), -2.3, 3.1)
        v = b.vertices(x)
        h = np.ptp(v[:, 1])
        mass = volume(b, v)[0] * 1000
        if 1.42 < h < 2.0 and 16.5 <= mass / h**2 <= 46.0:
            break
    else:
        raise ValueError("未產生有效的 GNM 體型。")
    weight = mass * rng.uniform(0.974, 1.029)
    joints = b.skeleton(x)
    measurements, _ = measure(b, v, joints)
    measurements["arm-length"] = measurements["arm_length"]
    measurements["leg-length"] = measurements["crotch_height"]
    measurements["shoulder-breadth"] = measurements["shoulder_width"]
    y = 100 * np.array([measurements[k] for k in TARGETS])
    distance = rng.uniform(1.8, 4.5)
    relative = rng.uniform(0.32, 0.66) if rng.random() < 0.8 else rng.uniform(0.1, 0.8)
    arm = rng.uniform(18, 42) if rng.random() < 0.78 else rng.uniform(4, 17)
    profiles = []
    for i in range(2):
        vertices = pose(
            b, x, [arm, rng.uniform(3, 13)][i], [rng.uniform(3, 9), rng.uniform(0, 4)][i]
        )
        uv = project(
            vertices,
            distance * rng.uniform(0.96, 1.04),
            90 * i + rng.normal() * 4,
            relative + rng.normal() * 0.02,
        )
        mask = raster(uv, b.surface, int(rng.integers(450, 931)))
        k = rng.choice((0, 0, 0, 1, -1, 1, -1, 2))
        if k > 0:
            mask = ndimage.binary_dilation(mask, iterations=int(k))
        if k < 0:
            mask = ndimage.binary_erosion(mask, iterations=int(-k))
        if rng.random() < 0.5:
            mask = mask[:, ::-1]
        profiles.append(from_mask(mask).profile)
    full, compact = descriptors(observe(*profiles))
    return full, compact, h * 100, weight, y
