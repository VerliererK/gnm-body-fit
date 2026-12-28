"""NHR 縮圖前景測試。兩種演算法共用每張圖片的同一次 ONNX 輸出。"""

import argparse
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image
from tqdm import tqdm

from gnm_datasets import DATA
from gnm_nhr_eval import ARCHIVES, LICENSE, SOURCE, first_frame, get_chunks
from gnm_paths import output_dir
from gnm_photos import FIXED, MATTING, from_mask, matte_mask, predict_matte, read_image

SIZES = (320, 480, 640, 800)


def resize(photo, reference, side):
    """Resize before network inference. BOX approximates pixel area for the reference."""
    image = read_image(io.BytesIO(photo))
    with Image.open(io.BytesIO(reference), formats=["JPEG"]) as mask:
        if image.size != mask.size:
            raise ValueError("實拍和前景檔案尺寸不一致。")
        image.thumbnail((side, side), resample=Image.Resampling.LANCZOS)
        target = np.asarray(mask.convert("L").resize(image.size, Image.Resampling.BOX)) >= 128
    return image, target


def metrics(predicted, target):
    if predicted.shape != target.shape or target.ndim != 2 or not np.any(target):
        raise ValueError("需要同尺寸、具有效前景的遮罩。")
    overlap = np.count_nonzero(predicted & target)
    union = np.count_nonzero(predicted | target)
    area = int(target.sum())
    try:
        flags = from_mask(predicted, "ppmattingv2").profile.flags
        silent = not bool({"cropped", "edges"}.intersection(flags))
        rejected = False
    except ValueError:
        silent, rejected = False, True
    touches = bool(target[[0, -1]].any() or target[:, [0, -1]].any())
    return {
        "iou": overlap / union,
        "recall": overlap / area,
        "area_bias_pct": 100 * (int(predicted.sum()) / area - 1),
        "row_width_mae_px": float(abs(predicted.sum(1) - target.sum(1)).mean()),
        "border_contact": touches,
        "unnoticed_contact": touches and silent,
        "rejected": rejected,
    }


def evaluate(photo, target):
    raw = predict_matte(photo)
    return {
        key: metrics(np.asarray(matte_mask(raw, photo, method)) >= 128, target)
        for key, method in (("fixed", FIXED), ("adaptive", MATTING))
    }


def summarize(rows):
    if not rows:
        raise ValueError("至少需要一對影像。")
    data = {"photos": len(rows)}
    for key in ("fixed", "adaptive"):
        out = {}
        for name in ("iou", "recall", "row_width_mae_px", "area_bias_pct"):
            out[name] = float(np.mean([row[key][name] for row in rows]))
        for name in ("border_contact", "unnoticed_contact", "rejected"):
            out[name] = sum(int(row[key][name]) for row in rows)
        out["p10_iou"] = float(np.quantile([row[key]["iou"] for row in rows], 0.10))
        data[key] = out
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--download", action="store_true", help="依 NHR 原始條款取用三組首幀。")
    p.add_argument("--limit", type=int, help="每段影片的前 N 個視角，另存 smoke。")
    args = p.parse_args()
    if args.limit is not None and args.limit < 1:
        p.error("--limit 須為正整數。")
    frames = {
        name: first_frame(get_chunks(args.data / "nhr", name, args.download), name)[: args.limit]
        for name in ARCHIVES
    }
    report = {
        "source": SOURCE,
        "license": LICENSE,
        "protocol": "NHR frame 0. LANCZOS photo / BOX mask + threshold 128. PP-MattingV2 shared, before connected component cleanup. No girth labels.",
        "development": ["sport_1"],
        "evaluation": ["sport_2", "sport_3"],
        "fixed": FIXED,
        "adaptive": MATTING,
        "sizes": {},
    }
    for size in SIZES:
        group = report["sizes"][str(size)] = {}
        pooled = []
        for name, views in frames.items():
            rows = [
                evaluate(*resize(a, b, size))
                for a, b in tqdm(views, desc=f"{size} {name}", mininterval=40)
            ]
            group[name] = summarize(rows)
            if name in report["evaluation"]:
                pooled.extend(rows)
        group["evaluation"] = summarize(pooled)
        print(size, group["evaluation"], flush=True)
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("resolution_smoke.json" if args.limit else "resolution.json")
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(dest)


if __name__ == "__main__":
    main()
