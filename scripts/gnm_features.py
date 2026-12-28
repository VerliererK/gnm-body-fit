"""Pose-tolerant silhouette features. No subject IDs, demographics or scan labels."""

import numpy as np
from scipy import ndimage

from gnm_observations import Observations
from gnm_photos import LEVELS

GIRTH_TARGETS = ("chest", "waist", "hip", "thigh", "calf", "bicep", "forearm", "ankle", "wrist")
TARGETS = (*GIRTH_TARGETS, "arm-length", "leg-length", "shoulder-breadth")
# The width fields in features.core and descriptors.compact that fix the
# transverse scale when the optional body mass is missing.
FULL_WIDTHS = slice(2, 6)
COMPACT_WIDTHS = slice(-11, -9)


def _bands(values, *ranges):
    out = []
    for low, high in ranges:
        sub = values[low:high]
        out.extend([sub.min(), sub.mean(), sub.max()])
    return np.asarray(out)


def features(obs: Observations):
    """Samples indexed bottom to top. All spatial features are scale invariant."""
    f, s = obs.front, obs.side
    fw, depth = obs.trunk_width, obs.trunk_depth
    span, total, sw, mid = ndimage.gaussian_filter1d(
        np.array([f.span, f.total, s.total, s.centre * s.facing]), 1.45, axis=1
    )
    # Quantities independent of whether the arm/waist gap closed in the mask.
    top = np.clip(f.total - f.width, 0, 0.18)
    arm = np.median(top[114:134][top[114:134] > 0.06]) if (top[114:134] > 0.06).any() else 0.109
    chest = np.clip(total[130:156] - arm, 0.09, 0.34)
    neck = span[160:178]
    hip = fw[93:112]
    waist = fw[111:134]
    belly = depth[110:134]
    at_waist = 110 + np.argmin(fw[110:134] + depth[110:134])
    outline = (fw + depth) * (np.pi / 2)
    core = np.r_[
        np.mean(f.total),
        np.mean(s.total),
        total[95:155].mean(),
        sw[95:155].mean(),
        f.total[22:78].mean(),
        s.total[22:78].mean(),
        np.mean(s.width[86:115]),
        hip.mean(),
        hip.max(),
        waist.mean(),
        waist.min(),
        belly.min(),
        chest.mean(),
        np.mean(span[148:158]),
        np.max(depth[130:155]),
        np.mean(depth[130:155]),
        outline[at_waist],
        outline[94:113].max(),
        neck.min(),
        total[35:53].max(),
        total[19:29].min(),
        arm,
        obs.arm_width or 0.053,
        obs.crotch or 0.43,
        obs.shoulder,
        np.mean(f.span[80:99]),
        np.mean(f.span[115:126]),
        np.mean(f.span[32:58]),
        np.mean(s.span[1:9]),
        at_waist / 200,
    ]
    contours = np.r_[
        span[10:85:4],
        span[84:166:3],
        total[6:88:3],
        total[88:170:2],
        fw[94:148:2],
        sw[8:168:3],
        depth[83:163:2],
        (mid + depth / 2)[89:166:3],
        (mid - depth / 2)[89:166:3],
    ]
    samples = np.r_[
        _bands(span, (14, 50), (52, 85), (151, 163), (160, 176), (175, 193)),
        _bands(total, (10, 26), (28, 56), (60, 78), (96, 120), (120, 138), (139, 156)),
        _bands(fw, (95, 112), (112, 130), (128, 142)),
        _bands(depth, (13, 29), (30, 58), (60, 80), (94, 114), (114, 133), (132, 153), (160, 177)),
        _bands(mid + depth / 2, (114, 136), (136, 158)),
        _bands(mid - depth / 2, (95, 113), (114, 133), (138, 160)),
    ]
    detail = np.r_[
        f.width[10:86:4],
        f.width[90:154:3],
        f.arms[92:145:3],
        s.width[13:89:4],
        s.width[169:195:4],
        f.total[168:195:4],
        s.span[88:168:4],
        mid[25:165:5],
        LEVELS[np.argmin(neck) + 160],
        np.max(span[82:120]),
        LEVELS[82 + span[82:120].argmax()],
        np.mean(obs.reliable[123:149]),
        np.mean(f.count[50:92] > 1),
        np.mean(s.span[72:165] - sw[72:165]),
        np.mean(span[124:150] - total[124:150]),
    ]
    return core, samples, contours, detail


