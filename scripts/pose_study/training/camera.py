"""只用 train 的輪廓訓練相機修正，估角亦共用此小型回歸。"""

import numpy as np
from scipy.linalg import eigh, solve

from pose_study.contours import cues, design
from pose_study.training.noise import random_profile


def fit_cues(x, y, ids, rank, l2, repeats=1, interaction=0.3):
    model = {
        "mean": x.mean(0),
        "std": x.std(0).clip(1.0e-6),
        "interaction": np.sqrt(interaction / (x.shape[1] + 50)),
        "offset": y.mean(0),
    }
    z = ((x - model["mean"]) / model["std"]).clip(-4.5, 4.5)
    dim = x.shape[1]
    _, pc = eigh(z.T @ z / len(x), subset_by_index=(dim - rank, dim - 1), driver="evr")
    model["pc"] = pc[:, ::-1]
    value = design(x, model).astype(np.float32)
    t = (y - model["offset"]).astype(np.float32)
    weight = np.bincount(ids)[ids].astype(np.float32) ** (-0.80)
    current = weight
    for step in range(3):
        wx = value * (current / current.mean())[:, None]
        gram = value.T @ wx
        gram.flat[:: len(gram) + 1] += l2 * x.shape[1] * repeats
        model["coef"] = solve(gram, wx.T @ t, assume_a="pos")
        if step != 2:
            err = (value @ model["coef"] - t)[:, :3].astype(float)
            current = weight / np.sqrt(1 + np.mean((err / 3) ** 2, axis=1)).astype(np.float32)
    return model


def train_camera(p, f, ids):
    x = [cues(p)]
    q = [np.zeros((len(p), 2))]
    for i in range(4):
        new, _, theta = random_profile(p, f, 83000 + i, amount=0.8 + 0.15 * i, yaw=0.16)
        x.append(cues(new))
        q.append(theta)
    return fit_cues(
        np.vstack(x), np.vstack(q), np.tile(ids, len(x)), rank=25, l2=0.35, repeats=len(x)
    )
