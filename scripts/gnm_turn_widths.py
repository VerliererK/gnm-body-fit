"""同一人另四次轉身的深度觀測能否支持個人化截面？

Texel Part 2 的五次轉身輪流作為輸入，模型只見該次的兩張黑白前景。
另四次的深度值只供事後評分。以相對站高比較可見的軀幹寬度和深度，
沒有對人體三圍作推定。以 Part 1 的另一台 Portal MX 檢查代理量測本身。
"""

import argparse
import hashlib
import io
import json
import re
from itertools import groupby
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval
from gnm_datasets import DATA
from gnm_mesh_eval import section
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_side_gaps import preview_mask, side_gaps
from gnm_texel import FRAMES, SHA256, SOURCE, get_archive, selected_files
from gnm_texel_repeat import ARCHIVE, HEIGHT, REPEATS, prepare, recordings, side_cost, tags
from gnm_texel_sections import RATIOS, portal_scan, reference_sections

# Millimetres on a fixed 1.70 m figure, independent of each capture's actual stature.
SCALE = 10 * HEIGHT
CANDIDATES = np.linspace(0.1, 0.9, 65)
NEIGHBOURS = 2
BAND = 9.0
DIMS = ("front_width", "side_depth")
MODES = ("template", "geometry", "calibrated", "edits")
MIN_CLEAR_FRAMES = 2
MIN_OTHER_TURNS = 2


def xyz(blob, lens):
    """Unproject only the sensor returns on the largest foreground component (mm)."""
    with Image.open(io.BytesIO(blob), formats=["PNG"]) as src:
        depth = np.asarray(src)
    if depth.ndim != 2 or depth.dtype != np.uint16 or min(lens["fx"], lens["fy"]) <= 0:
        raise ValueError("需要原始 16-bit 深度影格與相機內參。")
    labels, n = ndimage.label(depth > 0, np.ones((3, 3), bool))
    if not n:
        raise ValueError("深度影像沒有有效前景。")
    component = np.argmax(np.bincount(labels.ravel())[1:]) + 1
    v, u = np.nonzero(labels == component)
    z = depth[v, u].astype(np.float64)
    lo, hi = np.percentile(z, [1, 99])
    ok = (z > lo - 75) & (z < hi + 75)
    u, v, z = u[ok], v[ok], z[ok]
    x = (u - lens["cx"]) * z / lens["fx"]
    y = (lens["cy"] - v) * z / lens["fy"]
    return u, x, y, z


def width_at(u, z, fx, side, *, separate=False):
    """Estimate the span between visible edges in a narrow physical horizontal band.

    Use a single robust depth at the two edges to backproject their image
    separation. The widest front run can include a touching arm. The separate
    analysis keeps only the widest middle run flanked by two visible arm runs.
    For a side view the arm often masks the middle of the torso. Only the
    outside edges are compared. They can include a protruding hand.
    """
    if len(u) < 12:
        return np.nan
    if not side:
        order = np.argsort(u)
        segments = np.split(order, np.flatnonzero(np.diff(u[order]) > 3) + 1)
        if separate:
            segments = [s for s in segments if len(s) >= 12 and np.ptp(u[s]) >= 3]
            if len(segments) != 3:
                return np.nan
            left, best, right = segments
            if np.ptp(u[best]) <= max(np.ptp(u[left]), np.ptp(u[right])):
                return np.nan
        else:
            best = max(segments, key=lambda sel: np.ptp(u[sel]) if len(sel) > 3 else 0)
        u, z = u[best], z[best]
    if len(u) < 12:
        return np.nan
    start, end = u.min(), u.max()
    edge = np.minimum(u - start, end - u) <= 3
    return (end - start + 1) * np.median(z[edge]) / fx


def frame_spans(blob, lens, side, *, separate=False):
    u, _, y, z = xyz(blob, lens)
    low, high = np.percentile(y, [0.01, 99.99])
    height = high - low
    if not (1200 < height < 2300):
        return np.full(len(RATIOS), np.nan)
    values = []
    for ratio in RATIOS:
        hit = abs(y - (low + ratio * height)) < BAND
        width = width_at(u[hit], z[hit], lens["fx"], side, separate=separate)
        values.append(width * SCALE / height if width >= 0.06 * height else np.nan)
    return np.asarray(values)


def median_observations(values):
    """Do not impute missing observations from a subject's prediction."""
    if not len(values):
        raise ValueError("沒有可用的轉身影格。")
    return np.ma.median(np.ma.masked_invalid(np.asarray(values)), axis=0).filled(np.nan)


