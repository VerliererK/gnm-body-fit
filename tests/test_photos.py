"""輸入與輪廓。全套測試不需要外部真人資料或生圖 API。"""

import io
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageOps

from gnm_augment import perturb_pair
from gnm_observations import observe, view_flags, warnings
from gnm_photos import from_mask, read_image, read_view, segment
from gnm_pipeline import reconstruct, validate_inputs
from gnm_solver import fit

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


def encode(image, fmt="PNG", **kwargs):
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **kwargs)
    buffer.seek(0)
    return buffer


class PhotosTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.front = read_view(SAMPLE / "front.png")
        cls.side = read_view(SAMPLE / "side.png")

    def test_exif(self):
        im = Image.new("RGB", (480, 200))
        exif = im.getexif()
        exif[274] = 6
        self.assertEqual(read_image(encode(im, "JPEG", exif=exif)).size, (200, 480))

    def test_phone_formats(self):
        im = Image.fromarray(self.front.mask).convert("RGB")
        exif = im.getexif()
        exif[315] = "anonymous test"
        for kind in ("HEIF", "AVIF"):
            with self.subTest(format=kind):
                stream = encode(im, kind, quality=98, exif=exif.tobytes())
                img = read_image(stream)
                self.assertEqual(img.format, kind)
                self.assertEqual(img.size, im.size)
                self.assertNotIn("exif", img.info)
                stream.seek(0)
                encoded = read_view(stream, "mask").mask
                self.assertLess(np.mean(encoded != self.front.mask), 0.0001)

    def test_alpha_and_both_polarities(self):
        image = Image.fromarray(self.front.mask).convert("L")
        alpha = Image.new("RGBA", image.size, (20, 21, 22, 255))
        alpha.putalpha(image)
        with patch("gnm_photos.matting_session", side_effect=AssertionError):
            for candidate, source in (
                (image, "mask"),
                (ImageOps.invert(image), "mask"),
                (alpha, "alpha"),
                (Image.fromarray(self.front.mask.astype(np.uint8)), "mask"),
            ):
                view = read_view(encode(candidate))
                self.assertEqual(view.source, source)
                np.testing.assert_array_equal(view.mask, self.front.mask)

    def test_matting_resize(self):
        class Model:
            def run(mock, outputs, inputs):
                a = inputs["img"]
                self.assertEqual(a.shape[:2], (1, 3))
                self.assertEqual(a.shape[-1] % 32 + a.shape[-2] % 32, 0)
                self.assertEqual(a.dtype, np.float32)
                return [np.full((1, 1, *a.shape[-2:]), 0.7, np.float32)]

        with patch("gnm_photos.matting_session", return_value=Model()):
            request = Image.new("RGB", (417, 1045), "#908090")
            matte, origin = segment(request)
            self.assertEqual(origin, "ppmattingv2")
            self.assertEqual(request.size, matte.size)
            self.assertTrue(np.asarray(matte).min() > 128)

    def test_corrupt_or_non_static(self):
        im = Image.new("RGB", (85, 80))
        animated = encode(im, save_all=True, append_images=[Image.new("RGB", im.size, "red")])
        for bad in (io.BytesIO(b"invalid"), encode(Image.new("RGB", (30, 70))), animated):
            with self.assertRaises(ValueError):
                read_image(bad)
        with self.assertRaises(ValueError):
            segment(im, mode="unknown")

    def test_empty_rectangle_or_non_mask(self):
        for mask in (
            np.zeros((80, 150), bool),
            np.ones((130, 80), bool),
            np.pad(np.ones((260, 40), bool), 30),
            np.ones((60, 50, 3), bool),
        ):
            with self.assertRaises(ValueError):
                from_mask(mask)

    def test_component_and_crop_warnings(self):
        mask = self.front.mask
        two = from_mask(np.hstack([mask, np.zeros((len(mask), 30), bool), mask]))
        self.assertIn("multiple", two.profile.flags)
        row = self.front.profile.top
        cropped = from_mask(mask[row:])
        self.assertIn("cropped", cropped.profile.flags)
        self.assertIn("正面照", " ".join(warnings(view_flags(cropped.profile, "front"))))

    def test_resize_offset_and_mirror(self):
        s = self.side
        flipped = from_mask(np.fliplr(s.mask))
        self.assertEqual(s.profile.facing, -flipped.profile.facing)
        np.testing.assert_allclose(flipped.profile.width, s.profile.width)
        np.testing.assert_allclose(flipped.profile.centre, -s.profile.centre, atol=0.003)
        padded = from_mask(np.pad(s.mask, ((40, 25), (51, 79))))
        np.testing.assert_allclose(padded.profile.total, s.profile.total, atol=0.003)
        im = Image.fromarray(s.mask)
        im = im.resize((im.width // 2, im.height // 2), Image.Resampling.NEAREST)
        resized = from_mask(np.asarray(im))
        self.assertLess(np.mean(abs(resized.profile.width - s.profile.width)), 0.004)

    def test_duplicate_and_swap(self):
        f, s = self.front.profile, self.side.profile
        self.assertFalse(observe(f, s).flags)
        for obs in (observe(f, f), observe(s, f)):
            with self.assertRaises(ValueError):
                fit(obs, 1.74)
        with patch("gnm_pipeline.predict", side_effect=AssertionError):
            for pair in ((self.front, self.front), (self.side, self.front)):
                with self.assertRaises(ValueError):
                    reconstruct(*pair, 174)

    def test_numeric_inputs(self):
        validate_inputs(170, None)
        validate_inputs(170.5, 60.1)
        for height, weight in (
            (1.7, None),
            (245, None),
            (np.nan, None),
            (170, np.inf),
            (170, 0),
            (170, -3),
            (170, 310),
        ):
            with self.assertRaises(ValueError):
                validate_inputs(height, weight)

    def test_perturbations_are_deterministic_and_leave_input_untouched(self):
        pair = [self.front.profile, self.side.profile]
        first = perturb_pair(pair, 123)
        other = perturb_pair(pair, 123)
        for source, a, b in zip(pair, first, other, strict=True):
            np.testing.assert_array_equal(a.width, b.width)
            self.assertFalse(np.shares_memory(a.width, source.width))
            self.assertGreater(np.linalg.norm(a.width - source.width), 0.01)
