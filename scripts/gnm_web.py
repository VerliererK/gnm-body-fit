"""本機量測介面，僅綁定 loopback。瀏覽器上傳與輸出檔案皆在記憶體中處理。"""

import argparse
import base64
import hashlib
import io
import json
import re
import threading
from functools import lru_cache

from flask import Flask, Request, abort, jsonify, render_template, request, send_file
from PIL import Image
from werkzeug.exceptions import HTTPException

import gnm_perspective as lens
import gnm_real_example as real
from gnm_capture_check import ALIGNMENT, MIN_EXCESS, QUANTILE, preview_alignment
from gnm_coverage import coverage_advice, load_detector
from gnm_example import SAMPLE, SCAN, public_file, public_scan, reference_labels
from gnm_export import (
    LABELS,
    WEB,
    bundle,
    export_files,
    glb,
    mesh_object,
    paths_json,
    torso_edges,
)
from gnm_landscape import SOURCE as REFRAMED
from gnm_landscape import columns, reframe
from gnm_measure import length_guides, measure
from gnm_model import body
from gnm_observations import observe, view_direction, view_flags, warnings
from gnm_paths import output_dir
from gnm_photos import matting_session, read_oriented, read_view, view_from_image
from gnm_pipeline import reconstruct, validate_inputs
from gnm_predict import load_models
from gnm_projection import projected_pair
from gnm_refine import usable
from gnm_side_gaps import side_gaps

SCAN_OUTPUT = output_dir("samples") / "hsrd"
REPORT = output_dir("evaluation") / "photo" / "report.html"
GUIDE = REPORT.with_name("guide.html")
GUIDE_SHA256 = "338bc9fea39d008eb1e222bb8e89f4ff81ec69f6dbbf093d4ad14333575fe1a1"
PROFILES = REPORT.with_name("profiles.html")
PROFILES_SHA256 = "0b44efc002b7a50b4680fb22df1b2fd2a1a24c5b3866d8cee66da3bbaebd0c65"
ENVELOPE_PAGE = REPORT.with_name("envelope.html")
ENVELOPE_SHA256 = "8d6cb9e0608190b0e63d95b482ab003c0cfbf9489e4d5ebd958cc434788f3e8c"
COMFI = REPORT.with_name("comfi.html")
COMFI_SHA256 = "78452268249c567b027922b37af5632660e022b0e2a7e0195e7b666091962e3a"
LOCK = threading.Lock()


class InMemoryRequest(Request):
    def _get_file_stream(
        self, total_content_length, content_type, filename=None, content_length=None
    ):
        return io.BytesIO()


def _base64(binary):
    return base64.b64encode(binary).decode("ascii")


@lru_cache(maxsize=1)
def reference():
    b = body()
    v, j = b.base.copy(), b.joints.copy()
    ground = v[:, 1].min()
    v[:, 1] -= ground
    j[:, 1] -= ground
    _, paths = measure(b, v, j)
    return {"glb": _base64(glb(mesh_object(v))), "paths": paths_json(paths)}


def _upload(name):
    if name not in request.files:
        raise ValueError("請提供正面與側面各一張照片。")
    return request.files[name].stream


