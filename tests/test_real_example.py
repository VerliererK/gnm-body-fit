"""只對固定 COMFI 2112 實拍範例提供來源與獨立的關節長度。"""

import base64
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

import gnm_real_example as real
from gnm_comfi import PARTS
from gnm_web import create_app


class RealPhotoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = create_app().test_client()

    def test_published_pair_and_references(self):
        with self.client.get("/real/sample.json") as res:
            info = res.json
        self.assertEqual(info["subject"], "2112")
        self.assertEqual([info["static_frame"], info["walking_frame"]], [43, 636])
        self.assertEqual((info["height_cm"], info["weight_kg"]), (177, 62))
        self.assertNotIn("reference", str(info))
        for name in ("front.png", "side.png"):
            with self.client.get("/real/" + name) as res:
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.mimetype, "image/png")
                self.assertEqual(res.headers["Cache-Control"], "no-store")
                self.assertEqual(res.data, real.public_bytes(real.DIRECTORY, name))
                with Image.open(io.BytesIO(res.data)) as im:
                    self.assertEqual(im.size, (1280, 720))
                    self.assertEqual(im.mode, "RGB")
                    self.assertFalse(im.info)
        res = self.client.get("/api/real-reference")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(set(res.json), set(PARTS))
        self.assertAlmostEqual(res.json["upper_arm_length"], 33.3493)
        self.assertNotIn("waist", res.json)

    def test_only_public_bytes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(real, "DIRECTORY", Path(tmp)):
            for name in ("front.png", "side.png", "sample.json", "reference.json", "other.png"):
                (Path(tmp) / name).write_bytes(b"unpublished")
                self.assertEqual(self.client.get("/real/" + name).status_code, 404)
            self.assertEqual(self.client.get("/api/real-reference").status_code, 404)
        for key in (
            "reference.json",
            "front.mp4",
            "../comfi/side.png",
            "markers.csv",
            "private.png",
        ):
            self.assertEqual(self.client.get("/real/" + key).status_code, 404)
            if key != "reference.json":
                with self.assertRaises(ValueError):
                    real.public_bytes(real.DIRECTORY, key)

    def test_redaction_does_not_crop_or_touch_other_pixels(self):
        y, x = np.indices((720, 1280))
        image = Image.fromarray(np.uint8((x + y) % 2 * 255)).convert("RGB")
        binary = io.BytesIO()
        exif = image.getexif()
        exif[315] = "remove private EXIF"
        image.save(binary, "PNG", exif=exif.tobytes())
        for box in real.BOXES:
            with Image.open(io.BytesIO(real.redact(binary.getvalue(), box))) as out:
                self.assertFalse(out.info)
                self.assertEqual(image.size, out.size)
                changed = np.any(np.asarray(out) != np.asarray(image), axis=2)
                left, top, right, bottom = box
                self.assertGreater(changed.sum(), 1000)
                changed[top:bottom, left:right] = False
                self.assertFalse(changed.any())
        other = io.BytesIO()
        image.resize((640, 360)).save(other, "PNG")
        with self.assertRaises(ValueError):
            real.redact(other.getvalue(), real.BOXES[0])

    def test_blur_check_uses_signed_centimetres_and_only_photo_inputs(self):
        def prediction(chest, waist, hip):
            values = {"chest": chest, "waist": waist, "hip": hip}
            return SimpleNamespace(fit=SimpleNamespace(measurements=values))

        runs = [prediction(0.96, 0.85, 1.05), prediction(0.97, 0.82, 1.06)]
        before, after = (object(), object()), (object(), object())
        with patch.object(real, "reconstruct", side_effect=runs) as solve:
            change = real.compare_fits((before, after), 177, 62)
        np.testing.assert_allclose(change, [1, -3, 1])
        self.assertEqual(
            [c.args for c in solve.call_args_list], [(*pair, 177, 62) for pair in (before, after)]
        )

    def test_fit_both_modes_without_references(self):
        headers = {"X-GNM-Client": "1", "Origin": "http://localhost"}
        inputs = {}
        for view, expected in (("front", 504), ("side", 452)):
            im = real.public_bytes(real.DIRECTORY, view + ".png")
            res = self.client.post(
                "/api/segment",
                data={"image": (io.BytesIO(im), view + ".png"), "view": view},
                headers=headers,
            )
            self.addCleanup(res.request.input_stream.close)
            self.addCleanup(res.close)
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json["source"], "ppmattingv2")
            inputs[view] = base64.b64decode(res.json["mask"])
            with Image.open(io.BytesIO(inputs[view])) as mask:
                self.assertEqual(mask.size, (1280, 720))
                rows = np.where(np.asarray(mask).sum(axis=1) >= 2)[0]
                self.assertLessEqual(abs(rows[-1] - rows[0] + 1 - expected), 3)
        with patch.object(real, "public_bytes", side_effect=AssertionError("must not read labels")):
            for w in ("62", ""):
                payload = {
                    "height": "177",
                    "weight": w,
                    "front_source": "ppmattingv2",
                    "side_source": "ppmattingv2",
                }
                payload.update(
                    {key: (io.BytesIO(mask), key + ".png") for key, mask in inputs.items()}
                )
                res = self.client.post("/api/fit", data=payload, headers=headers)
                self.assertEqual(res.status_code, 200)
                out = res.json
                self.assertEqual(out["data"]["inputs"]["weight_kg"], 62 if w else None)
                for key in PARTS:
                    self.assertTrue(15 < out["data"]["measurements_cm"][key] < 60)
                self.assertNotIn("Vicon", str(out["data"]))
                with zipfile.ZipFile(io.BytesIO(base64.b64decode(out["zip"]))) as files:
                    self.assertEqual(len(files.namelist()), 10)
                    self.assertFalse(set(real.PUBLIC).intersection(files.namelist()))
                    self.assertEqual(json.loads(files.read("measurements.json")), out["data"])
