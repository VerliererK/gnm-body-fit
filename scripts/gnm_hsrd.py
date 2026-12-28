"""HSRD-100 真人掃描的彩色投影實驗。成人泳裝單例，無法估計群體誤差。"""

import argparse
import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np
import trimesh
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_datasets import DATA
from gnm_export import export_files, viewer_html, viewer_payload
from gnm_model import body
from gnm_paths import output_dir
from gnm_photos import MATTING, from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_texel_sections import RATIOS, centroid, rings_at

# Digital Reality Lab, HSRD-100. CC BY 4.0, https://www.digitalrealitylab.com/
SOURCE = "https://huggingface.co/datasets/digitalrealitylab/HSRD-100"
REVISION = "30afa4d7d40a2096bd9394c1d62a27002928a381"
POSE = "HSR0042-Body-045"
NAME = POSE + "-Scan-LOD1.zip"
URL = f"{SOURCE}/resolve/{REVISION}/data/HSR0042/{POSE}/scans/{NAME}"
SIZE = 54_749_786
SHA256 = "5d0c9d371b3209b643ba38d1fbbc997a5d13a960690dd289e686625e9b423f29"
HEIGHT = 179.0
WEIGHT = 112.0
FRAME = (1280, 1920)
DISTANCE = 3.5


def download_scan(folder, download):
    path = folder / NAME

    def verify(p):
        if p.stat().st_size != SIZE or hashlib.sha256(p.read_bytes()).hexdigest() != SHA256:
            raise ValueError("HSRD-100 掃描檔案版本不符。")

    if not path.exists():
        if not download:
            raise FileNotFoundError("缺少 HSRD-100 單例，請先用 --download。")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / NAME
            with urlopen(URL, timeout=120) as response:
                staged.write_bytes(response.read(SIZE + 1))
            verify(staged)
            staged.replace(path)
    else:
        verify(path)
    return path


def load_scan(path):
    """Keep shared vertices at UV seams for independently measurable sections."""
    with zipfile.ZipFile(path) as z:
        person = json.loads(z.read("person_metadata.json"))
        if (person["Height"], person["Weight"]) != (HEIGHT, WEIGHT) or person["Age"] < 18:
            raise ValueError("示範拍攝資料與指定的 HSRD-100 成人樣本不同。")
        lines = z.read(POSE + "_LOD1.obj").decode("ascii").splitlines()
        with Image.open(io.BytesIO(z.read(POSE + "_LOD1_u0_v0_diffuse.png"))) as src:
            texture = np.array(src.convert("RGB"))

    def values(prefix):
        return " ".join(row[len(prefix) :] for row in lines if row.startswith(prefix))

    data = np.fromstring(values("v "), sep=" ").reshape(-1, 6)
    coord = np.fromstring(values("vt "), sep=" ").reshape(-1, 2)
    index = (
        np.fromstring(values("f ").replace("/", " "), sep=" ", dtype=np.int64).reshape(-1, 3, 2) - 1
    )
    faces, uv_faces = index[:, :, 0], index[:, :, 1]
    # The distributed OBJ references a second texture on a small part of one
    # arm, but the archive supplies only u0. Use the scan's own vertex colours
    # for u1. Do not fill or change geometry anywhere.
    material = []
    first = None
    for row in lines:
        if row.startswith("usemtl "):
            first = row.endswith("_u0_v0")
        elif row.startswith("f "):
            if first is None:
                raise ValueError("HSRD-100 未指定貼圖分區。")
            material.append(first)
    if (len(data), len(faces), sum(material)) != (50016, 100028, 97800):
        raise ValueError("HSRD-100 頂點、三角面或貼圖分區有誤。")
    # OBJ is Z-up, looking towards +Y. Camera looks along -Z in GNM coordinates.
    v = data[:, [0, 2, 1]].copy()
    v[:, 0] *= -1
    v -= np.mean([v.max(0), v.min(0)], axis=0)
    m = trimesh.Trimesh(v, faces, process=False)
    if not m.is_watertight or not 1.2 < np.ptp(v[:, 1]) < 2.3:
        raise ValueError("需要完整的公尺制直立掃描。")
    return m, data[:, 3:] * 255, coord[uv_faces], np.array(material), texture


