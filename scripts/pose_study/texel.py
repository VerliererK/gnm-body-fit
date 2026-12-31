"""獨立真人深度相機前景。第一組有掃描標註，第二組只測重拍。"""

import argparse
from itertools import combinations
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_datasets import CIRC, DATA
from gnm_photos import read_view
from gnm_retake_eval import mask_key
from gnm_texel import SHA256, get_archive, paired_frames, selected_files
from gnm_texel_repeat import ARCHIVE, HEIGHT, REPEATS, trials
from pose_study.evaluate import arm, details
from pose_study.freeze import verify
from pose_study.metrics import compare, retake_pairs, write_report
from pose_study.workspace import directory


def reconstruct_pair(job):
    front, side, h = job
    return tuple(arm(front, side, h, None, "full", reference) for reference in (True, False))


def matched(pool, jobs, ids, truth, pairs):
    baseline, study = zip(*pool.imap(reconstruct_pair, jobs), strict=True)
    ids = np.asarray(ids)
    stats = compare(ids, truth, [r.cm for r in baseline], [r.cm for r in study], pairs)
    stats["baseline_notes"] = details(baseline, ids)
    stats["candidate_notes"] = details(study, ids)
    return stats


def scanner(pool):
    payload = selected_files(get_archive(DATA / "texel", False))
    rows, keys, jobs = [], [], []
    for row, a, b in paired_frames(payload):
        views = read_view(a, "mask"), read_view(b, "mask")
        rows.append(row)
        keys.append(tuple(mask_key(v.mask) for v in views))
        jobs.append((*views, row.height))
    pairs, unmatched = retake_pairs(rows, keys)
    if len(rows) != 20 or len({r.subject for r in rows}) != 10:
        raise ValueError("Texel Part 1 樣本不完整。")
    stats = matched(
        pool, jobs, [r.subject for r in rows], [[r.target[k] for k in CIRC] for r in rows], pairs
    )
    return {
        "archive_sha256": SHA256,
        "reference": "Portal MX, m5/m16/m10",
        "unmatched": unmatched,
        **stats,
    }


def repeats(pool):
    groups = trials(get_archive(DATA / "texel", False, **ARCHIVE), None)
    jobs, ids, pairs = [], [], []
    for i, group in enumerate(groups.values()):
        keys = []
        for k in range(REPEATS):
            _, views, _ = group[k]
            keys.append(tuple(mask_key(v.mask) for v in views))
            jobs.append((*views, HEIGHT))
            ids.append(i)
        for a, b in combinations(range(REPEATS), 2):
            if set(keys[a]).isdisjoint(keys[b]):
                pairs.append((i * REPEATS + a, i * REPEATS + b))
    stats = matched(pool, jobs, ids, np.full((len(jobs), 3), np.nan), pairs)
    return {
        "archive_sha256": ARCHIVE["sha256"],
        "reference": None,
        "standard_height_cm": HEIGHT,
        "trials_per_person": REPEATS,
        **stats,
    }


def main(workers):
    manifest = verify()
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        result = {
            "manifest_sha256": manifest,
            "source": "Texel BodyScan",
            "mode": "height",
            "part1": scanner(pool),
            "part2": repeats(pool),
        }
    if verify() != manifest:
        raise ValueError("凍結檔已變動。")
    write_report(directory() / "texel.json", result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=2)
    main(p.parse_args().workers)
