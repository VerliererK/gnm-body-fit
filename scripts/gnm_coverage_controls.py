"""未裁短的 NOMO 配準網格投影。保留 512 個完整身形做頭腳複核對照。"""

import argparse
import json
import zipfile
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_coverage import (
    ORDER,
    coverage_flags,
    detector_settings,
    load_detector,
)
from gnm_datasets import DATA
from gnm_nomo import DOI, FILES, FITS, archive, load_mesh, verify
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_simulation import project, raster

SEED = 87954
DEV = 768
COUNT = 512
# Camera distance in m, lens height as a fraction of stature, yaw offset, resolution.
VIEWS = {
    "reference": [3.5, 0.50, 0.0, 800],
    "near": [2.0, 0.50, 0.0, 800],
    "low": [3.5, 0.20, 3.0, 640],
    "turned": [3.5, 0.65, 10.0, 520],
    "small": [3.5, 0.5, 0.0, 300],
}


def select(path, count):
    verify(path)
    with zipfile.ZipFile(path) as z:
        names = [n for n in sorted(z.namelist()) if n.endswith(".obj")]
    if len(names) != 4132 or len(names) != len(set(names)):
        raise ValueError("NOMO 配準網格樣本不符。")
    ids = np.random.default_rng(SEED).permutation(len(names))
    return [names[i] for i in ids[DEV : DEV + count]]


def evaluate(job):
    path, name = job
    vertices, faces = load_mesh(archive(path).read(name))
    result = {}
    for key, (distance, lens, offset, size) in VIEWS.items():
        flags = []
        for view, angle in (("front", 0), ("side", 90)):
            uv = project(vertices, distance, angle + offset, lens)
            projected = from_mask(raster(uv, faces, size), "registered_scan")
            if "cropped" in projected.profile.flags:
                raise ValueError("投影碰觸上或下邊界。")
            flags += coverage_flags(projected, view)
        result[key] = flags
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int, help="只取前 N 人，另存 smoke。")
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and not 1 <= args.limit <= COUNT):
        parser.error("--workers 需為正整數，--limit 須介於 1 和 512。")
    if load_detector() is None:
        parser.error("請先放入已驗證的頭腳提醒權重。")
    path = args.data / "nomo" / FITS
    test = select(path, args.limit or COUNT)
    with threadpool_limits(limits=1), Pool(args.workers) as pool:
        jobs = [(path, key) for key in test]
        rows = list(tqdm(pool.imap(evaluate, jobs, chunksize=2), total=len(jobs), mininterval=25))
    report = {
        "source": DOI,
        "source_sha256": FILES[FITS][1],
        **detector_settings(),
        "seed": SEED,
        "development_excluded": DEV,
        "views": VIEWS,
        "people": len(test),
        "alerts": {
            key: {
                "pairs": sum(bool(r[key]) for r in rows),
                **{flag: sum(flag in r[key] for r in rows) for flag in ORDER},
            }
            for key in VIEWS
        },
    }
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("coverage_controls_smoke.json" if args.limit else "coverage_controls.json")
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        stage.replace(dest)
    print(dest, report["alerts"])


if __name__ == "__main__":
    main()
