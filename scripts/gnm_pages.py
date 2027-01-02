"""Build a self-contained static site using only allowlisted public inputs."""

import argparse
import base64
import gzip
import hashlib
import json
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw
from threadpoolctl import threadpool_limits

import gnm_coverage as coverage
import gnm_perspective as lens
from gnm_example import SAMPLE, public_file
from gnm_export import viewer_script
from gnm_measure import length_sites
from gnm_model import body
from gnm_paths import ROOT, output_dir
from gnm_real_example import DIRECTORY, public_bytes
from gnm_wasm_assets import (
    WASM,
    build,
    sha256,
    write_calibration,
    write_model,
    write_onnx_fp16,
)
from gnm_weights import CACHE, MATTE, Weights

SOURCE = Path(__file__).with_name("browser")
# Split assets larger than 7 MiB into resumable SHA-256 verified parts.
PART_BYTES = 7 * 1024 * 1024
RUNTIME = CACHE / "gnm-body-fit" / "web" / "1.31.1"
POSE_REV = "48b10fa505aeb51fbd127fc60a5c660040e823b7"
POSE_PATH = f"opencv/opencv_zoo/{POSE_REV}/models/pose_estimation_mediapipe"
POSE = Weights(
    "MediaPipe Pose (OpenCV Zoo)",
    f"https://media.githubusercontent.com/media/{POSE_PATH}/pose_estimation_mediapipe_2023mar.onnx",
    "pose_estimation_mediapipe_2023mar.onnx",
    "9d89c599319a18fb7d2e28451a883476164543182bafca5f09eb2cf767ed2f3f",
    5_557_238,
    CACHE / "gnm-body-fit" / "web" / "pose",
)
POSE_LICENSE = Weights(
    "MediaPipe Pose licence",
    f"https://raw.githubusercontent.com/{POSE_PATH}/LICENSE",
    "MediaPipe-Pose-LICENSE.txt",
    "58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd",
    11_357,
    POSE.cache_dir,
)
ORT = Weights(
    "ONNX Runtime Web 1.31.1",
    "https://registry.npmjs.org/onnxruntime-web/-/onnxruntime-web-1.31.1.tgz",
    "onnxruntime-web-1.31.1.tgz",
    "bdccdb9fbb9ab537247c0c734e9b1d2b1b338b4f2a09faa58f0dc1cfa27c312c",
    34_586_352,
    RUNTIME,
)
NOTICES = (
    ("LICENSE", 1073, "2f07c72751aed99790b8a4869cf2311df85a860b22ded05fa22803587a48922c"),
    (
        "ThirdPartyNotices.txt",
        338088,
        "143764b952fdb1a7c69ce653bfba74a7744d6a8a573bfb73e235fba356c83de3",
    ),
)
RUNTIME_FILES = (
    "ort.wasm.min.mjs",
    "ort-wasm-simd-threaded.mjs",
    "ort-wasm-simd-threaded.wasm",
)
STATIC = (
    "index.html",
    "style.css",
    "app.mjs",
    "support.mjs",
    "language.mjs",
    "photo.mjs",
    "pixels.mjs",
    "fit.mjs",
    "worker.mjs",
    "resources.mjs",
    "offline.mjs",
    "jobs.mjs",
    "capture.mjs",
    "viewfinder.mjs",
    "signals.mjs",
    "screen.mjs",
    "spoken.mjs",
    "level.mjs",
    "selfie.mjs",
    "shot-review.mjs",
    "practice.mjs",
    "framing.mjs",
    "pose.mjs",
    "pose-check.mjs",
    "results.mjs",
    "overlay.mjs",
    "export.mjs",
    "editor.mjs",
    "mask.mjs",
    "paint-view.mjs",
    "info.mjs",
    "guide.mjs",
    "diagrams.mjs",
    "review.mjs",
    "front.svg",
    "side.svg",
    "mark.svg",
    "manifest.webmanifest",
)


def write_runtime(site):
    """Extract only the exact browser distribution. Never run npm lifecycle hooks."""
    with tarfile.open(ORT.resolve(), "r:gz") as archive:
        for name in RUNTIME_FILES:
            entry = archive.getmember("package/dist/" + name)
            if not entry.isfile():
                raise ValueError("Unexpected ONNX Runtime archive entry")
            with archive.extractfile(entry) as src, (site / name).open("wb") as dest:
                shutil.copyfileobj(src, dest)
    for name, size, digest in NOTICES:
        url = "https://raw.githubusercontent.com/microsoft/onnxruntime/v1.31.1/" + name
        filename = "onnxruntime-" + name + (".txt" if name == "LICENSE" else "")
        source = Weights(name, url, filename, digest, size, RUNTIME)
        shutil.copyfile(source.resolve(), site / filename)


def write_examples(site):
    samples = {}
    for key, folder, reader in (("bodym", SAMPLE, public_file), ("comfi", DIRECTORY, public_bytes)):
        info = json.loads(reader(folder, "sample.json"))
        record = {k: info[k] for k in ("height_cm", "weight_kg")}
        for view in ("front", "side"):
            name = f"{key}-{view}.png"
            (site / name).write_bytes(reader(folder, f"{view}.png"))
            record[view] = name
        samples[key] = record
    return samples


