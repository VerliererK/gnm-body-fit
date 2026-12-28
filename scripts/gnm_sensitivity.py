"""固定同一組照片，量化輸入身高與體重的小幅誤差對最後網格的影響。"""

import argparse
import hashlib
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _cases, stats
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

# Field, magnitude and whether the reference reconstruction uses weight.
CHANGES = {
    "height_alone": ("height_cm", 1.0, False),
    "height_given_weight": ("height_cm", 1.0, True),
    "weight_1": ("weight_kg", 1.0, True),
    "weight_2": ("weight_kg", 2.0, True),
}


def first_pairs(rows):
    """One unselected consecutive pair per subject, without any measurement labels."""
    seen = set()
    for row in rows:
        if row.subject not in seen:
            seen.add(row.subject)
            yield row.front, row.side, row.height, row.weight


def changes(height, weight, measure):
    references = {False: measure(height, None), True: measure(height, weight)}
    out = {}
    for name, (field, amount, given) in CHANGES.items():
        baseline = references[given]
        deltas = []
        for direction in (-1, 1):
            h, w = height, weight if given else None
            if field == "height_cm":
                h += amount * direction
            else:
                w += amount * direction
            deltas.append(measure(h, w) - baseline)
        out[name] = np.stack(deltas)
    return out


def _case(job):
    front, side, height, weight = job
    try:
        a, b = read_view(front), read_view(side)

        def measure(h, w):
            result = reconstruct(a, b, h, w)
            return 100 * np.array([result.fit.measurements[k] for k in CIRC])

        return changes(height, weight, measure)
    except ValueError as error:
        # Keep the paired sample identical across all perturbations.
        return str(error)


def summarize(results):
    valid = [r for r in results if isinstance(r, dict)]
    report = {
        "subjects": len(results),
        "complete_people": len(valid),
        "failures": dict(Counter(r for r in results if isinstance(r, str))),
        "cases": {},
    }
    if not valid:
        return report
    subjects = np.repeat(np.arange(len(valid)), 2)
    for name, (field, amount, given) in CHANGES.items():
        delta = np.stack([r[name] for r in valid])
        # Opposite signs align the two directions for a signed change.
        aligned = (delta * np.array([-1.0, 1.0])[None, :, None]).reshape(-1, len(CIRC))
        out = {}
        for key, column in zip(CIRC, aligned.T, strict=True):
            result = stats(column, subjects)
            out[key] = {
                "mean_absolute_change_cm": result["mae"],
                "p90_absolute_change_cm": result["p90"],
                "mean_directed_change_cm": result["bias"],
            }
        report["cases"][name] = {
            "field": field,
            "magnitude": amount,
            "weight_supplied": given,
            "mean_absolute_change_cm": float(np.mean(abs(delta))),
            "measurements": out,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--limit、--workers 須為正整數。")
    selected = list(first_pairs(_cases("testB", args.data)))[: args.limit]
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        results = list(
            tqdm(
                pool.imap(_case, selected),
                total=len(selected),
                desc="BodyM Test-B sensitivity",
                mininterval=25,
            )
        )
    report = summarize(results)
    report.update(
        split="testB",
        unit="cm",
        input="first pair per subject, two-sided changes",
        model_sha256=hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    )
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / ("sensitivity_smoke.json" if args.limit else "sensitivity.json")
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(dest, report["complete_people"], "/", len(selected))
    for k, value in report["cases"].items():
        print(k, round(value["mean_absolute_change_cm"], 3), "cm")
    if not report["complete_people"]:
        parser.error("所有樣本均失敗。")


if __name__ == "__main__":
    main()
