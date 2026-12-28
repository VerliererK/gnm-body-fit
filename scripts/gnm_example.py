"""建立公開 BodyM 範例的離線比較頁。與個人網格的匯出路徑分開。"""

import base64
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from gnm_export import export_files, viewer_html, viewer_payload
from gnm_paths import EXAMPLES, output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct

SAMPLE = EXAMPLES / "bodym"
SCAN = EXAMPLES / "hsrd"
SCAN_FILES = {
    "front.jpg": "38f5341495b8342966994cbe1476ce325180056ecf4e66a0d320f89aa80cc716",
    "side.jpg": "9e69f8180b2dca379bec8179354988130e9476b9415cd1a6cc2511d4db4c5803",
    "case.html": "606b536f4fc4fb02fe881e970578d42650a8447cf7c8d9e77dd371576262b122",
}
# This demonstration is for the published example only. Guard against silently
# substituting a private silhouette or evaluating a different person.
PUBLIC_FILES = {
    "front.png": "94e69e52371d517e8ca10ee48a82a4f0496bd7c48f26aea4099dc495b3305b06",
    "side.png": "30c8c1cebf93f6102d6ae9c8ff073c6d332a3aa7d4561efb15297b99bad7a834",
    "second_front.png": "1d053b3dd52a3ee4858ccbd1be944cfe5a727f0ca1c68102f7c513240f5dbd53",
    "second_side.png": "4ed79012b4bf64d83849b6ffc39ec458299f61f0d535d33c3979af7f855dbbd9",
    "sample.json": "62b85b58459c46af38eb8c67f946ee72300ab412b8cb03e6afb8d9b7812fc17d",
    "reference.csv": "a7139d9ff55f1541ae998c798dcd6445c8bda997c75c5e19518bdb56093f2eb2",
}


def public_file(directory, name):
    if name not in PUBLIC_FILES:
        raise ValueError("這不是指定的 BodyM 示範檔案。")
    raw = (directory / name).read_bytes()
    canonical = raw if name.endswith(".png") else raw.replace(b"\r\n", b"\n")
    if hashlib.sha256(canonical).hexdigest() != PUBLIC_FILES[name]:
        raise ValueError("BodyM 示範檔案已變更，請還原原始檔案。")
    return raw


def public_scan(directory, name):
    """Serve only the published scan assets, never an arbitrary local export."""
    if name not in SCAN_FILES:
        raise ValueError("這不是指定的 HSRD-100 示範檔案。")
    raw = (directory / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCAN_FILES[name]:
        raise ValueError("HSRD-100 示範檔案已變更，請改用本機檔案開啟。")
    return raw


def reference_labels(directory):
    stream = io.StringIO(public_file(directory, "reference.csv").decode("utf-8-sig"))
    row = next(csv.DictReader(stream))
    return {key: float(row[key + "_cm"]) for key in ("chest", "waist", "hip")}


def comparison_page(directory):
    info = json.loads(public_file(directory, "sample.json"))
    height, weight = info["height_cm"], info["weight_kg"]
    views = [read_view(io.BytesIO(public_file(directory, n))) for n in ("front.png", "side.png")]
    both = export_files(reconstruct(*views, height, weight), include_viewer=False)
    height_only = export_files(reconstruct(*views, height), include_viewer=False)
    # Ground truth is only read after both independent reconstructions.
    details = {
        "height": viewer_payload(height_only),
        "overlays": {
            name: base64.b64encode(files["overlay.png"]).decode("ascii")
            for name, files in (("height", height_only), ("both", both))
        },
        "reference": reference_labels(directory),
    }
    return viewer_html(both, comparison=details)


def main():
    content = comparison_page(SAMPLE)
    folder = output_dir("samples") / "bodym"
    folder.mkdir(exist_ok=True)
    dest = folder / "comparison.html"
    with TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_bytes(content)
        staged.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
