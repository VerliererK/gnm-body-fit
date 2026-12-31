"""由 BodyM train 準備各分組的輪廓，僅用組內訓練者擬合相機與教師。"""

import argparse

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_predict import load_models
from pose_study.contours import correct
from pose_study.data import load, partition
from pose_study.sequence import channels
from pose_study.stress import conditions
from pose_study.training.camera import train_camera
from pose_study.training.noise import random_profile
from pose_study.training.teacher import average_predictions
from pose_study.workspace import calibration_path, stage


def inputs(data, split):
    root = stage(split)
    train, valid = partition(data["ids"], split)
    p, f, h, w, ids, y = [data[k][train] for k in ("profiles", "facing", "h", "w", "ids", "y")]
    camera = train_camera(p, f, ids)
    np.savez_compressed(root / "camera.npz", **camera)
    np.savez(root / "train.npz", ids=ids, y=y)
    base = load_models(calibration_path(split))
    for mode in (1, 0):
        t = average_predictions(data["x"][train], h, w if mode else None, ids, base)
        np.save(root / f"teacher-{mode}.npy", t)
    if valid.any():
        held = [(name, correct(b, camera), o) for name, b, o in conditions(data, valid)]
        for mode in (1, 0):
            vals = [
                channels(b, o, data["h"][valid], data["w"][valid] if mode else None)
                for _, b, o in held
            ]
            x, m, s = map(np.stack, zip(*vals, strict=True))
            np.savez(
                root / f"holdout-rect-{mode}.npz",
                x=x,
                m=m,
                s=s,
                y=data["y"][valid],
                ids=data["ids"][valid],
                names=[name for name, _, _ in held],
            )
    for k, amount in enumerate((0, 0.25, 0.5, 0.8, 1.15)):
        if k == 0:
            original, orient = p, f
        else:
            original, orient, _ = random_profile(p, f, 72061 + k, amount=amount, yaw=0.22)
        b = correct(original, camera)
        for mode in (1, 0):
            x, m, s = channels(b, orient, h, w if mode else None)
            np.savez(root / f"inputs-rect-{mode}-{k}.npz", x=x, m=m, s=s)
        print(split, k, len(h), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", default="dev", choices=["dev", "full", *(f"fold-{i}" for i in range(4))]
    )
    with threadpool_limits(limits=1, user_api="blas"):
        inputs(load(), parser.parse_args().split)
