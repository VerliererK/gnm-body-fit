"""選用側面細修。只移動 GNM identity，保留原模型已量得的 19 項尺寸。"""

from dataclasses import replace

import numpy as np
from scipy.spatial import QhullError
from threadpoolctl import threadpool_limits

from gnm_capture_check import check_alignment
from gnm_measure import BANDS, GIRTHS, horizontal, measure, torso_at, torso_bounds
from gnm_model import body
from gnm_observations import smooth
from gnm_photos import LEVELS
from gnm_solver import Problem, _length, profile_edges

VERSION = "side contour v2"
MAX_SITE_SHIFT = 0.010
MAX_FIXED_GIRTH = 0.005
LEVELS_CHECKED = 17
TOLERANCE = 0.000002
ROWS = np.arange(103, 149, 3)
LIMITS = {
    "raised",
    "side_gap",
    "side_pose",
    "order",
    "limit",
    "front_multiple",
    "side_multiple",
    "front_cropped",
    "side_cropped",
}
INELIGIBLE = "側面曲線不夠清楚或拍攝條件不符，已保留原模型。"
NO_CHANGE = "細修未通過尺寸或輪廓檢查，已保留原模型。"
APPLIED = "已用側面照微調腹背曲線。固定位置的水平皮尺讀值可能改變，請在相同高度複核。"


def usable(obs, fit):
    p = obs.side
    toes = np.median(p.centre[1:7]) - np.median(p.centre[13:22])
    single = p.count[ROWS] == 1
    return (
        not LIMITS.intersection(fit.flags)
        and p.height_px >= 250
        and toes * p.facing >= 0.012
        and np.sum(single) >= 8
        and single[:5].any()
        and single[-5:].any()
        and not check_alignment(obs.front, p)
    )


def gradients(fit):
    """18 independent constraints. Total arm length is determined by its two segments."""
    b = body()
    y = fit.vertices[:, 1]
    top, foot = np.argmax(y), np.argmin(y)
    crotch = b.crotch[np.argmin(y[b.crotch])]
    columns = {k: fit.tapes[k].gradient for k in GIRTHS}
    columns["height"] = b.jac_v[top, 1] - b.jac_v[foot, 1]
    columns["crotch_height"] = b.jac_v[crotch, 1] - b.jac_v[foot, 1]
    for key, first, last in (
        ("upper_arm_length", "left_arm", "left_elbow"),
        ("forearm_length", "left_elbow", "left_hand"),
        ("thigh_length", "left_leg", "left_knee"),
        ("shin_length", "left_knee", "left_foot"),
        ("shoulder_width", "left_arm", "right_arm"),
    ):
        columns[key] = _length(b, fit.joints, first, last)[1]
    return tuple(columns), np.stack(list(columns.values()))


def contour(fit, obs, problem, *, gradient):
    """Differentiate the projected front/back extrema with a fixed lens and pose."""
    b = body()
    v = b.vertices(fit.x)
    h = problem.height
    v[:, 1] -= h * 0.5
    cam = fit.cameras[1]
    scale = h * (problem.apparent[1] + cam[0])
    shift = h * (problem.shift[1] + cam[1])
    idx = ROWS[obs.side.count[ROWS] == 1]
    y = scale * (LEVELS[idx] - 0.5) + shift
    projection = profile_edges(
        v,
        b.jac_v,
        b.edges["torso"],
        y,
        2,
        problem.distance,
        bounds_only=not gradient,
        centres=gradient,
    )
    if not np.all(projection[0]):
        raise ValueError("側面軀幹沒有可比較的截面。")
    if gradient:
        _, width, gw, _, mid, gm = projection
    else:
        _, low, high = projection
        mid, width = (high + low) / 2, high - low
    mid -= scale * obs.side.facing * smooth(obs.side.centre)[idx]
    mid -= mid.mean()
    diff = width - scale * obs.trunk_depth[idx]
    if gradient:
        return mid, diff, gm - gm.mean(axis=0), gw
    return mid, diff


def shape_penalty(section):
    """Jacobians of horizontal supports; ignore a common x,z displacement within this slice."""
    b = body()
    theta = np.arange(12) * np.pi / 6
    axes = np.stack((np.cos(theta), np.sin(theta)))
    ids = (section.points[:, [0, 2]] @ axes).argmax(0)
    weights = np.stack((np.cos(theta), np.zeros_like(theta), np.sin(theta)), axis=-1)
    a, c = section.edges[ids].T
    edge = section.delta[ids]
    rate = np.sum(weights * edge, axis=-1) / edge[:, 1]
    weights[:, 1] -= rate
    t = section.t[ids, None]
    jac = np.einsum("ij,ijp->ip", (1 - t) * weights, b.jac_v[a])
    jac += np.einsum("ij,ijp->ip", t * weights, b.jac_v[c])
    jac += rate[:, None] * section.offset
    return jac - axes.T @ (axes @ jac) / 6


