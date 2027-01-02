"""Compare packaged capture advice and optional browser photo fits with Python."""

import argparse
import base64
import hashlib
import io
import json
import re
import subprocess
import tempfile
import threading
import zlib
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_coverage import coverage_flags
from gnm_coverage_eval import BOUNDARIES, ENDS, truncated
from gnm_example import SAMPLE, SCAN, public_file, public_scan
from gnm_measure import length_guides
from gnm_model import body
from gnm_paths import ROOT, output_dir
from gnm_perspective import preview
from gnm_photos import from_mask, read_view, segment
from gnm_pipeline import reconstruct
from gnm_real_example import DIRECTORY, public_bytes
from gnm_wasm_parity import PRIMARY, measurement_errors
from gnm_weights import MATTE

VIEWS = ("front", "side")


def _is_fp16_build(site):
    text = (site / "assets.mjs").read_text(encoding="utf-8")
    match = re.search(r"export const bundles = (\{.*?\});\n", text, re.DOTALL)
    if not match:
        return False
    bundles = json.loads(match.group(1))
    return bundles.get("body", {}).get("bytes", 52_489_920) < 52_489_920 or (
        bundles.get("matte", {}).get("bytes", MATTE.size) < MATTE.size
    )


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


def check_anchor_error(points, other, *, fp16):
    """Validate 3D length guide anchors with Euclidean distance for FP16 or strict axes for FP32."""
    if points.shape != other.shape or not np.isfinite(points).all() or not np.isfinite(other).all():
        raise ValueError("長度標註點形狀不符或包含非有限座標。")
    dist_mm = float(np.linalg.norm(points - other, axis=1).max()) * 1000
    if fp16:
        if not np.isfinite(dist_mm) or dist_mm > 1.0:
            raise ValueError(f"FP16 長度標註點 3D 歐氏距離超出 1 mm：{dist_mm:.6g} mm。")
    else:
        np.testing.assert_allclose(points, other, atol=3e-6, rtol=0)
    return dist_mm


def photo_checks(site):
    fp16 = _is_fp16_build(site)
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
            if fp16:
                inter = int(np.count_nonzero((mask > 0) & ref.mask))
                union = int(np.count_nonzero((mask > 0) | ref.mask))
                iou = inter / max(1, union)
                print(f"{key} {view}: {count} different pixels / {mask.size} (IoU {iou:.6f})")
                if iou < 0.9995:
                    raise ValueError(f"{key} {view} FP16 剪影 IoU 過低：{iou:.6f}。")
            else:
                print(f"{key} {view}: {count} different pixels / {mask.size}")
                if count:
                    raise ValueError(f"{key} {view} 剪影與 Python 不一致，請核對影像解碼與去背。")
        for mode, kg in (("weighted", weight), ("height_only", None)):
            reference = reconstruct(*refs, height, kg).fit
            data = actual[key][mode]
            errors = measurement_errors(data["values"], reference.measurements)
            expected = length_guides(body(), reference)
            if data["lengths"].keys() != expected.keys():
                raise ValueError(f"{key} {mode} 長度標註項目不一致。")
            max_mm = 0.0
            for name, line in data["lengths"].items():
                points = np.asarray(line["points"])
                other = np.asarray(expected[name]["points"])
                max_mm = max(max_mm, check_anchor_error(points, other, fp16=fp16))
                np.testing.assert_allclose(line["cm"], data["values"][name] * 100, rtol=1e-12)
            print(f"{key} {mode}: {len(expected)} length guides, max anchor error {max_mm:.6g} mm")
            major = max(errors[k] for k in PRIMARY)
            print(f"{key} {mode}: max girths {major:.6g} cm, all 19 {max(errors.values()):.6g} cm")


