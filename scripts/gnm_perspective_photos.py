"""在既有實拍和 BodyM 保留組檢查俯仰提醒。這些影像沒有校準後的仰俯角。"""

import argparse
import io
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _cases, _people_mean
from gnm_comfi_data import VIEWS, decode_frame, manifest, prepare
from gnm_datasets import CIRC, DATA
from gnm_perspective import eligible, suggested
from gnm_perspective_eval import MODES, compare, estimate, provenance, write
from gnm_photos import MATTING, read_view

SPLITS = ("testA", "testB", "rgb", "comfi")


def load(job):
    front, side, h, kg = job
    try:
        a, b = [read_view(io.BytesIO(p) if isinstance(p, bytes) else p) for p in (front, side)]
    except ValueError:
        return {"check": "unreadable"}
    if not (eligible(a.profile) and eligible(b.profile)):
        return {"check": "skipped"}
    hint = suggested(a.profile, b.profile)
    if not hint:
        return {"check": "none"}
    result = {"check": hint.direction}
    # COMFI has only Vicon distances, no girth labels. Count hints only.
    if h is not None:
        for mode, weight in zip(MODES, (None, kg), strict=True):
            result[mode] = estimate(a, b, h, weight)
    return result


def summary(rows, subjects, labels):
    if len(rows) != len(subjects) or not rows:
        raise ValueError("實拍筆數不符。")
    checks = Counter(row["check"] for row in rows)
    idx = [i for i, row in enumerate(rows) if row["check"] in ("high", "low")]
    hit = np.array([row["check"] in ("high", "low") for row in rows])
    out = {
        "pairs": len(rows),
        "people": len(set(subjects)),
        "checks": dict(checks),
        "alert_pairs": len(idx),
        "alert_people": len({subjects[i] for i in idx}),
        "alert_pct": float(100 * _people_mean(hit.astype(float), subjects).mean()),
    }
    if labels is None:
        return out
    if len(labels) != len(rows):
        raise ValueError("量測資料筆數不符。")
    for mode in MODES:
        result = {"status": dict(Counter(rows[i][mode]["status"] for i in idx))}
        take = [i for i in idx if rows[i][mode]["status"] == "applied"]
        valid = [i for i in take if np.isfinite(labels[i]).all()]
        result["scored_people"] = len({subjects[i] for i in valid})
        result["scored_pairs"] = len(valid)

        def score(which, mode=mode):
            a, b = [np.stack([rows[i][mode][k][:3] for i in which]) for k in ("before", "after")]
            return compare(a, b, np.asarray(labels)[which], np.asarray(subjects)[which])

        if result["scored_people"] >= 5:
            result["scored"] = score(valid)
            result["by_direction"] = {}
            for direction in ("high", "low"):
                which = [i for i in valid if rows[i]["check"] == direction]
                if len({subjects[i] for i in which}) >= 5:
                    result["by_direction"][direction] = score(which)
        out[mode] = result
    return out


def evaluate(directory, workers, limit):
    out = {**provenance(), "matting": MATTING, "splits": {}}
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        for split in SPLITS:
            if split == "comfi":
                root = directory / "comfi"
                plan = manifest()
                prepare(root, plan)
                cases = list(plan["cases"].items())[:limit]
                ids = [person for person, _ in cases]
                jobs = (
                    (*(decode_frame(root / person / v, row[v]["frame"]) for v in VIEWS), None, None)
                    for person, row in cases
                )
                labels = None
            else:
                samples = list(_cases(split, directory))[:limit]
                ids = [s.subject for s in samples]
                jobs = ((s.front, s.side, s.height, s.weight) for s in samples)
            results = list(tqdm(pool.imap(load, jobs), total=len(ids), desc=split, mininterval=45))
            if split != "comfi":
                labels = np.array([[r.target[k] for k in CIRC] for r in samples])
            scores = summary(results, ids, labels)
            print(split, scores["checks"], flush=True)
            out["splits"][split] = scores
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("workers 與 limit 須為正整數。")
    write(evaluate(args.data, args.workers, args.limit), "photos", args.limit)


if __name__ == "__main__":
    main()
