"""NOMO BODY-fit 研究驗證。測試另一種真人掃描擬合拓樸，無需原始相片或體重。"""

import argparse
import hashlib
import io
import json
import math
import os
import re
import zipfile
from collections import Counter
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np
import trimesh
from scipy.io import loadmat
from threadpoolctl import threadpool_limits
from tqdm import tqdm

import gnm_mesh_eval as geometry
from gnm_benchmark import stats
from gnm_datasets import DATA
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_simulation import project, raster

DOI = "https://doi.org/10.5281/zenodo.5172126"
RECORD = "https://zenodo.org/records/5172126/files"
LABELS = "bodymeasurement_mat.zip"
FITS = "caesar6449v_nicp_fits.zip"
FILES = {
    LABELS: (3974246, "10b2ca616aa88d3cdc8d660560f382936dc37fdc1236491b7f3da5b182320700"),
    FITS: (940182564, "7b7b40690ee049f11df02ec5194fcd01c3cbe82736fe517209cdddb37eab7adf"),
}
# These groups only resolve the different published label conventions. No group
# information is passed to reconstruction. Use no size adjustment or calibration.
MEASURES = {
    "female": {"chest": "BUST_Circ", "natural_waist": "NaturalWAIST_Circ", "hip": "HIP_Circ"},
    "male": {"chest": "CHEST_Circ", "waist": "MaxWAIST_Circ", "hip": "HIP_Circ"},
}
AUX = {
    "bicep": "Bicep_Circ",
    "calf": "Calf_Circ",
    "wrist": "Wrist_Circ",
    "thigh": "Thigh_Circ",
    "neck": "Neck_Circ",
    "crotch_height": "CROTCH_Height",
}


def verify(path):
    length, digest = FILES[path.name]
    with path.open("rb") as stream:
        if (
            path.stat().st_size != length
            or hashlib.file_digest(stream, "sha256").hexdigest() != digest
        ):
            raise ValueError(f"NOMO 完整性驗證失敗 {path.name}")


def get_files(folder, download, *, labels_only=False):
    if download:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, (size, _) in FILES.items():
        if labels_only and name != LABELS:
            continue
        dest = folder / name
        if dest.is_file():
            verify(dest)
            continue
        if not download:
            raise FileNotFoundError(f"找不到 {name}，詳見驗證說明。")
        with TemporaryDirectory(dir=folder) as tmp:
            temp = Path(tmp) / name
            with (
                urlopen(f"{RECORD}/{name}", timeout=120) as stream,
                temp.open("wb") as file,
                tqdm(total=size, unit="B", unit_scale=True, desc=name) as progress,
            ):
                while block := stream.read(1 << 20):
                    if file.tell() + len(block) > size:
                        raise ValueError("收到過大的 NOMO 壓縮檔。")
                    file.write(block)
                    progress.update(len(block))
            verify(temp)
            os.replace(temp, dest)


def value(row, name):
    """NOMO label units are millimetres. Ignore missing and negative sentinels."""
    try:
        x = float(row[name])
    except (TypeError, ValueError, KeyError):
        return math.nan
    return x / 10 if math.isfinite(x) and x > 0 else math.nan


def entries(folder, limit):
    with zipfile.ZipFile(folder / FITS) as fit_zip, zipfile.ZipFile(folder / LABELS) as label_zip:
        items = []
        for path in sorted(fit_zip.namelist()):
            match = re.fullmatch(r"caesar6449v_nicp_fits/(male|female)/([a-z]+_\d+)\.obj", path)
            if match:
                group, name = match.groups()
                label = f"bodymeasurement_mat/{group}/{name}.mat"
                items.append((group, path, label))
        # 4,149 MAT files but only 4,132 actual CAESAR registrations in this release.
        if len(items) != 4132 or len(set(items)) != len(items):
            raise ValueError("NOMO 資料筆數或目錄結構不符。")
        # When smoke testing, alternate the two label schemas.
        if limit:
            items = sorted(items, key=lambda i: int(Path(i[1]).stem.split("_")[-1]))[:limit]
        result = []
        for group, path, label in items:
            row = loadmat(io.BytesIO(label_zip.read(label)), simplify_cells=True)["s"]
            targets = {k: value(row, v) for k, v in (MEASURES[group] | AUX).items()}
            result.append((group, path, value(row, "Head_Top_Height"), targets))
    return result


@lru_cache(maxsize=1)
def archive(path):
    # Each worker opens a separate read-only handle, with no extraction to disk.
    return zipfile.ZipFile(path)


def load_mesh(data):
    mesh = trimesh.load(io.BytesIO(data), file_type="obj", process=False)
    v = np.array(mesh.vertices, dtype=float)
    f = np.asarray(mesh.faces)
    if v.shape != (6449, 3) or f.shape != (12894, 3) or not np.isfinite(v).all():
        raise ValueError("掃描擬合的頂點或面數異常。")
    v[:, 1] -= v[:, 1].min()
    v[:, [0, 2]] -= np.median(v[:, [0, 2]], axis=0)
    return v, f