def write_icons(site):
    # Keep the two nested contours within the maskable icon's safe zone.
    for size in (180, 192, 512):
        image = Image.new("RGB", (1024, 1024), "#145348")
        canvas = ImageDraw.Draw(image)
        for radius, color in ((300, "#ecf8e9"), (155, "#b8e4b0")):
            canvas.ellipse(
                (512 - radius, 512 - radius, 512 + radius, 512 + radius), outline=color, width=60
            )
        canvas.rectangle((485, 120, 539, 903), fill="#145348")
        canvas.rounded_rectangle((485, 172, 539, 852), radius=27, fill="#ecf8e9")
        image.resize((size, size), Image.Resampling.LANCZOS).save(site / f"icon-{size}.png")


def describe(path):
    return {"url": path.name, "sha256": sha256(path), "bytes": path.stat().st_size}


def package_binary(path, key, assets, bundles):
    """Keep a whole-file digest and store each resumable part just once."""
    item = describe(path)
    if item["bytes"] <= PART_BYTES:
        item["url"] = f"{path.stem}-{item['sha256'][:16]}{path.suffix}"
        path.rename(path.with_name(item["url"]))
        assets[key] = item
        return
    parts = []
    with path.open("rb") as src:
        while data := src.read(PART_BYTES):
            digest = hashlib.sha256(data).hexdigest()
            part = f"{key}{len(parts)}"
            url = f"{path.stem}-{len(parts):02d}-{digest[:16]}{path.suffix}"
            path.with_name(url).write_bytes(data)
            assets[part] = {"url": url, "sha256": digest, "bytes": len(data)}
            parts.append(part)
    path.unlink()
    bundles[key] = {
        "bytes": item["bytes"],
        "sha256": item["sha256"],
        "parts": parts,
        "legacy": path.stem + "-",
    }


