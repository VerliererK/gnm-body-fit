"""在本機驗證照片版本、共同比較樣本與實測評分分離。"""

import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_photo_changes import CHANGES, ENCODE, TRIALS, case, convert, movement, score, summarize
from gnm_photos import read_image


class PhotoChangeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        y, x = np.mgrid[:800, :400]
        cls.source = Image.fromarray(
            np.stack((x % 255, y % 255, (x + y) % 255), axis=-1).astype("uint8")
        )

    def test_all_physical_file_orientations_recover_pixels(self):
        modes = Image.Transpose
        reorder = {
            1: None,
            2: modes.FLIP_LEFT_RIGHT,
            3: modes.ROTATE_180,
            4: modes.FLIP_TOP_BOTTOM,
            5: modes.TRANSPOSE,
            6: modes.ROTATE_90,
            7: modes.TRANSVERSE,
            8: modes.ROTATE_270,
        }
        for number, method in reorder.items():
            with self.subTest(orientation=number):
                rgb = self.source if method is None else self.source.transpose(method)
                exif = Image.Exif()
                exif[274] = number
                exif[315] = "private"
                buf = io.BytesIO()
                rgb.save(buf, "PNG", exif=exif)
                buf.seek(0)
                normal = read_image(buf)
                self.assertEqual(normal.size, self.source.size)
                self.assertFalse(normal.getexif())
                np.testing.assert_array_equal(np.asarray(normal), np.asarray(self.source))

    def test_mirror_is_lossless_and_encoders_keep_aspect(self):
        raw = self.source.tobytes()
        np.testing.assert_array_equal(
            convert(self.source, "mirror"), np.asarray(self.source)[:, ::-1]
        )
        for name, (_, _, side) in ENCODE.items():
            with self.subTest(name=name):
                result = convert(self.source, name)
                self.assertEqual(result.mode, "RGB")
                self.assertEqual(result.size, (side // 2, side) if side else (400, 800))
                self.assertNotEqual(result.tobytes(), raw)
        self.assertEqual(self.source.tobytes(), raw)

    def test_reference_mask_mirror_bypasses_the_photo_network(self):
        buf = io.BytesIO()
        self.source.save(buf, "PNG")
        mask = np.array([[True, False], [True, True]])
        view = SimpleNamespace(source="ppmattingv2", mask=mask)
        inputs = ([buf.getvalue()] * 2, 167.0, 60.0)
        with (
            patch("gnm_photo_changes.view_from_image", return_value=view) as segment,
            patch("gnm_photo_changes.convert", return_value=self.source),
            patch("gnm_photo_changes.from_mask", return_value=view) as bypass,
            patch(
                "gnm_photo_changes.estimate", return_value=[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
            ) as fit,
        ):
            readings = case(inputs)
        self.assertEqual(set(readings), set(TRIALS))
        self.assertEqual(segment.call_count, 2 * (len(TRIALS) - 1))
        self.assertEqual(bypass.call_count, 2)
        for call in bypass.call_args_list:
            np.testing.assert_array_equal(call.args[0], mask[:, ::-1])
        self.assertEqual(fit.call_count, len(TRIALS))
        for call in fit.call_args_list:
            self.assertEqual(call.args, ([view, view], 167.0, 60.0))
        with (
            patch("gnm_photo_changes.convert", side_effect=ValueError("encoding")),
            patch("gnm_photo_changes.view_from_image", side_effect=ValueError),
            self.assertRaisesRegex(ValueError, "encoding"),
        ):
            case(inputs)

    def test_signed_absolute_and_tail_differ(self):
        report = movement([[4, 0, 0], [-4, 3, 2], [0, 0, 0]])
        self.assertEqual(report["people"], 3)
        self.assertEqual(report["signed_cm"]["chest"], 0.0)
        self.assertAlmostEqual(report["absolute_cm"]["chest"], 8 / 3)
        self.assertAlmostEqual(report["mean_cm"], 13 / 9)
        self.assertAlmostEqual(report["median_cm"], 4 / 3)
        self.assertEqual(report["over_2_cm"], 1)
        self.assertEqual(report["any_over_2_cm"], 2)
        for wrong in ([1], [[1, 2]], [], [[1, 2, np.nan]]):
            with self.assertRaises(ValueError):
                movement(wrong)

    def test_movement_is_not_an_accuracy_claim(self):
        labels = np.array([[8, 9, 10], [8, 9, 10], [8, np.nan, 10.0]])
        before = np.array([[5, 6, 7], [7, 9, 10], [99, 1, 3.0]])
        after = before + 3
        report = score(before, after, labels)
        self.assertEqual((report["people"], report["better"], report["worse"]), (2, 1, 1))
        self.assertAlmostEqual(report["original_mae_cm"], 5 / 3)
        self.assertAlmostEqual(report["changed_mae_cm"], 4 / 3)
        self.assertAlmostEqual(report["improvement_cm"], 1 / 3)
        self.assertIsNone(score(before, after, labels * np.nan))

    def test_same_people_for_every_format(self):
        baseline = [[90.0, 88.0, 95.0], [89.0, 87.0, 96.0]]
        rows = [dict.fromkeys(TRIALS, baseline) for _ in range(4)]
        rows[0]["jpeg480"] = [[92.0, 93.0, 97.0], [89.0, 87.0, 96.0]]
        rows[1]["original"] = None
        rows[2]["mirror"] = None
        rows[3]["jpeg640"] = None
        report = summarize(rows)
        self.assertEqual(report["common"], 1)
        self.assertEqual(report["success"]["original"], 3)
        self.assertEqual(report["changes"]["mirror"]["lost"], 1)
        self.assertEqual(report["changes"]["mirror"]["gained"], 1)
        self.assertEqual(report["changes"]["jpeg90"]["accepted_both"], 3)
        for name in CHANGES:
            r = report["changes"][name]
            self.assertEqual(r["height"]["people"], 1)
            self.assertNotIn("against_labels", r["height"])
        entry = report["changes"]["jpeg480"]
        self.assertEqual(entry["height"]["mean_cm"], 3.0)
        self.assertEqual(entry["height_weight"]["mean_cm"], 0.0)
        labelled = summarize(rows, [[90.0, 88.0, 95.0]] * 4)
        self.assertEqual(labelled["changes"]["jpeg480"]["height"]["against_labels"]["worse"], 1)
        with self.assertRaises(ValueError):
            summarize(rows, [[1, 2, 3]])
        with self.assertRaises(ValueError):
            summarize([])
        self.assertEqual(summarize(rows[1:])["common"], 0)
