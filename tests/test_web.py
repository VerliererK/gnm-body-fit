"""本機 Web 的上傳、隱私邊界、預覽、容錯與下載。"""

import base64
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from PIL import Image

from gnm_export import LABELS
from gnm_web import SAMPLE, create_app


class WebTest(unittest.TestCase):
    headers: ClassVar = {"X-GNM-Client": "1", "Origin": "http://localhost"}

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        cls.front, cls.side = [(SAMPLE / name).read_bytes() for name in ("front.png", "side.png")]

    def post(self, route, **fields):
        data = {
            k: (io.BytesIO(v), "private.png") if isinstance(v, bytes) else v
            for k, v in fields.items()
        }
        return self.client.post("/api/" + route, data=data, headers=self.headers)

    def test_research_reports_are_opt_in(self):
        home = self.client.get("/").data
        for url in (
            "/scan",
            "/guide",
            "/envelope",
            "/envelope.html",
            "/comfi",
            "/profiles",
            "/profiles.html",
            "/validation",
        ):
            with self.subTest(url=url):
                self.assertNotIn(f'href="{url}'.encode(), home)
                self.assertEqual(self.client.get(url).status_code, 404)
        for url in ("/sample/front.png", "/projection/side.jpg", "/real/front.png"):
            with self.client.get(url) as res:
                self.assertEqual(res.status_code, 200)

    def test_research_page_only_serves_verified_html(self):
        client = create_app(research_pages=True).test_client()
        script = b"console.log(1)"
        html = b"<script>" + script + b"</script>"
        digest = hashlib.sha256(html).hexdigest()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("gnm_web.GUIDE", Path(tmp) / "guide.html") as path,
            patch("gnm_web.GUIDE_SHA256", digest),
        ):
            path.write_bytes(html)
            response = client.get("/guide")
            self.assertEqual(response.data, html)
            policy = response.headers["Content-Security-Policy"]
            expected = base64.b64encode(hashlib.sha256(script).digest()).decode()
            self.assertIn(f"script-src 'sha256-{expected}'", policy)
            self.assertIn("default-src 'none'", policy)
            path.write_bytes(b"private")
            self.assertEqual(client.get("/guide").status_code, 404)

    def test_local_only(self):
        reply = self.client.get("/")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.headers["Cache-Control"], "no-store")
        self.assertNotIn("Access-Control-Allow-Origin", reply.headers)
        self.assertIn("frame-ancestors 'none'", reply.headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/", base_url="http://other.test/").status_code, 400)
        self.assertEqual(self.client.post("/api/fit").status_code, 403)
        for value in ("http://other.test", "https://localhost", "null"):
            origin = {**self.headers, "Origin": value}
            self.assertEqual(self.client.post("/api/fit", headers=origin).status_code, 403)

    def test_heic_editor_uses_local_jpeg_without_exif(self):
        source = Image.open(io.BytesIO(self.front)).convert("RGB")
        exif = source.getexif()
        exif[315] = "private EXIF"
        heic = io.BytesIO()
        source.save(heic, "HEIF", quality=99, exif=exif.tobytes())
        response = self.post("segment", image=heic.getvalue(), view="front")
        self.assertEqual(response.status_code, 200)
        jpeg = base64.b64decode(response.json["preview_jpeg"])
        self.assertNotIn(b"private EXIF", jpeg)
        with Image.open(io.BytesIO(jpeg)) as preview:
            self.assertEqual(preview.format, "JPEG")
            self.assertEqual(preview.size, source.size)
            self.assertFalse(preview.getexif())

    def test_exif_preview_does_not_disable_side_gap_detection(self):
        # A known narrow space inside the subject, plus a non-rectangular profile.
        upright = Image.new("L", (224, 416), 0)
        upright.paste(255, (96, 16, 128, 400))
        upright.paste(255, (81, 78, 139, 223))
        upright.paste(0, (109, 130, 111, 152))
        original = io.BytesIO()
        upright.save(original, "PNG")
        plain = self.post("segment", image=original.getvalue(), view="side")
        self.assertEqual(plain.status_code, 200)
        self.assertEqual(plain.json["side_gaps"], [[y, 109, 111] for y in range(130, 152)])
        for fmt in ("PNG", "WEBP"):
            with self.subTest(format=fmt):
                tagged = io.BytesIO()
                exif = Image.Exif()
                exif[274] = 6
                upright.transpose(Image.Transpose.ROTATE_90).save(
                    tagged, fmt, exif=exif.tobytes(), lossless=True
                )
                rotated = self.post("segment", image=tagged.getvalue(), view="side")
                self.assertEqual(rotated.status_code, 200)
                self.assertTrue(rotated.json["preview_png"])
                for key in (
                    "mask",
                    "source",
                    "direction",
                    "side_gaps",
                    "view_warnings",
                    "alignment",
                ):
                    self.assertEqual(rotated.json[key], plain.json[key], key)
                manual = self.post("segment", image=tagged.getvalue(), view="side", mode="mask")
                self.assertEqual(manual.json["side_gaps"], [])

    def test_limited_sample(self):
        for name in ("front.png", "side.png", "sample.json"):
            with self.client.get("/sample/" + name) as resp:
                self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.client.get("/sample/gnm_web.py").status_code, 404)
        self.assertEqual(self.client.get("/sample/reference.csv").status_code, 404)
        self.assertEqual(self.client.get("/sample/../README.md").status_code, 404)

    def test_transformed_webp_and_png_share_oriented_pixels_with_editor(self):
        with Image.open(io.BytesIO(self.front)) as template:
            mask = template.convert("L")
        oriented = mask.convert("RGB")
        tagged = oriented.transpose(Image.Transpose.ROTATE_90)
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "private author"
        for kind in ("WEBP", "PNG", "JPEG"):
            with self.subTest(kind=kind):
                source = io.BytesIO()
                tagged.save(source, kind, exif=exif.tobytes(), quality=100, lossless=True)
                response = self.post("segment", image=source.getvalue(), mode="mask")
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.json["preview_jpeg"])
                raw = base64.b64decode(response.json["preview_png"])
                self.assertNotIn(b"private author", raw)
                with Image.open(io.BytesIO(raw)) as preview:
                    self.assertEqual(preview.format, "PNG")
                    self.assertFalse(preview.getexif())
                    self.assertEqual(preview.size, oriented.size)
                    self.assertEqual(
                        preview.convert("L").point(lambda p: 255 if p >= 128 else 0).tobytes(),
                        mask.point(lambda p: 255 if p >= 128 else 0).tobytes(),
                    )
        rgba = Image.new("RGBA", oriented.size, (33, 88, 181, 255))
        rgba.putalpha(mask)
        source = io.BytesIO()
        rgba.transpose(Image.Transpose.ROTATE_90).save(source, "PNG", exif=exif)
        response = self.post("segment", image=source.getvalue(), view="front")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["source"], "alpha")
        with Image.open(io.BytesIO(base64.b64decode(response.json["preview_png"]))) as preview:
            self.assertEqual(preview.tobytes(), rgba.tobytes())
            self.assertFalse(preview.getexif())

    def test_demo_reference_is_separate_and_optional(self):
        ref = self.client.get("/api/example-reference").json
        self.assertEqual(ref, {"chest": 87.887985, "waist": 73.152466, "hip": 96.490822})
        with patch("gnm_web.SAMPLE", SAMPLE / "absent"):
            self.assertEqual(self.client.get("/api/example-reference").status_code, 404)
            # The fit, even on the example pair, needs no validation labels.
            result = self.post("fit", height="174", weight="56.7", front=self.front, side=self.side)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("reference", result.json["data"])
        self.assertNotIn("73.152466", str(result.json["data"]))
        self.assertNotIn("projection", result.json["data"])
        self.assertEqual(len(result.json["projection"]["views"]), 2)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(result.json["zip"]))) as archive:
            self.assertEqual(
                [n for n in archive.namelist() if n.endswith((".jpg", ".png"))], ["overlay.png"]
            )
            self.assertNotIn(b'"image_rect"', archive.read("viewer.html"))
            self.assertNotIn(b'"image_rect"', archive.read("measurements.json"))

    def test_mask_round_trip(self):
        preview = self.post("segment", image=self.front, view="front")
        self.assertEqual(preview.status_code, 200)
        data = preview.json
        self.assertIsNone(data["preview_jpeg"])
        self.assertIsNone(data["preview_png"])
        mask = base64.b64decode(data["mask"])
        self.assertEqual(Image.open(io.BytesIO(mask)).mode, "1")
        self.assertEqual(data["source"], "mask")
        self.assertEqual(data["direction"], "front")
        side = self.post("segment", image=self.side, view="side")
        self.assertEqual(side.json["direction"], "side")
        swapped = self.post("fit", height="174", front=self.side, side=self.front)
        self.assertEqual(swapped.status_code, 400)
        self.assertIn("放反", swapped.json["error"])
        self.assertEqual(set(data["view_warnings"]), {"front", "side"})
        self.assertEqual(data["warnings"], data["view_warnings"]["front"])
        response = self.post(
            "fit",
            height="174",
            weight="",
            front=mask,
            side=self.side,
            front_source="edited",
            side_source="ignored",
            side_multiple="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        payload = response.json
        self.assertGreater(payload["capture_score"], 0)
        self.assertNotIn("capture_score", payload["data"])
        self.assertEqual(len(payload["data"]["measurements_cm"]), len(LABELS))
        self.assertIsNone(payload["data"]["inputs"]["weight_kg"])
        self.assertEqual(payload["data"]["inputs"]["front"], "edited")
        self.assertEqual(payload["data"]["inputs"]["side"], "mask")
        self.assertNotIn("private.png", str(payload["data"]))
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(payload["zip"]))) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read("model.glb"), base64.b64decode(payload["glb"]))
            self.assertEqual(json.loads(archive.read("measurements.json")), payload["data"])
            self.assertEqual(json.loads(archive.read("sections.json")), payload["paths"])
            self.assertEqual(json.loads(archive.read("torso.json")), payload["torso"])
            self.assertNotIn("private.png", archive.namelist())

    def test_api_errors(self):
        with patch("gnm_web.read_view") as read:
            result = self.post("fit", height="NaN", front=self.front, side=self.side)
            self.assertEqual(result.status_code, 400)
            read.assert_not_called()
        self.assertEqual(self.post("segment", image=b"not a photo").status_code, 400)
        with patch.dict(self.app.config, {"MAX_CONTENT_LENGTH": 32}):
            self.assertEqual(self.post("segment", image=self.front).status_code, 413)
        with patch("gnm_web.view_from_image", side_effect=RuntimeError("需要模型")):
            r = self.post("segment", image=self.front)
            self.assertEqual(r.status_code, 503)
            self.assertIn("需要模型", r.json["error"])

    def test_template(self):
        d = self.client.get("/api/template").json
        self.assertEqual(base64.b64decode(d["glb"])[:4], b"glTF")
        self.assertIn("natural_waist", d["paths"])
