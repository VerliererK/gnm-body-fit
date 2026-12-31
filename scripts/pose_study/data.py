"""BodyM train 的本機開發快取。影像路徑、原始 ID 和重拍指紋都不寫入檔案。"""

import argparse
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import DATA, samples
from gnm_features import TARGETS, descriptors
from gnm_observations import observe
from gnm_photos import read_view
from gnm_predict import load_models, predict
from gnm_retake_eval import mask_key
from pose_study.contours import pack
from pose_study.geometry.projection import estimated
from pose_study.metrics import retake_pairs
from pose_study.workspace import calibration_path, directory, read


def split_ids(ids, fold=None):
    """回傳訓練、驗證的 row mask。四折交叉驗證永遠不使用最初保留的 400 人。"""
    unique, index = np.unique(ids, return_inverse=True)
    if len(unique) <= 400:
        raise ValueError("BodyM train 不完整，無法保留 400 名開發受試者。")
    chosen = np.random.default_rng(5).permutation(len(unique)) >= 400
    if fold is None:
        return chosen[index], (~chosen)[index]
    if fold not in range(4):
        raise ValueError("fold 必須是 0、1、2 或 3。")
    valid = np.zeros(len(unique), bool)
    valid[chosen] = np.random.default_rng(95732).permutation(chosen.sum()) % 4 == fold
    return (chosen & ~valid)[index], valid[index]


def split_train(root=DATA):
    """與 gnm_train.training_mask 使用相同切分。"""
    rows = list(samples("train", root))
    ids = np.unique([r.subject for r in rows], return_inverse=True)[1]
    return rows, ids, split_ids(ids)[1]


def partition(ids, split):
    if split == "full":
        return np.ones(len(ids), bool), np.zeros(len(ids), bool)
    return split_ids(ids, None if split == "dev" else int(split.removeprefix("fold-")))


def _row(job):
    paths, h, w, dev = job
    views = [read_view(p, "mask") for p in paths]
    f, s = (v.profile for v in views)
    obs = observe(f, s)
    p, _ = estimated(obs)
    flags = ["arms", "raised", "stance", "side_gap", "side_pose", "front_cropped", "side_cropped"]
    x, _ = descriptors(obs)
    result = np.full((2, len(TARGETS)), np.nan)
    if dev and "raised" not in obs.flags:
        models = load_models(calibration_path("dev"))
        for k, weight in enumerate((None, w)):
            constraints, _ = predict(obs, h / 100, weight, models=models)
            result[k] = [constraints[key] * 100 for key in TARGETS]
    return {
        "profiles": np.stack([pack(f), pack(s)]),
        "facing": (f.facing, s.facing),
        "flags": [flag in obs.flags for flag in flags],
        "pose": [p.arm, p.leg, obs.shoulder, f.height_px, s.height_px],
        "x": x,
        "base": result,
    }, tuple(mask_key(v.mask) for v in views)


def prepare(workers=1):
    rows, ids, dev = split_train()
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        jobs = (((r.front, r.side), r.height, r.weight, d) for r, d in zip(rows, dev, strict=True))
        values, keys = zip(
            *tqdm(pool.imap(_row, jobs, chunksize=8), total=len(rows), mininterval=30), strict=True
        )
    trials, _ = retake_pairs(rows, keys)
    np.savez(
        directory() / "train-profiles.npz",
        ids=ids,
        dev=dev,
        h=[r.height for r in rows],
        w=[r.weight for r in rows],
        y=[[r.target[k] for k in TARGETS] for r in rows],
        trials=trials,
        **{k: np.stack([v[k] for v in values]) for k in values[0]},
    )


def load():
    return read(directory() / "train-profiles.npz")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=2)
    prepare(**vars(parser.parse_args()))
