"""NOMO-3d-400 原始 TC² 掃描的雙照重建，分別比較掃描標註與同高度截面。

Yan, Wirta & Kämäräinen, Anthropometric clothing measurements from 3D body scans.
Machine Vision and Applications 31, 7 (2020). doi:10.1007/s00138-019-01054-4.
Only for scientific research. Read the original archive in place. Do not export scans.
"""

import argparse
import hashlib
import io
import json
import math
import zipfile
from collections import Counter
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np
import trimesh
from scipy.spatial import QhullError
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval, stats
from gnm_datasets import DATA
from gnm_measure import measure, torso_at, torso_bounds
from gnm_mesh_eval import DIRECTIONS
from gnm_model import body
from gnm_nomo import AUX, MEASURES
from gnm_paths import output_dir
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_simulation import project, raster
from gnm_texel_sections import RATIOS, centroid, rings_at

DOI = "https://doi.org/10.5281/zenodo.3735905"
FILENAME = "NOMO-3d-400-scans_and_tc2_measurements.zip"
URL = f"https://zenodo.org/records/3735905/files/{FILENAME}?download=1"
SHA256 = "a4f99a47225f1cca00f7c53c2680de3e6e7beb762ef27db1d8ba71f4741de2e3"
SIZE = 689761093
PREFIX = Path(FILENAME).stem + "/nomo-scans(repetitions-removed)/"
SIZES = {"female": 177, "male": 179}
WAIST_HEIGHT = {"female": "NaturalWaist_Height", "male": "MaxWaist_Height"}
MODES = ("template", "geometry", "calibrated")
LEVELS = {"torso": RATIOS, "leg": (0.15, 0.20, 0.25, 0.30, 0.35)}
DIMS = ("girth_cm", "width_cm", "depth_cm", "other_directions_mm")
PIXELS = 800
PROTOCOL = (
    "NOMO repetition-removed raw OBJ projections. TC2 height. "
    "Matched subjects. No weight. No hole filling."
)


def get_archive(folder, download):
    def verify(path):
        with path.open("rb") as stream:
            if (
                path.stat().st_size != SIZE
                or hashlib.file_digest(stream, "sha256").hexdigest() != SHA256
            ):
                raise ValueError("NOMO-3d-400 版本或 SHA-256 不符。")

    file = folder / FILENAME
    if file.is_file():
        verify(file)
        return file
    if not download:
        raise FileNotFoundError("尚未下載 NOMO-3d-400。請先閱讀研究條款，再以 --download 取得。")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp) / FILENAME
        with (
            urlopen(URL, timeout=120) as response,
            archive.open("wb") as stream,
            tqdm(total=SIZE, unit="B", unit_scale=True) as ui,
        ):
            while block := response.read(1024 * 1024):
                if stream.tell() + len(block) > SIZE:
                    raise ValueError("NOMO-3d-400 壓縮檔過大。")
                stream.write(block)
                ui.update(len(block))
        verify(archive)
        archive.chmod(0o600)
        archive.replace(file)
    return file


def records(blob):
    """TC² text units are cm. Ignore unrelated fields marked as errors."""
    lines = blob.decode("latin-1").splitlines()
    if not lines or lines[0] != "OPTION UNITS=cm":
        raise ValueError("TC² 尺寸須以 cm 表示。")
    fields = {}
    for line in lines[1:]:
        if line.startswith("MEASURE "):
            key, value = line[8:].split("=", 1)
            if "*" in value:
                continue
            value = float(value)
            if key in fields or not math.isfinite(value):
                raise ValueError("TC² 欄位重複或數值無效。")
            fields[key] = value
    return fields


