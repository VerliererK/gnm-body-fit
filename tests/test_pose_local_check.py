"""獨立 CSV 配對評分中的重拍、失敗分母與可選量測高度。"""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import pose_local_check as local
from gnm_datasets import Sample


def row(person, weight=None, waist=80.0, **levels):
    truth = dict(chest=92.0, natural_waist=waist, hip=97.0, **levels)
    return Sample(person, Path("private-front.png"), Path("private-side.png"), 170, weight, truth)


def fit(waist=80):
    return local.Outcome({"chest": 92, "natural_waist": waist, "waist": 99, "hip": 97})


class LocalPoseTest(unittest.TestCase):
    def test_mixed_weights_and_repeated_tapes_use_correct_denominators(self):
        rows = [row("private1", 67), row("private1", 67, waist=82), row("private2")]
        runs = [
            {"keys": (1, 2), "height": [fit(), fit(84)], "height_weight": [fit(), fit()]},
            {"keys": (3, 4), "height": [fit(), fit(81)], "height_weight": [fit(), fit(88)]},
            {"keys": (5, 6), "height": [fit(), fit()]},
        ]
        report = local.report(rows, runs, "natural_waist")
        all_h = report["all"]["height"]
        self.assertEqual(all_h["metrics"]["pass_pct"]["candidate"], 75)
        self.assertEqual(report["paired"]["height"]["metrics"]["pass_pct"]["candidate"], 50)
        hw = report["paired"]["height_weight"]
        self.assertEqual(hw["paired"], {"people": 1, "pairs": 2})
        self.assertEqual(hw["retakes"]["mean_abs_change_cm"]["candidate"], 8 / 3)
        self.assertNotIn("errors", hw["retakes"])
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_failures_do_not_reassign_retakes_and_mirrored_masks_are_not_reused(self):
        rows = [row("p")] * 4
        runs = [
            {"keys": (1, 2), "height": [fit(), fit()]},
            {"keys": (2, 3), "height": [fit(), fit()]},
            {"keys": (4, 5), "height": [fit(), local.Outcome({}, failure="fit")]},
            {"keys": (6, 7), "height": [fit(), fit()]},
        ]
        stats = local.report(rows, runs, "natural_waist")["all"]["height"]
        self.assertEqual(stats["unmatched"], {"reused": 1, "unpaired": 1})
        self.assertEqual(stats["retakes"]["attempted"], 1)
        self.assertEqual(stats["retakes"]["paired_trials"], 0)
        self.assertEqual(stats["failure_as_miss_pct"]["candidate"], 75)
        self.assertEqual(stats["candidate_notes"]["failures"], {"fit": 1})

    def test_height_comparison_uses_only_common_sections_after_fitting(self):
        rows = [row("p", waist_height_cm=103)] * 3
        runs = [
            {"keys": (1, 2), "height": [fit(), fit(86)]},
            {"keys": (3, 4), "height": [fit(), fit()]},
            {"keys": (5, 6), "height": [fit(), local.Outcome({}, failure="fit")]},
        ]
        with patch.object(
            local, "matched_tapes", side_effect=[[np.nan, w, np.nan] for w in (84, 78, 80, np.nan)]
        ):
            result = local.report(rows, runs, "natural_waist")["all"]["height"]
        waist = result["at_measured_heights"]["waist"]
        self.assertEqual(waist["requested_pairs"], 3)
        self.assertEqual(waist["failed_fits"], 1)
        self.assertEqual(waist["outside_torso"], 1)
        self.assertEqual(waist["scored_pairs"], 1)
        self.assertEqual(waist["automatic_mae_cm"]["delta"], 6)
        self.assertEqual(waist["measured_height_mae_cm"]["delta"], -2)

    def test_unreadable_pairs_stay_in_both_modes_without_leaking_paths(self):
        with patch.object(local, "read_view", side_effect=ValueError("private-front.png")):
            failed = local.capture(("front", "side", 170, 65))
        result = local.report([row("private", 65)], [failed], "natural_waist")
        for item in result["paired"].values():
            self.assertEqual(item["attempted"]["pairs"], 1)
            self.assertEqual(item["paired"]["pairs"], 0)
            self.assertEqual(item["failure_as_miss_pct"]["baseline"], 0)
            self.assertEqual(item["failure_as_miss_pct"]["candidate"], 0)
        self.assertNotIn("private", json.dumps(result, allow_nan=False))
