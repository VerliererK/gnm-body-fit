"""真人重拍交叉配對。保留方向、避免相同遮罩重覆評分。"""

import json
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from gnm_datasets import CIRC, Sample
from gnm_retake_eval import infer_trial, mask_key, match, summarize


def sample(person, tag):
    return Sample(
        person,
        Path("private_front_" + str(tag)),
        Path("private_side_" + str(tag)),
        170,
        60,
        dict.fromkeys(CIRC, 90.0),
    )


def trial(value, second, mixed1, mixed2, flags=()):
    values = np.broadcast_to(
        np.array([value, second, mixed1, mixed2], float)[None, :, None], (2, 4, 3)
    ).copy()
    return values, [[set(flags), set(), set(), set()] for _ in range(2)]


class RetakeTests(unittest.TestCase):
    def test_reject_reused_mirrored_or_padded_masks(self):
        mask = np.zeros((12, 7), bool)
        mask[1:10, 2:5] = True
        mask[4, 0] = True
        self.assertEqual(mask_key(mask), mask_key(np.pad(mask[:, ::-1], ((1, 2), (8, 5)))))
        different = mask.copy()
        different[3, 2] = False
        self.assertNotEqual(mask_key(mask), mask_key(different))
        self.assertNotEqual(mask_key(mask), mask_key(mask.T))

    def test_greedy_matching_uses_each_view_at_most_once_per_person(self):
        rows = [sample("A", i) for i in range(6)] + [sample("B", i) for i in range(2)]
        keys = ["ab", "ac", "db", "cd", "ef", "af", "ab", "cd"]
        paired, skipped = match(rows, keys)
        self.assertEqual(paired, [(rows[0], rows[3]), (rows[6], rows[7])])
        self.assertEqual(skipped, {"reused": 3, "unpaired": 1})
        with self.assertRaises(ValueError):
            match([rows[0], replace(rows[3], height=171)], keys[::3][:2])
        with self.assertRaises(ValueError):
            match(rows, keys[:-1])

    def test_four_fits_per_mode_keep_height_constant_without_target_labels(self):
        inputs = []

        def build(front, side, h, w):
            inputs.append((front, side, h, w))
            m = dict.fromkeys(CIRC, len(inputs) / 100)
            return SimpleNamespace(fit=SimpleNamespace(measurements=m, flags=["shape"]))

        with (
            patch("gnm_retake_eval.read_view", side_effect=lambda path, mode: path),
            patch("gnm_retake_eval.reconstruct", side_effect=build),
        ):
            results, flags = infer_trial((("f1", "f2"), ("s1", "s2"), 170, 60))
        self.assertEqual(
            inputs,
            [
                (f, s, 170, mass)
                for mass in (None, 60)
                for f, s in (("f1", "s1"), ("f2", "s2"), ("f2", "s1"), ("f1", "s2"))
            ],
        )
        np.testing.assert_allclose(results[:, :, 0], np.arange(1, 9).reshape(2, 4))
        self.assertEqual(flags, [[{"shape"}] * 4] * 2)

    def test_crossover_has_symmetric_sources_not_symmetric_labels(self):
        rows = [(sample("anon", "a"), sample("anon", "b"))]
        # A, B, (front B + side A), (front A + side B)
        run = trial(83, 91, 87, 90, flags=("side_gap", "side_cropped"))
        d = summarize(rows, [run], min_people=1)["height"]
        self.assertEqual(d["all"]["baseline_mae_cm"], 4)
        self.assertEqual(d["all"]["both"]["mean_change_cm"], 8)
        self.assertEqual(d["all"]["both"]["reduction_cm"], 0)
        self.assertEqual(d["all"]["front"]["mean_change_cm"], 2.5)
        self.assertEqual(d["all"]["side"]["mean_change_cm"], 5.5)
        self.assertEqual(d["all"]["side_minus_front_change_cm"], 3)
        self.assertNotIn("boundary_only", d)
        self.assertEqual(d["pose"]["front"]["mae_cm"], 3)
        self.assertEqual(d["no_warning"]["front"]["mae_cm"], 0)
        self.assertEqual(d["no_warning"]["side"]["mae_cm"], 3)
        self.assertEqual(d["no_warning"]["both"]["reduction_cm"], -6)
        self.assertEqual(d["pose_or_calibration"]["both"]["reduction_cm"], 6)
        self.assertEqual(d["pose"]["side"]["reduction_cm"], 7)

    def test_failure_discards_whole_block_and_each_person_has_equal_weight(self):
        rows = [(sample(k, i), sample(k, i + 1)) for i, k in enumerate("AABC")]
        x = trial(90, 90, 90, 90, ("side_cropped",))
        y = trial(80, 80, 82, 85, ("shape", "side_cropped"))
        d = summarize(rows, [x, x, y, "重建失敗"], min_people=1)
        self.assertEqual(d["failures"], {"重建失敗": 1})
        self.assertEqual(d["complete_trials"], 3)
        self.assertEqual(d["height"]["all"]["people"], 2)
        self.assertEqual(d["height"]["all"]["starts"], 6)
        self.assertEqual(d["height"]["all"]["baseline_mae_cm"], 5)
        self.assertEqual(d["height"]["all"]["front"]["mae_cm"], 3.25)
        self.assertEqual(d["height"]["all"]["side"]["mae_cm"], 3.25)
        self.assertEqual(d["height"]["boundary_only"]["starts"], 2)
        self.assertEqual(d["height_weight"]["calibration"]["starts"], 1)
        self.assertNotIn("private", json.dumps(d))
        self.assertEqual(summarize(rows, [x, x, y, "失敗"])["height"], {})

    def test_missing_data_or_mismatched_subject_cannot_be_scored(self):
        a = sample("A", "1")
        b = sample("A", "2")
        good = trial(80, 90, 85, 86)
        with self.assertRaises(ValueError):
            summarize([(a, replace(b, subject="B"))], [good])
        with self.assertRaises(ValueError):
            summarize([(a, replace(b, target=dict.fromkeys(CIRC, 91)))], [good])
        with self.assertRaises(ValueError):
            summarize([(a, b)], [(np.ones((3, 3)), good[1])])
        good[0][0, 3, 0] = np.nan
        with self.assertRaises(ValueError):
            summarize([(a, b)], [good])
        self.assertNotIn("height", summarize([(a, b)], ["未建模"]))


if __name__ == "__main__":
    unittest.main()
