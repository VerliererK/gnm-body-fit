"""NOMO 掃描配準網格的相機實驗。固定每個人的姿勢和身高，每次只改一個變數。"""

import argparse
import hashlib
import json
from collections import Counter
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval
from gnm_datasets import CIRC, DATA
from gnm_nomo import DOI, FITS, MEASURES, archive, entries, get_files, load_mesh
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_rendered import files as rendered_files
from gnm_simulation import project, raster

SEED = 20261226
COUNT = 128
PIXELS = 800
# Distance is in metres. Lens height is a fraction of scan stature. Three angles
# are degrees. A perturbation to a single view never changes the other one.
DEFAULT = {"distance": 3.5, "lens": 0.50, "front": 0, "side": 90, "roll": 0}
FACTORS = {
    "distance": (2.0, 2.5, 5.0),
    "lens": (0.20, 0.35, 0.65, 0.80),
    "front": (5, 10, 15),
    "side": (5, 10, 15),
    "roll": (3, 6),
}
KEYS = (*CIRC, "natural_waist")


def settings():
    yield "reference", [DEFAULT]
    for name, levels in FACTORS.items():
        for value in levels:
            values = (
                [DEFAULT[name] - value, DEFAULT[name] + value]
                if name in ("front", "side", "roll")
                else [value]
            )
            yield f"{name}_{value:g}", [DEFAULT | {name: v} for v in values]
    yield "other_side", [DEFAULT | {"side": -90}]


def selection(records, exclude, count):
    """Uniform sample in each label schema, independent of sizes and errors."""
    rng = np.random.default_rng(SEED)
    selected = []
    for group in MEASURES:
        candidates = [r for r in records if r[0] == group and Path(r[1]).stem not in exclude]
        indices = rng.choice(len(candidates), size=count, replace=False)
        selected.extend(candidates[idx] for idx in indices)
    return selected


def screen(vertices, distance, lens, angle, roll):
    uv = project(vertices, distance, angle, lens)
    if roll:
        c, s = np.cos(np.deg2rad(roll)), np.sin(np.deg2rad(roll))
        uv = uv @ np.array([[c, s], [-s, c]])
    return uv


def _case(job):
    path, key, height = job
    v, f = load_mesh(archive(path).read(key))

    @lru_cache(maxsize=2)
    def ideal(angle):
        uv = project(v, DEFAULT["distance"], angle, DEFAULT["lens"])
        return from_mask(raster(uv, f, PIXELS), "registered_scan")

    def view(angle, cfg):
        if (
            angle in (0, 90)
            and cfg["distance"] == DEFAULT["distance"]
            and cfg["lens"] == DEFAULT["lens"]
            and not cfg["roll"]
        ):
            return ideal(angle)
        uv = screen(v, cfg["distance"], cfg["lens"], angle, cfg["roll"])
        return from_mask(raster(uv, f, PIXELS), "registered_scan")

    def run(cfg):
        try:
            result = reconstruct(view(cfg["front"], cfg), view(cfg["side"], cfg), height)
            return [100 * result.fit.measurements[k] for k in KEYS], bool(result.fit.flags)
        except ValueError as exc:
            return str(exc)

    runs = {name: [run(cfg) for cfg in variations] for name, variations in settings()}
    ideal.cache_clear()
    return runs


def summarize(records, outcomes):
    """Average absolute differences over both signs, then over people."""
    pairs = list(zip(records, outcomes, strict=True))
    report = {}
    for name, variations in settings():
        valid = [
            (r, out)
            for r, out in pairs
            if not isinstance(out["reference"][0], str)
            and all(not isinstance(v, str) for v in out[name])
        ]
        failures = [v for _, out in pairs for v in out[name] if isinstance(v, str)]
        n = len(records) * len(variations)
        warned = sum(bool(v[1]) for _, out in pairs for v in out[name] if not isinstance(v, str))
        item = {
            "views": variations,
            "attempted_pairs": n,
            "success": n - len(failures),
            "warned": warned,
            "failures": dict(Counter(failures)),
            "paired_people": len(valid),
        }
        report[name] = item
        if not valid:
            continue
        reference = np.array([out["reference"][0][0] for _, out in valid])
        changed = np.array([[v[0] for v in out[name]] for _, out in valid])
        diff = abs(changed[:, :, :3] - reference[:, None, :3]).mean(axis=1)
        item["change_cm"] = dict(zip(CIRC, diff.mean(axis=0).tolist(), strict=True))
        mean = diff.mean(axis=1)
        item["macro_change_cm"] = float(mean.mean())
        item["change_ci95_cm"] = _interval(mean)
        item["p90_person_mean_change_cm"] = float(np.quantile(mean, 0.90))
        # Separate the two scanner label conventions. Use the same group of people
        # on both sides of every comparison. Do not mix the two waist labels.
        item["against_labels"] = {}
        for group, labels in MEASURES.items():
            keep = [
                i
                for i, (r, _) in enumerate(valid)
                if r[0] == group and all(np.isfinite(r[3][key]) for key in labels)
            ]
            if not keep:
                continue
            columns = [KEYS.index(key) for key in labels]
            truth = np.array([[valid[i][0][3][key] for key in labels] for i in keep])
            a = abs(reference[keep][:, columns] - truth).mean(1)
            b = abs(changed[keep][:, :, columns] - truth[:, None, :]).mean((1, 2))
            item["against_labels"][group] = {
                "people": len(keep),
                "measures": labels,
                "reference_mae_cm": float(a.mean()),
                "changed_mae_cm": float(b.mean()),
                "mae_increase_cm": float((b - a).mean()),
                "increase_ci95_cm": _interval(b - a),
            }
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--download", action="store_true", help="限依原條款進行 NOMO 科學研究。")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int, help="只作快速驗證，每組人數。")
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and not 1 <= args.limit <= COUNT):
        p.error(f"--workers 須為正整數。--limit 為 1–{COUNT}。")
    folder = args.data / "nomo"
    get_files(folder, args.download)
    excluded = {k for k, _ in rendered_files(folder / "rgb", args.download)}
    rows = selection(entries(folder, None), excluded, args.limit or COUNT)
    jobs = ((folder / FITS, key, height) for _, key, height, _ in rows)
    digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        outcomes = list(
            tqdm(pool.imap(_case, jobs), total=len(rows), desc="NOMO camera", mininterval=25)
        )
    report = {
        "source": DOI,
        "input": "CAESAR NICP registration projections, Head_Top_Height, no weight",
        "pixels": PIXELS,
        "seed": SEED,
        "people": len(rows),
        "excluded_rendered_ids": len(excluded),
        "model_sha256": digest,
        "cases": summarize(rows, outcomes),
    }
    root = output_dir("evaluation") / "photo"
    root.mkdir(exist_ok=True)
    dest = root / ("camera_smoke.json" if args.limit else "camera.json")
    with TemporaryDirectory(dir=root) as tmp:
        file = Path(tmp) / dest.name
        file.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        file.replace(dest)
    print(dest)
    for name, item in report["cases"].items():
        print(
            name,
            item["paired_people"],
            "平均改變",
            round(item.get("macro_change_cm", np.nan), 3),
            "cm",
        )


if __name__ == "__main__":
    main()
