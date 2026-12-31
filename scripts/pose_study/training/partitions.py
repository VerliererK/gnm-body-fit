"""BodyM train 內部的受試者切分。正式測試集不參與任何切分或校正。"""

import argparse

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_datasets import DATA
from gnm_train import TrainingSet, calibrate, extract_training_set, save_models, training_mask
from pose_study.data import split_ids
from pose_study.workspace import directory


def save_training(workers):
    data = extract_training_set(DATA, workers)
    np.savez(directory() / "training.npz", **vars(data))
    train, valid = split_ids(data.subject[data.source == 0])
    assert np.array_equal(train, training_mask(data, True)[data.source == 0])
    print("real pairs", train.sum(), valid.sum(), flush=True)


def features():
    with np.load(directory() / "training.npz", allow_pickle=False) as z:
        return TrainingSet(**dict(z))


def subset(data, real):
    take = np.r_[real, real, np.ones((data.source == 2).sum(), bool)]
    return TrainingSet(
        **{k: (v[:, take] if v.ndim == 3 else v[take]) for k, v in vars(data).items()}
    )


def calibration(folds):
    data = features()
    for split in folds:
        fold = None if split == "dev" else int(split)
        train, _ = split_ids(data.subject[data.source == 0], fold)
        selected = subset(data, train)
        dest = directory() / ("baseline-dev.npz" if fold is None else f"fold-{fold}.npz")
        # Reproduce the development reference byte for byte, including BLAS
        # reduction order. The four smaller folds use a single thread.
        with threadpool_limits(limits=2 if fold is None else 1, user_api="blas"):
            save_models(calibrate(selected), dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--folds", nargs="*", default=[])
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    with threadpool_limits(limits=1, user_api="blas"):
        if args.extract:
            save_training(args.workers)
        if args.folds:
            calibration(args.folds)
