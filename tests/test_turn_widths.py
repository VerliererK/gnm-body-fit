"""深度僅供交叉檢查，測試取樣比例、遮蔽、同人分組與資料隔離。"""

import io
import unittest

import numpy as np
from PIL import Image

from gnm_turn_widths import (
    MODES,
    RATIOS,
    SCALE,
    frame_spans,
    held_out,
    median_observations,
    paired_scores,
    paired_spans,
    scores,
    separated_summary,
    summarize,
    width_at,
    xyz,
)


def image_bytes(data):
    buf = io.BytesIO()
    Image.fromarray(data).save(buf, "PNG")
    return buf.getvalue()


def band(value):
    return np.full((len(RATIOS), 2), value, dtype=float)


class TurnWidthTest(unittest.TestCase):
    def test_unprojection_and_normalized_units(self):
        # 1 mm/pixel. The visible span covers 280 columns in a 1700 mm frame.
        z = np.zeros((1730, 340), np.uint16)
        z[10:1710, 30:310] = 1500
        z[1:4, 11:15] = 2000
        blob = image_bytes(z)
        lens = {"fx": 1500, "fy": 1500, "cx": 170, "cy": 860}
        u, x, y, d = xyz(blob, lens)
        self.assertEqual(len(x), 280 * 1700)
        np.testing.assert_allclose(x, u - 170)
        self.assertEqual(np.ptp(y), 1699.0)
        self.assertTrue(np.all(d == 1500))
        self.assertAlmostEqual(SCALE, 1700.0)
        np.testing.assert_allclose(frame_spans(blob, lens, False), 280 * 1700 / 1699)
        np.testing.assert_allclose(frame_spans(blob, lens, True), 280 * 1700 / 1699)
        with self.assertRaises(ValueError):
            xyz(image_bytes(z.astype("B")), lens)
        with self.assertRaises(ValueError):
            xyz(image_bytes(np.zeros_like(z)), lens)
        with self.assertRaises(ValueError):
            xyz(blob, lens | {"fx": 0.0})

    def test_front_excludes_disconnected_arm_and_side_uses_extent(self):
        cols = np.r_[np.arange(5, 24), np.arange(40, 160)]
        z = np.full(len(cols), 1800.0)
        self.assertAlmostEqual(width_at(cols, z, 900.0, False), 240.0)
        self.assertAlmostEqual(width_at(cols, z, 900.0, True), 310.0)
        self.assertTrue(np.isnan(width_at(cols[:7], z[:7], 900.0, True)))

    def test_do_not_score_against_same_turn_or_fill_missing_points(self):
        values = [band(x) for x in (1000.0, 1.0, 2.0, 3.0, 4.0)]
        np.testing.assert_allclose(held_out(values, 0), 2.5)
        values[0] *= 400
        np.testing.assert_allclose(held_out(values, 0), 2.5)
        for v in values[1:]:
            v[0, 0] = np.nan
        self.assertTrue(np.isnan(held_out(values, 0)[0, 0]))
        with self.assertRaises(ValueError):
            held_out(values[1:], 0)
        with self.assertRaises(ValueError):
            held_out(values, 5)
        with self.assertRaises(ValueError):
            median_observations([])

    def test_two_visible_arms_and_widest_middle_required(self):
        def span(*runs):
            cols = np.concatenate([np.arange(*r) for r in runs])[::-1]
            return width_at(cols, np.ones(len(cols)), 1.0, False, separate=True)

        a, b, c = (0, 20), (29, 180), (196, 218)
        self.assertEqual(span(a, b, c), 151)
        for runs in [(a, b), (a, (21, 180), c), (b,), (a, b, c, (225, 255)), (a, (26, 39), c)]:
            self.assertTrue(np.isnan(span(*runs)))

    def test_two_clear_frames_then_two_other_turns(self):
        front = np.full((6, len(RATIOS)), 350.0)
        side = np.full((10, len(RATIOS)), 200.0)
        side[:, 2] = np.nan
        strict = np.full_like(front, np.nan)
        strict[:2] = 320.0
        strict[1, 1] = np.nan
        raw, clean = paired_spans([front, side], strict)
        self.assertEqual(raw[1, 0], 350.0)
        self.assertEqual(clean[0, 0], 320.0)
        self.assertTrue(np.isnan(clean[1:3]).all())
        values = [band(42), clean, clean, band(np.nan), band(np.nan)]
        self.assertEqual(held_out(values, 0, separate=True)[0, 0], 320.0)
        values[2] = clean.copy()
        values[2][0, 1] = np.nan
        self.assertTrue(np.isnan(held_out(values, 0, separate=True)[0]).all())
        self.assertEqual(clean[0, 0], 320.0)

    def test_partial_observations_match_methods_and_weight_people(self):
        def trials(error):
            return {i: ({k: band(200 + error) for k in MODES}, band(200)) for i in range(5)}

        x, y = trials(10), trials(-30)
        for i in range(5):
            y[i][1][1:] = np.nan
            x[i][1][-1] = np.nan
            x[i][0]["template"][1:] += 20
            if i != 0:
                y[i][0]["edits"] = None
        report = separated_summary([x, y])
        levels = report["by_height"]
        self.assertEqual(levels[str(RATIOS[-1])], {"people": 0, "turns": 0})
        self.assertEqual(levels[str(RATIOS[0])]["people"], 2)
        self.assertEqual(levels[str(RATIOS[0])]["turns"], 6)
        total = report["all"]
        self.assertEqual(total["sections"], 21)
        self.assertEqual(total["turns"], 6)
        self.assertEqual(total["calibrated"]["mean_mae_mm"], 20)
        self.assertEqual(total["template"]["mean_mae_mm"], 27.5)
        self.assertEqual(total["edits"]["front_width"]["bias_mm"], -10)
        self.assertEqual(total["template_minus_calibrated"]["mae_reduction_mm"], 7.5)
        self.assertEqual(separated_summary([])["all"], {"people": 0, "turns": 0, "sections": 0})
        with self.assertRaises(ValueError):
            paired_scores({"sensor": band(42)})

    def test_same_turns_for_all_methods_person_weighted(self):
        def cases(offset):
            def pair():
                spans = {k: band(200 + offset) for k in MODES}
                spans["calibrated"] = band(200 + offset / 2)
                return spans, band(200)

            return {i: pair() for i in range(5)}

        a, b = cases(20.0), cases(-10.0)
        a[1][0]["edits"] = None
        a[2][0]["geometry"] = None
        stats = summarize([a, b])
        self.assertEqual(stats["people"], 2)
        self.assertEqual(stats["matched_turns"], 8)
        self.assertEqual(stats["failures"]["edits"], 1)
        self.assertEqual(stats["failures"]["geometry"], 1)
        self.assertAlmostEqual(stats["geometry"]["mean_mae_mm"], 15.0)
        self.assertAlmostEqual(stats["calibrated"]["front_width"]["mae_mm"], 7.5)
        self.assertAlmostEqual(stats["calibrated"]["side_depth"]["bias_mm"], 2.5)
        self.assertAlmostEqual(stats["geometry_minus_calibrated"]["mae_reduction_mm"], 7.5)
        self.assertEqual(stats["calibrated_minus_edits"]["larger"], 2)
        self.assertEqual(stats["template_minus_calibrated"]["smaller"], 2)
        a.pop(0)
        with self.assertRaises(ValueError):
            summarize([a, b])
        with self.assertRaises(ValueError):
            scores(band(3))
