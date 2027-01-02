"""Stage verified public engine assets and a pre-baked 0-second BodyM demo for web/."""

import io
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import gnm_pages as pages
from gnm_example import SAMPLE, public_file
from gnm_export import torso_edges, viewer_assets, viewer_payload
from gnm_paths import ROOT, output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_projection import projected_pair

ENGINE_WORKERS = (
    "fit.mjs",
    "photo.mjs",
    "worker.mjs",
    "resources.mjs",
    "pixels.mjs",
    "pose.mjs",
    "review.mjs",
    "support.mjs",
    "mask.mjs",
    "framing.mjs",
    "signals.mjs",
    "spoken.mjs",
)

ENGINE_PREFIXES = (
    "model-",
    "calibration-",
    "matte-",
    "pose-",
    "review-",
    "gnm_mesh-",
    "gnm_scalar-",
    "ort-wasm-simd-threaded-",
)

ENGINE_EXACT = (
    "assets.mjs",
    "mesh.mjs",
    "ort.wasm.min.mjs",
    "ort-wasm-simd-threaded.mjs",
    "bodym-front.png",
    "bodym-side.png",
    "comfi-front.png",
    "comfi-side.png",
    "icon-180.png",
    "icon-192.png",
    "icon-512.png",
    "NOTICE.md",
    "GNM-LICENSE.txt",
    "PP-MattingV2-LICENSE.txt",
    "MediaPipe-Pose-LICENSE.txt",
    "onnxruntime-LICENSE.txt",
    "onnxruntime-ThirdPartyNotices.txt",
)


def build_demo_payload():
    """Pre-bake the public BodyM example so visitors can spin 3D in < 1s with 0 MB AI downloads."""
    info = json.loads(public_file(SAMPLE, "sample.json"))
    masks = [public_file(SAMPLE, name) for name in ("front.png", "side.png")]
    views = [read_view(io.BytesIO(raw)) for raw in masks]
    result = reconstruct(*views, info["height_cm"], info["weight_kg"])
    output = viewer_payload(viewer_assets(result))
    data = output["data"]
    projection = projected_pair(result, with_tapes=True)
    return {
        "sample": "bodym",
        "inputs": {
            "height_cm": info["height_cm"],
            "weight_kg": info["weight_kg"],
            "front": "mask",
            "side": "mask",
        },
        "glb": output["glb"],
        "values_cm": data["measurements_cm"],
        "section_heights_cm": data["section_heights_cm"],
        "paths": output["paths"],
        "lengths": output["lengths"],
        "torso": output["torso"],
        "torso_edges": torso_edges(),
        "bounds_cm": data["ruler_range_cm"],
        "projection": projection,
        "diagnostics": data["diagnostics"],
    }


def stage(dest: Path):
    source_pages = output_dir("samples") / "pages"
    if not (source_pages / "assets.mjs").exists():
        pages.main()

    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "engine"
        staged.mkdir()

        for path in source_pages.iterdir():
            name = path.name
            if name in ENGINE_EXACT or name.startswith(ENGINE_PREFIXES):
                shutil.copyfile(path, staged / name)

        browser_dir = ROOT / "scripts" / "browser"
        for name in ENGINE_WORKERS:
            shutil.copyfile(browser_dir / name, staged / name)

        demo = build_demo_payload()
        (staged / "demo-bodym.json").write_text(
            json.dumps(demo, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

        # Copy icons to web/public/ root too for manifest.webmanifest
        for icon in ("icon-180.png", "icon-192.png", "icon-512.png"):
            if (staged / icon).exists():
                shutil.copyfile(staged / icon, dest.parent / icon)

        if dest.exists():
            shutil.rmtree(dest)
        staged.rename(dest)

    total = sum(p.stat().st_size for p in dest.iterdir())
    demo_size = (dest / "demo-bodym.json").stat().st_size
    print(f"Staged {dest} ({total:,} bytes; demo-bodym.json = {demo_size:,} bytes)")


def main():
    stage(ROOT / "web" / "public" / "engine")


if __name__ == "__main__":
    main()
