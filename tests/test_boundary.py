"""驗證去背複核框不改變剪影、只處理照片，並用獨立真值核對配對統計。"""

import base64
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_boundary import boundary_window, candidates, waist_window
from gnm_boundary_eval import (
    MODES,
    SITES,
    location,
    pixels,
    region,
    replace_pixels,
    score_nominal,
    summarize_modes,
    windows,
)
from gnm_photos import from_mask, view_from_image
from gnm_web import create_app


def silhouette():
    matte = np.zeros((280, 156), dtype=np.uint8)
    matte[20:260, 62:94] = 255
    matte[54:150, 56:100] = 255
    matte[165:, 77:79] = 0
    matte[140:150, 56:58] = 59
    return matte


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        self.matte = silhouette()
        self.image = Image.new("RGB", (156, 280), (73, 103, 120))

    def test_review_reuses_matte_and_all_mask_values(self):
        soft = Image.fromarray(self.matte)
        with patch("gnm_photos.predict_matte", return_value=soft) as predict:
            normal = view_from_image(self.image)
            self.assertIsNone(normal.boundary_box)
            predict.reset_mock()
            review = view_from_image(self.image, review=True)
            predict.assert_called_once()
            self.assertIsNone(view_from_image(self.image, baseline=True, review=True).boundary_box)
        self.assertEqual(normal.source, review.source)
        np.testing.assert_array_equal(normal.mask, review.mask)
        np.testing.assert_array_equal(review.mask, self.matte / 255 >= 0.23)
        self.assertEqual(set(vars(review)), {"mask", "profile", "source", "boundary_box"})
        box = review.boundary_box
        self.assertEqual(box[2:], (72, 30))
        self.assertEqual(int((self.matte[region(box)] == 59).sum()), 20)
        self.assertFalse((self.matte[region(windows(review)["waist"])] == 59).any())

    def test_bypass_soft_field(self):
        mask = Image.fromarray(255 * np.uint8(self.matte > 0))
        transparent = self.image.copy()
        transparent.putalpha(mask)
        with patch("gnm_photos.predict_matte", side_effect=AssertionError):
            for im, name in ((mask, "mask"), (transparent, "alpha")):
                view = view_from_image(im, review=True)
                self.assertEqual(view.source, name)
                self.assertIsNone(view.boundary_box)
        with patch("gnm_photos.predict_matte", return_value=mask):
            self.assertIsNone(view_from_image(self.image, review=True).boundary_box)

    def test_candidates_clipped_and_same_control_size(self):
        for left in (0, 71.4, 184):
            for shape in ((500, 184), (400, 59)):
                p = SimpleNamespace(top=0, height_px=400, left=left)
                boxes = candidates(p, shape)
                fixed = waist_window(p, boxes)
                self.assertEqual(fixed[1], 131)
                self.assertEqual(len(boxes), 33)
                for x, y, w, h in boxes:
                    self.assertGreaterEqual(min(x, y), 0)
                    self.assertLessEqual(x + w, shape[1])
                    self.assertLessEqual(y + h, shape[0])
                    self.assertEqual((w, h), fixed[2:])
                    self.assertEqual(w, min(120, shape[1]))

    def test_threshold_and_location_have_specific_effects(self):
        p = SimpleNamespace(top=0, height_px=400, left=160)
        alpha = np.zeros((400, 320), dtype=np.float32)
        # Ignore head, feet and a much larger patch away from the body.
        alpha[:50] = alpha[-35:] = alpha[:, 0:70] = 0.35
        self.assertIsNone(boundary_window(p, alpha, 0.35))
        for level in (0.0, 1.0, np.nan):
            with self.assertRaises(ValueError):
                boundary_window(p, alpha, level)
        alpha[110:116, 140:150] = 0.20
        alpha[192:198, 140:150] = 0.80
        for t in (0.2, 0.8):
            part = alpha[region(boundary_window(p, alpha, t))]
            self.assertEqual(int((part == t).sum()), 60)

    def test_segment_coordinates_and_no_soft_data(self):
        client = create_app().test_client()

        def post(image):
            file = io.BytesIO()
            image.save(file, "PNG")
            file.seek(0)
            res = client.post(
                "/api/segment",
                data={"image": (file, "private.png"), "view": "side"},
                headers={"X-GNM-Client": "1", "Origin": "http://localhost"},
            )
            self.assertEqual(res.status_code, 200)
            return res.json

        with patch("gnm_photos.predict_matte", return_value=Image.fromarray(self.matte)) as predict:
            response = post(self.image)
            with Image.open(io.BytesIO(base64.b64decode(response["mask"]))) as output:
                mask = np.asarray(output, dtype=bool)
                self.assertIsNone(post(output)["boundary_box"])
            predict.assert_called_once()
        np.testing.assert_array_equal(mask, self.matte / 255 >= 0.23)
        expected = boundary_window(from_mask(mask).profile, self.matte / 255, 0.23)
        self.assertEqual(tuple(response["boundary_box"]), expected)
        self.assertNotIn("alpha", response)
        self.assertNotIn("private.png", str(response))

    def test_location_and_local_replacement(self):
        view = from_mask(self.matte > 0)
        old = view.mask.copy()
        expected = old.copy()
        expected[142, 56] = False
        expected[200, 62:65] = False
        self.assertIsNone(location(view, expected))
        view.boundary_box = (42, 125, 72, 30)
        with self.assertRaises(ValueError):
            location(view, expected[:-1])
        row = location(view, expected)
        self.assertEqual(row, {"any_error": True, "waist": 0, "focus": 0.25})
        edited = replace_pixels(view, expected, view.boundary_box)
        manual = old.copy()
        manual[142, 56] = False
        np.testing.assert_array_equal(edited.mask, manual)
        np.testing.assert_array_equal(view.mask, old)
        self.assertIsNone(edited.boundary_box)
        out = pixels([row, location(view, old), None, False])
        self.assertEqual(
            (out["images"], out["rejected"], out["located"], out["with_errors"]), (4, 1, 2, 1)
        )
        self.assertEqual((out["focus_pct"], out["waist_pct"], out["more"]), (25, 0, 1))

    def test_paired_sign_and_counts(self):
        for bad in ([], [[1, 2]], [[1, 2, np.nan]]):
            with self.assertRaises(ValueError):
                summarize_modes(bad)
        rows = [[3, 1, 1], [5, 2, 3], [1, 0, 4], [1, 0, 1]]
        out = summarize_modes(rows)
        self.assertEqual(out["people"], 4)
        d = out["original_minus_focus"]
        self.assertEqual((d["smaller"], d["larger"], d["tied"]), (2, 1, 1))
        self.assertAlmostEqual(d["mean_cm"], 0.25)
        self.assertLessEqual(d["ci95_cm"][0], 0.25)
        self.assertGreaterEqual(d["ci95_cm"][1], 0.25)

    def test_backgrounds_are_paired_and_sites_follow_scan_protocol(self):
        base = dict.fromkeys(SITES, 100.0)
        rows = []
        for i in range(3):
            row = {"normalized": base, "recorded": base}
            for cond, offset in (("clearBG", 1), ("blurryBG", 3)):
                item = row[cond] = {"locations": [None, None]}
                for mode in MODES:
                    item[mode] = {
                        "normalized": {**base, "waist": 100.0 + offset * 3},
                        "recorded": {**base, "natural_waist": 103.0, "waist": 106.0},
                    }
                if i == 2 and cond == "blurryBG":
                    item["focus"] = None
            rows.append(row)
        out = score_nominal(rows, [("female", base), ("male", base), ("female", base)])
        self.assertEqual(out["combined"]["mae_cm"], dict.fromkeys(MODES, 2.0))
        self.assertEqual(out["combined"]["people"], 2)
        a, b = out["clearBG"], out["blurryBG"]
        self.assertEqual(a["normalized"]["people"], 3)
        self.assertEqual(b["scan"]["male"]["mae_cm"]["focus"], 2.0)
        self.assertEqual(b["scan"]["female"]["mae_cm"]["focus"], 1.0)
        self.assertEqual(b["scan"]["female"]["people"], 1)
        self.assertEqual(out["source_mae_cm"], {"female": 0.0, "male": 0.0})
