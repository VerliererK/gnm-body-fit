"""COMFI 全尺寸實拍。一次修改一張 RGB 的局部區域，重做去背與建模。

只以原先的剪影定位編輯區域。沒有臉孔辨識或人體實測三圍。僅公布彙總。
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import ImageFilter
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES
from gnm_comfi_data import (
    MANIFEST_SHA256,
    VIEWS,
    decode_frame,
    inputs,
    manifest,
    prepare,
)
from gnm_coverage import (
    coverage_flags,
    detector_settings,
    load_detector,
)
from gnm_coverage_eval import predict
from gnm_datasets import DATA
from gnm_paths import output_dir
from gnm_photos import MATTING, read_image, view_from_image
from gnm_predict import MODEL_PATH

PROTOCOL = "COMFI fixed frames. One RGB edited at a time. Blur interior, gray upper 14% or lower 8%. Relative to unmodified. v1"
STYLES = ("interior_blur", "head", "feet")
LOSS = 0.04


def simulate(image, original, style):
    """Rectangles are deterministic, in fractions of original apparent height."""
    profile = original.profile
    top_px = profile.top
    h = profile.height_px
    top, bottom = {
        "interior_blur": (0.025, 0.11),
        "head": (0, 0.14),
        "feet": (0.92, 1),
    }[style]
    a = top_px + round(top * h)
    b = top_px + round(bottom * h)
    y, x = np.nonzero(original.mask[a:b])
    if len(y) == 0:
        raise ValueError("原始剪影在測試位置沒有前景。")
    modified = image.copy()
    if style == "interior_blur":
        half = 0.038 * h
        center = np.median(x)
        box = (max(round(center - half), 0), a, min(round(center + half), image.width), b)
        blurred = image.crop(box).filter(ImageFilter.GaussianBlur(0.022 * h))
        modified.paste(blurred, box)
    else:
        margin = round(0.025 * h)
        x1 = max(0, int(x.min()) - margin)
        x2 = min(image.width, int(x.max()) + 1 + margin)
        y1 = max(a - margin, 0) if style == "head" else a
        y2 = min(image.height, b + margin) if style == "feet" else b
        modified.paste((128, 128, 128), (x1, y1, x2, y2))
    return modified


def shift(original, edited, style):
    """Fraction of original apparent height lost at the edited end."""
    if style == "feet":
        return (
            (original.top + original.height_px) - (edited.top + edited.height_px)
        ) / original.height_px
    return (edited.top - original.top) / original.height_px


def evaluate(folder, person, spec):
    # This study never reads motion-capture tracks. No tape labels in COMFI.
    height, weight = inputs(folder, person)
    images = [
        read_image(io.BytesIO(decode_frame(folder / person / key, spec[key]["frame"]))).convert(
            "RGB"
        )
        for key in VIEWS
    ]
    orig = [view_from_image(im, "photo") for im in images]
    base = predict(orig, height, weight)
    if base is None:
        raise ValueError("原始版本建模失敗，無法做配對比較。")
    rows = []
    for i, which in enumerate(("front", "side")):
        view = orig[i]
        notices = coverage_flags(view, which)
        for style in STYLES:
            image = simulate(images[i], view, style)
            row = {
                "view": which,
                "style": style,
                "original": bool(notices),
                "shift": None,
                "hit": False,
                "change": None,
            }
            rows.append(row)
            try:
                edited = view_from_image(image, "photo")
            except ValueError:
                continue
            row["shift"] = shift(view.profile, edited.profile, style)
            end = "feet" if style == "feet" else "head"
            row["hit"] = which + "_" + end in coverage_flags(edited, which)
            pair = orig.copy()
            pair[i] = edited
            trial = predict(pair, height, weight)
            if trial is not None:
                row["change"] = np.abs(base - trial).mean(axis=1)
    return rows


def stats(rows):
    usable = [r for r in rows if r["shift"] is not None]
    severe = [r for r in usable if r["shift"] >= LOSS]
    matched = [r["change"] for r in usable if r["change"] is not None]
    return {
        "views": len(rows),
        "valid_masks": len(usable),
        "matched_fits": len(matched),
        "mean_end_loss_pct": float(100 * np.mean([r["shift"] for r in usable])) if usable else None,
        "at_least_4pct": len(severe),
        "detected": sum(r["hit"] for r in severe),
        "total_alerts": sum(r["hit"] for r in usable),
        "mean_absolute_change_cm": dict(zip(MODES, np.mean(matched, axis=0).tolist(), strict=True))
        if matched
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="取得固定的公開 COMFI 影片片段和身高、體重資料。"
    )
    parser.add_argument("--limit", type=int, help="只用前 N 人另存 smoke。")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 需為正整數。")
    if load_detector() is None:
        parser.error("請先放入已驗證的頭腳提醒權重。")
    source = args.data / "comfi"
    plan = manifest()
    plan["cases"] = dict(list(plan["cases"].items())[: args.limit])
    prepare(source, plan, args.download)
    rows = []
    with threadpool_limits(limits=1):
        for person, spec in tqdm(plan["cases"].items(), mininterval=30):
            rows.extend(evaluate(source, person, spec))
    report = {
        "protocol": PROTOCOL,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "manifest_sha256": MANIFEST_SHA256,
        **detector_settings(),
        "matting": MATTING,
        "people": len(plan["cases"]),
        "unedited_alerts": sum(r["original"] for r in rows if r["style"] == STYLES[0]),
        "edits": {},
    }
    for style in STYLES:
        report["edits"][style] = {}
        for which in ("front", "side", "both"):
            sub = [
                r for r in rows if r["style"] == style and (which == "both" or r["view"] == which)
            ]
            report["edits"][style][which] = stats(sub)
        print(style, report["edits"][style]["both"])
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("coverage_photos_smoke.json" if args.limit else "coverage_photos.json")
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        stage.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
