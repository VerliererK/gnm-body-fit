"""橫拍僅重新定位模型的去背輸入，不縮放或重畫個人輪廓。"""

import base64
import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

import gnm_mads as mads
import gnm_photo_fit as cli
import gnm_real_example as real
from gnm_example import SAMPLE, SCAN
from gnm_landscape import SOURCE, Alternative, columns, comparable, reframe
from gnm_landscape_eval import (
    BACKGROUNDS,
    CIRC,
    METHODS,
    MODES,
    PARTS,
    SITES,
    VARIANTS,
    comparison,
    matte_score,
    summarize_comfi,
    summarize_nomo,
    widen,
)
from gnm_photos import from_mask
from gnm_web import create_app


def foreground():
    canvas = np.zeros((384, 640), bool)
    canvas[29:84, 378:418] = True
    canvas[76:217, 362:434] = True
    canvas[79:104, 336:460] = True
    canvas[90:194, 336:353] = True
    canvas[90:194, 443:460] = True
    canvas[210:356, 363:390] = True
    canvas[210:356, 406:433] = True
    return canvas


class LandscapeTest(unittest.TestCase):
    def setUp(self):
        self.mask = foreground()
        self.original = from_mask(self.mask, "ppmattingv2")
        y, x = np.indices(self.mask.shape)
        self.photo = Image.fromarray(np.dstack((x, y, x + y)).astype("uint8"))
        self.left, self.right = columns(self.original)

    def test_exact_local_pixels_and_repositioned_review_box(self):
        self.assertEqual((self.left, self.right), (270, 526))
        alternative = self.mask.copy()
        alternative[111:125, 434:436] = True
        detail = from_mask(alternative[:, self.left : self.right], "ppmattingv2")
        detail.boundary_box = (90, 155, 76, 33)
        before = self.original.mask.copy()
        with patch("gnm_landscape.view_from_image", return_value=detail) as segment:
            item = reframe(self.photo, self.original, review=True)
        segment.assert_called_once()
        self.assertEqual(segment.call_args.kwargs, {"mode": "photo", "review": True})
        np.testing.assert_array_equal(segment.call_args.args[0], np.asarray(self.photo)[:, 270:526])
        self.assertEqual(item.reason, "available")
        self.assertEqual(item.view.source, SOURCE)
        self.assertEqual(item.view.boundary_box, (360, 155, 76, 33))
        np.testing.assert_array_equal(item.view.mask, alternative)
        np.testing.assert_array_equal(self.original.mask, before)
        self.assertEqual((item.view.profile.height_px, item.view.profile.top), (327, 29))
        self.assertIsNone(columns(item.view))

    def test_honour_original_eligibility_without_extra_segmentation(self):
        for source in ("alpha", "mask", "edited", SOURCE):
            with self.subTest(source=source), patch("gnm_landscape.view_from_image") as run:
                self.assertIsNone(reframe(self.photo, from_mask(self.mask, source)).view)
                run.assert_not_called()
        for flag in ("edges", "cropped", "multiple"):
            self.original.profile.flags = (flag,)
            with patch("gnm_landscape.view_from_image") as run:
                self.assertEqual(reframe(self.photo, self.original).reason, "ineligible")
                run.assert_not_called()
        self.assertIsNone(columns(from_mask(self.mask[:, 280:520], "ppmattingv2")))
        self.assertIsNone(columns(from_mask(self.mask[:, 180:620], "ppmattingv2")))
        with self.assertRaises(ValueError):
            reframe(self.photo.transpose(Image.Transpose.ROTATE_90), self.original)

    def test_preserve_margin_or_decline_overwide(self):
        for dx in (-325, 145):
            moved = from_mask(np.roll(self.mask, dx, axis=1), "ppmattingv2")
            left, right = columns(moved)
            self.assertFalse(moved.mask[:, :left].any())
            self.assertFalse(moved.mask[:, right:].any())
            self.assertEqual((left == 0) or (right == 640), True)
            self.assertEqual(right - left, 256)
        self.mask[80:85, 20:620] = True
        self.assertIsNone(columns(from_mask(self.mask, "ppmattingv2")))

    def test_same_silhouette_shifted_subject_and_cropped_candidate(self):
        def run(mask):
            view = from_mask(mask[:, self.left : self.right])
            with patch("gnm_landscape.view_from_image", return_value=view):
                result = reframe(self.photo, self.original)
            self.assertIsNone(result.view)
            return result.reason

        self.assertEqual(run(self.mask), "identical")
        self.assertEqual(run(np.roll(self.mask, 48, axis=1)), "mismatch")
        self.assertEqual(run(np.roll(self.mask, 25, axis=0)), "mismatch")
        cut = self.mask.copy()
        cut[81, 270:343] = True
        self.assertEqual(run(cut), "edge_or_multiple")
        with patch("gnm_landscape.view_from_image", side_effect=ValueError("無法辨識")):
            self.assertEqual(reframe(self.photo, self.original).reason, "rejected")
        self.assertTrue(comparable(self.original, self.original))

    def test_background_extension_only(self):
        rgb = self.photo.crop((290, 0, 490, 384))
        rng = np.random.default_rng(74)
        extended, offset = widen(rgb, rng)
        a = np.asarray(extended)
        np.testing.assert_array_equal(a[:, offset : offset + 200], rgb)
        np.testing.assert_array_equal(a[:, 0], np.asarray(rgb)[:, 0])
        np.testing.assert_array_equal(a[:, -1], np.asarray(rgb)[:, -1])
        self.assertEqual(a.shape, (384, 683, 3))
        target = from_mask(self.mask[:, 290:490])
        result = np.zeros(a.shape[:2], bool)
        result[:, offset : offset + 200] = target.mask
        self.assertEqual(matte_score((from_mask(result), None), target, offset), [100, 0])
        with self.assertRaises(ValueError):
            widen(Image.new("RGB", (701, 384)), rng)


class LandscapeIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def post(self, route, **fields):
        data = {
            k: (io.BytesIO(v), "personal.png") if isinstance(v, bytes) else v
            for k, v in fields.items()
        }
        response = self.client.post(
            "/api/" + route, data=data, headers={"X-GNM-Client": "1", "Origin": "http://localhost"}
        )
        self.addCleanup(response.request.input_stream.close)
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        return response.json

    def run_cli(self, folder, ext, *, reframe=True, weight=None, height=177):
        args = [
            "gnm_photo_fit.py",
            "--front",
            str(folder / ("front." + ext)),
            "--side",
            str(folder / ("side." + ext)),
            "--height-cm",
            str(height),
            "--name",
            "paired",
        ]
        if reframe:
            args.append("--reframe")
        if weight is not None:
            args.extend(["--weight-kg", str(weight)])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(sys, "argv", args),
            patch.object(cli, "output_dir", return_value=Path(tmp)) as out,
            redirect_stdout(io.StringIO()) as stream,
        ):
            cli.main()
            out.assert_called_once_with("fit")
            artifacts = {p.name: p.read_bytes() for p in (Path(tmp) / "paired").iterdir()}
            if reframe:
                inputs = json.loads(artifacts["measurements.json"])["inputs"]
                for v in ("front", "side"):
                    self.assertIn(inputs[v], stream.getvalue())
            return artifacts

    def test_unavailable_and_initial_upload_does_not_run_detail_pass(self):
        photo = io.BytesIO()
        Image.new("RGB", (640, 384), "#336699").save(photo, "PNG")
        initial = from_mask(foreground(), "ppmattingv2")
        with (
            patch("gnm_web.view_from_image", return_value=initial),
            patch("gnm_web.reframe", return_value=Alternative(None, "mismatch")) as retry,
        ):
            preview = self.post("segment", image=photo.getvalue(), view="front")
            self.assertTrue(preview["can_reframe"])
            self.assertEqual(preview["source"], "ppmattingv2")
            retry.assert_not_called()
            result = self.post("segment", image=photo.getvalue(), view="front", mode="reframe")
            self.assertEqual(result, {"reframe_status": "mismatch"})
            retry.assert_called_once()
        result = self.post("segment", image=(SAMPLE / "front.png").read_bytes(), mode="reframe")
        self.assertEqual(result, {"reframe_status": "ineligible"})

    def test_same_ten_exports_through_cli_and_web_with_oriented_source(self):
        confirmed = {}
        for v in ("front", "side"):
            raw = real.public_bytes(real.DIRECTORY, v + ".png")
            exif = Image.Exif()
            exif[274] = 6
            exif[315] = "personal author"
            tagged = io.BytesIO()
            with Image.open(io.BytesIO(raw)) as im:
                im.transpose(Image.Transpose.ROTATE_90).save(tagged, "PNG", exif=exif)
            item = self.post("segment", image=tagged.getvalue(), view=v, mode="reframe")
            self.assertEqual(item["source"], SOURCE)
            self.assertFalse(item["can_reframe"])
            self.assertIsNone(item["preview_jpeg"])
            self.assertIsNone(item["preview_png"])
            self.assertTrue(item["boundary_box"])
            confirmed[v + "_source"] = item["source"]
            confirmed[v] = base64.b64decode(item["mask"])
            with Image.open(io.BytesIO(confirmed[v])) as mask:
                self.assertEqual(mask.size, (1280, 720))
                self.assertFalse(mask.getexif())
        with patch.object(real, "public_bytes", side_effect=AssertionError("no labels")):
            response = self.post("fit", height="177", weight="62", **confirmed)
            expected = self.run_cli(real.DIRECTORY, "png", weight=62)
        self.assertEqual(len(expected), 10)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(response["zip"]))) as archive:
            self.assertEqual(set(archive.namelist()), set(expected))
            for name, content in expected.items():
                self.assertNotIn(b"personal author", content)
                self.assertTrue(archive.read(name) == content, name)

    def test_cli_portraits_and_masks_unchanged(self):
        for folder, ext in ((SAMPLE, "png"), (SCAN, "jpg")):
            with (
                self.subTest(folder=folder),
                patch("gnm_landscape.columns", wraps=columns) as locate,
            ):
                baseline = self.run_cli(folder, ext, reframe=False, height=174)
                locate.assert_not_called()
                other = self.run_cli(folder, ext, height=174)
                self.assertEqual(locate.call_count, 2)
                self.assertEqual(set(baseline), set(other))
                for name, content in baseline.items():
                    self.assertTrue(other[name] == content, name)


