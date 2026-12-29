"""直接從 GNM 三角網格量測。圍度是水平或垂直於肢段的拉緊皮尺長度。"""

from dataclasses import dataclass

import numpy as np
from scipy.spatial import ConvexHull

from gnm_model import Body


@dataclass
class Section:
    points: np.ndarray
    edges: np.ndarray
    t: np.ndarray
    delta: np.ndarray
    normal: np.ndarray
    offset: np.ndarray
    d_normal: np.ndarray | None = None

    def gradient(self, b, indices, weights):
        """Chain rule through edge/plane intersection, for a weighted sum of points."""
        a, c = self.edges[indices].T
        t = self.t[indices, None]
        v = self.delta[indices]
        # t = (offset - n·a) / (n·(c-a)). Plane motion contributes separately.
        ratio = np.sum(weights * v, axis=1) / (v @ self.normal)
        weights = weights - ratio[:, None] * self.normal
        g = np.einsum("ij,ijp->p", weights * (1 - t), b.jac_v[a])
        g += np.einsum("ij,ijp->p", weights * t, b.jac_v[c])
        g += ratio.sum() * self.offset
        if self.d_normal is not None:
            g -= (ratio @ self.points[indices]) @ self.d_normal
        return g

    def hull_indices(self):
        """A taut tape bridges the small concavities of a skin-tight garment."""
        drop = np.argmax(abs(self.normal))
        flat = np.delete(self.points, drop, axis=1)
        if len(flat) < 3:
            raise ValueError("切面沒有封閉的輪廓，請核對身高與照片。")
        return ConvexHull(flat).vertices

    def tape(self, b):
        ids = self.hull_indices()
        path = self.points[ids]
        segments = path - np.roll(path, 1, axis=0)
        lengths = np.linalg.norm(segments, axis=1)
        unit = segments / np.maximum(1e-12, lengths[:, None])
        gradient = self.gradient(b, ids, unit - np.roll(unit, -1, axis=0))
        return Tape(float(lengths.sum()), gradient, path)


@dataclass
class Tape:
    value: float
    gradient: np.ndarray
    path: np.ndarray


UP = np.array([0.0, 1.0, 0.0])


def cut(vertices, edges, distance, d_offset, normal=UP, d_normal=None):
    """Intersect a mesh region with a plane. distance is signed per vertex."""
    i, j = edges.T
    hits = (distance[i] < 0) != (distance[j] < 0)
    crossing = edges[hits]
    i, j = crossing.T
    delta = vertices[j] - vertices[i]
    t = distance[i] / (distance[i] - distance[j])
    points = vertices[i] + t[:, None] * delta
    return Section(points, crossing, t, delta, normal, d_offset, d_normal)


def horizontal(vertices, edges, level, d_level):
    return cut(vertices, edges, vertices[:, 1] - level, d_level)


def between(b, joints, start, end, fraction):
    i, j = b.jid[start], b.jid[end]
    pos = (1 - fraction) * joints[i] + fraction * joints[j]
    derivative = (1 - fraction) * b.jac_j[i] + fraction * b.jac_j[j]
    return pos, derivative


def limb_cut(b, vertices, joints, name, side="left"):
    # A horizontal slice through the oblique arm substantially overstates biceps.
    first, last, fraction, region = {
        "thigh": ("leg", "knee", 0.44, "leg"),
        "calf": ("knee", "foot", 0.31, "leg"),
        "ankle": ("knee", "foot", 0.80, "leg"),
        "bicep": ("arm", "elbow", 0.51, "arm"),
        "forearm": ("elbow", "hand", 0.29, "arm"),
        "wrist": ("elbow", "hand", 0.94, "arm"),
    }[name]
    start, end = side + "_" + first, side + "_" + last
    return axis_cut(b, vertices, joints, b.edges[f"{side}_{region}"], start, end, fraction)


def axis_cut(b, vertices, joints, edges, start, end, fraction):
    i, j = b.jid[start], b.jid[end]
    centre, d_centre = between(b, joints, start, end, fraction)
    normal = joints[j] - joints[i]
    d_normal = b.jac_j[j] - b.jac_j[i]
    offset = normal @ centre
    d_offset = normal @ d_centre + centre @ d_normal
    return cut(
        vertices,
        edges,
        vertices @ normal - offset,
        d_offset,
        normal,
        d_normal,
    )


# Position the search bands anatomically, so a long torso or legs moves the
# tape. Restrict the bust interval to below the armpit in the bind pose.
BANDS = {
    "chest": ("spine_3", "neck", -0.10, 0.33, max),
    # The waist targets in BodyM are better matched by a lower abdominal
    # section than by the minimum girth. The location was selected in a
    # subject-held-out subset of *train* with the waist constraint disabled.
    "waist": ("spine_1", "spine_3", 0.125, 0.125, min),
    "hip": ("hips", "spine_1", -0.55, 0.6, max),
    "natural_waist": ("spine_1", "spine_3", 0.125, 0.76, min),
    "neck": ("neck", "head", 0.46, 0.72, min),
}