def rasterize(xy, depth, faces, shape):
    """Visibility buffer with perspective-correct barycentric coordinates.

    Evaluate pixel centres in batches of projected triangle bounding boxes.
    Both windings are supported. Take the closest intersection along each ray.
    """
    h, w = shape
    screen = xy[faces]
    lo = np.maximum(np.ceil(screen.min(1)).astype(int), [0, 0])
    hi = np.minimum(np.floor(screen.max(1)).astype(int), [w - 1, h - 1])
    size = (hi - lo + 1).clip(min=0)
    counts = size.prod(1)
    zbuf = np.zeros(h * w)
    which = np.full(h * w, -1, dtype=np.int32)
    weights = np.zeros((h * w, 3), np.float32)
    start = 0
    while start < len(faces):
        end = min(start + 4096, len(faces))
        n = counts[start:end]
        ids = np.repeat(np.arange(start, end), n)
        start = end
        if not len(ids):
            continue
        k = np.arange(len(ids)) - np.repeat(n.cumsum() - n, n)
        yy, xx = np.divmod(k, size[ids, 0])
        x, y = xx + lo[ids, 0], yy + lo[ids, 1]
        a, b, c = screen[ids].transpose(1, 2, 0)
        x0, y0 = a
        bx, by = b - a
        cx, cy = c - a
        area = bx * cy - by * cx
        inv = np.divide(1.0, area, out=np.zeros_like(area), where=abs(area) > 1e-10)
        u = ((x - x0) * cy - (y - y0) * cx) * inv
        v = ((y - y0) * bx - (x - x0) * by) * inv
        bary = np.column_stack([1 - u - v, u, v])
        hit = (inv != 0) & (bary.min(1) >= -1e-9)
        ids = ids[hit]
        pixel = (y[hit] * w + x[hit]).astype(int)
        bc = bary[hit] / depth[faces[ids]]
        inv_depth = bc.sum(1)
        np.maximum.at(zbuf, pixel, inv_depth)
        winning = inv_depth == zbuf[pixel]
        which[pixel[winning]] = ids[winning]
        weights[pixel[winning]] = bc[winning] / inv_depth[winning, None]
    fg = which >= 0
    return fg.reshape(shape), which[fg], weights[fg]


def project(points, yaw):
    """Pinhole projection, point centres at integer pixel coordinates."""
    x, y, z = points.T
    c, s = np.cos(np.deg2rad(yaw)), np.sin(np.deg2rad(yaw))
    depth = DISTANCE - (s * x + c * z)
    # Same lens, sensor, pitch and scale for front and side.
    w, h = FRAME
    focal = h * 0.80 * DISTANCE / (HEIGHT / 100)
    screen = np.column_stack([c * x - s * z, -y]) * focal / depth[:, None] + [
        (w - 1) / 2,
        (h - 1) / 2,
    ]
    return screen, depth


