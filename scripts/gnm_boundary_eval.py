"""用 NOMO 既有渲染、NHR 實拍測試去背複核位置。局部置換僅限研究評分。"""

import argparse
import hashlib
import io
import json
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval
from gnm_boundary import SETTINGS, candidates, waist_window
from gnm_datasets import CIRC, DATA
from gnm_nhr_eval import SOURCE, first_frame, get_chunks
from gnm_nomo import DOI, MEASURES, get_files
from gnm_paths import output_dir
from gnm_photos import MATTING, from_mask, read_image, read_view, view_from_image
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_rendered import CONDITIONS, files, paths
from gnm_rendered_tape import cohorts

MODES = ("original", "waist", "focus")
SITES = (*CIRC, "natural_waist")
HEIGHT = 170.0
NHR = ("sport_2", "sport_3")
PROTOCOL = "Torso review v1. One equal-sized window per image. Both views. No weight."


def windows(view):
    boxes = candidates(view.profile, view.mask.shape)
    fixed = waist_window(view.profile, boxes)
    return {"waist": fixed, "focus": view.boundary_box}


def region(box):
    x, y, width, height = box
    return np.s_[y : y + height, x : x + width]


def location(view, reference):
    """Fraction of all disagreement pixels in this image that fall inside each box."""
    if reference.shape != view.mask.shape:
        raise ValueError("去背實驗兩張圖的解析度不一致。")
    if view.boundary_box is None:
        return None
    boxes = windows(view)
    errors = view.mask ^ reference
    count = int(errors.sum())
    return {
        "any_error": count > 0,
        **{k: int(errors[region(v)].sum()) / max(count, 1) for k, v in boxes.items()},
    }


def replace_pixels(view, reference, box):
    """Use the reference inside the selected region. Apply normal component cleanup."""
    mask = view.mask.copy()
    if box is not None:
        area = region(box)
        mask[area] = reference[area]
    return from_mask(mask, source="edited")


def fit_pair(views, height):
    fit = reconstruct(*views, height).fit
    return {k: 100 * fit.measurements[k] for k in SITES}


def projected(job):
    """No reference measurements or identifiers enter the reproduction of the fits."""
    folder, key, height = job
    ref = [read_view(p, mode="mask") for p in paths(folder, key, "silh")]
    result = {"normalized": fit_pair(ref, HEIGHT), "recorded": fit_pair(ref, height)}
    for condition in CONDITIONS[1:]:
        photos = [
            view_from_image(read_image(p), "photo", review=True)
            for p in paths(folder, key, condition)
        ]
        boxes = list(map(windows, photos))
        record = result[condition] = {
            "locations": [location(v, r.mask) for v, r in zip(photos, ref, strict=True)]
        }
        for mode in MODES:
            try:
                views = photos
                if mode != "original":
                    views = [
                        replace_pixels(v, r.mask, box[mode])
                        for v, r, box in zip(photos, ref, boxes, strict=True)
                    ]
                record[mode] = {
                    "normalized": fit_pair(views, HEIGHT),
                    "recorded": fit_pair(views, height),
                }
            except ValueError:
                record[mode] = None
    return result


def photo(job):
    rgb, target = job
    try:
        view = view_from_image(read_image(io.BytesIO(rgb)), "photo", review=True)
    except ValueError:
        return False
    with Image.open(io.BytesIO(target), formats=["JPEG"]) as mask:
        reference = np.asarray(mask.convert("L")) >= 128
    return location(view, reference)


def pixels(rows):
    usable = [z for z in rows if isinstance(z, dict)]
    nonzero = [z for z in usable if z["any_error"]]
    result = {
        "images": len(rows),
        "rejected": sum(z is False for z in rows),
        "located": len(usable),
        "with_errors": len(nonzero),
    }
    if nonzero:
        fixed, focus = (np.array([z[k] for z in nonzero]) for k in MODES[1:])
        result.update(
            waist_pct=float(fixed.mean() * 100),
            focus_pct=float(focus.mean() * 100),
            more=int((focus > fixed).sum()),
            less=int((focus < fixed).sum()),
            equal=int((focus == fixed).sum()),
        )
    return result


