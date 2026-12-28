"""真人彩照的鏡像、重編碼和縮圖敏感度。只寫彙總，不輸出影像或個人資料。"""

import argparse
import hashlib
import io
import json
from importlib.metadata import version
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, features
from pillow_heif import libheif_info
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _cases, _interval
from gnm_comfi_data import MANIFEST_SHA256, SOURCE, VIEWS, decode_frame, inputs, manifest, prepare
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import MATTING, from_mask, read_image, view_from_image
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

PROTOCOL = (
    "Both views together, normalized source RGB, versus original mesh. One pair per person. v1"
)
MODES = ("height", "height_weight")
ENCODE = {
    "jpeg90": ("JPEG", 90, None),
    "jpeg70": ("JPEG", 70, None),
    "jpeg640": ("JPEG", 70, 640),
    "jpeg480": ("JPEG", 70, 480),
    "heif85": ("HEIF", 85, None),
}
CHANGES = ("mirror_mask", "mirror", *ENCODE)
SOURCE_MODE = "original"
TRIALS = (SOURCE_MODE, *CHANGES)


def convert(photo, name):
    """Work on the already oriented, size-capped RGB. Always decode through the normal reader."""
    if name == "mirror":
        return photo.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    fmt, quality, side = ENCODE[name]
    source = photo.copy()
    if side is not None:
        source.thumbnail((side, side), Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    args = {"subsampling": 2} if fmt == "JPEG" else {}
    source.save(stream, fmt, quality=quality, **args)
    stream.seek(0)
    return read_image(stream).convert("RGB")


def estimate(views, height, weight):
    measurements = []
    for kg in (None, weight):
        fit = reconstruct(*views, height, kg).fit
        measurements.append([float(fit.measurements[key] * 100) for key in CIRC])
    return measurements


def case(job):
    """No IDs, reference sizes, comparison numbers or extra images enter reconstruction."""
    photos, height, weight = job
    raw = [read_image(io.BytesIO(x) if isinstance(x, bytes) else x).convert("RGB") for x in photos]
    original = None
    results = {}
    for name in TRIALS:
        # Encoding and I/O failures are not rejections of people's photos.
        if name != "mirror_mask":
            images = raw if name == SOURCE_MODE else [convert(im, name) for im in raw]
        try:
            if name == "mirror_mask":
                if original is None:
                    results[name] = None
                    continue
                views = [from_mask(v.mask[:, ::-1]) for v in original]
            else:
                views = [view_from_image(im) for im in images]
                if any(v.source != "ppmattingv2" for v in views):
                    raise RuntimeError("實拍應走自動去背路徑。")
                if name == SOURCE_MODE:
                    original = views
            results[name] = estimate(views, height, weight)
        except ValueError:
            results[name] = None
    return results


def movement(values):
    """Each person contributes just once. Quantiles are on that person's mean |change|."""
    values = np.asarray(values, float)
    if (
        values.ndim != 2
        or not len(values)
        or values.shape[1] != len(CIRC)
        or not np.isfinite(values).all()
    ):
        raise ValueError("三圍變化需要相同人、各三個有效值。")
    per_person = abs(values).mean(axis=1)

    def sites(row):
        return dict(zip(CIRC, row.tolist(), strict=True))

    return {
        "people": len(values),
        "absolute_cm": sites(abs(values).mean(0)),
        "signed_cm": sites(values.mean(0)),
        "mean_cm": float(per_person.mean()),
        "ci95_cm": _interval(per_person),
        "median_cm": float(np.median(per_person)),
        "p90_cm": float(np.quantile(per_person, 0.90)),
        "over_2_cm": int((per_person > 2).sum()),
        "any_over_2_cm": int((abs(values).max(1) > 2).sum()),
    }


def score(before, after, labels):
    """A change in a prediction is not evidence of a change in accuracy."""
    ok = np.isfinite(labels).all(1)
    if not ok.any():
        return None
    a = abs(before[ok] - labels[ok]).mean(1)
    b = abs(after[ok] - labels[ok]).mean(1)
    d = a - b
    return {
        "people": len(d),
        "original_mae_cm": float(a.mean()),
        "changed_mae_cm": float(b.mean()),
        "improvement_cm": float(d.mean()),
        "ci95_cm": _interval(d),
        "better": int((d > 1e-9).sum()),
        "worse": int((d < -1e-9).sum()),
        "tied": int((abs(d) <= 1e-9).sum()),
    }


def summarize(rows, labels=None):
    if not rows:
        raise ValueError("缺少實拍雙照。")
    base = SOURCE_MODE
    counts = {k: sum(r[k] is not None for r in rows) for k in TRIALS}
    ids = [j for j, row in enumerate(rows) if all(row[k] is not None for k in TRIALS)]
    out = {
        "pairs": len(rows),
        "success": counts,
        "common": len(ids),
        "changes": {},
    }
    if labels is not None and np.shape(labels) != (len(rows), 3):
        raise ValueError("每對影像需要對應的三圍欄位。")
    # Count losses and gains for each setting, but use the same people in
    # every comparison. An easier subset must not make a change look better.
    for name in CHANGES:
        both = sum(r[base] is not None and r[name] is not None for r in rows)
        paired = out["changes"][name] = {
            "accepted_both": both,
            "lost": counts[base] - both,
            "gained": counts[name] - both,
        }
        if not ids:
            continue
        for i, mode in enumerate(MODES):
            original = np.asarray([rows[j][base][i] for j in ids])
            altered = np.asarray([rows[j][name][i] for j in ids])
            record = paired[mode] = movement(altered - original)
            if labels is not None:
                record["against_labels"] = score(original, altered, np.asarray(labels)[ids])
    return out


def evaluate(root, workers, limit=None):
    base = root / "comfi"
    plan = manifest()
    prepare(base, plan)
    cases = list(plan["cases"].items())[:limit]
    rgb = list(_cases("rgb", root))[:limit]

    def videos():
        for person, row in cases:
            pair = tuple(decode_frame(base / person / k, row[k]["frame"]) for k in VIEWS)
            yield pair, *inputs(base, person)

    other = (((s.front, s.side), s.height, s.weight) for s in rgb)
    sets = (("comfi", videos(), len(cases)), ("rgb", other, len(rgb)))
    results = {}
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        for key, jobs, n in sets:
            results[key] = list(tqdm(pool.imap(case, jobs), total=n, desc=key, mininterval=30))
            print(
                key,
                {name: sum(r[name] is not None for r in results[key]) for name in TRIALS},
                flush=True,
            )
    labels = np.array([[r.target[k] for k in CIRC] for r in rgb])
    heif = libheif_info()
    return {
        "protocol": PROTOCOL,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "matting": MATTING,
        "comfi_source": SOURCE,
        "manifest_sha256": MANIFEST_SHA256,
        "sites": list(CIRC),
        "encoders": ENCODE,
        "versions": {
            "pillow": version("pillow"),
            "pillow-heif": version("pillow-heif"),
            "libjpeg": features.version("jpg"),
            "libheif": heif["libheif"],
            "heif_encoder": heif["HEIF"],
        },
        "comfi": summarize(results["comfi"]),
        "rgb": summarize(results["rgb"], labels),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int, help="各資料集前 N 人，另存 smoke")
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        p.error("--workers 和 --limit 須為正整數")
    report = evaluate(args.data, args.workers, args.limit)
    dest = output_dir("evaluation") / "photo"
    dest.mkdir(exist_ok=True)
    name = "photo_changes_smoke.json" if args.limit else "photo_changes.json"
    with TemporaryDirectory(dir=dest) as tmp:
        staged = Path(tmp) / name
        staged.write_text(
            json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        staged.replace(dest / name)
    print(dest / name)


if __name__ == "__main__":
    main()
