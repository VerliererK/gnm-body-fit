"""編輯建議只在使用者確認後使用。包含預覽像素及配對統計測試。"""

import base64
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_gap_bodym import infer, summarize
from gnm_gap_eval import matched, paired_scores, stability
from gnm_photos import from_mask, read_view
from gnm_side_gaps import preview_mask, side_gaps
from gnm_web import create_app

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


class SideGapsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.front = read_view(SAMPLE / "front.png")
        cls.side = read_view(SAMPLE / "side.png")

    def damaged(self):
        a = self.side.mask.copy()
        self.assertTrue(a[365:531, 332:337].all())
        a[365:531, 332:337] = False
        return a

    def test_detect_and_preview_are_non_mutating(self):
        a = self.damaged()
        v = from_mask(a)
        self.assertEqual(side_gaps(self.front), [])
        self.assertEqual(side_gaps(self.side), [])
        spans = side_gaps(v)
        self.assertEqual(spans, [[i, 332, 337] for i in range(365, 531)])
        before = v.mask.copy()
        preview = preview_mask(v, spans)
        np.testing.assert_array_equal(v.mask, before)
        np.testing.assert_array_equal(preview, self.side.mask)
        self.assertFalse(np.shares_memory(preview, v.mask))

    def test_untouched_outside_and_large_gaps(self):
        a = self.side.mask.copy()
        a[365:531, 332:348] = False
        a[400:410, 315:317] = False
        a[180:240, 335:339] = False
        self.assertFalse(side_gaps(from_mask(a)))
        b = self.damaged()
        b[365:531, :302] = False
        v = from_mask(b)
        spans = side_gaps(v)
        self.assertTrue(spans)
        corrected = preview_mask(v, spans)
        for previous, current in zip(v.mask, corrected, strict=True):
            if previous.any():
                np.testing.assert_array_equal(
                    np.flatnonzero(previous)[[0, -1]], np.flatnonzero(current)[[0, -1]]
                )
        c = self.front.mask.copy()
        c[350:520, 350:352] = False
        self.assertEqual(side_gaps(from_mask(c)), [])

    def test_server_returns_original_even_when_proposal_is_available(self):
        client = create_app().test_client()
        data = io.BytesIO()
        Image.fromarray(self.damaged()).save(data, "PNG")
        headers = {"Origin": "http://localhost", "X-GNM-Client": "1"}
        for mode in ("auto", "mask"):
            r = client.post(
                "/api/segment",
                headers=headers,
                data={
                    "image": (io.BytesIO(data.getvalue()), "side.png"),
                    "view": "side",
                    "mode": mode,
                },
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(len(r.json["side_gaps"]), 166 if mode == "auto" else 0)
            with Image.open(io.BytesIO(base64.b64decode(r.json["mask"]))) as im:
                np.testing.assert_array_equal(np.asarray(im), self.damaged())

    def test_person_weighted_and_matched_successes(self):
        def case(x, y):
            def dims(v):
                return None if v is None else [v] * 3

            return {"original": dims(x), "edited": dims(y), "proposed": True}

        rows = {
            "p": [case(100, 100), case(101, 103), case(None, 90)],
            "q": [case(101, 101), case(103, 101), case(105, 101), case(100, None)],
        }
        summary = stability(rows)
        self.assertEqual(summary["matched_pairs"], 5)
        self.assertEqual(summary["success"], {"original": 6, "edited": 6})
        self.assertEqual(summary["comparisons"], 4)
        rate = summary["repeat_change"]
        self.assertEqual(rate["smaller"], 1)
        self.assertEqual(rate["larger"], 1)
        self.assertAlmostEqual(rate["original"]["mean_cm"], 0.5 * (1 + 8 / 3))
        self.assertAlmostEqual(rate["edited"]["mean_cm"], 1.5)
        self.assertAlmostEqual(rate["mean_reduction_cm"], 1 / 3)
        with self.assertRaises(ValueError):
            matched({"a": [case(None, 120)]})
        with self.assertRaises(ValueError):
            paired_scores([[[1, 2, 3], [1, 2, np.nan]]])

    def test_no_extra_model_unless_proposed(self):
        with patch("gnm_gap_bodym.reconstruct") as model:
            self.assertIsNone(infer((None, SAMPLE / "side.png", 174, 56.7)))
            model.assert_not_called()
        out = summarize([SimpleNamespace(subject="a")], [None])
        self.assertEqual(out["affected_people"], 0)
        self.assertNotIn("height", out)

    def test_study_both_weight_inputs_must_match(self):
        def target(name):
            return SimpleNamespace(subject=name, target={"chest": 90, "waist": 90, "hip": 90})

        def trial(x, y):
            return {
                key: {"proposed": True, "original": [90 + x] * 3, "edited": [90 + y] * 3}
                for key in ("height", "height_weight")
            }

        bad = trial(40, 50)
        bad["height_weight"]["edited"] = None
        out = summarize(
            list(map(target, "abbbcd")),
            [trial(-5, -3), trial(1, 1), trial(2, 2), trial(3, 3), bad, None],
        )
        self.assertEqual(out["pairs"], 6)
        self.assertEqual(out["proposals"], 5)
        self.assertEqual(out["affected_people"], 3)
        self.assertEqual(out["matched_people"], 2)
        self.assertEqual(out["matched_pairs"], 4)
        self.assertEqual(out["height"]["mae"]["original"]["mean_cm"], 3.5)
        self.assertEqual(out["height_weight"]["mae"]["mean_reduction_cm"], 1.0)
        self.assertAlmostEqual(out["height"]["absolute_change_cm"]["mae"], 1.0)
        self.assertEqual(out["success"]["height"]["edited"], 5)
        self.assertEqual(out["success"]["height_weight"]["edited"], 4)
        with self.assertRaises(ValueError):
            summarize([target("a")], [None, None])
