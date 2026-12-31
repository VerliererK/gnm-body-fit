"""Joint robust fitting of GNM identity, scale and two silhouette projections."""

from dataclasses import dataclass

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_measure import BANDS, band_sections, measure, tapes
from gnm_model import body
from gnm_observations import Observations
from gnm_photos import LEVELS


@dataclass
class Fit:
    x: np.ndarray
    vertices: np.ndarray
    joints: np.ndarray
    measurements: dict
    tapes: dict
    flags: list[str]
    cameras: np.ndarray
    residual_mm: dict
    steps: int


def profile_edges(
    vertices, basis, edges, levels, axis, distance, *, bounds_only=False, centres=False
):
    """Perspective scanline intersections, with analytic derivatives.

    levels are in metres on the focal plane through the body. Only differentiate
    the active extrema of the piecewise linear silhouette. Recompute them every
    step, including changes in which triangle is visible.
    """
    depth = 2 - axis
    inv = 1.0 / (1.0 - vertices[:, depth] / distance)
    u = vertices[:, axis] * inv
    v = vertices[:, 1] * inv
    a, c = edges.T
    bins = np.searchsorted(levels, v)
    ia, ic = bins[a], bins[c]
    hits = np.flatnonzero(ia != ic)
    first = np.minimum(ia[hits], ic[hits])
    counts = abs(ia[hits] - ic[hits])
    # Enumerate the crossed rows once per edge, including long edges that
    # straddle multiple rows. Most edges do not intersect any sampled row.
    idx = np.repeat(hits, counts)
    rows = np.repeat(first + counts - np.cumsum(counts), counts) + np.arange(len(idx))
    i, j = a[idx], c[idx]
    t = (levels[rows] - v[i]) / (v[j] - v[i])
    values = u[i] + t * (u[j] - u[i])
    low = np.full(len(levels), np.inf)
    high = -low
    np.minimum.at(low, rows, values)
    np.maximum.at(high, rows, values)
    keep = np.isfinite(low)
    if not np.any(keep):
        raise ValueError("模型與照片沒有可比對的截面。")
    if bounds_only:
        return keep, low[keep], high[keep]
    arg_min = np.zeros(len(levels), int)
    arg_max = np.zeros(len(levels), int)
    mask = values == low[rows]
    arg_min[rows[mask]] = np.flatnonzero(mask)
    mask = values == high[rows]
    arg_max[rows[mask]] = np.flatnonzero(mask)
    best = np.r_[arg_min[keep], arg_max[keep]]
    i, j, t = i[best], j[best], t[best]
    slope = (u[j] - u[i]) / (v[j] - v[i])

    def derivative(ids):
        # du - slope * dv. The remaining term is slope * d(level).
        return inv[ids, None] * (
            basis[ids, axis]
            - slope[:, None] * basis[ids, 1]
            + ((u[ids] - slope * v[ids]) / distance)[:, None] * basis[ids, depth]
        )

    jac = (1 - t[:, None]) * derivative(i) + t[:, None] * derivative(j)
    half = len(best) // 2
    out = keep, high[keep] - low[keep], jac[half:] - jac[:half], slope[half:] - slope[:half]
    if centres:
        # Camera parameters are fixed during the optional fit to the side contour.
        return *out, (high[keep] + low[keep]) * 0.5, (jac[half:] + jac[:half]) * 0.5
    return out


def volume(b, vertices):
    """Signed skin volume and d(volume)/d(parameters), excluding eye and mouth parts."""
    faces = b.surface
    p, q, r = (vertices[idx] for idx in faces.T)
    area = np.cross(q - p, r - p) / 6
    vol = np.einsum("ij,ij", p, area)
    weights = np.array(
        [np.bincount(faces.ravel(), np.repeat(col, 3), minlength=len(vertices)) for col in area.T]
    ).T
    return vol, np.einsum("ij,ijp->p", weights, b.jac_v)


def _length(b, j, first, last):
    i, k = b.jid[first], b.jid[last]
    diff = j[i] - j[k]
    length = np.linalg.norm(diff)
    return length, (diff / length) @ (b.jac_j[i] - b.jac_j[k])


