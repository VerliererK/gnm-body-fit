"""用固定鏡頭與已知轉角測試瀏覽器拍攝情境，不需要安裝瀏覽器。"""

import base64
import io
import unittest

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_pose_check import FRAME, LENSES, SEED, capture_summary, cases, edge_summary, summarize


def extent(sample, frame=FRAME):
    raw = base64.b64decode(sample["image"], validate=True)
    with Image.open(io.BytesIO(raw)) as img:
        assert img.size == frame
        data = np.array(img)
    assert set(np.unique(data)) == {0, 255}
    rows, columns = np.where(data != 0)
    return np.ptp(rows) + 1, np.ptp(columns) + 1


class PoseCheckTest(unittest.TestCase):
    def test_edge_cases_shift_the_same_pose_without_changing_height(self):
        with threadpool_limits(limits=1, user_api="blas"):
            samples = list(cases(SEED, edges=True))
        self.assertEqual(len(samples), 18)
        self.assertEqual(len({row["case"] for row in samples}), 18)
        for row in samples:
            self.assertFalse(row["crop"])
            self.assertEqual(row["view"], "front")
            _, width, position = row["case"].split("_")
            height, _ = extent(row, (int(width), 640))
            self.assertTrue(0.73 < height / 640 < 0.84)
            with Image.open(io.BytesIO(base64.b64decode(row["image"]))) as img:
                # The crown stays visible even if a hand falls outside the crop.
                top = img.getbbox()[1]
                head = np.nonzero(np.array(img)[top : top + 27])[1]
                x = head.mean() / img.width
                if position == "centre":
                    self.assertLess(abs(x - 0.5), 0.08)
                else:
                    self.assertTrue(x < 0.4 if position == "left" else x > 0.6)

    def test_mirrored_screen_directions_and_safety_margins(self):
        rows = [
            {"case": name, "cue": cue, "margin": margin}
            for name, cue, margin in [
                ("normal_480_left", "moveLeft", 0),
                ("normal_360_right", "moveRight", 0.01),
                ("raised_310_right", "moveLeft", 0),
                ("raised_360_centre", "raised", 0),
                ("normal_480_centre", "sideRoom", 0.01),
                ("normal_310_centre", "sideRoom", 0),
                ("normal_360_centre", None, 0),
            ]
        ]
        summary = edge_summary(rows)
        self.assertEqual(summary["offset"], 3)
        self.assertEqual(summary["towards_centre"], 2)
        self.assertEqual(summary["lower_arms"], 1)
        self.assertEqual(summary["suggest_more_space"], 2)
        self.assertEqual(summary["space_cue_before_edge"], 1)
        self.assertEqual(summary["touches_edge"], 5)
        self.assertEqual(summary["clear_at_edge"], 1)

    def test_fixed_focal_length_reduces_height_only_after_step(self):
        with threadpool_limits(limits=1, user_api="blas"):
            samples = list(cases(SEED))
        self.assertEqual(len(samples), 12)
        self.assertEqual((samples[0]["view"], samples[0]["case"]), ("front", "guided"))
        self.assertTrue(all(row["seed"] == SEED for row in samples))
        sizes = {(row["view"], row["case"]): extent(row) for row in samples}
        front, width = sizes["front", "guided"]
        side, _ = sizes["side", "guided"]
        self.assertLess(abs(int(front) - int(side)), FRAME[1] * 0.07)
        self.assertTrue(0.74 < front / FRAME[1] < 0.83)
        self.assertLess(sizes["side", "step_back"][0], 0.88 * side)
        self.assertLess(sizes["front", "arms_close"][1], width)
        self.assertGreater(sizes["front", "arms_high"][1], width)

    def test_failure_and_uncertainty_are_not_counted_as_clear(self):
        rows = [
            {"view": "side", "case": "guided", "cue": cue}
            for cue in (None, "uncertain", "turnSide", "empty", "turnSide")
        ]
        rows.append({"view": "front", "case": "guided", "cue": None})
        counts = summarize(rows)
        self.assertEqual(counts["front/guided"]["total"], 1)
        self.assertEqual(counts["side/guided"]["clear"], 1)
        self.assertEqual(counts["side/guided"]["total"], 5)
        self.assertEqual(counts["side/guided"]["cues"]["turnSide"], 2)

    def test_camera_focal_length_and_original_margins(self):
        with threadpool_limits(limits=1, user_api="blas"):
            for lens, (frame, _) in LENSES.items():
                front, side = list(cases(SEED, lens))[:2]
                self.assertTrue(front["crop"])
                for sample in (front, side):
                    height, width = extent(sample, frame)
                    self.assertGreater(height, 280)
                    self.assertGreater(sample["margin"], 0)
                    self.assertLessEqual(sample["margin"], 0.5 * (1 - height / frame[1]) + 1e-8)
                    self.assertLessEqual(sample["margin"], 0.5 * (1 - width / frame[0]) + 1e-8)
                if lens != "landscape":
                    self.assertLess(extent(front, frame)[0], frame[1] * 0.6)

    def test_accepted_pairs_use_both_views_with_unclipped_margins(self):
        rows = [
            {
                "case": "guided",
                "view": view,
                "seed": seed,
                "cue": issue,
                "margin": margin,
                "zoom": zoom,
            }
            for seed, view, issue, margin, zoom in [
                (1, "front", None, 0.06, 1.8),
                (1, "side", None, 0.12, 1.8),
                (2, "front", None, 0.02, 1.0),
                (2, "side", "turnSide", 0.02, 1.0),
                (3, "front", "cropped", 0.0, 1.0),
                (3, "side", None, 0.03, 1.0),
            ]
        ]
        self.assertEqual(
            capture_summary(rows),
            {
                "pairs": 3,
                "clear_pairs": 1,
                "cropped_pairs": 1,
                "min_margin": 0.06,
                "touches_edge": 0,
            },
        )
        rows[0]["margin"] = -0.02
        self.assertEqual(capture_summary(rows)["touches_edge"], 1)
