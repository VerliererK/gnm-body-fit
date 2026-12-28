"""獨立皮尺測試。從 SINTEF 真人點雲投影兩張剪影，不把點雲或裁縫標註交給擬合器。"""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import tarfile
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage
from threadpoolctl import threadpool_limits

from gnm_benchmark import stats
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import MATTING, from_mask, segment
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH

DOI = "https://doi.org/10.82923/h5fd-s294"
RECORD = "https://api.nva.unit.no/publication/01a0422ea3df-96a465de-cb44-4c4f-92e8-7852e04216a0"
# Download only the two small processed files, never the raw camera recordings.
FILES = {
    "measurements.csv": (
        "5981b58e-c1b8-49b4-afe2-7f327bc6bab9",
        3549,
        "bd156589a006f89afa66af688950c5139f26f024d3a7fae3efa493307678527e",
    ),
    "point-clouds.tar.gz": (
        "925f8b7b-2992-4d73-a2dc-76707fe35116",
        36463431,
        "59adb3769b574950fdead33e5d348e9f1dcb0222dfb6f3a2fd63d372dfebe3f5",
    ),
}


def verify(path):
    _, size, expected = FILES[path.name]
    if path.stat().st_size != size:
        raise ValueError(f"SINTEF 檔案大小錯誤 {path.name}")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"SINTEF 檔案驗證失敗 {path.name}")


def get_files(folder, download):
    if download:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, (identifier, size, _) in FILES.items():
        path = folder / name
        if path.exists():
            verify(path)
            continue
        if not download:
            raise FileNotFoundError(f"找不到 {name}，使用 --download 取得研究資料。")
        request = Request(f"{RECORD}/filelink/{identifier}", headers={"Accept": "application/json"})
        with urlopen(request, timeout=30) as response:
            url = json.load(response)["id"]
        if not url.startswith("https://"):
            raise ValueError("SINTEF 檔案連結無效。")
        with TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / name
            with urlopen(url, timeout=90) as response:
                staged.write_bytes(response.read(size + 1))
            verify(staged)
            os.replace(staged, path)


