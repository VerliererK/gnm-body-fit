"""用 BodyM train 的完整與人工截短剪影，訓練只用於目視複核的提醒。"""

import argparse
import csv
import hashlib
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.cluster.vq import kmeans2
from scipy.optimize import minimize
from scipy.special import expit
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_augment import TRAIN_SEED
from gnm_coverage import (
    CHANNELS,
    EXPECTED_SHA256,
    ORDER,
    WEIGHTS,
    design,
    end_shape,
    features,
)
from gnm_datasets import DATA
from gnm_photos import profile, read_view
from gnm_simulation import synthetic_case

SEED = 834011
AUGMENT = 480


DEVELOPMENT_SUBJECTS = 400


def paths(folder):
    # No height, weight, circumference or demographic tables.
    with (folder / "subject_to_photo_map.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        name = row["photo_id"] + ".png"
        if Path(name).name != name or "\\" in name:
            raise ValueError("無效的照片 ID。")
        yield row["subject_id"], folder / "mask" / name, folder / "mask_left" / name


def clip_profile(view, head, amount, wave):
    """Truncate the foreground only. Keep both the original resolution and margins."""
    mask, p = view.mask, view.profile
    height = p.height_px
    y = p.top + (amount if head else 1 - amount) * height
    if wave is not None:
        x = np.arange(mask.shape[1]) * (2 * np.pi / height)
        amp, freq, bias = wave
        y = y + height * amp * (np.sin(x * freq + bias) + 0.33 * np.cos(2.4 * freq * x + 2 * bias))
    rows = np.arange(mask.shape[0])[:, None]
    return profile(mask & ((rows >= y) if head else (rows <= y)))


def extract(job):
    i, pair = job
    rng = np.random.default_rng(SEED + i)
    if pair is None:
        views = synthetic_case(TRAIN_SEED + i, ("guided", "guided", "near", "low")[i % 4])[0]
    else:
        views = [read_view(path, "mask") for path in pair]
    results = []
    for view in views:

        def descriptor(p):
            return np.stack([getattr(p, name) for name in CHANNELS]).astype(np.float32)

        variants = [descriptor(view.profile)]
        for head in (True, False):
            for boundary in ("flat", "wave", "steep"):
                amount = rng.uniform(0.03, 0.17) if head else rng.uniform(0.023, 0.12)
                wave = None
                if boundary != "flat":
                    amplitude = rng.uniform(0.003, 0.016)
                    frequency = rng.uniform(4, 15) if boundary == "wave" else rng.uniform(1, 4)
                    wave = amplitude, frequency, rng.uniform(-np.pi, np.pi)
                try:
                    partial = clip_profile(view, head, amount, wave)
                except ValueError:
                    # An already-rejected mask never reaches this optional reminder.
                    variants.append(np.full_like(variants[0], np.nan))
                else:
                    variants.append(descriptor(partial))
        # A silhouette touching a horizontal frame edge may already be
        # truncated. Neither it nor its derivatives are reliable controls.
        # Keep consuming the same RNG stream for the other view.
        if "cropped" in view.profile.flags:
            variants = np.full_like(variants, np.nan)
        results.append(variants)
    return np.array(results)


def training_data(folder, workers):
    records = list(paths(folder / "train"))
    ids = np.unique([s for s, *_ in records], return_inverse=True)[1]
    if len(records) != 6134 or len(np.unique(ids)) != 2018:
        raise ValueError("請先取得完整的 BodyM train。")
    jobs = [(n + AUGMENT, (a, b)) for n, (_, a, b) in enumerate(records)]
    jobs.extend((i, None) for i in range(AUGMENT))
    with threadpool_limits(limits=1), Pool(workers) as pool:
        data = list(tqdm(pool.imap(extract, jobs, chunksize=4), total=len(jobs), mininterval=30))
    return np.array(data), np.r_[ids, np.full(AUGMENT, -1)]


def fit(x, head, side):
    offset = 1 if head else 4
    matrix = x[:, int(side), [0, offset, offset + 1, offset + 2]]
    inputs = matrix.reshape(-1, *matrix.shape[-2:])
    valid = np.isfinite(inputs).all(axis=(1, 2))
    target = np.tile([0.0, 1.0, 1.0, 1.0], len(matrix))[valid]
    terms = features(inputs[valid], head, side)
    print(f"原始 {int(sum(target == 0))} 個視角，截短 {int(sum(target == 1))} 個。", flush=True)
    mean = terms[target == 0].mean(axis=0)
    std = terms[target == 0].std(axis=0).clip(0.004)
    data = design(terms, mean, std)

    def loss(w):
        z = data @ w
        reg = 0.6
        cost = np.sum(np.logaddexp(0, z) - z * target) + reg * (w @ w)
        gradient = data.T @ (expit(z) - target) + 2 * reg * w
        return cost, gradient

    result = minimize(
        loss,
        np.zeros(data.shape[1]),
        jac=True,
        method="L-BFGS-B",
        options={"maxiter": 2000, "ftol": 1e-10},
    )
    if not result.success:
        raise ValueError(f"截短剪影分類器未收斂。{result.message}")
    return mean, std, result.x


def development_mask(subject):
    """Exclude all repeats of the same real person. Never select synthetic IDs."""
    people = np.unique(subject[subject >= 0])
    held = np.random.default_rng(4).permutation(people)[:DEVELOPMENT_SUBJECTS]
    return np.isin(subject, held)


def cluster_profiles(train, key):
    """Represent each family by local means of at least 15 training rows."""
    first = 1 if key.endswith("head") else 4
    groups = []
    for i in (0, first, first + 1, first + 2):
        views = train[:, int(key.startswith("side")), i]
        valid = np.isfinite(views).all(axis=(1, 2))
        groups.append(end_shape(views[valid], key).astype(np.float64))
    all_views = np.concatenate(groups)
    mean, std = all_views.mean(0), all_views.std(0).clip(0.002)
    groups = [((z - mean) / std).clip(-4, 4) for z in groups]
    centers = []
    for i, rows in enumerate(groups):
        centroids, labels = kmeans2(rows, 24, minit="++", iter=15, seed=1598 + i)
        centers.append(centroids[np.bincount(labels, minlength=24) >= 15])
    return {
        "profile_mean": mean,
        "profile_std": std,
        "original": centers[0],
        "partial": np.vstack(centers[1:]),
    }


def save_model(x, subjects, dest):
    held = development_mask(subjects)
    train = x[~held]
    print(
        f"訓練 {len(np.unique(subjects[~held & (subjects >= 0)]))} 人、{sum(~held & (subjects >= 0))} 對真人剪影和 {sum(subjects < 0)} 組模擬。保留 {sum(held)} 對作為開發對照。",
        flush=True,
    )
    data = {"schema": np.array(1, dtype="i4")}
    with threadpool_limits(limits=1):
        for key in ORDER:
            mean, std, w = fit(train, "head" in key, "side" in key)
            for suffix, v in (("_mean", mean), ("_std", std), ("_weights", w)):
                data[key + suffix] = v
            for suffix, v in cluster_profiles(train, key).items():
                data[key + "_" + suffix] = v
            print(key, "完成", flush=True)
    save_weights(data, dest)


def save_weights(data, dest):
    """Stage first. Never replace an unrelated file or activate an unverified build."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "retrained.npz"
        np.savez_compressed(stage, **data)
        digest = hashlib.sha256(stage.read_bytes()).hexdigest()
        if dest.resolve() == WEIGHTS.resolve() and digest != EXPECTED_SHA256:
            raise ValueError("重訓結果與發行版本不同。請用 --model 指定其他 .npz 檔案。")
        if dest.exists():
            if not dest.is_file() or hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                raise ValueError("目標已存在且內容不同。請用 --model 指定新檔案。")
        else:
            stage.replace(dest)
    print(dest, digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--model", type=Path, default=WEIGHTS)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers 須大於 0")
    if args.model.suffix != ".npz":
        parser.error("--model 須為 .npz 路徑。")
    try:
        save_model(*training_data(args.data, args.workers), args.model)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
