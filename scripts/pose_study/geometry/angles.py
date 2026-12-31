"""從模擬的成對剪影預估外展與側面偏轉幅度。訓練不使用真人或評估身形。"""

import argparse
from multiprocessing import Pool

import numpy as np
from scipy.ndimage import gaussian_filter1d
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_model import body
from gnm_photos import from_mask
from gnm_simulation import project, raster
from pose_study.contours import pack, regression
from pose_study.geometry.projection import Pose
from pose_study.training.camera import fit_cues
from pose_study.workspace import directory

ANGLE_START = 497306
N_SIM = 3072


def make_example(seed):
    b = body()
    rng = np.random.default_rng(seed)
    x = np.clip(rng.normal(size=b.n) * rng.uniform(0.5, 0.95), -2.5, 2.5)
    x[0] = rng.uniform(-1.8, 1.8)
    x[b.n_skel] = np.clip(rng.normal(0.1, 1.3), -2.3, 3.3)
    distance, elevation = rng.uniform(2.0, 4.5), rng.uniform(0.28, 0.73)
    front_leg = rng.uniform(0.2, 13)
    side_leg = rng.uniform(0.0, 6)
    front_arm = rng.uniform(6, 48)
    side_arm = rng.uniform(3, 20)
    front_turn = rng.normal(0, 6.0)
    side_turn = rng.choice([-1, 1]) * rng.uniform(0, 23)
    if rng.random() < 0.32:
        side_turn = rng.normal(0.0, 2.0)
    records = []
    for view, (arm, leg, turn) in enumerate(
        ((front_arm, front_leg, front_turn), (side_arm, side_leg, side_turn))
    ):
        pitch = rng.normal(0, 3.5)
        bend = rng.normal(0, 4.0) - pitch
        angles = Pose(arm, leg, pitch, bend, turn).rotations(b)
        rot = b.g.world_aligned_to_bone_aligned_rotations(angles.astype(np.float32))
        posed = b.g(identity=(x @ b.mapping).astype(np.float32), rotations=rot)
        uv = project(
            posed, distance * rng.uniform(0.96, 1.04), 90 * view, elevation + rng.normal(0, 0.018)
        )
        mask = raster(uv, b.surface, int(rng.integers(440, 880)))
        records.append(pack(from_mask(mask).profile))
    return np.stack(records), np.array(
        [front_arm, front_leg, abs(front_turn), side_arm, side_leg, abs(side_turn)]
    )


def features(p):
    f, s = p.transpose(1, 2, 0, 3)
    ft, fs, fw, st, ss, sw = gaussian_filter1d(
        np.stack([f[1], f[2], f[0], s[1], s[2], s[0]]), 2.0, axis=2
    )
    limbs = slice(18, 76, 4)
    arms = slice(93, 149, 3)
    return np.column_stack(
        [
            fs[:, limbs],
            fs[:, arms],
            ft[:, limbs],
            ft[:, arms],
            (ft - fw)[:, arms],
            (fs - ft)[:, arms],
            (fs - ft)[:, limbs],
            ss[:, 2:160:4],
            sw[:, 6:156:4],
            st[:, 10:160:4],
            (ss - st)[:, limbs],
            (ss - sw)[:, arms],
            (sw / ft.clip(0.03))[:, limbs],
            (ss / ft.clip(0.03))[:, limbs],
            (st / ft.clip(0.03))[:, arms],
            (f[4][:, 95:132] >= 3).mean(1),
            (s[4][:, 25:65] == 1).mean(1),
            (s[4][:, 98:146] == 1).mean(1),
            *(
                x[:, a:b].mean(1)
                for x in (ss, st, ft, fs)
                for a, b in ((4, 13), (17, 28), (33, 62), (97, 125))
            ),
        ]
    )


def infer(p, model):
    return regression(features(p), model)


def train(workers):
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        pairs = pool.imap(make_example, range(ANGLE_START, ANGLE_START + N_SIM), chunksize=4)
        p, y = map(np.stack, zip(*tqdm(pairs, total=N_SIM, mininterval=30), strict=True))
    with threadpool_limits(limits=1, user_api="blas"):
        model = fit_cues(features(p), y, np.arange(len(p)), rank=22, l2=0.08, interaction=0.35)
        np.savez_compressed(directory() / "angles.npz", **model)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=1)
    train(p.parse_args().workers)