def references(folder):
    keys = {"Bust": "chest", "Waist": "waist", "Hip": "hip"}
    targets = {}
    with (folder / "measurements.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            if row["Measurement location"] in keys:
                subject = row["Point cloud"].split("_")[1]
                key = keys[row["Measurement location"]]
                targets.setdefault(subject, {})[key] = 100 * float(row["Tailor"])
    return targets


def clouds(folder):
    with tarfile.open(folder / "point-clouds.tar.gz", mode="r|gz") as archive:
        for entry in archive:
            match = re.search(r"_(p\d\d)_(A|cactus-narrow)\.ply$", entry.name)
            if not match or not entry.isfile():
                continue
            with archive.extractfile(entry) as src:
                cloud = trimesh.load(io.BytesIO(src.read()), file_type="ply", process=False)
            yield *match.groups(), np.asarray(cloud.vertices), np.asarray(cloud.colors)[:, :3]


def camera_frame(points):
    """Align the two views without referring to any circumferences.

    All clouds are upright. Arm spread supplies the horizontal direction.
    The central strip excludes raised hands from the estimate of stature.
    """
    v = points.copy()
    v[:, 1] -= np.min(v[:, 1])
    trunk = (v[:, 1] > 0.85) & (v[:, 1] < 1.25)
    v[:, [0, 2]] -= np.median(v[trunk][:, [0, 2]], axis=0)
    upper = v[v[:, 1] > 0.9, :][:, [0, 2]]
    _, axes = np.linalg.eigh(np.cov(upper.T))
    right = axes[:, -1]
    if right[0] < 0:
        right = -right
    v[:, [0, 2]] = v[:, [0, 2]] @ np.array([right, [-right[1], right[0]]]).T
    height = v[abs(v[:, 0]) < 0.15, 1].max()
    v[:, 1] -= height / 2
    return v, float(height)


def project(points, side, distance=3.5, colors=None):
    """Perspective projection at waist height with 2.5 mm pixel spacing."""
    lateral, depth = (2, 0) if side else (0, 2)
    uv = points[:, [lateral, 1]] / (1 - points[:, depth, None] / distance)
    xy = np.rint(uv * 400).astype(int)
    xy -= xy.min(axis=0) - 20
    grid = np.zeros((xy[:, 1].max() + 21, xy[:, 0].max() + 21), dtype=bool)
    grid[xy[:, 1], xy[:, 0]] = True
    # Close small holes from sampling on a 3-D surface. Do not expand the
    # external boundary by the radius of a point splat.
    yy, xx = np.ogrid[-4:5, -4:5]
    mask = ndimage.binary_closing(grid, structure=xx**2 + yy**2 <= 16)
    mask = ndimage.binary_fill_holes(mask)
    if colors is None:
        return from_mask(mask[::-1], source="cloud_projection")
    # Optional separate test of matting on projections with the scan's measured
    # intensities. All three PLY color channels are equal. This is grayscale,
    # with a uniform background, not a smartphone photograph.
    idx = np.argsort(points[:, depth])
    visible = np.full(grid.shape, -1, np.int32)
    visible[xy[idx, 1], xy[idx, 0]] = idx
    nearest = ndimage.distance_transform_edt(~grid, return_distances=False, return_indices=True)
    foreground = colors[visible[tuple(nearest)]]
    rgb = ndimage.median_filter(foreground, size=(3, 3, 1))
    rgb[~mask] = [205, 210, 213]
    # Give both views normal phone-like margins.
    w, h = max(640, grid.shape[1] + 48), max(960, grid.shape[0] + 48)
    image = Image.new("RGB", (w, h), (205, 210, 213))
    image.paste(Image.fromarray(rgb[::-1]), ((w - grid.shape[1]) // 2, (h - grid.shape[0]) // 2))
    matte, source = segment(image, mode="photo")
    return from_mask(np.asarray(matte) >= 128, source=source)


def infer(points, geometry, colors=None):
    v, h = camera_frame(points)
    front = project(v, False, colors=colors)
    side = project(v, True, colors=colors)
    result = reconstruct(front, side, h * 100, geometry_only=geometry)
    return result.fit.measurements, result.fit.flags


def evaluate(folder, geometry, grayscale=False):
    labels = references(folder)
    groups = {"A": [], "cactus-narrow": []}
    if grayscale:
        groups["A_grayscale"] = []
    errors_by_group = {k: Counter() for k in groups}
    for subject, pose, vertices, colors in clouds(folder):
        methods = [(pose, None)]
        if grayscale and pose == "A":
            methods.append(("A_grayscale", colors))
        for name, texture in methods:
            try:
                measured, flags = infer(vertices, geometry, texture)
                groups[name].append((subject, measured, flags))
            except ValueError as exc:
                errors_by_group[name][str(exc)] += 1
    report = {
        "source": DOI,
        "unit": "cm",
        "input": "two projected masks, scan stature, no weight",
        "model_sha256": None if geometry else hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
    }
    if grayscale:
        report["matting"] = MATTING
    for pose, cases in groups.items():
        if not cases:
            report[pose] = {"pairs": 0, "failures": dict(errors_by_group[pose])}
            continue
        subjects = np.array([s for s, _, _ in cases])
        keys = {"chest": "chest", "waist": "waist", "hip": "hip"}
        if "natural_waist" in cases[0][1]:
            keys["waist"] = "natural_waist"
        errors = np.array([[100 * m[keys[k]] - labels[s][k] for k in CIRC] for s, m, _ in cases])
        metrics = {k: stats(x, subjects) for k, x in zip(CIRC, errors.T, strict=True)}
        report[pose] = {
            "people": len(set(subjects)),
            "pairs": len(cases),
            "failures": dict(errors_by_group[pose]),
            "source": "grayscale projection + matting"
            if pose == "A_grayscale"
            else "projection mask",
            "measurements": metrics,
            "mesh_keys": keys,
            "macro_mae_cm": float(np.mean([m["mae"] for m in metrics.values()])),
            "warnings_by_pair": dict(Counter(k for _, _, flags in cases for k in flags)),
        }
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--download", action="store_true", help="下載約 36 MB，CC BY-SA 4.0")
    p.add_argument("--geometry-only", action="store_true")
    p.add_argument("--grayscale", action="store_true", help="另測 A 姿勢點雲灰階投影的自動去背。")
    args = p.parse_args()
    folder = args.data / "sintef"
    get_files(folder, args.download)
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("sintef_geometry.json" if args.geometry_only else "sintef.json")
    with threadpool_limits(limits=1, user_api="blas"):
        report = evaluate(folder, args.geometry_only, args.grayscale)
    dest.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(dest)
    for pose in ("A", "cactus-narrow", "A_grayscale"):
        if pose in report:
            print(
                pose,
                report[pose].get("people", 0),
                "people, MAE (cm)",
                {k: round(m["mae"], 2) for k, m in report[pose].get("measurements", {}).items()},
                report[pose]["failures"],
            )


if __name__ == "__main__":
    main()