def step(fit, mid, depth, gm, gd):
    """A bounded ridge step in the null space of the current measurement Jacobian."""
    b = body()
    _, jac = gradients(fit)
    _, s, u = np.linalg.svd(jac, full_matrices=True)
    N = u[np.sum(s > 1e-5) :].T
    pieces = []
    rhs = np.zeros(N.shape[1])
    for err, grad, sigma in ((mid, gm, 0.002), (depth, gd, 0.004)):
        z = err / sigma
        w = np.sqrt(np.minimum(1.0, 1.7 / np.maximum(1e-8, np.abs(z))))
        rows = (grad @ N) * (w / sigma)[:, None]
        rhs -= rows.T @ (w * z)
        pieces.append(rows)
    # Restrain changes to the unobserved diagonal directions, tape lengths and joints.
    h = fit.measurements["height"]
    floor = b.jac_v[np.argmin(fit.vertices[:, 1]), 1]
    for ratio in np.arange(0.50, 0.74, 0.02):
        section = horizontal(fit.vertices, b.edges["torso"], h * ratio, floor)
        pieces.append(shape_penalty(section) @ N / 0.004)
        pieces.append(section.tape(b).gradient[None] @ N / 0.005)
    parts = (
        "hips",
        "spine_2",
        "spine_3",
        "left_arm",
        "left_hand",
        "head",
        "left_foot",
        "left_knee",
    )
    joints = b.jac_j[[b.jid[k] for k in parts]].reshape(-1, b.n)
    pieces.append(joints @ N / 0.003)
    matrix = np.vstack(pieces)
    delta = N @ np.linalg.solve(matrix.T @ matrix + np.eye(N.shape[1]), rhs)
    return delta / max(1, np.linalg.norm(delta) / 2.5)


def candidate(base, delta):
    """Re-measure the actual mesh after each Newton correction, including any changed extrema."""
    b = body()
    params = base.x + delta
    caps = np.full(b.n, 3.5)
    caps[b.n_skel] = 4.5
    for attempt in range(1, 6):
        if not np.isfinite(params).all() or np.any(abs(params) > caps):
            break
        v, j = b.vertices(params), b.skeleton(params)
        floor = v[:, 1].min()
        v[:, 1] -= floor
        j[:, 1] -= floor
        sizes, paths = measure(b, v, j)
        proposed = replace(base, x=params, vertices=v, joints=j, measurements=sizes, tapes=paths)
        offsets = {k: sizes[k] - val for k, val in base.measurements.items()}
        error = float(np.max(np.abs(list(offsets.values()))))
        if error <= TOLERANCE and abs(offsets["height"]) <= 1e-7:
            if np.max(np.linalg.norm(base.vertices - v, axis=1)) <= 0.015:
                return proposed, attempt, error
            break
        keys, matrix = gradients(proposed)
        params = (
            params - np.linalg.lstsq(matrix, np.array([offsets[k] for k in keys]), rcond=0.001)[0]
        )
    return None


def stability(base, new):
    """Bound movement of all five horizontal sites and variation at common physical levels."""
    b = body()
    shift = max(abs(base.tapes[k].path[0, 1] - new.tapes[k].path[0, 1]) for k in BANDS)
    if not shift <= MAX_SITE_SHIFT:
        return None
    spans = [
        torso_bounds(b, f.joints, f.measurements["crotch_height"], f.tapes["hip"].path[0, 1])
        for f in (base, new)
    ]
    lo = max(s[0] for s in spans)
    hi = min(s[1] for s in spans)
    if hi <= lo:
        return None
    levels = np.linspace(lo, hi, LEVELS_CHECKED)

    def perimeter(mesh):
        return np.array([torso_at(b, mesh.vertices, y).area for y in levels])

    change = np.max(np.abs(perimeter(base) - perimeter(new)))
    if not change <= MAX_FIXED_GIRTH:
        return None
    return float(shift), float(change)


def refine(obs, fit):
    """Keep the exact original fit on missing evidence, degeneracy or an unhelpful step."""
    if not usable(obs, fit):
        return fit, {"version": VERSION, "applied": False, "message": INELIGIBLE}
    problem = Problem(obs, fit.measurements["height"])
    rejected = {"version": VERSION, "applied": False, "message": NO_CHANGE}
    try:
        with (
            threadpool_limits(limits=1, user_api="blas"),
            np.errstate(divide="raise", invalid="raise", over="raise"),
        ):
            mid, depth, gm, gd = contour(fit, obs, problem, gradient=True)
            direction = step(fit, mid, depth, gm, gd)
            # A flat or multi-peaked band may switch extrema while barely changing
            # girth. Back off in the same direction before abandoning the trial.
            for factor in (1.0, 0.5, 0.25):
                proposal = candidate(fit, direction * factor)
                if proposal is not None:
                    new, n, error = proposal
                    changes = stability(fit, new)
                    if changes is not None:
                        shift, girth = changes
                        break
            else:
                return fit, rejected
            new_mid, new_depth = contour(new, obs, problem, gradient=False)
            before, after = [float(np.abs(x).mean()) for x in (mid, new_mid)]
            if after >= before or np.abs(new_depth).mean() > np.abs(depth).mean() + 0.0005:
                return fit, rejected
            _, _, res = problem.residual(np.r_[new.x, new.cameras.ravel()])
            flags = [flag for flag in fit.flags if flag not in ("residual", "limit")]
            if any(r is not None and r > 20 for r in res.values()):
                flags.append("residual")
            if abs(new.x).max() > 3.49:
                flags.append("limit")
            if set(flags) - set(fit.flags):
                return fit, rejected
            return replace(new, residual_mm=res, flags=flags), {
                "version": VERSION,
                "applied": True,
                "message": APPLIED,
                "side_rows": len(mid),
                "iterations": n,
                "max_size_change_mm": error * 1000,
                "step_scale": factor,
                "max_site_shift_mm": 1000 * shift,
                "ruler_levels": LEVELS_CHECKED,
                "max_ruler_change_mm": 1000 * girth,
                "midpoint_residual_mm": [before * 1000, after * 1000],
                "max_vertex_change_mm": float(
                    np.max(np.linalg.norm(fit.vertices - new.vertices, axis=1)) * 1000
                ),
            }
    except (ValueError, QhullError, np.linalg.LinAlgError, FloatingPointError):
        return fit, rejected
