"""用 GNM 相機投影學習俯仰訊號。BodyM train 僅限制對真實輪廓變化的反應。"""

import argparse
import hashlib
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy import ndimage
from scipy.linalg import eigh, solve
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_coverage_train import paths
from gnm_datasets import DATA
from gnm_model import body
from gnm_perspective import EXPECTED_SHA256, ORDER, WEIGHTS, design, features
from gnm_photos import from_mask, read_view
from gnm_simulation import pose, project, raster
from gnm_solver import volume

SEED = 2852400
COUNT = 768
DEVELOPMENT = 256
REAL_WEIGHT = 0.20
RANK = 18
PENALTY = 200.0


def draw(rng, b):
    for _ in range(40):
        x = np.clip(rng.normal(size=b.n) * rng.uniform(0.55, 1.0), -2.65, 2.65)
        x[0] = np.clip(rng.normal(scale=1.15), -2.35, 2.35)
        x[b.n_skel] = np.clip(rng.normal(scale=1.35), -2.45, 3.1)
        v = b.vertices(x)
        h = np.ptp(v[:, 1])
        if 1.42 < h < 2.03 and 16.5 < 1000 * volume(b, v)[0] / h**2 <= 46:
            return x
    raise ValueError("GNM 身形範圍異常")


def pack(profile):
    p = profile
    return np.stack([p.width, p.span, p.total]).astype("f")


def subject(seed):
    rng = np.random.default_rng(seed)
    b = body()
    x = draw(rng, b)
    wide = rng.uniform(19, 42) if rng.random() < 0.8 else rng.uniform(2, 18)
    out = []
    meta = []
    for side in (0, 1):
        arm = rng.uniform(3, 16) if side else wide
        leg = rng.uniform(0, 6) if side else rng.uniform(2, 10)
        v = pose(b, x, arm, leg)
        h = float(np.ptp(v[:, 1]))
        shots = []
        aux = []
        # Offsets specified as lens heights for common captures, elevation for stress.
        # Walk up to a person at 1.6–3 m, then measure from below the waist.
        near = rng.uniform(1.55, 3.05)
        settings = [
            (rng.uniform(2.85, 4.6), rng.uniform(0.415, 0.585)),
            (rng.uniform(1.7, 4.7), rng.uniform(0.23, 0.77)),
            (near, rng.uniform(0.035, 0.245)),
            (near, rng.uniform(0.755, 1.08)),
            (rng.uniform(1.8, 4.6), None),
            (rng.uniform(1.7, 4.6), None),
        ]
        baseyaw = rng.normal(0.0, 4.0)
        for j, (d, lens) in enumerate(settings):
            if lens is None:
                angle = rng.uniform(15.0, 27.0) if j == 4 else rng.uniform(27.0, 45.0)
                lens = 0.5 + np.tan(np.deg2rad(angle)) * d / h
            pitch = np.arctan((lens - 0.5) * h / d)
            delta = h * np.sin(pitch) * np.cos(pitch) / d
            yaw = baseyaw + rng.normal(0.0, 2.5) if rng.random() > 0.12 else rng.uniform(-16, 16)
            uv = project(v, d, 90 * side + yaw, lens)
            roll = rng.normal() * 2.05
            c, s = np.cos(np.deg2rad(roll)), np.sin(np.deg2rad(roll))
            uv = uv @ np.array([[c, s], [-s, c]])
            px = int(rng.integers(315, 760))
            bw = raster(uv, b.surface, px)
            noise = int(rng.choice((0, 0, 0, 0, -1, 1, 1, -2, 2)))
            if noise:
                bw = (ndimage.binary_erosion if noise < 0 else ndimage.binary_dilation)(
                    bw, iterations=abs(noise)
                )
            p = from_mask(bw).profile
            shots.append(pack(p))
            aux.append([np.rad2deg(pitch), delta])
        out.append(shots)
        meta.append(aux)
    return np.asarray(out), np.asarray(meta)


def split(folder):
    """Never use anthropometry or demographic labels to train this check."""
    records = list(paths(folder / "train"))
    _, ids = np.unique([s for s, *_ in records], return_inverse=True)
    if len(records) != 6134 or len(np.unique(ids)) != 2018:
        raise ValueError("請先取得 BodyM train 的完整剪影與對照表。")
    holdout = np.random.default_rng(5).permutation(2018)[ids] < 400
    return [(a, b) for flag, (_, a, b) in zip(holdout, records, strict=True) if not flag]


def original(pair):
    return np.array([pack(read_view(path, "mask").profile) for path in pair])


def calibration(generated, labels, real, side):
    """Linear combination of simulated regression loss and real response energy.

    Real camera angles are unknown. The additional term penalizes the squared
    magnitude of the response over training captures, not an angle measurement.
    """
    xs = features(generated.reshape(-1, 3, 200), side)
    xr = features(real, side)
    n = len(xs)
    x = np.vstack((xs, xr))
    target = np.vstack((labels.reshape(-1, 2), np.zeros((len(xr), 2))))
    weight = np.r_[np.ones(n), np.full(len(xr), REAL_WEIGHT * n / len(xr))]
    mu = x.mean(0)
    sd = x.std(0).clip(1.0e-4)
    z = ((x - mu) / sd).clip(-3.7, 3.7)
    _, basis = eigh(z.T @ z, subset_by_index=[z.shape[1] - RANK, z.shape[1] - 1])
    matrix = design(z, basis)
    offset = np.average(target, axis=0, weights=weight)
    rhs = matrix.T * weight
    coef = solve(
        rhs @ matrix + PENALTY * np.eye(matrix.shape[1]), rhs @ (target - offset), assume_a="pos"
    )
    return {"mean": mu, "std": sd, "basis": basis, "offset": offset, "coef": coef}


def train(generated, labels, real):
    result = {"schema": np.array(1)}
    for i, which in enumerate(ORDER):
        params = calibration(generated[:, i], labels[:, i], real[:, i], i == 1)
        result.update({f"{which}_{k}": v for k, v in params.items()})
    return result


def save(result, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "perspective.npz"
        np.savez_compressed(path, **result)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if dest.resolve() == WEIGHTS.resolve() and digest != EXPECTED_SHA256:
            raise ValueError("重訓結果與發行版不同，請用 --model 指定另一個 .npz 檔案。")
        if dest.exists():
            if not dest.is_file() or hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                raise ValueError("目標已存在且內容不同，請用 --model 指定新檔案。")
        else:
            path.replace(dest)
    print(dest, digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--model", type=Path, default=WEIGHTS)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers 須為正整數。")
    if args.model.suffix != ".npz":
        parser.error("--model 須為 .npz 路徑。")
    records = split(args.data)
    with threadpool_limits(limits=1, user_api="blas"):
        with Pool(args.workers) as pool:
            a = pool.imap(original, records, chunksize=4)
            real = np.array(list(tqdm(a, total=len(records), desc="BodyM train", mininterval=30)))
            jobs = pool.imap(subject, range(SEED, SEED + COUNT))
            cases = list(tqdm(jobs, total=COUNT, desc="GNM", mininterval=30))
        x, y = map(np.asarray, zip(*cases, strict=True))
        try:
            save(train(x, y, real), args.model)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