def paired_spans(values, clear):
    """Return all visible spans and paired spans with independent arm visibility."""
    raw = np.stack([median_observations(v) for v in values], axis=1)
    paired = raw.copy()
    paired[:, 0] = median_observations(clear)
    keep = (np.isfinite(clear).sum(axis=0) >= MIN_CLEAR_FRAMES) & np.isfinite(paired).all(axis=1)
    paired[~keep] = np.nan
    return raw, paired


def observed(frames, lens):
    """Fixed beginning/end plus the most side-on frame in each half of a turn."""
    names = sorted(frames)
    if len(names) < 80:
        raise ValueError("轉身影格不足。")
    indices = np.unique(np.rint(CANDIDATES * (len(names) - 1)).astype(int))
    scores = []
    for i in indices:
        with Image.open(io.BytesIO(frames[names[i]]), formats=["PNG"]) as frame:
            scores.append(side_cost(np.asarray(frame) > 0))
    values = [[], []]
    clear = []
    for half in (0, 1):
        take = np.flatnonzero((indices >= 0.5 * len(names)) == half)
        best = take[np.argmin(np.asarray(scores)[take])]
        for side, index in enumerate((0 if half == 0 else len(names) - 1, indices[best])):
            start = max(0, index - NEIGHBOURS)
            stop = min(len(names), index + NEIGHBOURS + 1)
            for j in range(start, stop):
                blob = frames[names[j]]
                values[side].append(frame_spans(blob, lens, bool(side)))
                if not side:
                    clear.append(frame_spans(blob, lens, False, separate=True))
    return paired_spans(values, clear)


def mesh_spans(vertices):
    """No registration to the test observations. Only normalize by the mesh's own height."""
    h = np.ptp(vertices[:, 1])
    base = vertices[:, 1].min()
    return np.array(
        [section(vertices, body().surface, base + h * r)[1][[0, 6]] * SCALE / h for r in RATIOS]
    )


def estimates(front, side):
    """Each call receives only two binary views. No sensor depths, coefficients or labels."""
    out = {"template": mesh_spans(body().base)}
    for mode in MODES[1:]:
        try:
            v = side
            if mode == "edits":
                ranges = side_gaps(side)
                if not ranges:
                    out[mode] = out["calibrated"]
                    continue
                v = from_mask(preview_mask(side, ranges), "edited")
            mesh = reconstruct(front, v, HEIGHT, geometry_only=mode == "geometry").fit.vertices
            out[mode] = mesh_spans(mesh)
        except ValueError:
            out[mode] = None
    return out


def part1_frames(path):
    """Read one consenting adult at a time. Keep range images private."""
    import libarchive

    with libarchive.file_reader(str(path)) as archive:
        files = (
            item
            for item in archive
            if item.isfile and re.fullmatch(r"Part1/(?:Man|Woman)\d/frames/\d+\.png", item.pathname)
        )
        for name, group in groupby(files, lambda f: f.pathname.split("/")[1]):
            frames = {}
            for item in group:
                if not 0 < item.size <= 300000:
                    raise ValueError("深度影格大小有誤。")
                frames[int(Path(item.pathname).stem)] = b"".join(item.get_blocks())
            yield name, frames


def portal_comparison(path):
    """Development check: the Kinect is not an independent girth standard."""
    p = selected_files(path, scan_reference=True)
    results = {}
    for name, frames in tqdm(
        part1_frames(path), desc="Sensor vs Portal MX", total=len(FRAMES), mininterval=30
    ):
        prefix = f"Part1/{name}/"
        tags(p[prefix + "person.scan.xml"])
        lens = json.loads(p[prefix + "params.json"])["params"]["intrinsics"]
        mesh = portal_scan(p, name)
        gold = (
            np.array([s[1][[0, 6]] for s in reference_sections(mesh)])
            * SCALE
            / np.ptp(mesh.vertices[:, 1])
        )
        if name in results:
            raise ValueError("Part 1 影格順序有誤。")
        raw, clear = observed(frames, lens)
        results[name] = raw - gold, clear - gold
    if results.keys() != FRAMES.keys():
        raise ValueError("Part 1 影格不完整。")
    diffs, clear = map(np.stack, zip(*results.values(), strict=True))
    if not np.isfinite(diffs).all():
        raise ValueError("Part 1 缺少參考截面。")
    return {
        "people": len(diffs),
        "sensor_minus_scan": scores(diffs),
        "separated": paired_scores({"sensor_minus_scan": clear[:, None]}),
    }


