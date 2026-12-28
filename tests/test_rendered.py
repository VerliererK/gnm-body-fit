"""驗證去背指標、配對標註、缺漏和資料選取。所有單元測試都可離線執行。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_benchmark import MEASURES
from gnm_datasets import Sample
from gnm_photos import from_mask, read_view, refine_alpha, segment
from gnm_rendered import CONDITIONS, discrepancy, files, paths, summarize
from gnm_rendered_tape import matched

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


class RenderedTest(unittest.TestCase):
    def test_discrepancy_at_fixed_height(self):
        a = read_view(SAMPLE / "front.png")
        perfect = discrepancy(a, a)
        self.assertAlmostEqual(perfect.pop("iou"), 1.0)
        self.assertTrue(all(x == 0 for x in perfect.values()))
        mask = a.mask.copy()
        row = int(a.profile.top + a.profile.height_px * 0.4)
        mask[row, np.flatnonzero(mask[row])[0]] = False
        one = discrepancy(a, from_mask(mask))
        self.assertLess(one["iou"], 1.0)
        self.assertGreater(one["torso_width_abs_pct"], 0.0)
        self.assertEqual(one["height_abs_pct"], 0.0)
        with self.assertRaises(ValueError):
            discrepancy(a, from_mask(np.pad(mask, 5)))

    def test_guided_mask_preserves_edge_and_dimensions(self):
        image = Image.new("RGB", (144, 256), "black")
        image.paste("white", (72, 0, 144, 256))
        alpha = refine_alpha(image.convert("L"), image, 2, 0.005)
        self.assertTrue(np.all(alpha[:, :72] < 0.1))
        self.assertTrue(np.all(alpha[:, 72:] > 0.9))

        class Constant:
            def run(self, _, inputs):
                shape = inputs["img"].shape
                return [np.full((1, 1, *shape[2:]), 0.4, np.float32)]

        with patch("gnm_photos.matting_session", return_value=Constant()):
            for baseline in (False, True):
                matte, kind = segment(image, "photo", baseline=baseline)
                self.assertEqual(kind, "ppmattingv2")
                self.assertEqual(matte.size, image.size)
                self.assertEqual(bool(np.all(np.asarray(matte) >= 128)), not baseline)
                # A 50/50 vertical edge has no unambiguous foreground. Use
                # a closed silhouette with a clear border for polarity tests.
                reference = np.zeros((256, 144), dtype=np.uint8)
                reference[10:-10, 50:94] = 255
                for pixels in (reference, 255 - reference):
                    original, kind = segment(Image.fromarray(pixels), "auto", baseline=baseline)
                    self.assertEqual(kind, "mask")
                    np.testing.assert_array_equal(np.asarray(original), reference)

    def test_download_is_explicit_and_index_is_verified(self):
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_rendered.download_bytes") as download:
            parent = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                files(parent)
            download.assert_not_called()
            (parent / "central").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                files(parent)
            self.assertEqual(
                paths(parent, "image", "silh"),
                [parent / "silh" / v / "image.png" for v in ("front", "side")],
            )

    def test_segmentation_and_fit_failures_use_correct_denominators(self):
        a = {"segmentation": [{"iou": 0.9}, {"iou": 0.8}]}
        merged = summarize(
            [
                {"invalid_reference": True},
                {},
                {"clearBG": a},
                {"clearBG": {**a, "cm": [-3.0, 1.0, 2.0]}},
            ]
        )
        self.assertEqual(merged["total"], 4)
        self.assertEqual(merged["invalid_reference"], 1)
        self.assertEqual(merged["clearBG"]["segmented"], 2)
        self.assertEqual(merged["clearBG"]["success"], 1)
        self.assertAlmostEqual(merged["clearBG"]["incremental_mae_cm"], 2.0)
        self.assertEqual(merged["blurryBG"]["success"], 0)
        self.assertNotIn("measurements", merged["blurryBG"])

    def test_tape_comparison_excludes_unpaired_failures(self):
        target = {"chest": 92.0, "hip": 96.0, "natural_waist": 75.0}

        def estimates(err):
            return [
                {
                    "cm": [target.get(k, 40.0) + err for k in MEASURES],
                    "height_error": 0.0,
                    "flags": [],
                    "transfer": None,
                    "source": ["mask", "mask"],
                }
            ]

        people = [Sample(str(i), Path("a"), Path("b"), 170.0, None, target) for i in range(3)]
        rows = {"female": dict.fromkeys(CONDITIONS, people)}
        results = {
            "female": {key: [estimates(3), estimates(2), estimates(10)] for key in CONDITIONS}
        }
        results["female"]["clearBG"][2] = "rejected"
        report = matched(rows, results)["female"]
        self.assertEqual(report["paired_success"], 2)
        self.assertEqual(report["silh"]["height"]["primary"]["complete_people"], 3)
        for key in CONDITIONS:
            self.assertAlmostEqual(report[key]["paired_primary"]["macro_mae_cm"], 2.5)
