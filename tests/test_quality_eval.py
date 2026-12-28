"""複核提醒不干預網格。重拍的配對、指標、同人等權和失敗案例。"""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from gnm_alignment_eval import ANGLES, summary
from gnm_capture_check import check_alignment, preview_alignment
from gnm_datasets import CIRC, Sample
from gnm_example import SAMPLE
from gnm_photos import read_view
from gnm_predict import comparison_score
from gnm_quality_eval import (
    KG_PER_LB,
    MODES,
    _estimate,
    selection_summary,
    selection_trials,
    summarize,
)
from gnm_weight_check import compare_meshes, weight_check


def sample(person):
    return Sample(person, Path("front.png"), Path("side.png"), 174, 56.7, dict.fromkeys(CIRC, 90))


def predictions(error, score, flag=False):
    result = {
        name: {
            "cm": [90 + error] * 3,
            "pose_or_shape": flag,
            "bmi": False,
            "change": 0.0,
            "review": False,
            "score": score,
        }
        for name in MODES
    }
    result["alignment"] = flag
    return result


class CaptureAdviceTests(unittest.TestCase):
    def test_same_legs_and_staggered_legs(self):
        front = read_view(SAMPLE / "front.png", "mask").profile
        side = read_view(SAMPLE / "side.png", "mask").profile
        self.assertEqual(len(preview_alignment(front)["widths"]), 37)
        # A small local defect should not trigger a reminder spanning the calf and knee.
        side.total[:] = front.total * 0.5
        side.total[34:46] += 0.1
        self.assertFalse(check_alignment(front, side))
        side.total[34:71] += 0.035
        self.assertTrue(check_alignment(front, side))
        front.count[30:68] = 1
        self.assertFalse(check_alignment(front, side))
        self.assertTrue(preview_alignment(front)["overlap"])

    def test_per_body_angle_summary(self):
        x = np.zeros((3, len(ANGLES), 2))
        x[2, 0, 0] = 1
        x[1:, -1, 0] = 0.5
        result = summary(x)
        self.assertEqual(result["angles"]["0"]["pairs"], 3)
        self.assertEqual(result["angles"]["20"]["pairs"], 6)
        self.assertAlmostEqual(result["angles"]["20"]["alert_pct"], 100 / 3)
        x[0, 0, 1] = np.nan
        with self.assertRaises(ValueError):
            summary(x)

    def test_dimensionless_score(self):
        x = np.array([[89.0] * 3, [90.0] * 3, [91.0] * 3])
        self.assertAlmostEqual(comparison_score(x, [0.3, 0.4, 6.0]), np.std(x) / 0.6)
        self.assertAlmostEqual(comparison_score(x, [0.3, 0.4, 6.0], 66), np.std(x) / 0.43)
        self.assertEqual(comparison_score(x, [0.0, 2.5, 2.1]), 2.1)

    def test_weight_directions_and_threshold(self):
        blank = dict.fromkeys(CIRC, 1.0)
        value = dict(zip(CIRC, [1.06, 0.91, 1.0], strict=True))
        report = compare_meshes(value, blank)
        self.assertEqual(report["mean_absolute_change_cm"], 5.0)
        self.assertFalse(report["review"])
        value["hip"] += 0.001
        report = compare_meshes(value, blank)
        self.assertTrue(report["review"])
        self.assertEqual(report["weighted_minus_blank_cm"]["waist"], -9.0)
        value["hip"] = np.nan
        with self.assertRaises(ValueError):
            compare_meshes(value, blank)

    def test_optional_weight_check_isolated(self):
        fit = SimpleNamespace(
            front=object(),
            side=object(),
            height_cm=170,
            calibration_sha256="calibration",
            weight_kg=None,
            constraints={"chest": 0.95},
            fit=SimpleNamespace(measurements=dict.fromkeys(CIRC, 1.02)),
        )
        with patch("gnm_weight_check.reconstruct", side_effect=ValueError("failed")) as solve:
            self.assertIsNone(weight_check(fit))
            solve.assert_not_called()
            fit.weight_kg = 72
            self.assertIsNone(weight_check(fit)["review"])
            solve.assert_called_once_with(fit.front, fit.side, fit.height_cm, geometry_only=False)
        with patch(
            "gnm_weight_check.reconstruct", return_value=SimpleNamespace(calibration_sha256="other")
        ):
            self.assertIsNone(weight_check(fit)["review"])
        self.assertEqual(fit.weight_kg, 72)
        self.assertEqual(fit.fit.measurements["hip"], 1.02)


