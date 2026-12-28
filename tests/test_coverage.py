"""頭腳複核只提出建議。檢查像素不變性、邊界提醒、封裝和研究統計。"""

import base64
import io
import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_coverage import ORDER, coverage_advice, coverage_flags, load_detector
from gnm_coverage_eval import choices, paired_scores, truncated
from gnm_coverage_photos import shift, simulate, stats
from gnm_coverage_train import development_mask, save_weights
from gnm_export import export_files
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_web import create_app

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


class CoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.front, cls.side = [read_view(SAMPLE / name) for name in ("front.png", "side.png")]

    def test_endpoints_without_frame_contact(self):
        self.assertEqual(tuple(load_detector()), ORDER)
        for key in ORDER:
            which, end = key.split("_")
            v = getattr(self, which)
            self.assertFalse(coverage_flags(v, which))
            clipped = truncated(v, end, 8 if end == "head" else 6, "straight")
            before = clipped.mask.copy()
            self.assertNotIn("cropped", clipped.profile.flags)
            self.assertEqual(coverage_flags(clipped, which), [key])
            self.assertEqual(coverage_flags(from_mask(clipped.mask[:, ::-1]), which), [key])
            self.assertIn("頭頂" if end == "head" else "腳底", coverage_advice(clipped, which)[0])
            np.testing.assert_array_equal(clipped.mask, before)
            self.assertGreater(shift(v.profile, clipped.profile, end), 0.05)

    def test_review_is_optional(self):
        view = truncated(self.front, "head", 8, "straight")
        for p in (replace(view.profile, flags=("cropped",)), replace(view.profile, height_px=195)):
            self.assertFalse(coverage_flags(replace(view, profile=p), "front"))
        self.assertRaises(ValueError, coverage_flags, view, "back")
        with TemporaryDirectory() as tmp, patch("gnm_coverage.WEIGHTS", Path(tmp) / "optional.npz"):
            load_detector.cache_clear()
            self.addCleanup(load_detector.cache_clear)
            self.assertFalse(coverage_flags(view, "front"))
            load_detector.cache_clear()
            (Path(tmp) / "optional.npz").write_bytes(b"unexpected bytes")
            with patch("gnm_coverage.np.load") as deserialize:
                self.assertIsNone(load_detector())
                deserialize.assert_not_called()

    def test_preview_and_export_leave_geometry_alone(self):
        view = truncated(self.front, "head", 8, "straight")
        raw = io.BytesIO()
        Image.fromarray(view.mask).save(raw, "PNG")
        raw.seek(0)
        client = create_app().test_client()
        response = client.post(
            "/api/segment",
            headers={"X-GNM-Client": "1"},
            data={"image": (raw, "view.png"), "view": "front"},
        )
        self.assertEqual(response.status_code, 200)
        message = coverage_advice(view, "front")[0]
        self.assertIn(message, response.json["view_warnings"]["front"])
        with Image.open(io.BytesIO(base64.b64decode(response.json["mask"]))) as image:
            np.testing.assert_array_equal(np.asarray(image), view.mask)
        result = reconstruct(view, self.side, 174.0)
        saved = export_files(result)
        with patch("gnm_coverage.load_detector", return_value=None):
            plain = export_files(result)
        a, b = (json.loads(r["measurements.json"]) for r in (saved, plain))
        self.assertIn(message, a["diagnostics"].pop("capture_advice"))
        b["diagnostics"].pop("capture_advice", None)
        self.assertEqual(a, b)
        for name in saved.keys() - {"measurements.json", "viewer.html"}:
            self.assertEqual(saved[name], plain[name], name)
        self.assertIn(message.encode(), saved["viewer.html"])

    def test_geometry_only_skips_research_detector(self):
        result = reconstruct(self.front, self.side, 174.0, geometry_only=True)
        with patch("gnm_coverage.load_detector", side_effect=AssertionError) as load:
            self.assertIn("model.glb", export_files(result))
            load.assert_not_called()

    def test_retraining_cannot_clobber_other_files(self):
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            dest = Path(tmp) / "probe.npz"
            data = {"a": np.arange(7)}
            save_weights(data, dest)
            packed = dest.read_bytes()
            save_weights(data, dest)
            with self.assertRaises(ValueError):
                save_weights({"a": np.arange(9)}, dest)
            self.assertEqual(dest.read_bytes(), packed)
            path = dest.with_name("published.npz")
            with patch("gnm_coverage_train.WEIGHTS", path), self.assertRaises(ValueError):
                save_weights(data, path)
            self.assertFalse(path.exists())

    def test_holdout_and_first_pair(self):
        ids = np.repeat(np.arange(420), 2)
        held = development_mask(np.r_[ids, -1, -1])
        self.assertEqual(held.sum(), 800)
        np.testing.assert_array_equal(held[::2], held[1::2])
        self.assertFalse(held[-1])
        rows = [SimpleNamespace(subject=k) for k in "aabb"]
        samples = [
            ([True, False], []),
            ([False, False], ["front_head"]),
            ([False, False], []),
            ([False, False], []),
        ]
        keep = choices(rows, samples)
        self.assertIs(keep[0], rows[1])
        self.assertIs(keep[1], rows[2])
        q = np.ones((2, 3)) * 90
        summary = paired_scores([[q, q + 3, q + 1], [q, q + 1, q]])
        self.assertEqual(summary["matched_people"], 2)
        self.assertEqual(summary["height"]["worse_people"], 2)
        self.assertEqual(summary["height_weight"]["original_mae_cm"], 0.5)
        self.assertEqual(summary["height_weight"]["truncated_mae_cm"], 1.5)
        self.assertEqual(summary["height_weight"]["mean_absolute_change_cm"], 2)

    def test_photo_edits_and_denominators(self):
        orig = Image.fromarray(self.front.mask).convert("RGB")
        edited = simulate(orig, self.front, "head")
        self.assertEqual(orig.size, edited.size)
        self.assertFalse(np.array_equal(np.asarray(orig), np.asarray(edited)))
        np.testing.assert_array_equal(np.asarray(orig)[300:], np.asarray(edited)[300:])
        np.testing.assert_array_equal(np.asarray(orig)[:, :, 0] > 0, self.front.mask)
        rows = [
            {"shift": x, "hit": y, "change": z}
            for x, y, z in (
                (None, False, None),
                (0.039, True, [1.0, 2.0]),
                (0.04, True, None),
                (0.1, False, [3.0, 4.0]),
            )
        ]
        summary = stats(rows)
        self.assertEqual(
            (
                summary["valid_masks"],
                summary["at_least_4pct"],
                summary["detected"],
                summary["total_alerts"],
            ),
            (3, 2, 1, 2),
        )
        self.assertEqual(summary["mean_absolute_change_cm"]["height_weight"], 3.0)
        self.assertIsNone(stats(rows[:1])["mean_end_loss_pct"])
