"""Build a self-contained interactive demo from the verified BodyM example."""

import base64
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from PIL import Image

from gnm_example import SAMPLE, public_file
from gnm_export import WEB, export_files, torso_edges, viewer_payload
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct


def thumbnail(raw):
    with Image.open(io.BytesIO(raw)) as image:
        mask = image.convert("L")
        mask = mask.crop(mask.getbbox())
        mask.thumbnail((180, 242))
        preview = Image.new("RGBA", mask.size, "#167469")
        preview.putalpha(mask)
        buf = io.BytesIO()
        preview.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")


def demo_page():
    info = json.loads(public_file(SAMPLE, "sample.json"))
    masks = [public_file(SAMPLE, name) for name in ("front.png", "side.png")]
    views = [read_view(io.BytesIO(raw)) for raw in masks]
    result = reconstruct(*views, info["height_cm"], info["weight_kg"])
    output = viewer_payload(export_files(result, include_viewer=False))
    data = output["data"]
    # Keep only the geometry and measurements needed by the interactive controls.
    payload = {key: output[key] for key in ("glb", "paths", "torso")}
    payload.update(torso_edges=torso_edges(), bounds=data["ruler_range_cm"])
    env = Environment(loader=FileSystemLoader(WEB), autoescape=True, undefined=StrictUndefined)
    return env.get_template("demo.html").render(
        payload=payload,
        asset=lambda name: (WEB / "static" / name).read_text(encoding="utf-8"),
        labels=output["labels"],
        readings=data["measurements_cm"],
        levels=data["section_heights_cm"],
        weight=info["weight_kg"],
        masks=[thumbnail(raw) for raw in masks],
    )


def main():
    page = demo_page()
    folder = output_dir("samples") / "demo"
    folder.mkdir(exist_ok=True)
    dest = folder / "index.html"
    with TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_text(page, encoding="utf-8")
        staged.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