def summarize_modes(records):
    """Each row is one paired person's mean absolute error over three sites."""
    values = np.asarray(records, dtype=float)
    if values.ndim != 2 or values.shape[1] != len(MODES) or not np.isfinite(values).all():
        raise ValueError("比較需要三組完整誤差。")
    out = {"people": len(values)}
    out["mae_cm"] = dict(zip(MODES, values.mean(axis=0).tolist(), strict=True))
    for i, key in enumerate(MODES[:2]):
        diff = values[:, i] - values[:, 2]
        out[key + "_minus_focus"] = {
            "mean_cm": float(diff.mean()),
            "ci95_cm": _interval(diff),
            "smaller": int((diff > 1e-9).sum()),
            "larger": int((diff < -1e-9).sum()),
            "tied": int((abs(diff) <= 1e-9).sum()),
        }
    return out


def score_nominal(rows, labels):
    """Compare to a mask-built fit, then independently to the scanner's labels.

    The label mapping is used only in the parent process after fitting. The
    original rendered views and the two backgrounds are paired by person.
    """
    detail, pooled, paired = {}, [], []
    for cond in CONDITIONS[1:]:
        entries = [r[cond] for r in rows]
        total = {
            "success": {k: sum(e[k] is not None for e in entries) for k in MODES},
            "location": pixels([loc for e in entries for loc in e["locations"]]),
        }
        errors, measured = [], {g: [] for g in MEASURES}
        for r, (group, target), item in zip(rows, labels, entries, strict=True):
            if any(item[k] is None for k in MODES):
                errors.append(None)
                continue
            errors.append(
                [
                    float(
                        np.mean([abs(item[m]["normalized"][k] - r["normalized"][k]) for k in CIRC])
                    )
                    for m in MODES
                ]
            )
            if all(np.isfinite(target.get(k, np.nan)) for k in MEASURES[group]):
                measured[group].append(
                    [
                        float(
                            np.mean(
                                [abs(item[m]["recorded"][k] - target[k]) for k in MEASURES[group]]
                            )
                        )
                        for m in MODES
                    ]
                )
        total["normalized"] = summarize_modes([e for e in errors if e is not None])
        total["scan"] = {g: summarize_modes(values) for g, values in measured.items() if values}
        detail[cond] = total
        pooled.append(errors)
    for both in zip(*pooled, strict=True):
        if all(e is not None for e in both):
            paired.append(np.mean(both, axis=0))
    detail["combined"] = summarize_modes(paired)
    # The original mask score is an independent label / units check.
    detail["source_mae_cm"] = {}
    for group, sites in MEASURES.items():
        errors = [
            np.mean([abs(r["recorded"][k] - t[k]) for k in sites])
            for r, (g, t) in zip(rows, labels, strict=True)
            if g == group and all(np.isfinite(t.get(k, np.nan)) for k in sites)
        ]
        if errors:
            detail["source_mae_cm"][group] = float(np.mean(errors))
    detail["images_per_person"] = 4
    detail["people"] = len(rows)
    return detail


def evaluate(root, pool, limit=None):
    get_files(root / "nomo", False, labels_only=True)
    folder = root / "nomo" / "rgb"
    records = files(folder)
    groups = cohorts(root / "nomo", records, limit)
    jobs, labels = [], []
    for group, modes in groups.items():
        for sample in modes["silh"]:
            jobs.append((folder, sample.subject, sample.height))
            labels.append((group, sample.target))
    photos = {}
    for name in NHR:
        inputs = first_frame(get_chunks(root / "nhr", name), name)[:limit]
        photos[name] = list(
            tqdm(pool.imap(photo, inputs), total=len(inputs), desc=name, mininterval=30)
        )
    nhr = {name: pixels(batch) for name, batch in photos.items()}
    nhr["all"] = pixels([row for batch in photos.values() for row in batch])
    print("NHR", nhr, flush=True)
    rows = list(tqdm(pool.imap(projected, jobs), total=len(jobs), desc="NOMO", mininterval=40))
    return {
        "protocol": PROTOCOL,
        "sources": [DOI, SOURCE],
        "matting": MATTING,
        "settings": SETTINGS,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "normalized_height_cm": HEIGHT,
        "nhr": nhr,
        "nomo": score_nominal(rows, labels),
    }


def save_report(report, limit=None):
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / ("boundary_smoke.json" if limit else "boundary.json")
    with TemporaryDirectory(dir=folder) as tmp:
        p = Path(tmp) / dest.name
        p.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        p.replace(dest)
    print(dest)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int, help="各組前 N 筆，另存 smoke")
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        p.error("--workers、--limit 須大於 0")
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        report = evaluate(args.data, pool, args.limit)
    save_report(report, args.limit)


if __name__ == "__main__":
    main()
