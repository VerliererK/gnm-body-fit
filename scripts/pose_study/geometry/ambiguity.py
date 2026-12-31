"""固定身高與體積的對照。尋找三圍明顯不同、外輪廓卻接近的兩個合成身形。"""

import argparse
from multiprocessing import Pool

import numpy as np
from scipy.ndimage import binary_erosion, distance_transform_edt
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import CIRC
from gnm_measure import tapes
from gnm_model import body
from gnm_photos import from_mask
from gnm_simulation import pose, project, raster
from gnm_solver import profile_edges, volume
from pose_study.geometry.projection import GUIDE, projection
from pose_study.metrics import write_report
from pose_study.workspace import directory

START = 930017
DIST = 2.4
RES = 800


def outline_metric(b, x, h):
    """Local quadratic cost of moving the silhouette in each of two posed views."""
    jac = []
    for i, settings in enumerate(GUIDE):
        camera = projection(settings, envelope=bool(i))
        v = camera.vertices(x)
        v[:, 1] -= 0.5 * h
        for key, levels in (
            ("torso", np.linspace(0.445, 0.77, 38)),
            ("left_leg", np.linspace(0.1, 0.4, 18)),
        ):
            _, _, width, _, _, centre = profile_edges(
                v, camera.basis, camera.edges[key], (levels - 0.5) * h, i * 2, DIST, centres=True
            )
            jac.extend([centre - width * 0.5, centre + width * 0.5])
    j = np.vstack(jac)
    return np.eye(b.n) + (j.T @ j) / (0.004**2)


def constrain(b, x, h, mass, metric):
    """Project both endpoints back to the original height and skin volume."""
    for _ in range(5):
        v = b.vertices(x)
        vol, g = volume(b, v)
        y = v[:, 1]
        r = np.array([h - np.ptp(y), mass - vol])
        if abs(r).max() < 2.0e-7:
            break
        A = np.stack([b.jac_v[y.argmax(), 1] - b.jac_v[y.argmin(), 1], g])
        z = np.linalg.solve(metric, A.T)
        x = x + z @ np.linalg.solve(A @ z, r)
    return x


def masks(b, x):
    views = []
    for i, p in enumerate(GUIDE):
        v = pose(b, x, p.arm, p.leg)
        uv = project(v, DIST, 90 * i, 0.5)
        mask = raster(uv, b.surface, RES)
        neck = from_mask(mask).profile
        views.append((mask, round(neck.left), neck.top))
    return views


def separation(a, b, height):
    """Both images have the same nominal resolution. Align only by translation."""

    def centered(item):
        mask, mid, top = item
        return np.pad(
            mask,
            ((40 - top, RES + 80 - (40 - top) - len(mask)), (RES - mid, RES + mid - mask.shape[1])),
        )

    x, y = centered(a), centered(b)
    e, f = x ^ binary_erosion(x), y ^ binary_erosion(y)
    # Restrict distance transforms to the common bounding rectangle.
    rows, cols = np.nonzero(e | f)
    crop = np.s_[rows.min() : rows.max() + 1, cols.min() : cols.max() + 1]
    e, f = e[crop], f[crop]
    gap = np.r_[distance_transform_edt(~e)[f], distance_transform_edt(~f)[e]] * 1000 * height / RES
    return [(x & y).sum() / (x | y).sum(), gap.mean(), np.percentile(gap, 95), gap.max()]


def shapes(index, keys=CIRC):
    b = body()
    rng = np.random.default_rng(START + index)
    x = np.clip(rng.normal(0, 0.68, b.n), -2.0, 2.0)
    v = b.vertices(x)
    h = np.ptp(v[:, 1])
    mass, g = volume(b, v)
    height = b.jac_v[v[:, 1].argmax(), 1] - b.jac_v[v[:, 1].argmin(), 1]
    sections = tapes(b, v, b.skeleton(x), CIRC)
    metric = outline_metric(b, x, h)
    for key in keys:
        A = np.stack([height, g, sections[key].gradient])
        z = np.linalg.solve(metric, A.T)
        dx = z @ np.linalg.solve(A @ z, np.array([0.0, 0.0, 0.038]))
        dx = dx / max(1.0, np.linalg.norm(dx) / 3.0)
        variants = []
        for sign in (-1.0, 1.0):
            alt = constrain(b, x + sign * dx, h, mass, metric)
            verts = b.vertices(alt)
            t = tapes(b, verts, b.skeleton(alt), CIRC)
            variants.append(
                (
                    np.array([t[k].value * 100 for k in CIRC]),
                    alt,
                    np.ptp(verts[:, 1]),
                    volume(b, verts)[0],
                    np.linalg.norm(alt - x),
                    abs(alt).max(),
                )
            )
        yield key, h, mass, *variants


def pair(index):
    b = body()
    out = []
    for key, h, _, minus, plus in shapes(index):
        shift = (plus[0] - minus[0])[CIRC.index(key)]
        views = masks(b, minus[1]), masks(b, plus[1])
        stats = np.array([separation(a, c, h) for a, c in zip(*views, strict=True)])
        out.append(
            [
                shift,
                100 * abs(plus[2] - minus[2]),
                1000 * abs(plus[3] - minus[3]),
                max(plus[4], minus[4]),
                max(plus[5], minus[5]),
                stats[:, 0].min(),
                *stats[:, 1:].max(0),
            ]
        )
    return out


def main(workers, count):
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        pairs = np.array(list(tqdm(pool.imap(pair, range(count)), total=count, mininterval=40)))
    result = {"seed": START, "shapes": count, "pixels": RES, "distance_m": DIST}
    names = [
        "change_cm",
        "height_diff_cm",
        "mass_proxy_diff_kg",
        "step",
        "max_abs_parameter",
        "smaller_iou",
        "larger_mean_mm",
        "larger_p95_mm",
        "larger_max_mm",
    ]
    for key, a in zip(CIRC, pairs.transpose(1, 0, 2), strict=True):
        record = {
            k: [float(np.min(v)), float(np.median(v)), float(np.max(v))]
            for k, v in zip(names, a.T, strict=True)
        }
        record["over_6_cm"] = int((a[:, 0] > 6.0).sum())
        record["over_6_cm_and_p95_le_5_mm"] = int(((a[:, 0] > 6.0) & (a[:, 7] <= 5.0)).sum())
        result[key] = record
        print(
            key,
            np.round(np.median(a, 0), 4),
            record["over_6_cm"],
            record["over_6_cm_and_p95_le_5_mm"],
            flush=True,
        )
    write_report(directory() / f"ambiguity-{count}.json", result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--count", type=int, default=64)
    main(**vars(p.parse_args()))