def samples(path, group):
    """Only use the publisher's repetition-removed subset, matched by stem."""
    with zipfile.ZipFile(path) as z:
        meshes = z.read(PREFIX + group + "_obj.zip")
        tables = z.read(PREFIX + f"TC2_{group.capitalize()}_Meas_txt.zip")
    with zipfile.ZipFile(io.BytesIO(meshes)) as m, zipfile.ZipFile(io.BytesIO(tables)) as t:
        names = sorted(n for n in m.namelist() if n.endswith(".obj"))
        labels = {Path(n).stem: n for n in t.namelist() if n.endswith(".txt")}
        if (
            len(names) != SIZES[group]
            or len(labels) != SIZES[group]
            or {Path(n).stem for n in names} != set(labels)
        ):
            raise ValueError("NOMO 原始掃描與標註無法一對一配對。")
        for name in names:
            row = records(t.read(labels[Path(name).stem]))
            ref = {k: row[v] for k, v in (MEASURES[group] | AUX).items()}
            height = row["Head_Top_Height"]
            waist = row[WAIST_HEIGHT[group]]
            if not (120 <= height <= 230 and 0 < waist < height and min(ref.values()) > 0):
                raise ValueError("NOMO 參考高度或圍度不完整。")
            yield name, height, ref, waist


@lru_cache(maxsize=1)
def meshes(path, group):
    with zipfile.ZipFile(path) as z:
        return zipfile.ZipFile(io.BytesIO(z.read(PREFIX + group + "_obj.zip")))


def surface(blob):
    """Use only indexed triangles. No completion, remeshing or shape prior on the reference."""
    vertices, sep, faces = blob.partition(b"\nf ")
    if not sep:
        raise ValueError("缺少三角面。")
    v = np.fromstring(vertices.replace(b"v ", b" "), sep=" ").reshape(-1, 3)
    f = np.fromstring(faces.replace(b"f ", b" "), sep=" ", dtype=np.int64).reshape(-1, 3) - 1
    if len(f) < 1 or f.min() < 0 or f.max() >= len(v) or not np.isfinite(v).all():
        raise ValueError("原始 OBJ 的座標或三角面不完整。")
    used, idx = np.unique(f, return_inverse=True)
    v = v[used]
    if not 1.2 < np.ptp(v[:, 1]) < 2.3:
        raise ValueError("需公尺制的直立掃描。")
    v[:, 1] -= v[:, 1].min()
    v[:, [0, 2]] -= np.median(v[:, [0, 2]], axis=0)
    return trimesh.Trimesh(vertices=v, faces=idx.reshape(-1, 3), process=False)


def silhouettes(mesh):
    """Both windings contribute to the optical silhouette on an open surface."""
    faces = np.asarray(mesh.faces)
    faces = np.concatenate((faces, faces[:, ::-1]))
    return tuple(
        from_mask(
            raster(project(np.asarray(mesh.vertices), 3.5, angle, 0.5), faces, PIXELS), "mask"
        )
        for angle in (0, 90)
    )


def template(height):
    b = body()
    scale = height / 100 / np.ptp(b.base[:, 1])
    v, j = scale * b.base, scale * b.joints
    offset = v[:, 1].min()
    v[:, 1] -= offset
    j[:, 1] -= offset
    return v, j, measure(b, v, j)[0]


def models(front, side, height):
    """Model inference is independent of scanner labels, group, ID and mesh."""
    fits = {"template": template(height)}
    flags = {}
    shape = None
    for key in MODES[1:]:
        try:
            fit = reconstruct(front, side, height, geometry_only=(key == "geometry")).fit
            fits[key] = fit.vertices, fit.joints, fit.measurements
            flags[key] = fit.flags
            if key == "calibrated":
                shape = fit.x.copy()
        except ValueError:
            fits[key] = None
    return fits, flags, shape


def spans(ring):
    return np.r_[ring.area, np.ptp(ring.points[ring.vertices] @ DIRECTIONS, axis=0)]


def observed(mesh, level, kind, *, raw):
    """Require both legs or a closed central trunk. For a raw trunk require both arms."""
    y = mesh.vertices[:, 1]
    try:
        rings = rings_at(mesh, (level - y.min()) / np.ptp(y))
    except (ValueError, QhullError):
        return None
    if kind == "leg":
        if len(rings) != 2:
            return None
        return np.mean([spans(h) for h in rings], axis=0)
    if kind != "torso":
        raise ValueError("未知截面。")
    if not rings:
        return None
    if raw:
        if len(rings) != 3:
            return None
        x = centroid(rings[0])[0]
        arms = sorted(centroid(h)[0] for h in rings[1:])
        if not arms[0] < x < arms[1]:
            return None
    return spans(rings[0])


