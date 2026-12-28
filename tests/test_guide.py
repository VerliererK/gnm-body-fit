"""驗證兩組體重基準、相機、重拍、公開頁面資料範圍和讀取邊界。"""

import hashlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_guide import STUDIES, overlap, read_studies, render
from gnm_predict import MODEL_PATH
from gnm_web import GUIDE, GUIDE_SHA256, create_app


class GuideTest(unittest.TestCase):
    def require_studies(self):
        for study in (*STUDIES, "testA", "testB"):
            if not (GUIDE.parent / f"{study}.json").is_file():
                self.skipTest(f"需先建立 {study}.json")
        self.digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        self.folder = GUIDE.parent
        if self.digest != json.loads((self.folder / "camera.json").read_bytes())["model_sha256"]:
            self.skipTest("已更換權重，請先重跑相機與體重研究。")

    @unittest.skipUnless(GUIDE.is_file(), "需先建立拍攝指南")
    def test_no_private_files_and_exact_published_stats(self):
        self.require_studies()
        studies = read_studies(self.folder, self.digest)
        raw = GUIDE.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), GUIDE_SHA256)
        state = json.loads(
            re.search(b'<script type="application/json" id="study">(.*?)</script>', raw, re.DOTALL)[
                1
            ]
        )
        for k, d in studies.items():
            self.assertEqual(state[k], d)
        self.assertEqual(set(state["indexes"]), set(state["camera"]))
        self.assertEqual(len(state["camera"]), 17)
        self.assertEqual(sum(item["success"] for item in state["camera"].values()), 6400)
        self.assertEqual(sum(item["complete_trials"] for item in state["retakes"].values()), 995)
        self.assertEqual(
            sum(v["selection"]["both"]["recorded"]["scored"] for v in state["quality"].values()),
            995,
        )
        self.assertEqual(state["alignment"]["nomo"]["bodies"], 512)
        self.assertEqual(set(state["case"]["modes"]), {"recorded", "height"})
        for item in state["retakes"].values():
            for mode in ("height", "height_weight"):
                groups = item[mode]
                self.assertIn("boundary_only", groups)
                self.assertIn("pose_or_calibration", groups)
                self.assertAlmostEqual(groups["all"]["both"]["reduction_cm"], 0)
        self.assertEqual(state["indexes"]["side_15"][0], state["indexes"]["reference"][0])
        self.assertNotEqual(state["indexes"]["side_15"][1], state["indexes"]["reference"][1])
        self.assertEqual(
            render(studies, {"images": state["images"], "indexes": state["indexes"]}), raw.decode()
        )

    def test_strict_pairing_with_validation_reports(self):
        self.require_studies()
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for k in (*STUDIES, "testA", "testB"):
                (d / f"{k}.json").write_bytes((self.folder / f"{k}.json").read_bytes())
            (d / "local_secret.json").write_text("private, non-json")
            read_studies(d, self.digest)
            with self.assertRaisesRegex(ValueError, "權重"):
                read_studies(d, "incorrect")
            for name, keys in [
                ("weight_offsets_testA", ["complete_people"]),
                ("weight_offsets_testB", ["recorded", "macro_mae_cm"]),
                ("weight_offsets_testA", ["offsets", 2, "under", "macro_mae_cm"]),
                ("camera", ["cases", "lens_0.2", "views", 0, "lens"]),
                ("camera", ["cases", "side_5", "against_labels", "male", "changed_mae_cm"]),
                ("camera", ["excluded_rendered_ids"]),
                ("retake_testA", ["skipped", "reused"]),
                ("retake_testA", ["height_weight", "any_warning", "starts"]),
                ("retake_testB", ["height", "all", "side", "mae_cm"]),
                ("retake_testB", ["height", "no_warning", "side", "change_by_site_cm", "hip"]),
                ("retake_testA", ["height", "pose_or_calibration", "baseline_mae_cm"]),
                ("quality_testB", ["selection", "side", "recorded", "random_mae_cm"]),
                ("quality_testA", ["inputs", "plus_8kg", "all", "mae_cm"]),
                ("quality_testB", ["inputs", "recorded", "eligible"]),
                ("retake_case", ["modes", "recorded", "both", "mae_cm"]),
                ("alignment", ["nomo", "angles", "0", "pairs"]),
            ]:
                f = d / f"{name}.json"
                baseline = f.read_bytes()
                record = json.loads(baseline)
                item = record
                for key in keys[:-1]:
                    item = item[key]
                item[keys[-1]] += 1
                f.write_text(json.dumps(record))
                with self.subTest(name=name, keys=keys), self.assertRaises(ValueError):
                    read_studies(d, self.digest)
                f.write_bytes(baseline)

    def test_centered_silhouettes_and_bounds(self):
        from base64 import b64decode

        a = np.ones((125, 40), bool)
        t = np.pad(a, ((3, 2), (6, 17)))
        first = overlap(a, t)
        self.assertEqual(first, overlap(a, a))
        with Image.open(io.BytesIO(b64decode(first))) as im:
            self.assertEqual(im.size, (360, 510))
            self.assertEqual(im.getpixel((180, 255)), (38, 70, 84, 255))
        with self.assertRaises(ValueError):
            overlap(a, np.ones((35, 500), bool))

    @unittest.skipUnless(GUIDE.is_file(), "需先建立拍攝指南")
    def test_guided_page_csp(self):
        client = create_app(research_pages=True).test_client()
        self.assertIn(b"/guide#weight", client.get("/").data)
        response = client.get("/guide")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Security-Policy"].count("'sha256-"), 1)
        self.assertIn("default-src 'none'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_guided_page_local_substitution(self):
        client = create_app(research_pages=True).test_client()
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_web.GUIDE", Path(tmp) / "guide.html"):
            self.assertNotIn(b"/guide#weight", client.get("/").data)
            self.assertEqual(client.get("/guide").status_code, 404)
            (Path(tmp) / "guide.html").write_bytes(b"<script>private</script>")
            response = client.get("/guide")
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(b"private", response.data)