class EvaluationTest(unittest.TestCase):
    def test_reduction_by_person(self):
        row = comparison([[[0, 1, 2], [1, 2, 3]], [[5, 7, 6], [3, 3, 3]]], CIRC)
        self.assertEqual((row["smaller"], row["larger"], row["tied"]), (1, 1, 0))
        self.assertEqual(row["reduction_cm"], 1)
        self.assertEqual(row["per_site_cm"]["original"]["chest"], 2.5)
        for bad in ([], [[[0], [2]]], [[[1, 2, 3], [np.nan, 0, 0]]]):
            with self.assertRaises(ValueError):
                comparison(bad, CIRC)

    def test_scan_keys_paired_failures_and_missing_labels(self):
        def sample():
            row = {"mask": dict.fromkeys(SITES, 86)}
            for key in BACKGROUNDS:
                row[key] = {"iou": [[10, 20], [30, 40]], "status": ["available", "ineligible"]}
                for j, m in enumerate(METHODS):
                    row[key][m] = {
                        task: {**dict.fromkeys(SITES, 90 + j), "natural_waist": 75 + j}
                        for task in ("normalized", "recorded")
                    }
            return row

        ref = {**dict.fromkeys(SITES, 88), "natural_waist": 82}
        rows = [sample() for _ in range(4)]
        labels = [("female", ref), ("male", ref), ("female", {**ref, "hip": np.nan}), ("male", ref)]
        rows[3][BACKGROUNDS[0]]["original"]["recorded"] = None
        score = summarize_nomo(rows, labels)
        self.assertEqual(score["common"], 3)
        self.assertEqual(score["combined"]["people"], 3)
        self.assertEqual(score["combined"]["mean_cm"], dict(zip(METHODS, [4, 5], strict=True)))
        for key in BACKGROUNDS:
            data = score[key]
            self.assertEqual(data["status"], {"available": 4, "ineligible": 4})
            self.assertEqual(data["iou_pct"], {"original": 20, "reframed": 30})
            self.assertEqual(data["scan"]["female"]["people"], 1)
            waist = data["scan"]["female"]["per_site_cm"]["original"]
            self.assertEqual(waist["natural_waist"], 7)
            self.assertNotIn("waist", waist)
            self.assertEqual(data["scan"]["male"]["per_site_cm"]["original"]["waist"], 2)

    def test_compare_repeatability_to_each_methods_own_baseline(self):
        def sample():
            row = {}
            for v in VARIANTS:
                record = row[v] = {"status": ["available", "ineligible"]}
                for i, m in enumerate(METHODS):
                    record[m] = {
                        mode: {
                            **dict.fromkeys(SITES, 70 + 10 * i + (v != "original") * (3 - i)),
                            **dict.fromkeys(PARTS, 28 + i),
                        }
                        for mode in MODES
                    }
            return row

        rows = [sample(), sample()]
        rows[0]["jpeg640"]["reframed"]["height"] = None
        d = summarize_comfi(rows, [dict.fromkeys(PARTS, 27)] * 2)
        self.assertEqual(d["common"], 1)
        self.assertEqual(
            d["differences"]["mirror"]["height"]["mean_cm"], {"original": 3.0, "reframed": 2.0}
        )
        self.assertEqual(
            d["segments"]["height_weight"]["mean_cm"], {"original": 1.0, "reframed": 2.0}
        )