def scores(diffs):
    d = np.asarray(diffs)
    if d.ndim != 3 or d.shape[1:] != (len(RATIOS), 2) or not len(d) or not np.isfinite(d).all():
        raise ValueError("需要每人五個截面的正側面差異。")
    return {
        k: {
            "mae_mm": float(np.mean(abs(col))),
            "bias_mm": float(np.mean(col)),
            "by_height_mae_mm": dict(
                zip(map(str, RATIOS), np.mean(abs(col), axis=0).tolist(), strict=True)
            ),
        }
        for k, col in zip(DIMS, d.transpose(2, 0, 1), strict=True)
    }


def held_out(values, index, *, separate=False):
    """Only use sensor returns from the other four turns. Never recycle the fitted trial."""
    if len(values) != REPEATS or not 0 <= index < REPEATS:
        raise ValueError("需要同一位成人的五次完整轉身。")
    excluded = [v for j, v in enumerate(values) if j != index]
    if separate:
        other = np.asarray(excluded, dtype=float)
        valid = np.isfinite(other).all(axis=-1)
        other[~valid] = np.nan
        ref = median_observations(other)
        ref[valid.sum(axis=0) < MIN_OTHER_TURNS] = np.nan
        return ref
    return median_observations(excluded)


def paired_scores(errors):
    """[subject, trial, height, dimension]. Equal subjects, then heights, then trials."""
    methods = list(errors)
    a = np.stack(list(errors.values()), axis=0)
    if a.ndim != 5 or a.shape[-2:] != (len(RATIOS), 2):
        raise ValueError("截面誤差的維度不符。")
    valid = np.isfinite(a).all(axis=(0, -1))
    counts = valid.sum(axis=1)
    common = np.where(valid[None, :, :, :, None], a, 0.0)
    subject = np.stack([np.abs(common), common], axis=-1).sum(axis=2)
    subject /= np.maximum(1, counts[None, :, :, None, None])

    def summarize_rows(rows, count):
        keep = count > 0
        info = {"people": int(keep.sum()), "turns": int(count.sum())}
        if not keep.any():
            return info
        for key, samples in zip(methods, rows[:, keep], strict=True):
            info[key] = {
                dim: {"mae_mm": float(mae), "bias_mm": float(bias)}
                for dim, (mae, bias) in zip(DIMS, samples.mean(axis=0), strict=True)
            }
            info[key]["mean_mae_mm"] = float(samples[..., 0].mean())
        return info

    levels = {str(h): summarize_rows(subject[:, :, j], counts[:, j]) for j, h in enumerate(RATIOS)}
    n = (counts > 0).sum(axis=1)
    pooled = subject.sum(axis=2) / np.maximum(1, n[None, :, None, None])
    overall = summarize_rows(pooled, valid.any(axis=2).sum(axis=1))
    overall["sections"] = int(counts.sum())
    if methods == list(MODES) and (n > 0).any():
        means = pooled[..., 0][:, n > 0].mean(axis=2)
        for i, j in ((0, 2), (1, 2), (2, 3)):
            delta = means[i] - means[j]
            overall[f"{methods[i]}_minus_{methods[j]}"] = {
                "mae_reduction_mm": float(delta.mean()),
                "ci95_mm": _interval(delta),
                "smaller": int(np.sum(delta > 1e-8)),
                "larger": int(np.sum(delta < -1e-8)),
            }
    return {"all": overall, "by_height": levels}


def separated_summary(people):
    """Matched methods at each level. Missing sections never count as zero error."""
    errors = {k: np.full((len(people), REPEATS, len(RATIOS), 2), np.nan) for k in MODES}
    for person, trials in enumerate(people):
        if set(trials) != set(range(REPEATS)):
            raise ValueError("受試者缺少轉身序號。")
        spans = [trials[i][1] for i in range(REPEATS)]
        for index, (predictions, _) in sorted(trials.items()):
            reference = held_out(spans, index, separate=True)
            for mode in MODES:
                if predictions[mode] is not None:
                    errors[mode][person, index] = predictions[mode] - reference
    return paired_scores(errors)