def descriptors(o):
    """Use absolute and anatomically aligned profiles so torso lengths may differ."""
    f, s = o.front, o.side
    fw, depth = o.trunk_width, o.trunk_depth
    total, side, span, mid = ndimage.gaussian_filter1d(
        np.array([f.total, s.total, f.span, s.centre * s.facing]), 1.9, axis=1
    )
    front_edge = mid + depth / 2
    back_edge = mid - depth / 2
    gradients = np.r_[
        mid[85:159:3],
        np.gradient(front_edge)[87:165:3],
        np.gradient(back_edge)[87:165:3],
        np.gradient(fw)[95:146:3],
        np.gradient(total)[82:165:3],
        np.gradient(depth)[84:164:3],
        np.gradient(span)[82:166:3],
    ]
    # Estimate local landmarks without requiring a pose model or manual clicks.
    hip = 90 + depth[90:112].argmax()
    waist = 113 + (depth[113:133] + fw[113:133]).argmin()
    chest = 135 + depth[135:152].argmax()
    by_shape = np.interp(
        np.arange(90, 161, 2), [90, 102, 123, 143, 160], [90, hip, waist, chest, 160]
    )
    by_shoulder = np.arange(95, 161, 2) + (np.clip(o.shoulder, 0.777, 0.833) - 0.8) * 140
    aligned = np.concatenate(
        [
            np.interp(grid, np.arange(200), signal)
            for grid in (by_shoulder, by_shape)
            for signal in (depth, total, fw, front_edge, back_edge, span)
        ]
    )
    # Relative widths and curvature distinguish e.g. upper- from lower-body volume.
    scale = 0.5 * (total[100:148].mean() + depth[100:149].mean())
    width = fw[100:142].mean()
    thick = depth[100:150].mean()
    n, r, leg = slice(80, 165, 4), slice(100, 160, 3), slice(13, 70, 4)
    ratios = np.r_[
        depth[n] / thick,
        fw[r] / width,
        depth[r] / np.maximum(fw[r], 0.04),
        total[r] / scale,
        (total + side)[n] / scale,
        (side - total)[n] / scale,
        (span - total)[105:150:4] / scale,
        (side / total.clip(0.05))[14:87:4],
        total[15:75:4] / scale,
        depth[20:74:4] / scale,
        total[leg] / max(0.01, total[13:70].mean()),
        depth[leg] / max(0.01, depth[13:70].mean()),
        hip,
        waist,
        chest,
        front_edge[128:149].max() - front_edge[114:134].min(),
        np.ptp(depth[113:147]),
        np.ptp(fw[95:135]),
        np.ptp(side[93:137]),
        front_edge[113:132].mean() - front_edge[133:155].mean(),
        back_edge[96:111].mean() - back_edge[113:127].mean(),
        total[92:120].mean() - total[135:150].mean(),
        depth[95:115].mean() - depth[130:151].mean(),
        fw[95:115].mean() - fw[120:142].mean(),
        depth[chest] / thick,
        depth[hip] / thick,
        fw[waist] / width,
        fw[hip] / width,
    ]
    # An additional compact branch ignores the upper-body span and armpit
    # features that fail if the person pressed their arms to their sides.
    compact = np.r_[
        total[10:160:3],
        side[9:167:3],
        depth[84:159:2],
        front_edge[91:159:3],
        back_edge[91:159:3],
        span[15:75:5],
        np.gradient(depth)[86:156:3],
        f.total.mean(),
        s.total.mean(),
        total[96:145].mean(),
        depth[96:145].mean(),
        _bands(depth, (94, 115), (115, 135), (135, 153)),
    ]
    return np.concatenate([*features(o), gradients, ratios, aligned]), compact
