"""統計、訓練和標註處理的回歸測試。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from gnm_benchmark import MEASURES, _cases, stats, summarize
from gnm_datasets import Sample, _id, _number
from gnm_features import TARGETS
from gnm_predict import load_models, regress
from gnm_train import TrainingSet, save_models, train, training_mask


class ValidationTest(unittest.TestCase):
    def test_subject_balance(self):
        result = stats(np.array([1.0, 1.0, -7.0, np.nan]), np.array(["a", "a", "b", "c"]))
        self.assertEqual(result["pairs"], 3)
        self.assertEqual(result["people"], 2)
        self.assertAlmostEqual(result["mae"], 4.0)
        self.assertAlmostEqual(result["bias"], -3.0)
        self.assertEqual(result["p90"], 7.0)
        self.assertAlmostEqual(result["within_2cm_pct"], 50.0)
        self.assertIsNone(stats(np.array([np.nan]), np.array(["a"])))

    def test_missing_and_failure(self):
        def pair(person, waist=77.0):
            return Sample(
                person,
                Path("a"),
                Path("b"),
                170.0,
                64.0,
                {"waist": waist, "chest": 90.0, "hip": 92.0},
            )

        def result(err):
            target = pair("x").target
            return [
                {
                    "cm": [target.get(k, 44.0) + offset for k in MEASURES],
                    "height_error": 0.0,
                    "flags": [],
                    "transfer": None,
                    "source": ["mask", "mask"],
                }
                for offset in (err, err / 2)
            ]

        rows = [pair("a"), pair("a"), pair("b"), pair("c", np.nan), pair("d")]
        d = summarize(rows, [result(2), result(4), result(9), result(1), "bad"])
        self.assertEqual(d["success"], 4)
        self.assertEqual(d["failures"], {"bad": 1})
        self.assertEqual(d["height"]["primary"]["complete_people"], 2)
        self.assertAlmostEqual(d["height"]["primary"]["macro_mae_cm"], 6.0)
        self.assertAlmostEqual(d["height_weight"]["primary"]["macro_mae_cm"], 3.0)
        self.assertAlmostEqual(d["optional_weight"]["reduction_cm"], 3.0)
        # Subject a passes one of two captures, subject b passes none.
        self.assertEqual(d["height"]["primary"]["all_three_within_3cm_pct"], 25.0)
        boundary = result(0)
        boundary[0]["cm"][MEASURES.index("waist")] += 3
        self.assertEqual(
            summarize(rows[:1], [boundary])["height"]["primary"]["all_three_within_3cm_pct"],
            100.0,
        )
        boundary[0]["cm"][MEASURES.index("waist")] += 0.01
        self.assertEqual(
            summarize(rows[:1], [boundary])["height"]["primary"]["all_three_within_3cm_pct"],
            0.0,
        )
        self.assertEqual(d["height"]["measurements"]["chest"]["people"], 3)
        self.assertEqual(d["height"]["mean_within_subject_sd_cm"]["people"], 1)
        self.assertEqual(summarize(rows[:1], ["bad"])["success"], 0)

    def test_subject_overlap_is_not_allowed(self):
        row = Sample("overlap", Path("a"), Path("b"), 170.0, 64.0, {})
        with (
            patch("gnm_benchmark.samples", return_value=[row]),
            self.assertRaisesRegex(ValueError, "相同受試者"),
        ):
            list(_cases("testA", Path("missing")))

    def test_invalid_label_handling(self):
        self.assertTrue(np.isnan(_number("72.4_tbr")))
        self.assertTrue(np.isnan(_number(None)))
        self.assertEqual(_number("73.4"), 73.4)
        with self.assertRaises(ValueError):
            _id("../abc")

    def test_group_holdout(self):
        n = 813
        people = np.r_[np.arange(n), np.arange(n), np.arange(n), n, n + 1]
        source = np.repeat([0, 1, 2], [2 * n, n, 2])
        data = TrainingSet(None, None, people, None, None, None, source)
        keep = training_mask(data, True)
        self.assertFalse(set(people[keep]) & set(people[~keep]))
        self.assertEqual(len(set(people[~keep])), 400)
        self.assertTrue(keep[source == 2].all())
        self.assertTrue(training_mask(data, False).all())

    def test_model_serialization(self):
        rng = np.random.default_rng(21)
        x = rng.normal(size=(60, 12)).astype(np.float32)
        h, w = rng.normal(170.0, 5.0, 60), rng.normal(70.0, 5.0, 60)
        y = rng.normal(80.0, 6.0, (60, len(TARGETS)))
        model = train(x, np.arange(60), h, w, y, np.zeros(60, int), rank=5, penalty=50)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fitted.npz"
            save_models({"hw_full": model}, path)
            copy = load_models(path)["hw_full"]
            self.assertIn("threshold", copy)
            np.testing.assert_allclose(regress(x, h, w, model), regress(x, h, w, copy), atol=2e-5)
            with self.assertRaises(RuntimeError):
                load_models(Path(tmp) / "missing")
