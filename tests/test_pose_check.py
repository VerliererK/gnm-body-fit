"""用固定鏡頭與已知轉角測試瀏覽器拍攝情境，不需要安裝瀏覽器。"""

import base64
import io
import unittest

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_pose_check import FRAME, LENSES, SEED, capture_summary, cases, summarize


def extent(sample, frame=FRAME):
    raw = base64.b64decode(sample["image"], validate=True)
    with Image.open(io.BytesIO(raw)) as img:
        assert img.size == frame
        data = np.array(img)
    assert set(np.unique(data)) == {0, 255}
    rows, columns = np.where(data != 0)
    return np.ptp(rows) + 1, np.ptp(columns) + 1


class PoseCheckTest(unittest.TestCase):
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
