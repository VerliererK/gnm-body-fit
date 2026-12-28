"""以完整網格對照掃描或皮尺標註，統計時每人等權，只輸出彙總結果。"""

import argparse
import hashlib
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_datasets import CIRC, DATA, Sample, samples
from gnm_measure import GIRTHS, torso_bounds
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import MATTING, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

MODES = ("height", "height_weight")
MEASURES = (*GIRTHS, "arm_length", "shoulder_width", "crotch_height")
LENGTHS = {
    "arm_length": "arm-length",
    "shoulder_width": "shoulder-breadth",
    "crotch_height": "leg-length",
}


def _cases(split, root):
    if split == "rgb":
        seen = set()
        for source in ("unique", "extra"):
            for r in samples(source, root):
                pair = hashlib.sha256(r.front.read_bytes() + r.side.read_bytes()).digest()
                if pair in seen:
                    continue
                seen.add(pair)
                # Include both GNM waist definitions against the same reference.
                target = {**r.target, "natural_waist": r.target.get("waist", np.nan)}
                yield Sample(source + r.subject, r.front, r.side, r.height, r.weight, target)
    else:
        ids = {r.subject for r in samples("train", root)}
        for r in samples(split, root):
            if r.subject in ids:
                raise ValueError(f"{split} 與 train 有相同受試者，停止評估。")
            yield r


def _infer(job, *, include_shape=False, matting=MATTING):
    # Deliberately receives no subject IDs and no reference measurements.
    front, side, height, weight, geometry = job
    try:
        a, b = read_view(front, matting=matting), read_view(side, matting=matting)
        runs = []
        for mass in (None, weight) if weight is not None else (None,):
            result = reconstruct(a, b, height, mass, geometry_only=geometry)
            actual = result.fit.measurements
            runs.append(
                {
                    "cm": [100 * actual[k] for k in MEASURES],
                    "height_error": abs(100 * actual["height"] - height),
                    "flags": result.fit.flags,
                    "transfer": [100 * (actual[k] - result.constraints[k]) for k in CIRC]
                    if result.constraints
                    else None,
                    "source": (a.source, b.source),
                }
            )
            if include_shape:
                # The local tape study reconstructs this same surface for
                # scoring in the parent process. Never serialize it to JSON.
                runs[-1]["shape"] = result.fit.x.copy()
                runs[-1]["bounds"] = torso_bounds(
                    body(),
                    result.fit.joints,
                    actual["crotch_height"],
                    result.fit.tapes["hip"].path[0, 1],
                )
        return runs
    except ValueError as exc:
        return str(exc)


def weighted_quantile(x, w, q):
    ix = np.argsort(x)
    cum = np.cumsum(w[ix])
    return float(x[ix[np.searchsorted(cum, q * cum[-1])]])


def stats(values, subjects):
    """Each subject has weight 1 across all their valid pairs for this metric."""
    ok = np.isfinite(values)
    if not ok.any():
        return None
    v = values[ok]
    person, group, counts = np.unique(subjects[ok], return_inverse=True, return_counts=True)
    w = 1 / counts[group]
    absolute = abs(v)
    return {
        "people": len(person),
        "pairs": len(v),
        "mae": float(np.average(absolute, weights=w)),
        "bias": float(np.average(v, weights=w)),
        "rmse": float(np.sqrt(np.average(v**2, weights=w))),
        "p50": weighted_quantile(absolute, w, 0.50),
        "p90": weighted_quantile(absolute, w, 0.90),
        "within_2cm_pct": float(np.average(absolute <= 2, weights=w) * 100),
        "within_5cm_pct": float(np.average(absolute <= 5, weights=w) * 100),
    }


def _people_mean(values, subjects):
    _, group, counts = np.unique(subjects, return_inverse=True, return_counts=True)
    return np.bincount(group, weights=values) / counts


def _interval(values):
    rng = np.random.default_rng(428)
    draws = rng.choice(values, size=(2000, len(values)), replace=True)
    return np.quantile(draws.mean(1), [0.025, 0.975]).tolist()


def _subgroups(errors, ids, sample, runs):
    """Descriptive groups only. Do not use test labels to filter the main score."""
    bmi = np.array(
        [r.weight / (r.height / 100) ** 2 if r.weight is not None else np.nan for r in sample]
    )
    flagged = np.array([bool(v["flags"]) for v in runs])
    groups = {
        "no_warning": ~flagged,
        "with_warning": flagged,
        "bmi_lt18.5": bmi < 18.5,
        "bmi_18.5_25": (bmi >= 18.5) & (bmi < 25),
        "bmi_25_30": (bmi >= 25) & (bmi < 30),
        "bmi_ge30": bmi >= 30,
    }
    result = {}
    for name, mask in groups.items():
        subjects = ids[mask]
        # Avoid publishing tiny cells.
        if len(set(subjects)) < 10:
            continue
        values = _people_mean(errors[mask].mean(1), subjects)
        result[name] = {
            "people": len(values),
            "pairs": len(subjects),
            "macro_mae_cm": float(values.mean()),
        }
    return result


def _variation(errors, subjects, keys=CIRC):
    """Within-person variation over different captures, not an accuracy estimate."""
    _, group, counts = np.unique(subjects, return_inverse=True, return_counts=True)
    repeated = counts > 1
    if not repeated.any():
        return None
    out = {"people": int(repeated.sum())}
    for key, column in zip(keys, errors.T, strict=True):
        centered = column - _people_mean(column, subjects)[group]
        variance = np.bincount(group, weights=centered**2)[repeated] / (counts[repeated] - 1)
        out[key] = float(np.mean(np.sqrt(variance)))
    return out


