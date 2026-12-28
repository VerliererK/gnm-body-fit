"""正側面配對防呆測試。只讀 BodyM 測試剪影與匿名同人分組，完全不使用尺寸。"""

import argparse
import csv
import json
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

from tqdm import tqdm

from gnm_datasets import DATA, _id
from gnm_observations import observe
from gnm_paths import output_dir
from gnm_photos import read_view

SPLITS = ("testA", "testB")


def rows(directory):
    with (directory / "subject_to_photo_map.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            name = _id(row["photo_id"]) + ".png"
            yield row["subject_id"], directory / "mask" / name, directory / "mask_left" / name


def profiles(job):
    subject, front, side = job
    return subject, read_view(front, "mask").profile, read_view(side, "mask").profile


def rejected(a, b):
    observation = observe(a, b)
    try:
        observation.validate_pair()
    except ValueError:
        return 1
    return 0


def summarize(items):
    groups = defaultdict(list)
    for subject, front, side in items:
        groups[subject].append((front, side))
    counts = {
        case: {"pairs": 0, "rejected": 0}
        for case in ("correct", "swapped", "two_fronts", "two_sides", "duplicate")
    }

    def check(case, a, b):
        counts[case]["pairs"] += 1
        counts[case]["rejected"] += rejected(a, b)

    for group in groups.values():
        for f, s in group:
            check("correct", f, s)
            check("swapped", s, f)
            check("duplicate", f, f)
            check("duplicate", s, s)
        # Pick just the first two recorded captures for each repeated subject.
        if len(group) >= 2:
            check("two_fronts", group[0][0], group[1][0])
            check("two_sides", group[0][1], group[1][1])
    return {"people": len(groups), "cases": counts}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--workers", type=int, default=3)
    args = p.parse_args()
    if args.workers < 1:
        p.error("--workers 須大於 0")
    result = {"protocol": "BodyM view order and first two captures per repeated subject"}
    with Pool(args.workers) as pool:
        for split in SPLITS:
            cases = list(rows(args.data / split))
            result[split] = summarize(
                tqdm(
                    pool.imap(profiles, cases, chunksize=8),
                    total=len(cases),
                    desc=split,
                    mininterval=15,
                )
            )
            print(split, result[split], flush=True)
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / "capture.json"
    dest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(dest)


if __name__ == "__main__":
    main()
