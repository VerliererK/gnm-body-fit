"""配對輸入敏感度。更改量不可混入人體標註，也不能當作真值誤差。"""

import unittest
from pathlib import Path

import numpy as np

from gnm_datasets import Sample
from gnm_sensitivity import changes, first_pairs, summarize


class SensitivityTest(unittest.TestCase):
    def test_first_capture_has_no_labels(self):
        rows = [
            Sample(str(i), Path(str(j)), Path("side"), 176.0, 61.0, {"chest": 1.0})
            for j, i in enumerate([1, 1, 2, 1])
        ]
        self.assertEqual(
            list(first_pairs(rows)),
            [(Path("0"), Path("side"), 176.0, 61.0), (Path("2"), Path("side"), 176.0, 61.0)],
        )

    def test_directed_differences_and_partial_failure(self):
        def dummy(h, w):
            return np.array([h + (w or 0), h - (w or 0), -h * 2])

        sample = changes(172.0, 80.0, dummy)
        report = summarize([sample, "失敗", sample])
        self.assertEqual(report["subjects"], 3)
        self.assertEqual(report["complete_people"], 2)
        self.assertEqual(report["failures"], {"失敗": 1})
        self.assertAlmostEqual(report["cases"]["weight_1"]["mean_absolute_change_cm"], 2 / 3)
        for key in ("weight_2", "height_alone", "height_given_weight"):
            self.assertAlmostEqual(report["cases"][key]["mean_absolute_change_cm"], 4 / 3)
        waist = report["cases"]["weight_2"]["measurements"]["waist"]
        self.assertAlmostEqual(waist["mean_absolute_change_cm"], 2.0)
        self.assertAlmostEqual(waist["mean_directed_change_cm"], -2.0)
        self.assertEqual(summarize(["失敗"])["cases"], {})