def band_sections(b, vertices, joints, key):
    first, last, lo, hi, select = BANDS[key]
    neck = key == "neck"
    edges = b.edges["neck" if neck else "torso"]
    start, end = joints[b.jid[first]], joints[b.jid[last]]
    # Filter along the same normal used for cutting, including tilted necks.
    normal = end - start if neck else UP
    levels = vertices @ normal if neck else vertices[:, 1]
    a, c = edges.T
    ay, cy = levels[a], levels[c]
    bottom, top = start @ normal, end @ normal
    # Filter the search once per band rather than traversing the whole mesh
    # for every section. Take the perimeter of the extremal cross section.
    low, high = bottom + (top - bottom) * np.array([lo, hi])
    relevant = edges[(np.maximum(ay, cy) >= low) & (np.minimum(ay, cy) <= high)]
    candidates = []
    for f in [lo] if lo == hi else np.linspace(lo, hi, 13):
        if neck:
            sec = axis_cut(b, vertices, joints, relevant, first, last, f)
        else:
            p, d = between(b, joints, first, last, f)
            sec = horizontal(vertices, relevant, p[1], d[1])
        if len(sec.points) < 4:
            continue
        if neck:
            path = sec.points[sec.hull_indices()]
            perimeter = np.linalg.norm(path - np.roll(path, 1, axis=0), axis=1).sum()
        else:
            perimeter = ConvexHull(sec.points[:, [0, 2]]).area
        candidates.append((perimeter, sec))
    if not candidates:
        raise ValueError("找不到有效的軀幹截面，請檢查照片或輸入值。")
    return sorted(candidates, key=lambda pair: pair[0], reverse=select is max)


def tapes(b: Body, vertices, joints, keys):
    result = {}
    for name in keys:
        if name in BANDS:
            result[name] = band_sections(b, vertices, joints, name)[0][1].tape(b)
        else:
            result[name] = limb_cut(b, vertices, joints, name).tape(b)
    return result


GIRTHS = (*BANDS, "thigh", "calf", "bicep", "forearm", "ankle", "wrist")


def torso_bounds(b, joints, crotch_height, hip_level):
    """Safe ground-relative range in metres shared by the ruler and scoring."""
    first, last, _, high, _ = BANDS["chest"]
    top = between(b, joints, first, last, high)[0][1]
    return max(crotch_height + 0.005, hip_level - 0.04), top


def torso_at(b, vertices, height):
    """Horizontal tape at an exact height in metres inside torso_bounds."""
    sec = horizontal(vertices, b.edges["torso"], height, 0)
    xz = sec.points[:, (0, 2)]
    if len(xz) < 3:
        raise ValueError("軀幹截面不完整，請核對身高與照片。")
    return ConvexHull(xz)


def torso_profile(b, vertices, joints, measurements, paths):
    """Taut horizontal tapes every 5 mm, above the crotch and below the axilla.

    This is a read-only scan of the finished, ground-aligned mesh. Changing
    the selected level in a viewer must never influence the fitted shape.
    """
    bottom, top = torso_bounds(b, joints, measurements["crotch_height"], paths["hip"].path[0, 1])
    rows = []
    for step in range(int(np.ceil(200 * bottom)), int(np.floor(200 * top)) + 1):
        hull = torso_at(b, vertices, step / 200)
        xz = hull.points
        width, depth = np.ptp(xz, axis=0)
        rows.append(
            {
                "height_cm": step / 2,
                "girth_cm": round(hull.area * 100, 4),
                "width_cm": round(float(width) * 100, 4),
                "depth_cm": round(float(depth) * 100, 4),
                "path_xz_m": np.round(xz[hull.vertices], 6).tolist(),
            }
        )
    return rows


LIMB_SEGMENTS = {
    "upper_arm_length": ("left_arm", "left_elbow"),
    "forearm_length": ("left_elbow", "left_hand"),
    "thigh_length": ("left_leg", "left_knee"),
    "shin_length": ("left_knee", "left_foot"),
}
SHOULDERS = ("left_arm", "right_arm")


def length_sites(b):
    """Public topology only. The viewer gets positions from the finished fit."""
    chains = {
        **LIMB_SEGMENTS,
        "arm_length": (*LIMB_SEGMENTS["upper_arm_length"], LIMB_SEGMENTS["forearm_length"][1]),
        "shoulder_width": SHOULDERS,
    }
    return {
        "joints": {key: [b.jid[k] for k in names] for key, names in chains.items()},
        "crotch": b.crotch.tolist(),
    }


def length_guides(b, fit):
    """Open chains in metres. For height and crotch height only Y is measured."""
    v = fit.vertices
    floor = v[:, 1].argmin()
    crotch = b.crotch[v[b.crotch, 1].argmin()]
    paths = {k: fit.joints[ids] for k, ids in length_sites(b)["joints"].items()}
    paths["height"] = v[[floor, v[:, 1].argmax()]]
    paths["crotch_height"] = v[[floor, crotch]]
    return {
        k: {"points": points.tolist(), "cm": fit.measurements[k] * 100}
        for k, points in paths.items()
    }


def measure(b, vertices, joints):
    """Measure a concrete mesh in metres; retain the exact tape paths for display."""
    paths = tapes(b, vertices, joints, GIRTHS)
    metrics = {key: tape.value for key, tape in paths.items()}
    metrics["height"] = float(np.ptp(vertices[:, 1]))
    for label, (first, last) in LIMB_SEGMENTS.items():
        metrics[label] = float(np.linalg.norm(joints[b.jid[first]] - joints[b.jid[last]]))
    metrics["arm_length"] = metrics["upper_arm_length"] + metrics["forearm_length"]
    left, right = (joints[b.jid[k]] for k in SHOULDERS)
    metrics["shoulder_width"] = float(np.linalg.norm(left - right))
    metrics["crotch_height"] = float(vertices[b.crotch, 1].min() - vertices[:, 1].min())
    return metrics, paths
