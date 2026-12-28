"""Compare packaged capture advice and optional browser photo fits with Python."""

import argparse
import base64
import io
import json
import subprocess
import threading
import zlib
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_coverage import coverage_flags
from gnm_coverage_eval import BOUNDARIES, ENDS, truncated
from gnm_example import SAMPLE, SCAN, public_file, public_scan
from gnm_paths import ROOT, output_dir
from gnm_perspective import preview
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_real_example import DIRECTORY, public_bytes
from gnm_wasm_parity import PRIMARY, measurement_errors

VIEWS = ("front", "side")


def checks():
    """Mirror gnm_coverage_eval without reading a benchmark directory."""
    for prefix in ("", "second_"):
        for view in VIEWS:
            raw = public_file(SAMPLE, prefix + view + ".png")
            original = read_view(io.BytesIO(raw))
            yield view, original
            for end, sizes in ENDS.items():
                for size in sizes:
                    for cut in BOUNDARIES:
                        yield view, truncated(original, end, size, cut)


def review_rows():
    rows = []
    for view, v in checks():
        # Each runtime must see the same input, even if a cut detached a foot.
        clean = from_mask(v.mask)
        scores = preview(clean.profile)
        data = zlib.compress(clean.mask.astype("u1").tobytes())
        rows.append(
            {
                "view": view,
                "shape": clean.mask.shape,
                "pixels": base64.b64encode(data).decode(),
                "tilt": scores[view] if scores else None,
                "coverage": coverage_flags(clean, view),
            }
        )
    return rows


def samples():
    from gnm_hsrd import HEIGHT, WEIGHT

    for key, folder, read in (
        ("bodym", SAMPLE, public_file),
        ("comfi", DIRECTORY, public_bytes),
        ("hsrd", SCAN, public_scan),
    ):
        ext = ".jpg" if key == "hsrd" else ".png"
        pair = [read(folder, v + ext) for v in VIEWS]
        if key == "hsrd":
            yield key, pair, HEIGHT, WEIGHT
        else:
            info = json.loads(read(folder, "sample.json"))
            yield key, pair, info["height_cm"], info["weight_kg"]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def serve(site):
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=site)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def run_node(site, payload):
    result = subprocess.run(
        ["node", ROOT / "tests" / "pages_parity.mjs", site],
        input=json.dumps(payload),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return json.loads(result.stdout)


def photo_checks(site):
    cases = list(samples())
    inputs = [
        {
            "key": key,
            "height": height,
            "weight": weight,
            "files": [base64.b64encode(raw).decode() for raw in pair],
        }
        for key, pair, height, weight in cases
    ]
    with serve(site) as url:
        actual = run_node(site, {"photos": inputs, "url": url})
    for key, pair, height, weight in cases:
        refs = [read_view(io.BytesIO(raw)) for raw in pair]
        for view, ref in zip(VIEWS, refs, strict=True):
            buf = base64.b64decode(actual[key][view]["mask"], validate=True)
            mask = np.frombuffer(buf, "u1").reshape(ref.mask.shape)
            count = int(np.count_nonzero(mask != ref.mask))
            print(f"{key} {view}: {count} different pixels / {mask.size}")
            if count:
                raise ValueError(f"{key} {view} 剪影與 Python 不一致，請核對影像解碼與去背。")
        for mode, kg in (("weighted", weight), ("height_only", None)):
            reference = reconstruct(*refs, height, kg).fit.measurements
            errors = measurement_errors(actual[key][mode], reference)
            major = max(errors[k] for k in PRIMARY)
            print(f"{key} {mode}: max girths {major:.6g} cm, all 19 {max(errors.values()):.6g} cm")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--photos", action="store_true", help="Also run Chromium with public photos."
    )
    args = parser.parse_args()
    site = output_dir("samples") / "pages"
    if not (site / "assets.mjs").is_file():
        parser.error("請先執行 .venv/bin/python scripts/gnm_pages.py")
    with threadpool_limits(limits=1, user_api="blas"):
        result = run_node(site, {"reviews": review_rows()})
        print(
            f"Capture checks: {result['count']} profiles, max score difference {result['max']:.6g}"
        )
        if args.photos:
            photo_checks(site)


if __name__ == "__main__":
    main()