def deltas(target, prediction):
    d = prediction - target
    # Width index 0 is front, 6 is side. Here d[0] is the perimeter.
    other = np.delete(d[1:], [0, 6])
    return np.r_[d[[0, 1, 7]] * 100, abs(other).mean() * 1000]


def evaluate_shape(mesh, fits, height):
    fit_meshes = {k: trimesh.Trimesh(fits[k][0], body().surface, process=False) for k in MODES}
    out = {}
    for kind, ratios in LEVELS.items():
        errors = np.full((len(ratios), len(MODES), len(DIMS)), np.nan)
        found = np.zeros(len(ratios), bool)
        for i, r in enumerate(ratios):
            level = r * height / 100
            ref = observed(mesh, level, kind, raw=True)
            if ref is None:
                continue
            found[i] = True
            estimates = [observed(v, level, kind, raw=False) for v in fit_meshes.values()]
            if all(e is not None for e in estimates):
                errors[i] = np.array([deltas(ref, e) for e in estimates])
        out[kind] = (found, errors)
    return out


def run(job):
    path, group, name, height = job
    mesh = surface(meshes(path, group).read(name))
    result = {"mesh_height_cm": float(np.ptp(mesh.vertices[:, 1]) * 100)}
    try:
        front, side = silhouettes(mesh)
    except ValueError:
        return result
    fits, flags, shape = models(front, side, height)
    result["flags"] = flags
    result["measurements"] = {
        k: {key: 100 * v for key, v in fit[2].items()} for k, fit in fits.items() if fit is not None
    }
    if len(result["measurements"]) == len(MODES):
        result["sections"] = evaluate_shape(mesh, fits, height)
        # Only for the parent process's post-fit comparison at TC²'s waist height.
        v, j, m = fits["calibrated"]
        lo, hi = torso_bounds(
            body(), j, m["crotch_height"], measure(body(), v, j)[1]["hip"].path[0, 1]
        )
        result["ruler"] = (lo, hi, shape)
    return result


def difference(values):
    """First minus second. Each row already represents one distinct scan."""
    if not len(values):
        return None
    d = np.asarray(values)
    if d.ndim != 1 or not np.isfinite(d).all():
        raise ValueError("需要每人一筆有效差值。")
    return {
        "reduction": float(d.mean()),
        "ci95": _interval(d),
        "improved": int((d > 1e-8).sum()),
        "worse": int((d < -1e-8).sum()),
    }


def per_mode(values):
    """Rows are people. Columns are shape methods. Units depend on the requested metric."""
    if not len(values):
        return {"people": 0}
    x = np.array(values)
    if x.shape != (len(values), len(MODES)) or not np.isfinite(x).all():
        raise ValueError("各方法須有相同的有效掃描。")
    result = {"people": len(x)}
    for index, key in enumerate(MODES):
        col = x[:, index]
        result[key] = {"mae": float(abs(col).mean()), "bias": float(col.mean())}
        if key != "calibrated":
            result[f"{key}_minus_calibrated"] = difference(abs(col) - abs(x[:, -1]))
    return result


def sections_summary(results, kind):
    found, errors = map(np.stack, zip(*(r["sections"][kind] for r in results), strict=True))
    valid = np.isfinite(errors).all(axis=(2, 3))
    if (valid & ~found).any():
        raise ValueError("不得補全缺少的掃描截面。")
    levels = {}
    for i, ratio in enumerate(LEVELS[kind]):
        group = levels[str(ratio)] = {
            "raw_closed": int(found[:, i].sum()),
            "matched": int(valid[:, i].sum()),
        }
        for j, dim in enumerate(DIMS):
            metric = per_mode(errors[valid[:, i], i, :, j])
            if dim == DIMS[-1] and metric["people"]:
                for key in MODES:
                    metric[key].pop("bias")
            group[dim] = metric
    count = valid.sum(axis=1)
    keep = count > 0
    total = {"people": int(keep.sum()), "sections": int(count.sum())}
    # Equal people. Within a person, give each observable height equal weight.
    if keep.any():
        totals = np.where(valid[:, :, None, None], abs(errors), 0.0).sum(axis=1)
        avg = totals[keep] / count[keep, None, None]
        for j, dim in enumerate(DIMS):
            v = per_mode(avg[:, :, j])
            for key in MODES:
                v[key].pop("bias")
            total[dim] = v
    return {"all": total, "levels": levels}


