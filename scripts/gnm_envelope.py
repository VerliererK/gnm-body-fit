"""用同一軀幹的多個閉合截面，比對前後、左右與斜向的外廓，長度以 m 計。"""

import numpy as np
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components
from scipy.spatial import ConvexHull, QhullError

RATIOS = np.arange(40, 59) / 80
ANGLES = np.arange(24) * np.pi / 12
AXES = np.stack((np.cos(ANGLES), np.sin(ANGLES)))
MIN_AREA = 0.0005
METRICS = ("support", "profile", "front", "back", "centre", "width", "depth", "perimeter", "shape")


def outlines(vertices, faces, level):
    """Find separate closed cuts by triangle adjacency. An open cut cannot be repaired by a hull."""
    y = vertices[:, 1]
    below = y[faces] < level
    faces = faces[below.any(axis=1) & ~below.all(axis=1)]
    if not len(faces):
        return []
    ends = faces[:, [1, 2, 0]]
    hit = (y[faces] < level) != (y[ends] < level)
    a, b = faces[hit], ends[hit]
    key = np.minimum(a, b).astype(np.int64) * len(y) + np.maximum(a, b)
    _, index, ids, degree = np.unique(
        key, return_index=True, return_inverse=True, return_counts=True
    )
    n = len(index)
    graph = coo_array((np.ones(len(ids) // 2, np.uint8), (ids[::2], ids[1::2])), shape=(n, n))
    groups, labels = connected_components(graph, directed=False)
    a, b = a[index], b[index]
    u = (level - y[a]) / (y[b] - y[a])
    pts = (vertices[a] + u[:, None] * (vertices[b] - vertices[a]))[:, [0, 2]]
    rings = []
    for i in range(groups):
        part = labels == i
        if part.sum() < 3:
            continue
        try:
            hull = ConvexHull(pts[part])
        except QhullError:
            continue
        if hull.volume < MIN_AREA:
            continue
        if not np.all(degree[part] == 2):
            return []
        rings.append(hull)
    return sorted(rings, key=lambda h: h.volume, reverse=True)


def centre(hull):
    p = hull.points[hull.vertices]
    q = np.roll(p, -1, axis=0)
    w = p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]
    return w @ (p + q) / (3 * w.sum())


def toe_offset(v, axes):
    y = v[:, 1] - v[:, 1].min()
    levels = y / y.max()
    z = v[:, [0, 2]] @ axes[:, 1]

    def pos(lo, hi):
        val = z[(levels >= lo) & (levels < hi)]
        return float(np.mean(np.quantile(val, (0.025, 0.975)))) if val.size >= 10 else np.nan

    return pos(0.006, 0.032) - pos(0.07, 0.105)


def facing(v, f, *, align=False):
    axes = np.eye(2)
    if align:
        central = outlines(v, f, v[:, 1].min() + 0.60 * np.ptp(v[:, 1]))
        if len(central) != 3:
            return None
        side = centre(central[1]) - centre(central[2])
        norm = np.linalg.norm(side)
        if norm < 0.25:
            return None
        x, z = side / norm
        axes = np.array([[x, -z], [z, x]])
    offset = toe_offset(v, axes)
    if not np.isfinite(offset) or abs(offset) < 0.025:
        return None
    return axes if offset > 0 else -axes


def sections(v, f, height, *, reference=False, axes=None):
    """Support on a fixed direction grid. One horizontal frame for every level."""
    axes = np.eye(2) if axes is None else axes
    result = np.full((len(RATIOS), 1 + len(ANGLES)), np.nan)
    y = v[:, 1]
    yr = y[f]
    low, high = yr.min(1), yr.max(1)
    for i, ratio in enumerate(RATIOS):
        level = ratio * height + y.min()
        parts = outlines(v, f[(low < level) & (high >= level)], level)
        if not parts:
            continue
        if reference:
            if len(parts) != 3:
                continue
            x, a, b = [(centre(h) @ axes)[0] for h in parts]
            if not min(a, b) < x < max(a, b):
                continue
        hull = parts[0]
        dots = hull.points[hull.vertices] @ axes @ AXES
        result[i, 0] = hull.area
        result[i, 1:] = dots.max(0)
    return result


def score(target, estimated):
    """Project out just one translation for the whole trunk, with no rotation, deformation or scaling."""
    delta = 1000 * (estimated - target)
    girth = delta[:, 0]
    d = delta[:, 1:]
    shifts = (2 / len(ANGLES)) * d @ AXES.T
    common = d - shifts.mean(0) @ AXES
    centred = d - shifts @ AXES
    front, back = common[:, 6], common[:, 18]
    width = d[:, 0] + d[:, 12]
    depth = d[:, 6] + d[:, 18]
    distances = [
        common,
        np.column_stack((front, back)),
        front,
        back,
        (front - back) / 2,
        width,
        depth,
        girth,
        centred,
    ]
    return np.array([np.abs(x).mean() for x in distances])


def eligible(mask):
    return mask.sum() >= 10 and mask[:5].any() and mask[5:12].any() and mask[12:].any()
