"""真人影格、關節形態、兩種肩點評分與範例影像遮蔽。"""

import base64
import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_comfi import (
    EXAMPLE,
    MEASURES,
    MODES,
    PILOT,
    display_images,
    distances,
    marker_check,
    positions,
    summarize,
)
from gnm_comfi_data import (
    _cache,
    _remote,
    decode_frame,
    decompress,
    inputs,
    manifest,
    prepare,
)
from gnm_model import body


class SourceTest(unittest.TestCase):
    def test_fixed_case_coverage_and_no_implicit_dataset_download(self):
        plan = manifest()
        self.assertEqual(len(plan["cases"]), 18)
        self.assertEqual(plan["cases"][EXAMPLE]["side.mp4"]["frame"], 636)
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_comfi_data.urlopen") as request:
            with self.assertRaises(FileNotFoundError):
                prepare(Path(tmp), plan)
            with self.assertRaises(ValueError):
                _remote("videos2", 10_000_000_000, 0, 10_000_000_000)
            request.assert_not_called()

    def test_bounded_single_member_and_stale_cache(self):
        b = io.BytesIO()
        buf = b"test" * 100
        with zipfile.ZipFile(b, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("x.mp4", buf)
            n = z.getinfo("x.mp4").compress_size
        raw = b.getvalue()
        self.assertEqual(decompress(raw, "x.mp4", n, len(buf)), buf)
        with self.assertRaises(ValueError):
            decompress(raw, "x.mp4", n, 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache"
            digest = hashlib.sha256(buf).hexdigest()
            with self.assertRaises(ValueError):
                _cache(path, len(buf), digest, True, lambda: bytes(len(buf)))
            self.assertFalse(path.exists())
            path.write_bytes(b"old")
            with self.assertRaises(ValueError):
                _cache(path, len(buf), digest, True, lambda: buf)
            self.assertEqual(path.read_bytes(), b"old")

    def test_inputs_and_decoder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root / "metadata.zip", "w") as f:
                f.writestr("metadata/0011.yaml", "gender: anything\nheight: 1.75\nweight: 82\n")
                f.writestr("metadata/0012.yaml", "height: 1.75\nweight: 82\nweight: 67\n")
            self.assertEqual(inputs(root, "0011"), (175.0, 82.0))
            with self.assertRaises(ValueError):
                inputs(root, "0012")
        with patch("gnm_comfi_data.subprocess.check_output", return_value=b"") as run:
            with self.assertRaises(ValueError):
                decode_frame("video.mp4", -1)
            run.assert_not_called()
            with self.assertRaises(ValueError):
                decode_frame("video.mp4", 427)
            self.assertIn(r"select=eq(n\,427)", run.call_args.args[0])

    def test_column_names_and_mm_to_cm(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "joint.csv"
            path.write_text("J_Z[mm],K_Y[mm],J_Y[mm],J_X[mm]\n30,8,20,10\n")
            np.testing.assert_equal(positions(path, ("J",)), [[[1.0, 2.0, 3.0]]])
            path.write_text("J_X[mm],J_X[mm],J_Z[mm]\n10,2,3\n")
            with self.assertRaisesRegex(ValueError, "重複"):
                positions(path, ("J",))


class ReferenceTest(unittest.TestCase):
    def test_3d_distances_and_shift_invariance(self):
        j = np.array(
            [
                [-15, 110, 0],
                [15, 110, 0],
                [15, 80, 0],
                [15, 80, 25],
                [-9, 60, 0],
                [9, 60, 0],
                [9, 20, 0],
                [9, -16, 0],
            ],
            dtype=float,
        )
        expected = np.array([30, 25, 40, 36, 55, 76, 30, 50])
        np.testing.assert_allclose(distances(j), expected)
        np.testing.assert_allclose(distances(np.stack([j, -j + 120])), [expected, expected])
        from gnm_comfi import gnm_lengths
        from gnm_measure import measure

        b = body()
        actual = gnm_lengths(b, b.joints)
        exported, _ = measure(b, b.base, b.joints)
        for key, value in zip(MEASURES, actual, strict=True):
            if key in exported:
                self.assertAlmostEqual(value, 100 * exported[key])

    def test_shoulder_convention_never_changes_other_centres(self):
        m = np.zeros((3, 10, 3))
        m[:, 0, 0] = -20
        m[:, 1, 0] = 20
        m[:, :2, 2] = 30
        m[:, 6:8] = [20, 50, 30]
        m[:, 8:10] = [21, 55, 30]
        j = np.zeros((3, 8, 3))
        j[:, :2] = m[:, :2]
        j[:, 2] = m[:, 6]
        j[:, 3] = m[:, 8]
        alt, gap, control = marker_check(j, m)
        self.assertAlmostEqual(gap, 6.8)
        self.assertEqual(control, 0)
        np.testing.assert_equal(j[:, :2, 2], 30.0)
        np.testing.assert_allclose(alt[:, :2, 2], 23.2)
        np.testing.assert_equal(alt[:, 2:], j[:, 2:])
        with self.assertRaisesRegex(ValueError, "不一致"):
            marker_check(j, m[:1])
        m[:, 6, 1] += 1
        with self.assertRaisesRegex(ValueError, "未對齊"):
            marker_check(j, m)

    def test_people_weighting_and_exclusion_of_double_counted_lengths(self):
        flags = {name: [] for name in MODES[1:]}
        predictions, references = {}, {}
        for tag, num in ((PILOT, 1), ("person", 100)):
            pred = {name: np.array([num, 0, 0, 0, 145, 145, 145, 145]) for name in MODES}
            pred["height_weight"][0] = 0
            predictions[tag] = (pred, flags)
            references[tag] = (np.zeros(8), num, num)
        report = summarize(predictions, references)
        self.assertEqual(report["modes"]["height"]["four_segments_mae_cm"], 101 / 8)
        self.assertEqual(report["modes"]["height"]["excluding_pilot_mae_cm"], 25)
        self.assertEqual(report["paired"]["height_to_height_weight"]["improved_people"], 2)
        with self.assertRaises(ValueError):
            summarize(predictions, {})

    def test_display_images_mask_faces_and_strip_metadata(self):
        source = io.BytesIO()
        exif = Image.Exif()
        exif[315] = "private"
        Image.new("RGB", (1280, 720), "white").save(source, "PNG", exif=exif)
        view = SimpleNamespace(mask=np.zeros((720, 1280), bool))
        images = display_images([source.getvalue()] * 2, [view, view])
        for item, xy in zip(images, [(132, 61), (117, 85)], strict=True):
            image = Image.open(io.BytesIO(base64.b64decode(item["photo"])))
            mask = Image.open(io.BytesIO(base64.b64decode(item["mask"])))
            self.assertEqual(image.size, mask.size)
            self.assertLess(image.width, 275)
            self.assertFalse(image.getexif())
            np.testing.assert_allclose(image.getpixel(xy), (36, 58, 67), atol=5)