def at_waist(accepted, key):
    """Read the original named waist landmark only after both fits have finished."""
    b = body()
    errors = []
    for (_, _, labels, waist), result in accepted:
        lo, hi, x = result["ruler"]
        if not lo <= waist / 100 <= hi:
            continue
        v = b.vertices(x)
        v[:, 1] -= v[:, 1].min()
        girth = torso_at(b, v, waist / 100).area * 100
        value = result["measurements"]["calibrated"][key]
        errors.append([value - labels[key], girth - labels[key]])
    if not errors:
        return {"people": 0}
    a, b = np.asarray(errors).T
    return {
        "people": len(errors),
        "named": stats(a, np.arange(len(a))),
        "at_label_height": stats(b, np.arange(len(b))),
        "named_minus_at_label_height": difference(abs(a) - abs(b)),
    }


def summary(group, rows, results):
    keys = list(MEASURES[group])
    metrics = [*keys, *AUX]
    pairs = list(zip(rows, results, strict=True))
    accepted = [(row, r) for row, r in pairs if "sections" in r]
    all_rows = {
        "scans": len(pairs),
        "keys": keys,
        "references": MEASURES[group] | AUX,
        "mesh_minus_record_height_cm": stats(
            np.array([r["mesh_height_cm"] - row[1] for row, r in pairs]), np.arange(len(pairs))
        ),
        "success": {k: sum(k in r.get("measurements", {}) for _, r in pairs) for k in MODES},
        "matched": len(accepted),
    }
    if not accepted:
        return all_rows
    all_rows["warnings"] = dict(
        Counter(key for _, r in accepted for key in r["flags"]["calibrated"])
    )
    all_rows["with_warnings"] = sum(bool(r["flags"]["calibrated"]) for _, r in accepted)
    errors = np.array(
        [
            [[r["measurements"][mode][k] - row[2][k] for k in metrics] for mode in MODES]
            for row, r in accepted
        ]
    )
    all_rows["cm"] = {k: per_mode(errors[:, :, j]) for j, k in enumerate(metrics)}
    macro = abs(errors[:, :, :3]).mean(axis=2)
    primary = all_rows["primary_cm"] = per_mode(macro)
    for j, key in enumerate(MODES):
        primary[key].pop("bias")
        primary[key]["ci95"] = _interval(macro[:, j])
        primary[key]["all_three_within_5cm_pct"] = float(
            100 * (abs(errors[:, j, :3]).max(axis=1) <= 5).mean()
        )
    all_rows["waist_cm"] = {"reference": WAIST_HEIGHT[group], **at_waist(accepted, keys[1])}
    return all_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="僅供科學研究。NOMO-3d-400 約 658 MiB。"
    )
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int, help="每個標註組前 N 人，另存 smoke。")
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--limit 及 --workers 須為正整數。")
    path = get_archive(args.data / "nomo400", args.download)
    report = {
        "source": DOI,
        "archive_sha256": SHA256,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "protocol": PROTOCOL,
        "distance_m": 3.5,
        "apparent_height_px": PIXELS,
        "height": "Head_Top_Height",
        "weight": None,
        "tape_levels": LEVELS,
        "groups": {},
    }
    valid = []
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for group in SIZES:
            rows = list(samples(path, group))[: args.limit]
            jobs = [(path, group, name, h) for name, h, _, _ in rows]
            results = tqdm(
                pool.imap(run, jobs, chunksize=1), desc=group, total=len(jobs), mininterval=20
            )
            output = list(results)
            valid.extend(r for r in output if "sections" in r)
            item = report["groups"][group] = summary(group, rows, output)
            print(group, item["success"], item.get("primary_cm"))
    if valid:
        report["sections"] = {kind: sections_summary(valid, kind) for kind in LEVELS}
    directory = output_dir("evaluation") / "photo"
    directory.mkdir(exist_ok=True)
    dest = directory / ("nomo_scans_smoke.json" if args.limit else "nomo_scans.json")
    with TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        stage.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