def summarize(people):
    raw = {mode: [] for mode in MODES}
    bias = {mode: [] for mode in MODES}
    count = 0
    missing = 0
    failed = dict.fromkeys(MODES, 0)
    for trials in people:
        if set(trials) != set(range(REPEATS)):
            raise ValueError("受試者缺少轉身序號。")
        spans = [trials[i][1] for i in range(REPEATS)]
        results = {key: [] for key in MODES}
        for index, (predictions, _) in sorted(trials.items()):
            reference = held_out(spans, index)
            for mode in MODES:
                failed[mode] += predictions[mode] is None
            if not np.isfinite(reference).all():
                missing += 1
                continue
            if any(predictions[k] is None for k in MODES):
                continue
            for mode in MODES:
                results[mode].append(predictions[mode] - reference)
            count += 1
        for mode, rows in results.items():
            if rows:
                raw[mode].append(np.mean(abs(np.stack(rows)), axis=0))
                bias[mode].append(np.mean(rows, axis=0))
    output = {
        "people": len(people),
        "turns": len(people) * REPEATS,
        "matched_turns": count,
        "matched_people": len(raw["template"]),
        "missing_reference": missing,
        "failures": failed,
    }
    if not count:
        return output
    for mode, x in raw.items():
        group = output[mode] = scores(x)
        for i, dim in enumerate(DIMS):
            group[dim]["bias_mm"] = float(np.mean(np.asarray(bias[mode])[:, :, i]))
        group["mean_mae_mm"] = float(np.mean(x))
    for a, b in (("template", "calibrated"), ("geometry", "calibrated"), ("calibrated", "edits")):
        change = np.mean(np.asarray(raw[a]) - np.asarray(raw[b]), axis=(1, 2))
        output[f"{a}_minus_{b}"] = {
            "mae_reduction_mm": float(np.mean(change)),
            "ci95_mm": _interval(change),
            "smaller": int(np.sum(change > 1e-8)),
            "larger": int(np.sum(change < -1e-8)),
        }
    return output


def assess(rows, limit=None):
    groups = {}
    for key, meta, frames in tqdm(
        rows, desc="Unseen turns", total=(limit or 42) * REPEATS, mininterval=40
    ):
        ident, trial, cloth, views, count = prepare(key, meta, frames)
        predictions = estimates(*views)
        lens = json.loads(meta["params.json"])["params"]["intrinsics"]
        spans = observed(frames, lens)
        trials = groups.setdefault((ident, cloth), {})
        if trial in trials:
            raise ValueError("重複的轉身序號。")
        trials[trial] = (predictions, spans)
        if limit and len(groups) == limit and all(len(g) == REPEATS for g in groups.values()):
            break
    if len(groups) != (limit or 42):
        raise ValueError("轉身資料人數不符。")
    kinds = sorted({k for _, k in groups})

    def analyze(kind, column):
        return [
            {i: (pred, obs[column]) for i, (pred, obs) in v.items()}
            for (_, k), v in groups.items()
            if k == kind
        ]

    return (
        {kind: summarize(analyze(kind, 0)) for kind in kinds},
        {kind: separated_summary(analyze(kind, 1)) for kind in kinds},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download",
        action="store_true",
        help="非商業研究。Texel Part 1 與 Part 2 合計約 1.12 GB。",
    )
    parser.add_argument("--limit", type=int, help="Part 2 前 N 人。另存 smoke。")
    args = parser.parse_args()
    if args.limit is not None and not 1 <= args.limit <= 42:
        parser.error("--limit 須為 1 至 42。")
    folder = args.data / "texel"
    with threadpool_limits(limits=1, user_api="blas"):
        dev = portal_comparison(get_archive(folder, args.download))
        result, clear = assess(
            recordings(get_archive(folder, args.download, **ARCHIVE)), args.limit
        )
    study = {
        "source": SOURCE,
        "license": "CC BY-NC 4.0",
        "archive_sha256": {"part1": SHA256, "part2": ARCHIVE["sha256"]},
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "protocol": "Other four turns only for depth scoring. Equal subject weights. No depth/weight input or girth labels.",
        "normalized_height_mm": SCALE,
        "ratios": RATIOS,
        "band_half_height_mm": BAND,
        "reference_views": len(CANDIDATES),
        "separated_rule": {
            "front_runs": 3,
            "widest": "middle",
            "min_clear_frames": MIN_CLEAR_FRAMES,
            "min_other_turns": MIN_OTHER_TURNS,
        },
        "part1": dev,
        "part2": result,
        "part2_separated": clear,
    }
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("turn_widths_smoke.json" if args.limit else "turn_widths.json")
    dest.write_text(json.dumps(study, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    print(dest, dev)
    for k, v in result.items():
        print(
            k,
            "matched",
            v["matched_turns"],
            {mode: v.get(mode, {}).get("mean_mae_mm") for mode in MODES},
        )


if __name__ == "__main__":
    main()
