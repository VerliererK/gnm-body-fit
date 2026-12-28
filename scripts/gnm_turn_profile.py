"""Compare front and back surface depth excursions in independent turns."""

import argparse
import hashlib
import io
import json
from collections import defaultdict

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import DATA
from gnm_envelope import RATIOS, eligible, facing, sections
from gnm_envelope_eval import METHODS, difference, model_group, write
from gnm_predict import MODEL_PATH
from gnm_refine import VERSION
from gnm_texel import SHA256, get_archive, selected_files
from gnm_texel_repeat import ARCHIVE, HEIGHT, REPEATS, prepare, recordings, side_cost, tags
from gnm_texel_sections import portal_scan
from gnm_turn_widths import BAND, SCALE, held_out, median_observations, part1_frames, xyz

KEYS = ("front", "back", "profile", "detrended_front", "detrended_back", "detrended_profile")


def planes(blob, lens):
    """Near surface of the central torso. Each frame has an unknown depth origin."""
    _, x, y, z = xyz(blob, lens)
    low, top = np.percentile(y, [0.01, 99.99])
    h = top - low
    out = np.full(len(RATIOS), np.nan)
    if not 1200 < h < 2300:
        return out
    # body centre robust to x motion; only retain central 0.15 × body height
    middle = x[(y > low + 0.50 * h) & (y < low + 0.72 * h)]
    if not len(middle):
        return out
    centre = np.median(middle)
    for i, r in enumerate(RATIOS):
        keep = (abs(x - centre) < 0.075 * h) & (abs(y - (low + r * h)) < BAND)
        vals = z[keep]
        if len(vals) < 30:
            continue
        out[i] = -np.quantile(vals, 0.025) * SCALE / h
    if not eligible(np.isfinite(out)):
        return out * np.nan
    return out - np.nanmean(out)


def view_group(frames):
    times = sorted(frames)
    n = len(times)
    if n < 80:
        raise ValueError
    # Width from the shoulder span and legs; no numeric depth and no measurement labels.
    indices = np.unique(np.rint(np.linspace(0.325, 0.675, 29) * (n - 1)).astype(int))
    scores = []
    for i in indices:
        with Image.open(io.BytesIO(frames[times[i]]), formats=["PNG"]) as frame:
            scores.append(side_cost(np.asarray(frame) > 0))
    valid = np.isfinite(scores)
    if not valid.any():
        raise ValueError
    best = indices[np.argmax(np.where(valid, scores, -np.inf))]
    return times[:3] + times[-3:], times[best - 2 : best + 3]


def observe(frames, lens):
    result = []
    for selected in view_group(frames):
        curves = np.array([planes(frames[i], lens) for i in selected])
        m = median_observations(curves)
        m[np.isfinite(curves).sum(axis=0) < 2] = np.nan
        result.append(m)
    return np.stack(result, axis=1)


def score(est, obs):
    ok = np.isfinite(est).all(1) & np.isfinite(obs).all(1)
    if not eligible(ok):
        return None
    diff = est[ok] - obs[ok]
    diff -= np.mean(diff, axis=0)
    t = RATIOS[ok] - RATIOS[ok].mean()
    lin = diff - t[:, None] * (t @ diff / (t @ t))
    return np.r_[abs(diff).mean(0), abs(diff).mean(), abs(lin).mean(0), abs(lin).mean()]


def part1():
    file = get_archive(DATA / "texel", False)
    p = selected_files(file, scan_reference=True)
    summary = []
    for subject, frames in part1_frames(file):
        key = f"Part1/{subject}/"
        tags(p[key + "person.scan.xml"])
        lens = json.loads(p[key + "params.json"])["params"]["intrinsics"]
        curve = observe(frames, lens)
        raw = portal_scan(p, subject)
        v, f = raw.vertices, raw.faces
        axis = facing(v, f, align=True)
        assert axis is not None
        h = np.ptp(v[:, 1])
        ref = sections(v, f, h, reference=True, axes=axis)
        orig = ref[:, [7, 19]] * SCALE / h
        direct = score(orig, curve)
        rev = score(orig, curve[:, ::-1])
        summary.append(np.stack([direct, rev]))
    summary = np.stack(summary)
    return {
        "people": len(summary),
        "mae_mm": metrics(summary[:, 0].mean(0)),
        "swapped_mae_mm": metrics(summary[:, 1].mean(0)),
        "correct_smaller": dict(
            zip(KEYS, (summary[:, 0] < summary[:, 1]).sum(0).tolist(), strict=True)
        ),
    }


