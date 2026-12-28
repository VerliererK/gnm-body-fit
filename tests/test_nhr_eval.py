"""不用第三方影像或壓縮檔，驗證 NHR 去背與裁切評分。"""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_nhr_eval import get_chunks, score_frame, summarize


def jpeg(mask):
    data = io.BytesIO()
    Image.fromarray(np.uint8(mask) * 255).save(data, format="JPEG", quality=100)
    return data.getvalue()


class ForegroundTests(unittest.TestCase):
    def setUp(self):
        self.photo = Image.new("RGB", (51, 80))
        self.mask = np.zeros((80, 51), dtype=bool)
        self.mask[0:60, 16:36] = True

    def score(self, predicted, reference, side_effect=None):
        with (
            patch("gnm_nhr_eval.read_image", return_value=self.photo),
            patch(
                "gnm_nhr_eval.segment",
                return_value=(Image.fromarray(predicted.astype("uint8") * 255), "ppmattingv2"),
            ),
            patch("gnm_nhr_eval.from_mask", side_effect=side_effect) as classify,
        ):
            classify.return_value.profile.flags = ("cropped",)
            result = score_frame(b"original", jpeg(reference))
        return result

    def test_rejected_photo_still_counts_towards_raw_iou(self):
        fail = self.score(self.mask & False, self.mask, ValueError("無法建模"))
        part = self.score(np.roll(self.mask, 10, axis=1), self.mask)
        full = self.score(self.mask, self.mask)
        self.assertTrue(fail["border_contact"])
        self.assertEqual(fail["iou"], 0)
        self.assertAlmostEqual(part["iou"], 1 / 3)
        self.assertEqual(part["foreground_recall"], 0.5)
        self.assertEqual(full["iou"], 1)
        out = summarize([fail, part, full])
        self.assertAlmostEqual(out["mean_iou"], 4 / 9)
        self.assertEqual(out["images"], 3)
        self.assertEqual(out["rejected"], 1)
        self.assertEqual(out["boundary_warning"], 2)
        self.assertEqual(out["no_boundary_warning"], 0)

    def test_contact_comes_from_the_reference(self):
        interior = np.roll(self.mask, 3, axis=0)
        self.assertFalse(self.score(self.mask, interior)["border_contact"])
        self.assertTrue(self.score(interior, self.mask)["border_contact"])
        with self.assertRaises(ValueError):
            self.score(self.mask, self.mask & False)
        with self.assertRaises(ValueError):
            self.score(self.mask, self.mask[:-1])

    def test_archive_cannot_fall_back_to_an_unverified_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                get_chunks(Path(tmp), "sport_2")
            f = Path(tmp) / "sport_2_first.bin"
            f.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                get_chunks(Path(tmp), "sport_2", True)
            self.assertEqual(f.read_bytes(), b"wrong")
