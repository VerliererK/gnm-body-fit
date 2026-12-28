"""小圖的去背設定、原圖與遮罩的相容性。只使用人造像素。"""

import io
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_photos import BASELINE, FIXED, MATTING, matte_mask, refine_alpha, segment
from gnm_resolution_eval import evaluate, metrics, resize, summarize


class ResolutionTest(unittest.TestCase):
    def test_small_raw_levels_without_a_second_filter(self):
        with patch("gnm_photos.refine_alpha", side_effect=AssertionError):
            for size, level in ((160, 0.23), (320, 0.23), (400, 0.19), (480, 0.15), (640, 0.15)):
                with self.subTest(size=size):
                    pixels = np.broadcast_to(
                        np.arange(256, dtype=np.uint8)[: min(128, size)], (size, 128)
                    )
                    for t in (pixels, pixels.T):
                        raw = Image.fromarray(t)
                        binary = matte_mask(raw, raw.convert("RGB"))
                        np.testing.assert_array_equal(np.asarray(binary), (t / 255 >= level) * 255)

    def test_transition_uses_both_alpha_fields(self):
        pixels = np.tile(np.arange(256, dtype=np.uint8), (800, 1))
        raw = Image.fromarray(pixels)
        filtered = np.full(pixels.shape, 0.2, np.float32)
        with patch("gnm_photos.refine_alpha", return_value=filtered) as guide:
            binary = matte_mask(raw, raw.convert("RGB"))
            guide.assert_called_once()
        np.testing.assert_array_equal(
            np.asarray(binary), (0.5 * (0.2 + pixels / 255) >= 0.25) * 255
        )

    def test_large_photo_reproduces_fixed_mask_bitwise(self):
        rng = np.random.default_rng(71)
        for size in (960, 967, 1333, 1800):
            matte = Image.fromarray(rng.integers(0, 256, size=(size, 70), dtype=np.uint8))
            photo = Image.fromarray(rng.integers(0, 256, size=(size, 70, 3), dtype=np.uint8))
            previous = refine_alpha(matte, photo, 2, 0.005) >= 0.35
            for config in (FIXED, MATTING):
                binary = matte_mask(matte, photo, config)
                np.testing.assert_array_equal(np.asarray(binary) >= 128, previous)
            self.assertIs(matte_mask(matte, photo, BASELINE), matte)

    def test_binary_and_transparent_inputs_bypass_resolution_rules(self):
        with patch("gnm_photos.predict_matte", side_effect=AssertionError):
            for size in (320, 480, 640, 800, 960, 1600):
                mask = Image.new("L", (120, size), 0)
                mask.paste(255, (30, 15, 90, size - 15))
                rgba = Image.new("RGBA", mask.size, (100, 100, 100, 255))
                rgba.putalpha(mask)
                for im, source in ((mask, "mask"), (rgba, "alpha")):
                    for config in (FIXED, MATTING):
                        output, name = segment(im, matting=config)
                        self.assertEqual(source, name)
                        np.testing.assert_array_equal(np.asarray(output), np.asarray(mask))

    def test_shared_model_and_inclusive_metrics(self):
        photo = Image.new("RGB", (160, 320), (32, 128, 160))
        target = np.zeros((320, 160), bool)
        target[:160, 40:90] = True
        target[160:, 50:80] = True
        matte = Image.fromarray(np.uint8(target) * 64)
        with patch("gnm_resolution_eval.predict_matte", return_value=matte) as model:
            row = evaluate(photo, target)
            model.assert_called_once_with(photo)
        self.assertEqual(row["adaptive"]["iou"], 1.0)
        self.assertEqual(row["fixed"]["iou"], 0.0)
        self.assertTrue(row["fixed"]["rejected"])
        result = summarize([row, row])
        self.assertEqual(result["photos"], 2)
        for key in ("fixed", "adaptive"):
            self.assertEqual(result[key]["border_contact"], 2)
            self.assertEqual(result[key]["unnoticed_contact"], 0)
        self.assertEqual(result["fixed"]["rejected"], 2)
        self.assertEqual(result["adaptive"]["area_bias_pct"], 0.0)
        self.assertEqual(result["adaptive"]["row_width_mae_px"], 0.0)
        self.assertAlmostEqual(result["fixed"]["row_width_mae_px"], 40.0)
        self.assertEqual(result["fixed"]["area_bias_pct"], -100.0)
        with self.assertRaises(ValueError):
            metrics(target[:50], target)
        with self.assertRaises(ValueError):
            metrics(target, target & False)
        with self.assertRaises(ValueError):
            summarize([])

    def test_same_input_grid_required_for_reference(self):
        def jpeg(size, shade):
            stream = io.BytesIO()
            Image.new("L", size, shade).save(stream, "JPEG")
            return stream.getvalue()

        raw = jpeg((600, 900), 50)
        img, mask = resize(raw, jpeg((600, 900), 255), 480)
        self.assertEqual(img.size, (320, 480))
        self.assertEqual(mask.shape, (480, 320))
        self.assertTrue(mask.all())
        with self.assertRaises(ValueError):
            resize(raw, jpeg((650, 900), 255), 480)