def metrics(columns):
    return dict(zip(KEYS, columns.tolist(), strict=True))


def summarize(groups):
    scores = []
    turns = 0
    changed = 0
    change = 0.0
    made = 0
    for trials in groups:
        if set(trials) != set(range(REPEATS)):
            raise ValueError("需要完整五次轉身。")
        sensors = [trials[i][1] for i in range(REPEATS)]
        matches = []
        for idx in range(REPEATS):
            output, _ = trials[idx]
            if output is None:
                continue
            made += 1
            models, meta = output
            other = held_out(sensors, idx, separate=True)
            common = np.isfinite(models).all(axis=(0, 2))
            other[~common] = np.nan
            if not eligible(np.isfinite(other).all(1)):
                continue
            curves = models[:, :, [7, 19]] * (SCALE / (HEIGHT / 100))
            matches.append(np.stack([score(curve, other) for curve in curves]))
            turns += 1
            changed += meta["applied"]
            change = max(change, meta.get("max_size_change_mm", 0.0))
        if matches:
            scores.append(np.mean(matches, axis=0))
    arr = np.stack(scores)
    delta = arr[:, 2] - arr[:, 3]
    return {
        "people": len(groups),
        "turns": len(groups) * REPEATS,
        "built": made,
        "scored_people": len(arr),
        "scored_turns": turns,
        "applied_turns": changed,
        "max_size_change_mm": change,
        "mae_mm": {key: metrics(col) for key, col in zip(METHODS, arr.mean(0), strict=True)},
        "calibrated_minus_refined": {
            key: difference(d) for key, d in zip(KEYS, delta.T, strict=True)
        },
    }


def part2(limit):
    path = get_archive(DATA / "texel", False, **ARCHIVE)
    data = defaultdict(dict)
    cloth = {}
    for key, meta, frames in tqdm(
        recordings(path), total=(limit or 42) * REPEATS, desc="Free Fusion", mininterval=30
    ):
        person, idx, clothes, views, _ = prepare(key, meta, frames)
        if idx in data[person] or cloth.setdefault(person, clothes) != clothes:
            raise ValueError("轉身重複或衣物不一致。")
        try:
            result = model_group(*views, HEIGHT)
        except ValueError:
            result = None
        # Native depth values are only read for scoring, after the two binary views were fit.
        lens = json.loads(meta["params.json"])["params"]["intrinsics"]
        data[person][idx] = result, observe(frames, lens)
        if limit and len(data) >= limit and all(len(d) == REPEATS for d in data.values()):
            break
    return {
        kind: summarize([d for k, d in data.items() if cloth[k] == kind])
        for kind in sorted(set(cloth.values()))
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and not 1 <= args.limit <= 42:
        parser.error("--limit 介於 1 至 42。")
    with threadpool_limits(limits=1, user_api="blas"):
        checks = part1()
        print("Portal MX", checks, flush=True)
        study = part2(args.limit)
    report = {
        "version": VERSION,
        "archive_sha256": [SHA256, ARCHIVE["sha256"]],
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "height_mm": SCALE,
        "ratios": RATIOS.tolist(),
        "band_mm": BAND,
        "part1": checks,
        "part2": study,
    }
    write("envelope_turns", report, smoke=args.limit is not None)
    for kind, row in study.items():
        print(kind, row["scored_people"], row["applied_turns"], row["mae_mm"])
