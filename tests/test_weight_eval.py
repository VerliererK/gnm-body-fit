"""體重誤填實驗。分清楚輸出變動與對照掃描的實際誤差。"""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from gnm_datasets import CIRC, Sample
from gnm_weight_eval import MAGNITUDES, OFFSETS, _infer, summarize


class WeightOffsetsTest(unittest.TestCase):
    def test_grid_is_symmetric_and_uses_only_the_resulting_mesh(self):
        settings = []

        def infer(front, side, height, weight):
            self.assertEqual((front, side, height), ("a", "b", 160))
            settings.append(weight)
            return SimpleNamespace(
                constraints=dict.fromkeys(CIRC, 50),
                fit=SimpleNamespace(measurements=dict.fromkeys(CIRC, 0.71)),
            )

        with (
            patch("gnm_weight_eval.read_view", side_effect=["a", "b"]),
            patch("gnm_weight_eval.reconstruct", infer),
        ):
            actual = _infer(("front", "side", 160, 70))
        self.assertEqual(settings, [None, 70, *(70 + s * m for m in MAGNITUDES for s in (-1, 1))])
        self.assertEqual(len(settings), len(set(settings)))
        np.testing.assert_allclose(actual, np.full((len(OFFSETS), 3), 71.0))

    def test_same_people_and_signs_never_cancel_before_absolute_error(self):
        subjects = [
            Sample(k, Path("a"), Path("b"), 160, 70, dict.fromkeys(CIRC, 90.0))
            for k in ("a", "a", "b", "c")
        ]
        a = np.full((len(OFFSETS), 3), 90.0)
        a[0] += 8
        a[2] -= 6
        a[3] += 4
        b = np.full_like(a, 90.0)
        b[0] -= 2
        b[1] += 3
        b[2] += 2
        b[3] -= 2
        data = summarize(subjects, [a, a, b, "失敗"])
        self.assertEqual(data["failures"], {"失敗": 1})
        self.assertEqual(data["complete_people"], 2)
        self.assertEqual(data["complete_pairs"], 3)
        self.assertEqual(data["blank"]["macro_mae_cm"], 5)
        self.assertEqual(data["recorded"]["reduction_vs_blank_cm"], 3.5)
        self.assertEqual(data["recorded"]["people_improved_pct"], 50)
        trial = data["offsets"][0]
        self.assertEqual(trial["absolute_kg"], 1)
        self.assertEqual(trial["under"]["macro_mae_cm"], 4)
        self.assertEqual(trial["over"]["macro_mae_cm"], 3)
        self.assertEqual(trial["both_signs"]["macro_mae_cm"], 3.5)
        self.assertEqual(trial["both_signs"]["mae_cm"], dict.fromkeys(CIRC, 3.5))
        self.assertEqual(trial["both_signs"]["reduction_vs_blank_cm"], 1.5)
        self.assertEqual(summarize(subjects, ["失敗"] * 4)["complete_people"], 0)
        with self.assertRaisesRegex(ValueError, "重建數"):
            summarize(subjects[:1], [a[:3]])
        a[2, 0] = np.nan
        with self.assertRaisesRegex(ValueError, "完整"):
            summarize(subjects[:1], [a])
