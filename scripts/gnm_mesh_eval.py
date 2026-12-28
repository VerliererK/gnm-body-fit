"""與 GNM 分區無關的三維檢查。只需要直立網格和三角形索引。"""

import numpy as np
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components
from scipy.spatial import ConvexHull, QhullError

# Same fractional heights and directions on both meshes. These are diagnostic
# cross sections, not labels for the person's bust, waist or hip.
LEVELS = (0.50, 0.60, 0.70)
ANGLES = np.arange(12) * np.pi / 12
DIRECTIONS = np.stack([np.cos(ANGLES), np.sin(ANGLES)])
FIELDS = ("perimeter_cm", "front_width_cm", "depth_cm", "mean_caliper_error_mm")


def section(vertices, faces, level):
    """Take the largest connected ring so detached arms don't enter a trunk tape.

    Link intersections by the unordered vertex pair of each crossed edge.
    Using triangle connectivity avoids any distance heuristic at the armpits.
    """
    y = vertices[:, 1]
    below = y[faces] < level
    crossed = faces[below.any(axis=1) & ~below.all(axis=1)]
    if not len(crossed):
        raise ValueError("網格沒有涵蓋指定高度。")
    ends = crossed[:, [1, 2, 0]]
    hit = (y[crossed] < level) != (y[ends] < level)
    a, b = crossed[hit], ends[hit]
    code = np.minimum(a, b).astype(np.int64) * len(vertices) + np.maximum(a, b)
    _, first, labels = np.unique(code, return_index=True, return_inverse=True)
    n = len(first)
    if n < 3 or len(labels) % 2:
        raise ValueError("找不到完整截面。")
    graph = coo_array(
        (np.ones(len(labels) // 2, np.uint8), (labels[::2], labels[1::2])), shape=(n, n)
    )
    groups, assignment = connected_components(graph, directed=False)
    a, b = a[first], b[first]
    t = (level - y[a]) / (y[b] - y[a])
    points = (vertices[a] + t[:, None] * (vertices[b] - vertices[a]))[:, [0, 2]]
    best = None
    for group in range(groups):
        ring = points[assignment == group]
        if len(ring) < 3:
            continue
        try:
            hull = ConvexHull(ring)
        except QhullError:
            continue
        if best is None or hull.volume > best.volume:
            best = hull
    if best is None:
        raise ValueError("截面退化。")
    # In two dimensions scipy uses area for perimeter and volume for area.
    widths = np.ptp(best.points[best.vertices] @ DIRECTIONS, axis=0)
    return best.area, widths


def slices(vertices, faces):
    """Use each object's own unscaled stature. Do not translate or rescale a fit."""
    lo = vertices[:, 1].min()
    h = np.ptp(vertices[:, 1])
    return [section(vertices, faces, lo + h * ratio) for ratio in LEVELS]


def differences(reference, predicted):
    """Signed perimeter and width differences plus a 12-direction caliper MAE."""
    result = []
    for (a, s), (b, t) in zip(reference, predicted, strict=True):
        q = t - s
        result.append([100 * (b - a), 100 * q[0], 100 * q[6], 1000 * np.mean(np.abs(q))])
    return np.asarray(result)