def render(pair, yaw):
    """Generate an RGB input and a separate exact-coverage control."""
    mesh, colors, uv, material, texture = pair
    w, h = FRAME
    screen, depth = project(mesh.vertices, yaw)
    mask, index, bc = rasterize(screen, depth, mesh.faces, (h, w))
    colour = np.empty((len(index), 3), np.float32)
    textured = material[index]
    coords = np.einsum("ij,ijk->ik", bc[textured], uv[index[textured]])
    u, v = np.clip(coords, 0, 1).T
    a, b = texture.shape[:2]
    colour[textured] = texture[
        np.rint((1 - v) * (a - 1)).astype(int), np.rint(u * (b - 1)).astype(int)
    ]
    other = index[~textured]
    colour[~textured] = np.einsum("ij,ijk->ik", bc[~textured], colors[mesh.faces[other]])
    img = np.full((h, w, 3), [226, 229, 228], np.uint8)
    img[mask] = np.clip(np.round(colour), 0, 255).astype(np.uint8)
    rgb = Image.fromarray(img).resize((640, 960), Image.Resampling.LANCZOS)
    jpg = io.BytesIO()
    rgb.save(jpg, "JPEG", quality=92)
    return jpg.getvalue(), mask.reshape(h // 2, 2, w // 2, 2).sum((1, 3)) >= 2


def sections(mesh, *, reference=False):
    """Convex tape, physically scaled front/back, no model-dependent alignment."""
    rows, paths = [], {}
    for i, ratio in enumerate(RATIOS):
        rings = rings_at(mesh, ratio)
        # At these levels the raw scan has one torso and two detached arms.
        # The bind pose may have hands ending above the lower levels.
        if not rings or (reference and len(rings) != 3):
            raise ValueError("無法在指定的軀幹高度分離手臂。")
        hull = rings[0]
        p = hull.points[hull.vertices]
        xz = (p - centroid(hull)) * 100
        level = mesh.bounds[0, 1] + ratio * mesh.extents[1]
        paths[f"layer{i}"] = np.round(
            np.column_stack((p[:, 0], np.full(len(p), level), p[:, 1])), 6
        ).tolist()
        rows.append(
            {
                "ratio": ratio,
                "height_cm": round(float(ratio * mesh.extents[1] * 100), 4),
                "girth_cm": round(float(hull.area * 100), 4),
                "width_cm": round(float(np.ptp(xz[:, 0])), 4),
                "depth_cm": round(float(np.ptp(xz[:, 1])), 4),
                "path_xz_cm": np.round(xz, 4).tolist(),
            }
        )
    return rows, paths


def evaluate(scan):
    rendered = [render(scan, yaw) for yaw in (0, 90)]
    jpegs = [encoded for encoded, _ in rendered]
    rgb = [read_view(io.BytesIO(encoded)) for encoded in jpegs]
    controls = [from_mask(mask) for _, mask in rendered]
    if any(v.source != "ppmattingv2" for v in rgb):
        raise ValueError("兩張彩色 JPEG 都必須經過去背。")
    iou = [
        np.count_nonzero(a.mask & b.mask) / np.count_nonzero(a.mask | b.mask)
        for a, b in zip(rgb, controls, strict=True)
    ]
    results = {}
    digests = set()
    models = {}
    # Neither the scanner's height nor any section of it is used for fitting.
    for mode, weight in (("height", None), ("both", WEIGHT)):
        entry = {}
        for source, views in (("rgb", rgb), ("control", controls)):
            reconstruction = reconstruct(*views, HEIGHT, weight)
            digests.add(reconstruction.calibration_sha256)
            fit = reconstruction.fit
            mesh = trimesh.Trimesh(fit.vertices, body().surface, process=False)
            rows, paths = sections(mesh)
            entry[source] = {
                "sections": rows,
                "measurements_cm": {
                    k: round(100 * fit.measurements[k], 4) for k in ("chest", "waist", "hip")
                },
                "flags": fit.flags,
            }
            if source == "rgb":
                files = export_files(reconstruction, include_viewer=False)
                # Extra ratio paths exist only in this dedicated study page.
                files["sections.json"] = json.dumps(
                    {**json.loads(files["sections.json"]), **paths}
                ).encode()
                models[mode] = files
        results[mode] = entry

    if len(digests) != 1 or None in digests:
        raise ValueError("示範模型未使用相同的 BodyM 校正。")
    reference, raw_paths = sections(scan[0], reference=True)
    for i, row in enumerate(reference):
        points = np.asarray(raw_paths[f"layer{i}"])
        # Project after prediction. The JPEG fed to matting has no markings.
        for view, yaw in (("front", 0), ("side", 90)):
            screen, _ = project(points, yaw)
            row[view + "_px"] = np.round((screen + 0.5) / 2, 3).tolist()
    for entry in results.values():
        for mode in ("rgb", "control"):
            errors = [
                p["girth_cm"] - q["girth_cm"]
                for p, q in zip(entry[mode]["sections"], reference, strict=True)
            ]
            entry[mode]["girth_mae_cm"] = round(float(np.mean(np.abs(errors))), 4)
    report = {
        "source": SOURCE,
        "revision": REVISION,
        "pose": POSE,
        "archive_sha256": SHA256,
        "license": "HSRD-100 by Digital Reality Lab, CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "changes": (
            "Rendered front and side JPEGs with the original texture and fallback vertex "
            "colours, measured sections and reconstructed two GNM models. Geometry of "
            "the reference scan was not modified. BodyM calibration is non-commercial."
        ),
        "model_sha256": digests.pop(),
        "matting": MATTING,
        "input": {
            "height_cm": HEIGHT,
            "optional_weight_kg": WEIGHT,
            "kind": "scan projections",
            "distance_m": DISTANCE,
        },
        "people": 1,
        "scan_height_cm": round(float(scan[0].extents[1] * 100), 4),
        "iou": iou,
        "reference": reference,
        "estimates": results,
    }
    return report, jpegs, models


def build_page(report, images, models):
    extra = {
        "height": viewer_payload(models["height"]),
        "study": report,
        "images": [base64.b64encode(blob).decode("ascii") for blob in images],
    }
    return viewer_html(models["both"], comparison=extra, study="scan")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument(
        "--download", action="store_true", help="取得一份 55 MB 的 HSRD-100 LOD1 掃描，CC BY 4.0。"
    )
    args = parser.parse_args()
    archive = download_scan(args.data / "hsrd", args.download)
    with threadpool_limits(limits=1, user_api="blas"):
        report, images, models = evaluate(load_scan(archive))
    html = build_page(report, images, models)
    folder = output_dir("samples") / "hsrd"
    folder.mkdir(exist_ok=True)
    payload = {
        "front.jpg": images[0],
        "side.jpg": images[1],
        "case.json": (
            json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        ).encode(),
        "case.html": html,
    }
    with TemporaryDirectory(dir=folder) as tmp:
        for name, data in payload.items():
            (Path(tmp) / name).write_bytes(data)
        for name in payload:
            (Path(tmp) / name).replace(folder / name)
    for mode, entry in report["estimates"].items():
        print(mode, "五截面平均周長絕對差", entry["rgb"]["girth_mae_cm"], "cm")
    print(folder / "case.html")


if __name__ == "__main__":
    main()
