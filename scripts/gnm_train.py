"""BodyM train 校正。推論權重僅含統計量、投影和回歸係數。"""

import argparse
import os
from dataclasses import dataclass
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.linalg import eigh, solve
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_augment import (
    SYNTHETIC_COUNT,
    TRAIN_SEED,
    simulated_training_row,
    training_pair,
)
from gnm_datasets import DATA, samples
from gnm_features import TARGETS, descriptors
from gnm_observations import observe
from gnm_photos import read_view
from gnm_predict import MODEL_PATH, VARIANTS, design, projection_error, regress, transform


@dataclass
class TrainingSet:
    full: np.ndarray
    compact: np.ndarray
    subject: np.ndarray
    height: np.ndarray
    weight: np.ndarray
    target: np.ndarray
    # 0: original train photo, 1: perturbed train photo, 2: GNM simulation
    source: np.ndarray


def _extract(job):
    idx, front, side = job
    pair = (read_view(front, "mask").profile, read_view(side, "mask").profile)
    original = descriptors(observe(*pair))
    return [original, *(descriptors(observe(*training_pair(pair, idx, v))) for v in VARIANTS)]


def extract_training_set(root, workers):
    """Only open the train split. Photo IDs are discarded after grouping."""
    rows = list(samples("train", root))
    subject = np.unique([r.subject for r in rows], return_inverse=True)[1]
    height = np.array([r.height for r in rows])
    weight = np.array([r.weight for r in rows])
    y = np.array([[r.target[k] for k in TARGETS] for r in rows])
    with Pool(workers) as pool:
        jobs = ((i, r.front, r.side) for i, r in enumerate(rows))
        features = pool.imap(_extract, jobs, chunksize=8)
        features = list(tqdm(features, total=len(rows), desc="BodyM train", mininterval=10))
        # The first group is always unmodified. Keep each variant in the
        # original row order so the target indices and augmentation agree.
        full, compact = [], []
        for group in zip(*features, strict=True):
            dense, reduced = zip(*group, strict=True)
            full.append(dense)
            compact.append(reduced)
        sims = pool.imap(
            simulated_training_row, range(TRAIN_SEED, TRAIN_SEED + SYNTHETIC_COUNT), chunksize=4
        )
        sim_full, sim_compact, h, w, target = zip(
            *tqdm(sims, total=SYNTHETIC_COUNT, desc="GNM training poses", mininterval=10),
            strict=True,
        )
    sim_ids = subject.max() + 1 + np.arange(SYNTHETIC_COUNT)

    def stack_variants(groups, simulated):
        return np.stack(
            [np.vstack((groups[0], group, simulated)).astype(np.float32) for group in groups[1:]]
        )

    return TrainingSet(
        stack_variants(full, sim_full),
        stack_variants(compact, sim_compact),
        np.concatenate((subject, subject, sim_ids)),
        np.concatenate((height, height, h)),
        np.concatenate((weight, weight, w)),
        np.vstack((y, y, target)),
        np.repeat([0, 1, 2], [len(rows), len(rows), SYNTHETIC_COUNT]),
    )


def training_mask(data, holdout):
    if not holdout:
        return np.ones(len(data.subject), dtype=bool)
    # Never split a person's repeated images or their artificial perturbations.
    subjects = np.unique(data.subject[data.source == 0])
    if len(subjects) <= 400:
        raise ValueError("保留 400 人驗證時，需要更多訓練樣本。")
    keep = np.random.default_rng(5).permutation(len(subjects)) >= 400
    return ~np.isin(data.subject, subjects[~keep])


