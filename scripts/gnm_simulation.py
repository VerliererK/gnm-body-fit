"""可重現的相機與姿勢測試。用 GNM 產生數值遮罩，不需要付費生圖服務。"""

import argparse
import hashlib
import json
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import stats
from gnm_datasets import CIRC
from gnm_measure import measure
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_solver import volume

SCENES = ("guided", "near", "low", "arms")
SEED = 782095


def pose(b, x, arm_deg, leg_deg):
    """Two independent views with actual 3-D joint rotations and skinning."""
    angles = np.zeros((b.g.num_joints, 3), np.float32)
    for side, sign in (("left", 1), ("right", -1)):
        angles[b.jid[side + "_arm"], 2] = sign * np.radians(arm_deg - 45)
        angles[b.jid[side + "_leg"], 2] = sign * np.radians(leg_deg - 5)
    if b.g.rotation_frame == "bone_aligned":
        angles = b.g.world_aligned_to_bone_aligned_rotations(angles)
    return b.g(identity=(x @ b.mapping).astype(np.float32), rotations=angles)


def project(vertices, distance, angle_deg, camera_height):
    """Orient a pinhole camera at the person's mid-height, including pitch."""
    h = np.ptp(vertices[:, 1])
    theta = np.radians(angle_deg)
    c, s = np.cos(theta), np.sin(theta)
    u = c * vertices[:, 0] - s * vertices[:, 2]
    z = s * vertices[:, 0] + c * vertices[:, 2]
    y = vertices[:, 1] - vertices[:, 1].min() - h * camera_height
    pitch = np.arctan((0.5 - camera_height) * h / distance)
    denom = np.cos(pitch) * (distance - z) + np.sin(pitch) * y
    v = np.cos(pitch) * y - np.sin(pitch) * (distance - z)
    return np.stack([u / denom, v / denom], axis=1)


def raster(uv, faces, size):
    """Rasterize the union of projected triangles, independently of the solver.

    Accumulate signed edge crossings on each scanline for all front-facing
    triangles. This also keeps gaps between the limbs and trunk.
    """
    uv = (uv - uv.min(axis=0)) * (size / np.ptp(uv[:, 1])) + 20
    shape = np.ceil(uv.max(0)).astype(int) + 20
    a, b, c = faces.T
    x, y = uv.T
    visible = ((x[b] - x[a]) * (y[c] - y[a]) - (y[b] - y[a]) * (x[c] - x[a])) > 0
    triangles = uv[faces[visible]]
    heights = np.ceil(triangles[:, :, 1]).astype(int)
    other = np.roll(heights, -1, 1)
    low = np.minimum(heights, other)
    count = abs(heights - other)
    i, j = np.where(count > 0)
    n = count[i, j]
    index = np.repeat(i, n)
    a = np.repeat(j, n)
    b = (a + 1) % 3
    rows = np.repeat(low[i, j] + n - n.cumsum(), n) + np.arange(n.sum())
    x0, y0 = triangles[index, a].T
    x1, y1 = triangles[index, b].T
    columns = np.ceil(x0 + (x1 - x0) * (rows - y0) / (y1 - y0)).astype(int)
    edges = np.zeros(shape[::-1], dtype=np.int16)
    np.add.at(edges, (rows, columns), np.sign(y1 - y0).astype(np.int16))
    return (edges.cumsum(axis=1) != 0)[::-1]


def synthetic_case(seed, scene):
    b = body()
    rng = np.random.default_rng(seed)
    x = np.clip(rng.normal(size=b.n) * 0.8, -2.3, 2.3)
    x[0] *= 1.12
    x[b.n_skel] *= 1.4
    v, joints = b.vertices(x), b.skeleton(x)
    floor = v[:, 1].min()
    v[:, 1] -= floor
    joints[:, 1] -= floor
    measurements, _ = measure(b, v, joints)
    # A synthetic proxy, never a validation of actual human mass or density.
    weight = 1000 * volume(b, v)[0]
    views = []
    relative = rng.uniform(0.43, 0.57)
    distance = rng.uniform(3.0, 4.0)
    if scene == "near":
        distance = 1.85
    if scene == "low":
        relative = 0.14
    for i in range(2):
        arm = [30.0, 6.0][i] + rng.uniform(-5.0, 5.0)
        leg = [5.0, 1.0][i] + rng.uniform(-1.0, 2.0)
        if scene == "arms" and i == 0:
            arm = 6.0
        vertices = pose(b, x, arm, leg)
        uv = project(vertices, distance, i * 90 + rng.uniform(-3.0, 3.0), relative)
        # Different phone resolutions or crops are allowed in the two photos.
        mask = raster(uv, b.surface, size=int(rng.integers(420, 960)))
        views.append(from_mask(mask, source="synthetic"))
    return views, measurements, float(weight), v, joints


def _run(job):
    seed, scene, geometry = job
    views, m, weight, v, joints = synthetic_case(seed, scene)
    b = body()
    runs = []
    for w in (None, weight):
        result = reconstruct(*views, m["height"] * 100, w, geometry_only=geometry)
        fit = result.fit
        # Same canonical pose and ground origin. No shape alignment, rescaling
        # or Procrustes transform after prediction.
        surface = np.linalg.norm(fit.vertices[b.skin] - v[b.skin], axis=1)
        displacement = np.linalg.norm(fit.joints - joints, axis=1)
        runs.append(
            {
                "diff": {k: 100 * (fit.measurements[k] - t) for k, t in m.items()},
                "surface_mm": float(surface.mean()) * 1000,
                "joints_mm": float(displacement.mean()) * 1000,
                "warned": bool(fit.flags),
            }
        )
    return runs


def summarize(results):
    ids = np.arange(len(results))
    out = {}
    for i, name in enumerate(("height", "height_proxy_weight")):
        rows = [r[i] for r in results]
        measures = {k: stats(np.array([x["diff"][k] for x in rows]), ids) for k in rows[0]["diff"]}
        out[name] = {
            "measurements": measures,
            "macro_mae_cm": float(np.mean([measures[k]["mae"] for k in CIRC])),
            "mean_vertex_error_mm": float(np.mean([x["surface_mm"] for x in rows])),
            "mean_joint_error_mm": float(np.mean([x["joints_mm"] for x in rows])),
            "warned_pairs": sum(x["warned"] for x in rows),
        }
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--count", type=int, default=64)
    p.add_argument("--scenes", nargs="+", choices=SCENES, default=list(SCENES))
    p.add_argument("--geometry-only", action="store_true")
    args = p.parse_args()
    if args.count <= 0 or args.workers <= 0:
        p.error("--workers 和 --count 必須大於零。")
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    suffix = "_geometry" if args.geometry_only else ""
    if args.count != 64 or tuple(args.scenes) != SCENES:
        suffix += "_custom"
    dest = out / f"simulation{suffix}.json"
    report = {
        "source": "simulated GNM Body V4, noiseless masks, two posed views",
        "seed": SEED,
        "identities_per_scene": args.count,
        "same_identities_across_scenes": True,
        "proxy_weight": "1000 kg/m³ times skin volume",
        "model_sha256": None
        if args.geometry_only
        else hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "scenes": {},
    }
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for scene in args.scenes:
            jobs = [(SEED + i, scene, args.geometry_only) for i in range(args.count)]
            results = list(tqdm(pool.imap(_run, jobs), total=len(jobs), desc=scene, mininterval=10))
            report["scenes"][scene] = data = summarize(results)
            for mode, metrics in data.items():
                print(scene, mode, round(metrics["macro_mae_cm"], 3), "cm", flush=True)
    dest.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(dest)


if __name__ == "__main__":
    main()