class Problem:
    """Dimensions in metres, weight in kg. The two photos need not be the same size."""

    def __init__(self, obs: Observations, height, weight=None, targets=None, distance=3.5):
        self.b = body()
        self.obs, self.height, self.weight = obs, height, weight
        self.targets = targets or {}
        self.distance = distance
        self.n = self.b.n
        # Projected stature grows when toes are nearer than the hips. Hair,
        # camera height, and a different stance can shift each view separately.
        self.apparent = 1.0 + np.array([0.105, 0.072]) / distance
        self.shift = -np.array([0.036, 0.021]) / distance
        self.profile = self._profiles()
        self.dim = self.n + 4

    def _profiles(self):
        o = self.obs
        # Sparse rows reduce correlation between residuals. No hand/torso
        # correspondences are used. Width of both legs / 2 cancels stance.
        trunk = np.arange(97, 151, 3)
        leg = np.arange(17, 80, 5)
        rows = []
        for i, name in enumerate(("front", "side")):
            if i == 0:
                target = o.trunk_width
                sigma = np.where(o.reliable[trunk], 0.008, 0.032)
                leg_width = o.front.total / 2
                leg_sigma = 0.011
            else:
                target = o.trunk_depth
                sigma = np.full(len(trunk), 0.010)
                if "side_pose" in o.flags or "side_gap" in o.flags:
                    sigma *= 2
                leg_width = o.side.width
                leg_sigma = 0.016
            for reg, idx, data, sd in (
                ("torso", trunk, target, sigma),
                ("left_leg", leg, leg_width, np.full(len(leg), leg_sigma)),
            ):
                rows.append((name, i, reg, LEVELS[idx] - 0.5, data[idx], sd))
        return rows

    def _project(self, identity, centred, view, region, ys):
        """Default camera sees the same canonical shape as the tape measurements."""
        b = self.b
        return profile_edges(
            centred, b.jac_v, b.edges[region], ys, view * 2, self.distance
        )

    def residual(self, x):
        b, n = self.b, self.n
        v = b.vertices(x[:n])
        j = b.skeleton(x[:n])
        h = self.height
        cam = x[n:].reshape(2, 2)
        errors, derivatives = [], []
        diagnostics = {}

        def add(value, gradient, tol, robust=False):
            r = np.atleast_1d(value / tol)
            g = np.atleast_2d(gradient) / np.asarray(tol).reshape(-1, 1)
            if g.shape[1] == n:
                g = np.pad(g, ((0, 0), (0, 4)))
            # Huber IRLS prevents a stray silhouette run dominating the fit.
            if robust:
                a = np.abs(r)
                w = np.sqrt(np.minimum(1.0, 1.7 / np.maximum(1e-8, a)))
                r, g = r * w, g * w[:, None]
            errors.append(r)
            derivatives.append(g)

        # Use a near-hard height constraint in the solve, and project it exactly
        # before export. All coordinates are in a common, ground-planted frame.
        high, low = np.argmax(v[:, 1]), np.argmin(v[:, 1])
        add(v[high, 1] - v[low, 1] - h, b.jac_v[high, 1] - b.jac_v[low, 1], 0.0005)
        centred = v.copy()
        centred[:, 1] -= 0.5 * h
        for name, i, region, rows, target, sigma in self.profile:
            scale = h * (self.apparent[i] + cam[i, 0])
            ys = scale * rows + h * (self.shift[i] + cam[i, 1])
            keep, widths, dg, slope = self._project(x[:n], centred, i, region, ys)
            diff = widths - scale * target[keep]
            jac = np.zeros((len(diff), self.dim))
            jac[:, :n] = dg
            jac[:, n + 2 * i] = h * (slope * rows[keep] - target[keep])
            jac[:, n + 2 * i + 1] = slope * h
            add(diff, jac, sigma[keep], robust=True)
            if region == "torso":
                confident = sigma[keep] < 0.025
                diagnostics[name] = (
                    float(np.median(abs(diff[confident])) * 1e3) if np.any(confident) else None
                )
        # Pose-independent vertical cues and limb lengths help preserve proportions.
        arm = b.jid["left_arm"]
        add(j[arm, 1] - h * self.obs.shoulder, b.jac_j[arm, 1], 0.032, True)
        crotch = b.crotch[v[b.crotch, 1].argmin()]
        if self.obs.crotch is not None:
            add(v[crotch, 1] - h * self.obs.crotch, b.jac_v[crotch, 1], 0.045, True)
        if self.targets:
            self._measurements(v, j, crotch, add)
        else:
            if self.obs.arm_width is not None:
                a = tapes(b, v, j, ["bicep"])["bicep"]
                add(a.value - self.obs.arm_width * h * np.pi, a.gradient, 0.036, True)
            if self.weight is not None:
                vol, dvol = volume(b, v)
                add(1000 * vol - self.weight, 1000 * dvol, max(1.4, 0.025 * self.weight), True)
        prior = np.ones(self.dim)
        prior[0] = 3.0
        prior[n:] = [0.018, 0.013] * 2
        add(x, np.eye(self.dim), prior)
        return np.concatenate(errors), np.vstack(derivatives), diagnostics

    def _measurements(self, v, j, crotch, add):
        b, target = self.b, self.targets
        # Tight tolerances on the three most important dimensions, and softer
        # constraints on auxiliary dimensions with varying tape conventions.
        # Include one-sided violations elsewhere in the search band to
        # prevent bouncing between adjacent extrema. The lower waist uses
        # one fixed section, leaving the upper waist free to follow the photos.
        for key in ("chest", "waist", "hip"):
            if key not in target:
                continue
            sections = band_sections(b, v, j, key)
            sign = 1 if BANDS[key][-1] is max else -1
            for index, (perimeter, section) in enumerate(sections):
                error = perimeter - target[key]
                if index and sign * error <= 0:
                    break
                add(error, section.tape(b).gradient, 0.0016 if not index else 0.0035)
        tol = {
            "thigh": 0.004,
            "calf": 0.003,
            "bicep": 0.004,
            "forearm": 0.0035,
            "ankle": 0.003,
            "wrist": 0.0025,
        }
        measured = tapes(b, v, j, (k for k in tol if k in target))
        for key, tape in measured.items():
            add(tape.value - target[key], tape.gradient, tol[key])
        if "leg-length" in target:
            add(v[crotch, 1] - target["leg-length"], b.jac_v[crotch, 1], 0.011, True)
        if "shoulder-breadth" in target:
            length, gradient = _length(b, j, "left_arm", "right_arm")
            add(length - target["shoulder-breadth"], gradient, 0.011, True)
        if "arm-length" in target:
            u, du = _length(b, j, "left_arm", "left_elbow")
            a, da = _length(b, j, "left_elbow", "left_hand")
            add(u + a - target["arm-length"], du + da, 0.008, True)

    def solve(self, iterations=9):
        b, n = self.b, self.n
        x = np.zeros(self.dim)
        x[:n] = b.for_height(self.height)
        best = np.inf
        saved = x.copy()
        damping = 0.8
        bounds = np.full(self.dim, 3.5)
        bounds[b.n_skel] = 4.5
        bounds[n:] = 0.07
        for step in range(iterations):  # noqa: B007 - count attempted steps on exit
            r, jac, diag = self.residual(x)
            cost = float(r @ r)
            if cost < best:
                improvement = best - cost
                best, saved, diagnostics = cost, x.copy(), diag
                damping = max(0.15, damping * 0.5)
                if improvement < 1e-4 * max(1, best):
                    break
            else:
                # Backtrack towards the best observed shape.
                x = 0.5 * (x + saved)
                damping *= 3
                continue
            A = jac.T @ jac
            A.flat[:: self.dim + 1] += damping
            rhs = -(jac.T @ r)
            update = np.linalg.solve(A, rhs)
            # Re-solve for remaining directions when a mode reaches its
            # limit. Just clipping the update stalls large or unusual shapes.
            free = np.ones(self.dim, bool)
            for _ in range(6):
                hit = free & (abs(x + update) > bounds)
                if not hit.any():
                    break
                update[hit] = np.sign(x[hit] + update[hit]) * bounds[hit] - x[hit]
                free[hit] = False
                update[free] = np.linalg.solve(
                    A[np.ix_(free, free)], rhs[free] - A[np.ix_(free, ~free)] @ update[~free]
                )
            x += update / max(1.0, np.linalg.norm(update[:n]) / 5.0)
            x = np.clip(x, -bounds, bounds)
            if np.linalg.norm(update) < 0.003:
                break
        p = b.for_height(self.height, saved[:n])
        v, j = b.vertices(p), b.skeleton(p)
        floor = float(v[:, 1].min())
        v[:, 1] -= floor
        j[:, 1] -= floor
        measurements, paths = measure(b, v, j)
        flags = self.obs.flags.copy()
        if any(r is not None and r > 20 for r in diagnostics.values()):
            flags.append("residual")
        if abs(p).max() > 3.49:
            flags.append("limit")
        return Fit(
            p, v, j, measurements, paths, flags, saved[n:].reshape(2, 2), diagnostics, step + 1
        )


def fit(obs, height, weight=None, targets=None, *, distance=3.5, iterations=9):
    """Fit a canonical A-pose. Lengths incl. targets in metres. No test labels."""
    if not 1.2 <= height <= 2.3:
        raise ValueError("請輸入 120–230 cm 範圍內的身高。")
    if weight is not None and not 20 <= weight <= 300:
        raise ValueError("請以 kg 輸入體重，或留白。")
    if distance < 1.5 or not np.isfinite(distance):
        raise ValueError("相機距離須至少 1.5 m。")
    if iterations < 1:
        raise ValueError("擬合迭代數需大於零。")
    obs.validate_pair()
    with threadpool_limits(limits=1, user_api="blas"):
        return Problem(obs, height, weight, targets, distance).solve(iterations)
