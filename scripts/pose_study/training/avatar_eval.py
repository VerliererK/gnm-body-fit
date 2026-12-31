"""從 GNM 重投影取得訓練輸入。只輸出該分組的訓練者。"""

import argparse

import numpy as np
from threadpoolctl import threadpool_limits

from pose_study.contours import correct
from pose_study.data import load, partition
from pose_study.sequence import channels
from pose_study.workspace import directory, read, stage


def prepare(data, avatars, split):
    root = stage(split)
    camera = read(root / "camera.npz")
    train, _ = partition(data["ids"], split)
    rows = avatars["rows"]
    use = train[rows]
    selected = rows[use]
    ids, h, w = [data[k][selected] for k in ("ids", "h", "w")]
    if not np.array_equal(ids, np.unique(data["ids"][train])):
        raise ValueError("模擬與真人訓練分組不一致。")
    profiles = avatars["profiles"][use].astype(float).swapaxes(0, 1)
    faces = avatars["facing"][use].swapaxes(0, 1)
    corrected = np.stack([correct(p, camera) for p in profiles])
    for mode in (1, 0):
        cases = [
            channels(p, f, h, w if mode else None) for p, f in zip(corrected, faces, strict=True)
        ]
        x, m, s = map(np.stack, zip(*cases, strict=True))
        np.savez(root / f"avatar-train-{mode}.npz", x=x, m=m, s=s, ids=ids)
    print(split, "train", len(ids), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="dev")
    args = parser.parse_args()
    with threadpool_limits(limits=1, user_api="blas"):
        bank = read(directory() / "avatars.npz")
        inputs = load()
        prepare(inputs, bank, args.split)
