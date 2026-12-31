"""第二套開發壓力測試。直接轉換真人剪影像素，再走原本的輪廓抽取。"""

import numpy as np
from PIL import Image, ImageFilter
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES
from gnm_observations import observe
from gnm_photos import from_mask, read_view
from pose_study import estimator
from pose_study.contours import pack
from pose_study.data import load, split_train
from pose_study.metrics import compare, write_report
from pose_study.validation import profile_predictions
from pose_study.workspace import directory

MASK_SEED = 811401


def photo(view, tilt, ratio, roll, res, threshold):
    p = view.profile
    mask = view.mask
    # Inverse homography from the rolled, pitched image to the unmodified raster.
    c, s = np.cos(roll), np.sin(roll)
    q = ratio * np.cos(tilt) * np.sin(tilt)
    size = round(1.30 * res)
    crop = np.array(
        [[1 / res, 0, -size / (2 * res)], [0, -1 / res, 0.5 + size / (2 * res)], [0, 0, 1]]
    )
    rotate = np.array([[c, -s, 0.5 * s], [s, c, (1 - c) / 2], [0, 0, 1]])
    lens = np.array([[np.cos(tilt), 0, 0], [0, 1 + q / 2, 0], [0, q, 1 - q / 2]])
    source = np.array([[p.height_px, 0, p.left], [0, -p.height_px, p.top + p.height_px], [0, 0, 1]])
    matrix = source @ lens @ rotate @ crop
    im = Image.fromarray(mask.astype(np.uint8) * 255)
    pic = im.transform(
        (size, size),
        Image.Transform.PERSPECTIVE,
        (matrix / matrix[2, 2]).ravel()[:8],
        Image.Resampling.BILINEAR,
    )
    return from_mask(np.asarray(pic.filter(ImageFilter.GaussianBlur(1.05))) >= threshold)


def pair(views, seed):
    rng = np.random.default_rng(seed)
    theta = rng.uniform(-0.34, 0.34)
    h_d = rng.uniform(0.46, 1.05)
    res = int(rng.integers(275, 590))
    roll = rng.uniform(-0.052, 0.052)
    threshold = rng.uniform(68, 187)
    result = []
    for view in views:
        result.append(
            photo(
                view,
                theta + rng.normal(0, 0.037),
                h_d,
                roll + rng.normal(0, 0.016),
                res,
                threshold + rng.normal(0, 14),
            )
        )
    return result


def run():
    rows, ids, dev = split_train()
    d = load()
    np.testing.assert_array_equal(d["ids"], ids)
    np.testing.assert_array_equal(d["dev"], dev)
    cases = [row for row, held in zip(rows, dev, strict=True) if held]
    h, w, y = [d[k][dev] for k in ("h", "w", "y")]
    model = estimator.load("dev")
    pred = np.full((2, 2, len(cases), 3), np.nan)
    inputs = []
    failures = raised = 0
    for i, row in enumerate(tqdm(cases, mininterval=30)):
        views = [read_view(path, "mask") for path in (row.front, row.side)]
        try:
            a, b = [v.profile for v in pair(views, MASK_SEED + i)]
            obs = observe(a, b)
            obs.validate_pair()
        except ValueError:
            failures += 1
            continue
        if "raised" in obs.flags:
            raised += 1
            continue
        inputs.append((i, [pack(a), pack(b)], [a.facing, b.facing]))
    selected, p, f = map(np.stack, zip(*inputs, strict=True))
    pred[:, :, selected] = np.stack(profile_predictions(model, p, f, h[selected], w[selected]))
    result = {
        "seed": MASK_SEED,
        "invalid": failures,
        "raised": raised,
        "candidate_sha256": model.digest,
    }
    for k, name in enumerate(MODES):
        result[name] = compare(ids[dev], y[:, :3], *pred[:, k])
    write_report(directory() / "tight-optics-dev.json", result)


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        run()