class MadsTest(unittest.TestCase):
    def test_compare_manual_rows_and_do_not_drop_empty_results(self):
        fg = np.array([[0, 0, 0], [1, 1, 0], [0, 1, 0]], bool)
        estimate = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 1]], bool)
        self.assertEqual(mads.metrics(fg, fg), (100, 100, 100, 0))
        self.assertEqual(mads.metrics(estimate, fg), (50, 200 / 3, 200 / 3, 1))
        self.assertEqual(mads.metrics(np.zeros_like(fg), fg), (0, 0, 0, 1.5))
        with self.assertRaises(ValueError):
            mads.metrics(estimate, np.zeros_like(fg))

    def test_failed_photos_and_alpha_in_the_reference(self):
        rgb = io.BytesIO()
        Image.new("RGB", (512, 384), "#124963").save(rgb, "PNG")
        target = io.BytesIO()
        im = Image.new("RGBA", (512, 384), "black")
        im.paste((255, 255, 255, 255), (161, 48, 218, 351))
        im.save(target, "PNG")
        job = ("sequence", rgb.getvalue(), target.getvalue())
        with patch("gnm_mads.view_from_image", side_effect=ValueError):
            _, status, score = mads.score(job)
        self.assertEqual(status, "no_view")
        np.testing.assert_array_equal(score, np.array([[0, 0, 0, 57]] * 2))
        with patch("gnm_mads.view_from_image", return_value=SimpleNamespace(source="alpha")):
            self.assertRaises(ValueError, mads.score, job)

    def test_separate_equal_frame_and_sequence_weighting(self):
        high = np.array([[90.0, 90, 90, 1], [100, 100, 100, 0]])
        low = np.array([[10.0, 10, 10, 9], [10, 10, 10, 9]])
        vals = [("A", "available", high), ("A", "available", high), ("B", "ineligible", low)]
        d = mads.describe(vals)
        self.assertEqual(d["frames"], 3)
        self.assertEqual(d["sequences"], 2)
        self.assertEqual(d["per_sequence"]["original"]["iou_pct"], 50)
        self.assertAlmostEqual(d["per_frame"]["original"]["iou_pct"], 190 / 3)
        self.assertEqual((d["iou_higher"], d["iou_lower"], d["iou_equal"]), (2, 0, 1))

    def test_unknown_cache_and_ambiguous_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                mads.archive(directory)
            path = directory / mads.ARCHIVE
            with zipfile.ZipFile(path, "w") as z:
                for member in ("images/one.png", "masks/one.png", "nested/images/one.png"):
                    z.writestr(member, b"no")
            with self.assertRaises(ValueError):
                mads.archive(directory, True)
            with self.assertRaises(ValueError):
                list(mads.frames(path))
