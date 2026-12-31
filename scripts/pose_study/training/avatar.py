"""用 train 每人一個擬合身形重投影。合成影像只在該人的分組內使用，無需儲存網格。"""

import argparse
from multiprocessing import Pool

import numpy as np
from scipy.ndimage import gaussian_filter1d
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_features import TARGETS
from gnm_model import body
from gnm_observations import observe
from gnm_photos import from_mask
from gnm_simulation import project, raster
from gnm_solver import Problem
from pose_study.contours import pack, unpack
from pose_study.data import load
from pose_study.geometry.projection import Pose
from pose_study.workspace import directory

SEED = 401577
SCENES = ("neutral", "down", "up", "turn", "free", "noise")


def parameters(rng):
    """Paired interventions reuse the pose, distance and sensor resolution."""
    pitches = rng.normal(0.0, 2.0, 2)
    bends = rng.normal(0.0, 3.0, 2) - pitches
    arms = (rng.uniform(19.0, 40.0), rng.uniform(3.0, 11.0))
    legs = (rng.uniform(2.0, 11.0), rng.uniform(0.5, 4.0))
    poses = [Pose(*values) for values in zip(arms, legs, pitches, bends, strict=True)]
    yaw = rng.normal(0.0, 2.5, 2)
    near = rng.uniform(1.82, 2.6)
    distance = near * rng.uniform(0.96, 1.04, 2)
    elevation = rng.normal(0.51, 0.028) + rng.normal(0.0, 0.012, 2)
    size = rng.integers(500, 840, 2)
    yield poses, yaw, distance, elevation, size
    yield poses, yaw, distance, elevation + 0.32, size
    yield poses, yaw, distance, elevation - 0.32, size
    yield poses, yaw + rng.choice([-1.0, 1.0], 2) * [7.0, 12.0], distance, elevation, size
    for _ in range(2):
        arm = (rng.uniform(11.0, 49.0), rng.uniform(2.0, 20.0))
        leg = (rng.uniform(0.5, 13.0), rng.uniform(0.0, 8.0))
        pitch = rng.normal(0.0, 5.0, 2)
        poses = [
            Pose(*values)
            for values in zip(arm, leg, pitch, rng.normal(0, 4, 2) - pitch, strict=True)
        ]
        turn = rng.normal(size=2) * np.array([5, 8])
        dist = rng.uniform(1.65, 3.8) * rng.uniform(0.93, 1.07, 2)
        height = rng.uniform(0.12, 0.90) + rng.normal(0, 0.038, 2)
        yield poses, turn, dist, height, rng.integers(345, 850, 2)


def sensor(uv, rng):
    turn = rng.normal(0, 0.038)
    c, s = np.cos(turn), np.sin(turn)
    uv = uv @ np.array([[c, -s], [s, c]])
    uv[:, 0] *= np.exp(rng.normal(0, 0.012))
    return uv


def segmentation(p, rng):
    """Soft mask bias: random dilation/erosion varying smoothly along the contour."""
    h, _w = p.shape
    offset = (gaussian_filter1d(rng.normal(0.0, 0.009, h), h * 0.02) + rng.normal(0, 0.0018)) * h
    offset = np.round(offset).astype(int).clip(-6, 6)
    from scipy.ndimage import maximum_filter1d, minimum_filter1d

    for k in np.unique(offset):
        if k:
            op = maximum_filter1d if k > 0 else minimum_filter1d
            p[offset == k] = op(p[offset == k], abs(k) * 2 + 1, axis=1)
    return p


def example(job):
    number, profile, facing, h, w, y = job
    obs = observe(*(unpack(a, b) for a, b in zip(profile, facing, strict=True)))
    targets = dict(zip(TARGETS, y / 100.0, strict=True))
    # Construct a labelled simulation for every train subject, even if
    # the source pose would trigger a retake in the public photo pipeline.
    # No such bypass is used in reconstruction or evaluation.
    mesh = Problem(obs, h / 100.0, w, targets).solve()
    b = body()
    identity = (mesh.x @ b.mapping).astype(np.float32)
    rng = np.random.default_rng(SEED + number)
    records = []
    last = None
    for j, (poses, yaw, distance, elevation, sizes) in enumerate(parameters(rng)):
        if last != poses:
            last = poses
            posed = []
            for pose in poses:
                angles = b.g.world_aligned_to_bone_aligned_rotations(
                    pose.rotations(b).astype(np.float32)
                )
                posed.append(b.g(identity=identity, rotations=angles))
        views = []
        for i in (0, 1):
            uv = project(posed[i], distance[i], i * 90 + yaw[i], elevation[i])
            if j == 5:
                uv = sensor(uv, rng)
            mask = raster(uv, b.surface, int(sizes[i]))
            if j == 5:
                mask = segmentation(mask, rng)
            views.append(from_mask(mask).profile)
        records.append((np.stack([pack(v) for v in views]), [v.facing for v in views]))
    profiles, orientations = map(np.stack, zip(*records, strict=True))
    measured = [100 * mesh.measurements[k] for k in TARGETS[:3]]
    return profiles.astype(np.float32), orientations, measured


def run(workers=1, limit=None):
    d = load()
    _, first = np.unique(d["ids"], return_index=True)
    first = first[:limit]
    groups = []
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        for j in tqdm(range(0, len(first), 128), mininterval=25):
            path = directory() / f"avatar-chunk-{j}.npz"
            rows = first[j : j + 128]
            if limit is None and path.exists():
                with np.load(path, allow_pickle=False) as z:
                    np.testing.assert_array_equal(z["rows"], rows)
                    groups.append((z["p"], z["f"], z["m"]))
                continue
            jobs = (
                (k, *(d[name][k] for name in ("profiles", "facing", "h", "w", "y"))) for k in rows
            )
            values = pool.imap(example, jobs, chunksize=2)
            p, f, m = map(np.stack, zip(*values, strict=True))
            if limit is None:
                np.savez(path, rows=rows, p=p, f=f, m=m)
            groups.append((p, f, m))
    p, f, m = map(np.concatenate, zip(*groups, strict=True))
    print("profiles", p.shape, "mesh transfer", abs(m - d["y"][first, :3]).mean(0))
    if limit is None:
        np.savez(
            directory() / "avatars.npz", rows=first, profiles=p, facing=f, measures=m, scenes=SCENES
        )
        for j in range(0, len(first), 128):
            (directory() / f"avatar-chunk-{j}.npz").unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--limit", type=int)
    run(**vars(parser.parse_args()))