class QualityStudyTests(unittest.TestCase):
    def test_blind_weight_estimates_and_rejections(self):
        received = []

        def solve(front, side, height, weight):
            received.append((height, weight))
            return SimpleNamespace(
                capture_score=0.2,
                fit=SimpleNamespace(measurements=dict.fromkeys(CIRC, 0.91), flags=[]),
            )

        with patch("gnm_quality_eval.reconstruct", solve):
            args = (SAMPLE / "front.png", SAMPLE / "side.png", 174, 60)
            _, result = _estimate(args)
            self.assertEqual(received, [(174, w) for w in (None, 60, 52, 68, 60 / KG_PER_LB)])
            self.assertEqual(result["height"]["score"], 0.2)
            self.assertEqual(result["recorded"]["change"], 0.0)
            received.clear()
            _, out = _estimate((*args[:3], 160))
            self.assertEqual(out["lb_as_kg"], "out_of_range")
            self.assertEqual(len(received), 4)
            received.clear()
            _estimate(args, crossed=True)
            self.assertEqual(received, [(174, None), (174, 60)])

    def test_nonoverlapping_blocks_and_crossover(self):
        rows = [sample("case") for _ in range(2)]
        v = [predictions(3, 5, True), predictions(1, 2), predictions(4, 1), predictions(2, 4)]
        runs = [((1, 2), v[0]), ((3, 4), v[1])]
        cross = [((3, 2), v[2]), ((1, 4), v[3])]
        stats = summarize("testB", rows, runs, cross, min_people=1)
        self.assertEqual(stats["alignment"]["advised_pairs"], 1)
        group = stats["alignment"]["changes"]
        self.assertEqual(group["front"]["recorded"]["reduction_cm"], -1)
        self.assertEqual(group["side"]["recorded"]["reduction_cm"], 1)
        selected = stats["selection"]
        self.assertEqual(selected["both"]["recorded"]["disagreement"]["mae_cm"], 1)
        self.assertEqual(selected["front"]["height"]["disagreement"]["mae_cm"], 2.5)
        self.assertEqual(selected["side"]["height"]["disagreement"]["mae_cm"], 3)
        self.assertNotIn("case", json.dumps(stats))
        with self.assertRaises(ValueError):
            selection_trials(rows, runs, cross[::-1])
        with self.assertRaises(ValueError):
            selection_trials(rows, runs, cross[:1])

    def test_equal_subject_weight_ties_and_exclusion(self):
        a = sample("a")
        b = sample("b")
        bad = predictions(7, 2)
        bad["height"] = "rejected"
        trials = [
            (a, predictions(1, 0.1), predictions(3, 1.3)),
            (a, predictions(4, 1.0), predictions(6, 1.0)),
            (b, predictions(2, 1.6), predictions(8, 0.3)),
            (b, bad, predictions(2, 0.1)),
        ]
        r = selection_summary(trials, "height")
        self.assertEqual(r["scored"], 3)
        self.assertEqual(r["disagreement"]["decided"], 2)
        self.assertEqual(r["random_mae_cm"], (3.5 + 5) / 2)
        self.assertEqual(r["disagreement"]["mae_cm"], (3 + 8) / 2)
        self.assertEqual(r["disagreement"]["people_better_pct"], 50.0)
        self.assertEqual(r["disagreement"]["people_worse_pct"], 50.0)
