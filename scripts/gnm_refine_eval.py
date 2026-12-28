"""核對側面細修前後的 19 項尺寸與固定高度水平皮尺。受試者的量測標註不參與比較。"""

import argparse
import hashlib
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES, _cases, _people_mean
from gnm_datasets import DATA
from gnm_envelope_eval import write
from gnm_labels import LABELS
from gnm_measure import BANDS, torso_at, torso_bounds
from gnm_model import body
from gnm_observations import observe
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_refine import TOLERANCE, VERSION, refine

LEVELS = 17


def reading(a, b):
    delta = np.abs([b.measurements[k] - a.measurements[k] for k in LABELS]) * 1000
    if np.max(delta) > 1000 * TOLERANCE or len(delta) != 19:
        raise AssertionError("細修沒有保留原有尺寸。")
    limits = [
        torso_bounds(body(), f.joints, f.measurements["crotch_height"], f.tapes["hip"].path[0, 1])
        for f in (a, b)
    ]
    lo = max(v[0] for v in limits)
    hi = min(v[1] for v in limits)
    if hi <= lo:
        raise ValueError("沒有可比對的水平皮尺。")
    levels = np.linspace(lo, hi, LEVELS)
    perimeters = np.array(
        [[torso_at(body(), fit.vertices, y).area for y in levels] for fit in (a, b)]
    )
    ruler = np.abs(perimeters[0] - perimeters[1]) * 1e3
    move = np.array([abs(a.tapes[k].path[0, 1] - b.tapes[k].path[0, 1]) for k in BANDS]) * 1e3
    if ruler.max() > 5 or move.max() > 10:
        raise AssertionError("固定高度或自動選位變化超過限制。")
    return [delta.max(), ruler.mean(), ruler.max(), move.max()]


def run(job):
    front, side, height, weight = job
    a, b = read_view(front), read_view(side)
    obs = observe(a.profile, b.profile)
    trials = []
    for mass in (None, weight):
        original = reconstruct(a, b, height, mass).fit
        candidate, detail = refine(obs, original)
        if detail["applied"]:
            trials.append(
                [
                    1,
                    *reading(original, candidate),
                    *detail["midpoint_residual_mm"],
                    detail["step_scale"],
                ]
            )
        else:
            if candidate is not original:
                raise AssertionError("未套用時必須保留原始模型。")
            trials.append(np.zeros(8))
    return trials


def summarize(names, results):
    ids = np.asarray(names)
    output = {"pairs": len(names), "people": len(set(names))}
    for mode, rows in zip(MODES, np.asarray(results).transpose(1, 0, 2), strict=True):
        chosen = rows[:, 0] == 1
        selected = rows[chosen]
        subjects = ids[chosen]
        summary = output[mode] = {"applied": len(selected), "people": len(set(subjects))}
        if len(selected):
            summary.update(
                max_size_change_mm=float(selected[:, 1].max()),
                mean_ruler_change_mm=float(_people_mean(selected[:, 2], subjects).mean()),
                max_ruler_change_mm=float(selected[:, 3].max()),
                max_site_height_change_mm=float(selected[:, 4].max()),
                mid_before_mm=float(_people_mean(selected[:, 5], subjects).mean()),
                mid_after_mm=float(_people_mean(selected[:, 6], subjects).mean()),
                reduced_step=int(np.sum(selected[:, 7] < 1.0)),
            )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("請使用正整數。")
    report = {
        "version": VERSION,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "sites": list(LABELS),
        "ruler_levels": LEVELS,
        "limit_mm": 1000 * TOLERANCE,
        "splits": {},
    }
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for split in ("testB", "testA"):
            cases = list(_cases(split, DATA))[: args.limit]
            jobs = [(s.front, s.side, s.height, s.weight) for s in cases]
            results = list(tqdm(pool.imap(run, jobs), desc=split, total=len(jobs), mininterval=60))
            row = summarize([s.subject for s in cases], results)
            report["splits"][split] = row
            print(split, row, flush=True)
    write("envelope_sizes", report, smoke=args.limit is not None)