def infer(v, f, supplied_height, geometry_only):
    # Views share the recommended camera distance and half-stature lens height.
    # Projection is the ONLY part using the source mesh before reconstruction.
    views = [
        from_mask(raster(project(v, 3.5, angle, 0.5), f, 800), "registered_scan")
        for angle in (0, 90)
    ]
    result = reconstruct(*views, supplied_height, geometry_only=geometry_only)
    fit = result.fit
    try:
        reference = geometry.slices(v, f)
        estimate = geometry.slices(fit.vertices, body().surface)
        diff = geometry.differences(reference, estimate).tolist()
    except ValueError:
        diff = None
    return {
        "height_cm": float(np.ptp(v[:, 1]) * 100),
        "cm": {k: 100 * x for k, x in fit.measurements.items()},
        "flags": fit.flags,
        "sections": diff,
    }


def _run(job):
    path, key, height, geometry_only = job
    try:
        v, f = load_mesh(archive(path).read(key))
        return infer(v, f, height if height is not None else 100 * np.ptp(v[:, 1]), geometry_only)
    except ValueError as exc:
        return str(exc)


def _summarize(group, rows, results):
    valid = [(r, run) for r, run in zip(rows, results, strict=True) if isinstance(run, dict)]
    summary = {
        "registrations": len(rows),
        "success": len(valid),
        "failures": dict(Counter(run for run in results if isinstance(run, str))),
    }
    if not valid:
        return summary
    summary["warnings_by_pair"] = dict(Counter(k for _, run in valid for k in run["flags"]))
    ids = np.arange(len(valid))
    summary["mesh_height_minus_record_cm"] = stats(
        np.array([run["height_cm"] - row[2] for row, run in valid]), ids
    )
    if group is not None:
        metrics = {}
        for key, label in (MEASURES[group] | AUX).items():
            error = np.array([run["cm"][key] - row[3][key] for row, run in valid])
            metrics[key] = {"label": label, "error_cm": stats(error, ids)}
        summary["measurements"] = metrics
        errors = np.array(
            [[run["cm"][key] - row[3][key] for key in MEASURES[group]] for row, run in valid]
        )
        complete = np.isfinite(errors).all(axis=1)
        if complete.any():
            summary["primary"] = {
                "keys": list(MEASURES[group]),
                "complete": int(complete.sum()),
                "mae_cm": float(abs(errors[complete]).mean()),
            }
    diffs = np.array([run["sections"] for _, run in valid if run["sections"] is not None])
    summary["section_comparisons"] = len(diffs)
    comparisons = {}
    if len(diffs):
        for i, ratio in enumerate(geometry.LEVELS):
            comparisons[str(ratio)] = {
                k: {"mae": float(np.mean(abs(col))), "mean": float(np.mean(col))}
                for k, col in zip(geometry.FIELDS, diffs[:, i].T, strict=True)
            }
    summary["sections"] = comparisons
    return summary


def summarize(rows, results):
    # Keep female NaturalWAIST and male MaxWAIST separated, never pool the two.
    report = {"all": _summarize(None, rows, results)}
    for group in MEASURES:
        idx = [i for i, r in enumerate(rows) if r[0] == group]
        if idx:
            report[group] = _summarize(group, [rows[i] for i in idx], [results[i] for i in idx])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--download", action="store_true", help="僅供科學研究。下載約 945 MB。")
    parser.add_argument("--geometry-only", action="store_true")
    parser.add_argument(
        "--mesh-height",
        action="store_true",
        help="使用網格站高，預設採用資料表的 Head_Top_Height。",
    )
    parser.add_argument("--limit", type=int, help="小樣本測試，另存為 smoke。")
    args = parser.parse_args()
    if args.workers <= 0 or (args.limit is not None and args.limit <= 0):
        parser.error("--workers 與 --limit 須大於 0")
    directory = args.data / "nomo"
    get_files(directory, args.download)
    rows = entries(directory, args.limit)
    jobs = (
        (directory / FITS, key, None if args.mesh_height else height, args.geometry_only)
        for _, key, height, _ in rows
    )
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        results = list(
            tqdm(
                pool.imap(_run, jobs, chunksize=2),
                total=len(rows),
                desc="NOMO BODY-fit",
                mininterval=10,
            )
        )
    report = summarize(rows, results)
    report.update(
        source=DOI,
        label_files=4149,
        unmatched_labels=17,
        input="two projections of CAESAR NICP registrations, no weight",
        height="mesh" if args.mesh_height else "Head_Top_Height",
        model_sha256=None
        if args.geometry_only
        else hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    )
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    suffix = "_mesh" if args.mesh_height else ""
    suffix += "_geometry" if args.geometry_only else ""
    suffix += "_smoke" if args.limit else ""
    dest = out / f"nomo{suffix}.json"
    dest.write_text(json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2) + "\n")
    print(dest)
    print(report["all"]["success"], "/", len(rows), report["all"]["failures"])
    for group in MEASURES:
        print(group, report.get(group, {}).get("primary"))


if __name__ == "__main__":
    main()
