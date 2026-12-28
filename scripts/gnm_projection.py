"""在剪影座標內投影已完成的網格與量測線。與去背或尺寸擬合無關。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_model import body
from gnm_observations import observe
from gnm_solver import Problem, profile_edges

PANEL_WIDTH = 360
STATURE = 540
TOP = 45
SITES = ("chest", "waist", "natural_waist", "hip")


def tape_arcs(path, axis, ground, height, distance, apparent, shift, middle, sign, centre):
    """Separate camera-facing and far arcs at the horizontal perspective tangencies.

    Girth paths are closed in the ground-aligned output frame. The camera in
    Problem operates on ungrounded vertices, with its origin at half stature.
    """
    # SciPy hull vertices do not repeat the first point. A caller may also
    # provide an explicitly closed ring. Keep every distinct hull vertex.
    ring = np.asarray(path)
    if np.array_equal(ring[0], ring[-1]):
        ring = ring[:-1]
    depth = ring[:, 2 - axis]
    magnification = 1 / (1 - depth / distance)
    horizontal = magnification * ring[:, axis]
    vertical = magnification * (ring[:, 1] + ground - height * 0.5)
    x = centre + sign * (horizontal - middle) * STATURE / apparent
    y = TOP + STATURE * (0.5 - (vertical - shift) / apparent)
    points = np.column_stack((x, y))
    left, right = sorted((int(np.argmin(x)), int(np.argmax(x))))
    a = np.arange(left, right + 1)
    b = np.arange(right, left + len(points) + 1) % len(points)
    # The surface away from the camera is dashed. These arcs illustrate
    # horizontal tape placement, not visibility through a hand or an arm.
    near, far = (a, b) if np.mean(depth[a]) >= np.mean(depth[b]) else (b, a)
    return {"near": points[near].round(3).tolist(), "far": points[far].round(3).tolist()}


def projected_pair(result, *, with_tapes=True):
    """Share one projection between overlay.png and the interactive local preview.

    The client applies the returned axis-aligned rectangle to its own input
    pixels. The projection itself contains no photograph or reference sizes.
    """
    profiles = (result.front.profile, result.side.profile)
    if result.perspective is not None:
        profiles = result.perspective.apply(*profiles)
    obs = observe(*profiles)
    h = result.height_cm / 100
    problem = Problem(obs, h)
    b = body()
    with threadpool_limits(limits=1, user_api="blas"):
        centred = b.vertices(result.fit.x)
    ground = float(centred[:, 1].min())
    centred[:, 1] -= 0.5 * h
    views = []
    for i, view in enumerate((result.front, result.side)):
        p = view.profile
        scale = STATURE / p.height_px
        centre = PANEL_WIDTH * i + PANEL_WIDTH // 2
        rows = np.linspace(0.48, 0.75, 145)
        cam = result.fit.cameras[i]
        apparent = h * (problem.apparent[i] + cam[0])
        shift = h * (problem.shift[i] + cam[1])
        y = apparent * (rows - 0.5) + shift
        keep, left, right = profile_edges(
            centred, None, b.edges["torso"], y, 2 * i, problem.distance, bounds_only=True
        )
        sign = p.facing if i else 1
        middle = np.median((left + right) * 0.5)
        boundary = [
            np.column_stack(
                (
                    centre + sign * (x - middle) * STATURE / apparent,
                    TOP + STATURE * (1 - rows[keep]),
                )
            ).tolist()
            for x in (left, right)
        ]
        info = {"boundary": boundary}
        if with_tapes:
            # The studio can project a new, user-selected section locally.
            # Include the same pixel transform used by tape_arcs above.
            unit = STATURE / apparent
            info["camera"] = {
                "axis": 2 * i,
                "distance": float(problem.distance),
                "height": 0.5 * h - ground,
                "scale": [float(sign * unit), float(-unit)],
                "centre": [
                    float(centre - sign * middle * unit),
                    float(TOP + STATURE / 2 + shift * unit),
                ],
            }
            info["image_rect"] = [
                centre - p.left * scale,
                TOP - p.top * scale,
                view.mask.shape[1] * scale,
                view.mask.shape[0] * scale,
            ]
            info["lines"] = {
                key: tape_arcs(
                    result.fit.tapes[key].path,
                    2 * i,
                    ground,
                    h,
                    problem.distance,
                    apparent,
                    shift,
                    middle,
                    sign,
                    centre,
                )
                for key in SITES
            }
        if result.perspective is not None:
            # The photograph and confirmed mask never move. Map the fitted
            # torso, static tape arcs and dynamic ruler back to their source.
            warp = result.perspective.views[i]

            def project(points, warp=warp, centre=centre):
                return warp.panel(np.asarray(points), centre, TOP, STATURE).tolist()

            info["boundary"] = [project(points) for points in info["boundary"]]
            if with_tapes:
                info["camera"]["warp"] = warp.payload(centre, TOP, STATURE)
                for arcs in info["lines"].values():
                    for key, line in arcs.items():
                        arcs[key] = project(line)
        views.append(info)
    return {"width": 2 * PANEL_WIDTH, "height": STATURE + 100, "views": views}