def write_review(path):
    """Pack the verified, advisory-only endpoint and camera checks without retraining."""
    layout = {}
    with path.open("wb") as dest:
        for source in (coverage, lens):
            weights = source.load_detector()
            if weights is None:
                raise ValueError(f"Missing or unverified {source.WEIGHTS.name}")
            for key in source.ORDER:
                sizes = {}
                for part in source.PARTS:
                    values = np.ascontiguousarray(weights[key][part], dtype="<f8")
                    if not np.isfinite(values).all():
                        raise ValueError(f"Invalid {key} {part}")
                    sizes[part] = [dest.tell() // 8, values.size]
                    values.tofile(dest)
                layout[key] = sizes
    return {
        "layout": layout,
        "coverage": coverage.detector_settings(),
        "bands": lens.BANDS,
        "tilt": {k: v for k, v in lens.ui_config().items() if k != "messages"},
        "min_px": lens.MIN_PX,
        "excluded": sorted(lens.EXCLUDE_FLAGS),
        "perspective_sha256": lens.EXPECTED_SHA256,
    }


def write_notice(path, *, fp16, matte_sha, pose_sha):
    """Copy NOTICE.md and append build-specific provenance and modification notices."""
    base = (ROOT / "models" / "licenses" / "NOTICE.md").read_text(encoding="utf-8").rstrip()
    if fp16:
        section = (
            "## 本次建置包檔案說明\n\n"
            "本建置包採預設 **FP16** 模式（`scripts/gnm_pages.py`）：\n\n"
            "- `model.bin`：`GNM4` v3，將 GNM Body V4 投影後之 `jac_v` 以 IEEE-754 FP16 儲存，載入時原地展開為 FP32。\n"
            f"- `matte.onnx`（封裝 SHA-256：`{matte_sha}`）：由本專案修改自上游 `{MATTE.filename}`（原始 SHA-256：`{MATTE.sha256}`），執行 `ORT_ENABLE_BASIC` 圖最佳化與大型 `float32` 權重之標準 FP16 轉換（加掛 `Cast(to=FLOAT)`）。修改聲明已寫入檔內 `doc_string` 與 `metadata_props`。\n"
            f"- `pose.onnx`（封裝 SHA-256：`{pose_sha}`）：由本專案修改自上游 `{POSE.filename}`（原始 SHA-256：`{POSE.sha256}`），執行相同最佳化與 FP16 轉換。修改聲明已寫入檔內 `doc_string` 與 `metadata_props`。\n"
        )
    else:
        if matte_sha != MATTE.sha256 or pose_sha != POSE.sha256:
            raise ValueError("--fp32 建置的 ONNX 摘要與上游原始檔不符。")
        section = (
            "## 本次建置包檔案說明\n\n"
            "本建置包採 **FP32** 模式（`scripts/gnm_pages.py --fp32`）：\n\n"
            "- `model.bin`：`GNM4` v2，以原始 `float32` 儲存 `jac_v`。\n"
            f"- `matte.onnx`（SHA-256：`{matte_sha}`）：未修改之上游原始 `{MATTE.filename}`。\n"
            f"- `pose.onnx`（SHA-256：`{pose_sha}`）：未修改之上游原始 `{POSE.filename}`。\n"
        )
    Path(path).write_text(f"{base}\n\n{section}", encoding="utf-8")


def site_assets(site, *, fp16=True):
    # No copying arbitrary paths from outputs, no precomputed user fits.
    write_runtime(site)
    samples = write_examples(site)
    write_icons(site)
    for name in ("GNM-LICENSE.txt", "PP-MattingV2-LICENSE.txt"):
        shutil.copyfile(ROOT / "models" / "licenses" / name, site / name)
    (site / "viewer.js").write_text(viewer_script(), encoding="utf-8")
    shutil.copyfile(WASM / "mesh.mjs", site / "mesh.mjs")
    for simd in (False, True):
        build(site, simd=simd)
        if not simd:
            (site / "gnm_mesh.wasm").rename(site / "gnm_scalar.wasm")
    with threadpool_limits(limits=1, user_api="blas"):
        model = body()
        write_model(site / "model.bin", model, fp16=fp16)
    write_calibration(site / "calibration.bin")
    review = write_review(site / "review.bin")
    if fp16:
        write_onnx_fp16(
            MATTE.resolve(),
            site / "matte.onnx",
            source_name=f"{MATTE.name} ({MATTE.filename})",
            source_sha256=MATTE.sha256,
        )
        write_onnx_fp16(
            POSE.resolve(),
            site / "pose.onnx",
            source_name=f"{POSE.name} ({POSE.filename})",
            source_sha256=POSE.sha256,
        )
    else:
        shutil.copyfile(MATTE.resolve(), site / "matte.onnx")
        shutil.copyfile(POSE.resolve(), site / "pose.onnx")
    write_notice(
        site / "NOTICE.md",
        fp16=fp16,
        matte_sha=sha256(site / "matte.onnx"),
        pose_sha=sha256(site / "pose.onnx"),
    )
    shutil.copyfile(POSE_LICENSE.resolve(), site / POSE_LICENSE.filename)
    assets, bundles = {}, {}
    for key, name in (
        ("body", "model.bin"),
        ("calibration", "calibration.bin"),
        ("matte", "matte.onnx"),
        ("pose", "pose.onnx"),
        ("review", "review.bin"),
        ("simd", "gnm_mesh.wasm"),
        ("scalar", "gnm_scalar.wasm"),
        ("ort", "ort-wasm-simd-threaded.wasm"),
    ):
        package_binary(site / name, key, assets, bundles)
    # Estimate HTTP transfer per file so resumed downloads count only missing parts.
    for asset in assets.values():
        data = (site / asset["url"]).read_bytes()
        asset["gzipBytes"] = len(gzip.compress(data, compresslevel=6, mtime=0))
    (site / "assets.mjs").write_text(
        f"export const assets = {json.dumps(assets, indent=2)};\n"
        f"export const bundles = {json.dumps(bundles, indent=2)};\n"
        f"export const samples = {json.dumps(samples, indent=2)};\n"
        f"export const lengthSites = {json.dumps(length_sites(model))};\n"
        f"export const review = {json.dumps(review, indent=2)};\n",
        encoding="utf-8",
    )
    return assets, bundles


def finish(site, assets, bundles):
    for name in STATIC:
        source = SOURCE / name
        if source.is_symlink():
            raise ValueError(f"Refuse to publish symlink {name}")
        shutil.copyfile(source, site / name)
    files = {p.name: sha256(p) for p in sorted(site.iterdir()) if p.name != "sw.js"}
    shell = [name for name in files if name not in {entry["url"] for entry in assets.values()}]
    integrity = {
        name: "sha256-" + base64.b64encode(bytes.fromhex(files[name])).decode("ascii")
        for name in shell
    }
    worker = (SOURCE / "sw.js").read_text(encoding="utf-8")
    revision = hashlib.sha256((json.dumps(files) + worker).encode()).hexdigest()[:16]
    (site / "sw.js").write_text(
        f"const revision = '{revision}';\n"
        f"const shell = {json.dumps(shell)};\n"
        f"const binaries = {json.dumps(assets)};\n"
        f"const integrity = {json.dumps(integrity)};\n"
        f"const bundles = {json.dumps(bundles)};\n" + worker,
        encoding="utf-8",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fp32",
        action="store_true",
        help="Package original FP32 GNM v2 and ONNX models instead of standard FP16.",
    )
    args = parser.parse_args(argv)
    parent = output_dir("samples")
    dest = parent / "pages"
    with TemporaryDirectory(dir=parent) as work:
        stage = Path(work) / "site"
        stage.mkdir()
        finish(stage, *site_assets(stage, fp16=not args.fp32))
        if dest.exists():
            dest.rename(Path(work) / "previous")
        stage.rename(dest)
    print(f"Built {dest} ({sum(p.stat().st_size for p in dest.iterdir()):,} bytes)")


if __name__ == "__main__":
    main()