def color_frame(view, width, height):
    """Convert a public COMFI frame to studio-range, planar YUV420."""
    with Image.open(io.BytesIO(public_bytes(DIRECTORY, view + ".png"))) as image:
        if image.size != (width, height):
            raise ValueError("COMFI 範例與測試影像尺寸不符。")
        y, u, v = image.convert("YCbCr").split()
    half = (width // 2, height // 2)
    luma = y.point(lambda x: 16 + 219 * x / 255)
    chroma = [
        plane.resize(half, Image.Resampling.BOX).point(lambda x: 128 + 224 * (x - 128) / 255)
        for plane in (u, v)
    ]
    return b"".join(plane.tobytes() for plane in (luma, *chroma))


def camera_clip(path, width, height, fill):
    """Use the original colour pair or frame the BodyM masks at a known scale."""
    masks = []
    fps = 8
    with path.open("wb") as dst:
        dst.write(f"YUV4MPEG2 W{width} H{height} F{fps}:1 Ip A1:1 C420jpeg\n".encode())
        for view, seconds in (("front", 12), ("side", 14)):
            if fill is None:
                pixels = color_frame(view, width, height)
            else:
                with Image.open(io.BytesIO(public_file(SAMPLE, view + ".png"))) as image:
                    subject = image.convert("L").crop(image.getbbox())
                scale = height * fill / subject.height
                size = (round(subject.width * scale), round(subject.height * scale))
                canvas = Image.new("L", (width, height))
                canvas.paste(
                    subject.resize(size, Image.Resampling.LANCZOS),
                    ((width - size[0]) // 2, (height - size[1]) // 2),
                )
                mask = np.asarray(canvas) >= 127
                masks.append(mask)
                y = np.where(mask, 235, 16).astype("u1").tobytes()
                pixels = y + bytes([128]) * (width * height // 2)
            frame = b"FRAME\n" + pixels
            for _ in range(fps * seconds):
                dst.write(frame)
    return masks


def captured_mask(view, data):
    # Compare against the exact shutter pixels. YUV420 loses chroma detail,
    # so matting the original full-colour PNG would test a different image.
    raw = base64.b64decode(data["png"], validate=True)
    with Image.open(io.BytesIO(raw)) as image:
        photo = image.convert("RGB")
    matte, source = segment(photo)
    if source != "ppmattingv2":
        raise ValueError("彩色影格未執行去背。")
    mask = np.asarray(matte) >= 128
    with Image.open(io.BytesIO(public_bytes(DIRECTORY, view + ".png"))) as original:
        delta = np.abs(np.asarray(original, dtype=np.int16) - np.asarray(photo))
    if not mask.any() or delta[mask].mean() > 8:
        raise ValueError(f"COMFI {view} 影格與原圖差距過大。")
    return mask


def camera_checks(site):
    """Use a native Chromium virtual device on loopback, never a physical camera."""
    fp16 = _is_fp16_build(site)
    comfi = json.loads(public_bytes(DIRECTORY, "sample.json"))
    bodym = json.loads(public_file(SAMPLE, "sample.json"))
    with tempfile.TemporaryDirectory(dir=output_dir("evaluation")) as tmp, serve(site) as url:
        clip = Path(tmp) / "pair.y4m"
        for mode, width, height, fill in (
            ("portrait", 720, 1080, 0.80),
            ("distance", 720, 1080, 0.38),
            ("landscape", 1280, 720, 0.78),
            ("timed", 720, 1080, 0.80),
            ("comfi", 1280, 720, None),
        ):
            masks = camera_clip(clip, width, height, fill)
            height_cm = (comfi if mode == "comfi" else bodym)["height_cm"]
            result = subprocess.run(
                ["node", ROOT / "tests" / "pages_native.mjs", url, clip, mode, str(height_cm)],
                text=True,
                stdout=subprocess.PIPE,
                check=True,
            )
            data = json.loads(result.stdout)
            if data["video"] != [width, height]:
                raise ValueError(f"{mode} 相機串流的解析度不符。")
            if mode == "comfi":
                masks = [captured_mask(view, data[view]) for view in VIEWS]
            elif mode == "distance":
                masks = [
                    m[height // 4 : height * 3 // 4, width // 4 : width * 3 // 4] for m in masks
                ]
            exact_mask = not (fp16 and mode == "comfi")
            ious = []
            for view, mask in zip(VIEWS, masks, strict=True):
                actual = data[view]
                if actual["size"] != list(reversed(mask.shape)):
                    raise ValueError(f"{mode} {view} 與預期的取景範圍不同。")
                if exact_mask:
                    if actual["sha256"] != hashlib.sha256(mask.tobytes()).hexdigest():
                        raise ValueError(f"{mode} {view} 與預期的像素不同。")
                else:
                    buf = base64.b64decode(actual["mask"], validate=True)
                    browser_mask = np.frombuffer(buf, "u1").reshape(mask.shape)
                    if hashlib.sha256(browser_mask.tobytes()).hexdigest() != actual["sha256"]:
                        raise ValueError(f"{mode} {view} 回傳遮罩與編輯器摘要不符。")
                    inter = int(np.count_nonzero((browser_mask > 0) & mask))
                    union = int(np.count_nonzero((browser_mask > 0) | mask))
                    iou = inter / max(1, union)
                    ious.append(iou)
                    if iou < 0.9995:
                        raise ValueError(f"{mode} {view} FP16 剪影 IoU 過低：{iou:.6f}。")
            reference = reconstruct(*(from_mask(mask) for mask in masks), height_cm, None)
            values = {key: v / 100 for key, v in data["measurements_cm"].items()}
            errors = measurement_errors(values, reference.fit.measurements)
            if not fp16 and max(errors.values()) > 0.00006:
                raise ValueError(f"{mode} 匯出差異超出四位小數與數值誤差範圍。")
            mask_note = (
                "both masks identical"
                if exact_mask
                else f"both masks verified (min IoU {min(ious):.6f})"
            )
            print(
                f"Virtual camera {mode} {width}x{height}: {mask_note}, "
                f"max exported difference {max(errors.values()):.6g} cm (19 dimensions)",
                flush=True,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--photos", action="store_true", help="Also run Chromium with public photos."
    )
    parser.add_argument(
        "--virtual-camera",
        action="store_true",
        help="Check paired capture and matting with public BodyM and COMFI video fixtures.",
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
        if args.virtual_camera:
            camera_checks(site)


if __name__ == "__main__":
    main()