def summarize(rows, results, *, modes=MODES, primary_keys=CIRC):
    """Summarize the chosen waist definition and compare only paired modes."""
    valid = [(r, res) for r, res in zip(rows, results, strict=True) if isinstance(res, list)]
    out = {
        "pairs": len(rows),
        "subjects": len({r.subject for r in rows}),
        "success": len(valid),
        "failures": dict(Counter(res for res in results if isinstance(res, str))),
    }
    if not valid:
        return out
    subjects = np.array([r.subject for r, _ in valid])
    target = np.array(
        [[r.target.get(LENGTHS.get(k, k), np.nan) for k in MEASURES] for r, _ in valid]
    )
    primary = [MEASURES.index(k) for k in primary_keys]
    complete = np.isfinite(target[:, primary]).all(axis=1)
    means = []
    for mode in modes:
        index = MODES.index(mode)
        runs = [res[index] for _, res in valid]
        delta = np.stack([v["cm"] for v in runs]) - target
        metrics = {k: stats(x, subjects) for k, x in zip(MEASURES, delta.T, strict=True)}
        details = {
            "measurements": {k: m for k, m in metrics.items() if m is not None},
            "max_input_height_error_cm": max(v["height_error"] for v in runs),
            "warnings_by_pair": dict(Counter(flag for v in runs for flag in v["flags"])),
            "pairs_without_warnings": sum(not v["flags"] for v in runs),
            "image_sources": dict(Counter(kind for v in runs for kind in v["source"])),
        }
        calibrated = np.array([v["transfer"] is not None for v in runs])
        details["calibrated_pairs"] = int(calibrated.sum())
        if calibrated.any():
            diff = np.stack([v["transfer"] for v in runs if v["transfer"] is not None])
            details["mesh_minus_prediction_cm"] = {
                k: stats(v, subjects[calibrated]) for k, v in zip(CIRC, diff.T, strict=True)
            }
        if complete.any():
            absolute = abs(delta[complete][:, primary])
            ids = subjects[complete]
            per_person = _people_mean(absolute.mean(axis=1), ids)
            means.append(per_person)
            details["primary"] = {
                "complete_people": len(per_person),
                "complete_pairs": int(complete.sum()),
                "macro_mae_cm": float(per_person.mean()),
                "ci95_cm": _interval(per_person),
                "all_three_within_2cm_pct": float(
                    _people_mean((absolute.max(1) <= 2).astype(float), ids).mean() * 100
                ),
                "all_three_within_3cm_pct": float(
                    _people_mean((absolute.max(1) <= 3).astype(float), ids).mean() * 100
                ),
                "all_three_within_5cm_pct": float(
                    _people_mean((absolute.max(1) <= 5).astype(float), ids).mean() * 100
                ),
            }
            rows_complete = [r for (r, _), ok in zip(valid, complete, strict=True) if ok]
            runs_complete = [v for v, ok in zip(runs, complete, strict=True) if ok]
            details["subgroups"] = _subgroups(absolute, ids, rows_complete, runs_complete)
            details["mean_within_subject_sd_cm"] = _variation(
                delta[complete][:, primary], ids, primary_keys
            )
            alternative = MEASURES.index("natural_waist")
            if primary_keys == CIRC and np.isfinite(target[complete, alternative]).all():
                other = abs(delta[complete][:, [primary[0], alternative, primary[2]]])
                details["macro_mae_with_natural_waist_cm"] = float(
                    _people_mean(other.mean(1), ids).mean()
                )
        out[mode] = details
    if len(means) == 2:
        diff = means[0] - means[1]
        out["optional_weight"] = {
            "reduction_cm": float(diff.mean()),
            "ci95_cm": _interval(diff),
            "people_improved_pct": float((diff > 0).mean() * 100),
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--splits", nargs="+", choices=("testA", "testB", "rgb"), default=["testA", "testB", "rgb"]
    )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int, help="只檢查前 N 組，另存為 smoke 結果。")
    parser.add_argument("--geometry-only", action="store_true")
    args = parser.parse_args()
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit 須大於 0")
    if args.workers <= 0:
        parser.error("--workers 須大於 0")
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    suffix = "_geometry" if args.geometry_only else ""
    if args.limit:
        suffix += "_smoke"
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for split in args.splits:
            rows = list(_cases(split, args.data))[: args.limit]
            if not rows:
                parser.error(f"{split} 沒有可用的評估樣本。")
            jobs = ((r.front, r.side, r.height, r.weight, args.geometry_only) for r in rows)
            runs = list(
                tqdm(
                    pool.imap(_infer, jobs, chunksize=2),
                    total=len(rows),
                    desc=split,
                    mininterval=10,
                )
            )
            summary = summarize(rows, runs)
            if split == "rgb":
                summary["matting"] = MATTING
            summary.update(
                split=split,
                unit="cm",
                subject_weighted=True,
                model_sha256=(
                    hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
                    if not args.geometry_only
                    else None
                ),
            )
            dest = out / (split + suffix + ".json")
            dest.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            )
            print(dest, summary["success"], "/", len(rows), flush=True)
            for mode in MODES:
                if mode in summary:
                    print(mode, summary[mode].get("primary"), flush=True)


if __name__ == "__main__":
    main()