def train(x, subject, height, weight, y, source, rank, penalty, compact=False, clip=1.0):
    """Subject-balanced, robust multi-response ridge. All statistics are train-only."""
    x, meta, scale = transform(x, height, weight, compact)
    model = {
        "compact": np.array(int(compact)),
        "clip": np.array(clip),
        "mean": x.mean(0),
        "std": x.std(0).clip(1e-9),
        "meta_mean": meta.mean(0),
        "meta_std": meta.std(0).clip(1e-9),
    }
    z = np.clip((x - model["mean"]) / model["std"], -4.5, 4.5)
    dim = z.shape[1]
    _, model["pca"] = eigh(z.T @ z, subset_by_index=(dim - rank, dim - 1))
    model["threshold"] = np.quantile(projection_error(x[source == 0], model), 0.98)
    data = np.ascontiguousarray(design(x, meta, model), dtype=np.float32)
    response = y / scale
    model["offset"] = response.mean(0)
    response = (response - model["offset"]).astype(np.float32)
    # A person may have up to 27 pairs. Partially balance their contribution.
    # GNM examples regularize pose and camera extremes. They get a smaller
    # weight than real people. The factor 2 accounts for paired perturbations.
    base = np.bincount(subject)[subject].astype(np.float32) ** -0.8
    base[source == 2] *= 0.30 / (2**0.8)
    penalty *= len(source) / np.sum(source == 0)
    w = base
    for iteration in range(3):
        weighted = data * (w / w.mean())[:, None]
        system = weighted.T @ data
        system.flat[:: len(system) + 1] += penalty
        model["coef"] = solve(system, weighted.T @ response, assume_a="pos")
        if iteration != 2:
            err = (data @ model["coef"] - response)[:, :3] * scale[:, :3]
            w = base / np.sqrt(1 + np.mean((err / 3) ** 2, axis=1)).astype(np.float32)
    return {k: v.astype(np.float32) for k, v in model.items()}


def calibrate(data, holdout=False):
    s, h, w, y = data.subject, data.height, data.weight, data.target
    keep = training_mask(data, holdout)
    models = {}
    for mode, x, rank, penalty in (("full", data.full, 48, 250), ("compact", data.compact, 26, 65)):
        for key, weight in (("h", None), ("hw", w)):
            predictions = []
            for variant, values in zip(VARIANTS, x, strict=True):
                name = f"{key}_{mode}_{variant}"
                print(f"Training {name} on {keep.sum()} rows incl. augmentation", flush=True)
                models[name] = train(
                    values[keep],
                    s[keep],
                    h[keep],
                    None if weight is None else weight[keep],
                    y[keep],
                    data.source[keep],
                    rank,
                    penalty,
                    compact=mode == "compact",
                )
                if holdout:
                    # Identical clean and standard-perturbation inputs for all three members.
                    predictions.append(
                        regress(
                            x[0][~keep],
                            h[~keep],
                            None if weight is None else w[~keep],
                            models[name],
                        )
                    )
            if holdout:
                errors = abs(np.mean(predictions, axis=0) - y[~keep])
                for kind in (0, 1):
                    selection = data.source[~keep] == kind
                    subjects = s[~keep][selection]
                    sw = 1 / np.bincount(subjects)[subjects]
                    mae = np.average(errors[selection], axis=0, weights=sw)
                    print(
                        f"{key} {mode}, 400-person development, source {kind}, MAE (cm), "
                        f"{TARGETS[:3]}: {mae[:3].round(3)}",
                        flush=True,
                    )
    return models


def save_models(models, dest):
    dest.parent.mkdir(exist_ok=True, parents=True)
    packed = {
        f"{mode}.{key}": value for mode, data in models.items() for key, value in data.items()
    }
    with TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "calibration.npz"
        np.savez_compressed(staged, schema=3, targets=TARGETS, **packed)
        os.replace(staged, dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--model", type=Path, default=MODEL_PATH)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument(
        "--validate", action="store_true", help="先從 train 保留 400 人評估，再用全體 train 重訓。"
    )
    args = parser.parse_args()
    if args.workers <= 0:
        parser.error("--workers 須大於 0")
    with threadpool_limits(limits=1, user_api="blas"):
        data = extract_training_set(args.data, args.workers)
    with threadpool_limits(limits=2, user_api="blas"):
        if args.validate:
            calibrate(data, holdout=True)
        save_models(calibrate(data), args.model)
    print("Saved", args.model)


if __name__ == "__main__":
    main()
