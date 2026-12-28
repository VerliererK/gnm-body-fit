"""量化體重填錯時的網格尺寸誤差。固定照片和身高，比對掃描標註。"""

import argparse
import hashlib
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _cases, _interval, _people_mean
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

# Fixed grid, no prediction- or label-dependent selection.
MAGNITUDES = (1, 2, 3, 4, 5, 8)
OFFSETS = (None, 0, *(d for m in MAGNITUDES for d in (-m, m)))


def _infer(job):
    """No reference girths, identifiers or results from other captures."""
    front, side, height, weight = job
    try:
        a, b = read_view(front), read_view(side)
        rows = []
        for offset in OFFSETS:
            mass = None if offset is None else weight + offset
            fit = reconstruct(a, b, height, mass).fit
            rows.append([100 * fit.measurements[k] for k in CIRC])
        return np.asarray(rows)
    except ValueError as exc:
        # Never let one mode drop a difficult subject from just its own score.
        return str(exc)


def summarize(samples, results):
    valid = [(r, v) for r, v in zip(samples, results, strict=True) if isinstance(v, np.ndarray)]
    out = {
        "pairs": len(samples),
        "subjects": len({s.subject for s in samples}),
        "complete_pairs": len(valid),
        "complete_people": len({r.subject for r, _ in valid}),
        "failures": dict(Counter(r for r in results if isinstance(r, str))),
    }
    if not valid:
        return out
    ids = np.asarray([r.subject for r, _ in valid])
    target = np.asarray([[r.target[k] for k in CIRC] for r, _ in valid])
    prediction = np.stack([p for _, p in valid])
    if prediction.shape != (len(ids), len(OFFSETS), len(CIRC)):
        raise ValueError("重建數與指定體重偏移數不一致。")
    errors = abs(prediction - target[:, None, :])
    if not np.isfinite(errors).all():
        raise ValueError("所有模式均需有完整的三圍與標註。")
    blank = _people_mean(errors[:, 0].mean(1), ids)

    def compare(indices):
        # Take absolute values BEFORE averaging over opposite signs.
        row = errors[:, indices].mean(axis=1)
        individual = _people_mean(row.mean(axis=1), ids)
        reduction = blank - individual
        return {
            "macro_mae_cm": float(individual.mean()),
            "mae_cm": {
                key: float(_people_mean(values, ids).mean())
                for key, values in zip(CIRC, row.T, strict=True)
            },
            "reduction_vs_blank_cm": float(reduction.mean()),
            "reduction_ci95_cm": _interval(reduction),
            "people_improved_pct": float(np.mean(reduction > 0) * 100),
        }

    out["blank"] = compare([0])
    out["recorded"] = compare([1])
    out["offsets"] = []
    for magnitude in MAGNITUDES:
        lo, hi = OFFSETS.index(-magnitude), OFFSETS.index(magnitude)
        out["offsets"].append(
            {
                "absolute_kg": magnitude,
                "under": compare([lo]),
                "over": compare([hi]),
                "both_signs": compare([lo, hi]),
            }
        )
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--splits", nargs="+", choices=("testA", "testB"), default=["testB", "testA"]
    )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--limit、--workers 須為正整數。")
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    for split in args.splits:
        samples = list(_cases(split, args.data))[: args.limit]
        jobs = ((r.front, r.side, r.height, r.weight) for r in samples)
        with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
            results = list(
                tqdm(pool.imap(_infer, jobs), total=len(samples), desc=split, mininterval=25)
            )
        report = summarize(samples, results)
        report.update(
            split=split,
            model_sha256=digest,
            protocol="BodyM all pairs, fixed height, signed weight offsets, final mesh",
            subject_weighted=True,
        )
        suffix = "_smoke" if args.limit else ""
        dest = folder / f"weight_offsets_{split}{suffix}.json"
        with TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp) / dest.name
            path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            )
            path.replace(dest)
        print(dest, report["complete_pairs"], "/", len(samples), flush=True)
        if not report["complete_pairs"]:
            parser.error("所有樣本均失敗。")


if __name__ == "__main__":
    main()