def create_app(*, research_pages=False):
    app = Flask(__name__, template_folder=str(WEB / "templates"), static_folder=str(WEB / "static"))
    app.request_class = InMemoryRequest
    app.config.update(
        MAX_CONTENT_LENGTH=48 * 1024**2,
        MAX_FORM_PARTS=12,
        TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"],
    )

    @app.before_request
    def local_requests():
        if not research_pages and request.endpoint in {
            "scan",
            "guide",
            "envelope",
            "comfi",
            "profiles",
            "validation",
        }:
            abort(404)
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if request.headers.get("X-GNM-Client") != "1" or (
                origin is not None and origin != request.host_url.rstrip("/")
            ):
                abort(403)

    @app.after_request
    def private_response(response):
        policy = (
            "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": response.headers.get("Content-Security-Policy", policy),
            }
        )
        return response

    @app.errorhandler(Exception)
    def error(exc):
        if isinstance(exc, HTTPException):
            reason = "檔案過大，請將照片縮小後再試。" if exc.code == 413 else "無法接受這個請求。"
            return jsonify(error=reason), exc.code
        if isinstance(exc, ValueError):
            return jsonify(error=str(exc)), 400
        if isinstance(exc, RuntimeError):
            return jsonify(error=str(exc)), 503
        app.logger.exception("GNM inference failed")
        return jsonify(error="建模失敗，請核對照片與輸入資料後再試。"), 500

    @app.get("/")
    def home():
        return render_template(
            "index.html",
            labels=LABELS,
            alignment_message=ALIGNMENT,
            alignment_limit=MIN_EXCESS,
            alignment_quantile=QUANTILE,
            perspective_config=lens.ui_config(),
            has_report=research_pages and REPORT.is_file(),
            has_scan_page=research_pages and (SCAN_OUTPUT / "case.html").is_file(),
            has_guide=research_pages and GUIDE.is_file(),
            has_comfi=research_pages and COMFI.is_file(),
            has_profiles=research_pages and PROFILES.is_file(),
        )

    def public_page(raw):
        # Only verified public pages may add their own inline script hashes.
        # The studio and personal exports never need this policy.
        allowed = " ".join(
            "'sha256-" + _base64(hashlib.sha256(code).digest()) + "'"
            for code in re.findall(b"<script>(.*?)</script>", raw, re.DOTALL)
        )
        response = app.response_class(raw, mimetype="text/html")
        response.headers["Content-Security-Policy"] = (
            f"default-src 'none'; script-src {allowed}; img-src data:; style-src 'unsafe-inline'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
        )
        return response

    @app.get("/scan")
    def scan():
        try:
            return public_page(public_scan(SCAN_OUTPUT, "case.html"))
        except (OSError, ValueError):
            abort(404)

    def verified_page(path, expected):
        try:
            raw = path.read_bytes().replace(b"\r\n", b"\n")
        except OSError:
            abort(404)
        if hashlib.sha256(raw).hexdigest() != expected:
            abort(404)
        return public_page(raw)

    @app.get("/guide")
    def guide():
        return verified_page(GUIDE, GUIDE_SHA256)

    @app.get("/envelope")
    @app.get("/envelope.html")
    def envelope():
        return verified_page(ENVELOPE_PAGE, ENVELOPE_SHA256)

    @app.get("/comfi")
    def comfi():
        return verified_page(COMFI, COMFI_SHA256)

    @app.get("/profiles")
    @app.get("/profiles.html")
    def profiles():
        return verified_page(PROFILES, PROFILES_SHA256)

    @app.get("/projection/<name>")
    def projection(name):
        if name not in {"front.jpg", "side.jpg"}:
            abort(404)
        try:
            return send_file(io.BytesIO(public_scan(SCAN, name)), download_name=name)
        except (OSError, ValueError):
            abort(404)

    @app.get("/validation")
    def validation():
        if not REPORT.is_file():
            abort(404)
        return send_file(REPORT, mimetype="text/html")

    @app.get("/api/template")
    def template():
        with LOCK:
            return jsonify(reference())

    @app.get("/sample/<name>")
    def sample(name):
        if name not in {"front.png", "side.png", "sample.json"}:
            abort(404)
        try:
            return send_file(io.BytesIO(public_file(SAMPLE, name)), download_name=name)
        except (OSError, ValueError):
            abort(404)

    @app.get("/api/example-reference")
    def example_reference():
        """Only the public example, requested by the browser after the fit."""
        try:
            return jsonify(reference_labels(SAMPLE))
        except (OSError, ValueError, KeyError):
            abort(404)

    @app.get("/real/<name>")
    def real_sample(name):
        if name not in {"front.png", "side.png", "sample.json"}:
            abort(404)
        try:
            return send_file(
                io.BytesIO(real.public_bytes(real.DIRECTORY, name)), download_name=name
            )
        except (OSError, ValueError):
            abort(404)

    @app.get("/api/real-reference")
    def real_reference():
        """Separate public Vicon values from both the sample inputs and the fit."""
        try:
            content = real.public_bytes(real.DIRECTORY, "reference.json")
            return jsonify(json.loads(content)["reference_cm"])
        except (OSError, ValueError, KeyError):
            abort(404)

    @app.post("/api/segment")
    def preview():
        stream = _upload("image")
        with LOCK:
            mode = "mask" if request.form.get("mode") == "mask" else "auto"
            image, transformed = read_oriented(stream)
            compare = request.form.get("mode") == "reframe"
            view = view_from_image(image, mode=mode, review=not compare)
            if compare:
                # Reproduce the full pass from the source and check that the detail
                # pass kept the same subject. Never reuse an edited browser mask.
                option = reframe(image, view, review=True)
                if option.view is None:
                    return jsonify(reframe_status=option.reason)
                view = option.view
            png = io.BytesIO()
            Image.fromarray(view.mask).save(png, "PNG")
            # WebP EXIF is ignored by some browsers. Return the exact oriented
            # pixels for the editor, preserving transparency and stripping tags.
            preview_jpeg = preview_png = None
            needs_decoder = image.format in ("HEIF", "AVIF", "MPO")
            if not compare and (transformed or (needs_decoder and "A" in image.getbands())):
                pixels = io.BytesIO()
                pixel_mode = "RGBA" if "A" in image.getbands() else "RGB"
                image.convert(pixel_mode).save(pixels, "PNG", compress_level=2)
                preview_png = _base64(pixels.getvalue())
            elif needs_decoder and not compare:
                jpeg = io.BytesIO()
                image.convert("RGB").save(jpeg, "JPEG", quality=90)
                preview_jpeg = _base64(jpeg.getvalue())
        which = "side" if request.form.get("view") == "side" else "front"
        per_view = {
            v: warnings(view_flags(view.profile, v)) + coverage_advice(view, v)
            for v in ("front", "side")
        }
        return jsonify(
            mask=_base64(png.getvalue()),
            source=view.source,
            can_reframe=columns(view) is not None,
            preview_jpeg=preview_jpeg,
            preview_png=preview_png,
            direction=view_direction(view.profile),
            side_gaps=side_gaps(view) if mode == "auto" else [],
            boundary_box=view.boundary_box,
            alignment=preview_alignment(view.profile),
            perspective=lens.preview(view.profile),
            multiple="multiple" in view.profile.flags,
            warnings=per_view[which],
            view_warnings=per_view,
        )

    @app.post("/api/fit")
    def fit():
        try:
            height = float(request.form.get("height", ""))
            weight = request.form.get("weight", "").strip()
            weight = float(weight) if weight else None
        except ValueError:
            raise ValueError("請輸入正確的身高與體重數值。") from None
        validate_inputs(height, weight)
        with LOCK:
            views = []
            for which in ("front", "side"):
                view = read_view(_upload(which))
                # Browser sends the exact confirmed mask, possibly hand-corrected.
                origin = request.form.get(which + "_source")
                if view.source == "mask" and origin in (
                    "mask",
                    "alpha",
                    "ppmattingv2",
                    REFRAMED,
                    "edited",
                ):
                    view.source = origin
                    if request.form.get(which + "_multiple") == "true":
                        view.profile.flags = tuple(dict.fromkeys((*view.profile.flags, "multiple")))
                views.append(view)
            result = reconstruct(
                *views,
                height,
                weight,
                perspective=request.form.get("perspective") == "true",
                refine_side=request.form.get("refine_side") == "true",
            )
            projection = projected_pair(result)
            files = export_files(result, projection=projection)
        data = json.loads(files["measurements.json"])
        return jsonify(
            data=data,
            can_refine=bool(
                result.refinement is None
                and "perspective" not in data["diagnostics"]
                and usable(observe(views[0].profile, views[1].profile), result.fit)
            ),
            capture_score=result.capture_score,
            torso=json.loads(files["torso.json"]),
            torso_edges=torso_edges(),
            paths=json.loads(files["sections.json"]),
            lengths=length_guides(body(), result.fit),
            glb=_base64(files["model.glb"]),
            overlay=_base64(files["overlay.png"]),
            projection=projection,
            zip=_base64(bundle(files)),
        )

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--prepare", action="store_true", help="先下載並檢查模型，完成後退出。")
    parser.add_argument(
        "--research-pages", action="store_true", help="在本機提供另行產生的研究頁面。"
    )
    args = parser.parse_args()
    if args.prepare:
        body()
        load_models()
        matting_session()
        print("GNM Body V4、BodyM 與 PP-MattingV2 已就緒，可離線執行。")
        if load_detector() is None:
            print("未載入選用的頭腳遺漏提醒。請核對 models/coverage_v1.npz。")
        if lens.load_detector() is None:
            print("未載入選用的透視校正。請核對 models/perspective_v1.npz。")
    else:
        create_app(research_pages=args.research_pages).run(
            host="127.0.0.1", port=args.port, debug=False, use_reloader=False
        )
