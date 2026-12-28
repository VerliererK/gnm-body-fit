"""TC² 與原始掃描評分。純幾何測試，不讀取 NOMO 資料庫。"""

import unittest

import numpy as np
import trimesh

from gnm_measure import torso_at
from gnm_model import body
from gnm_nomo_scans import (
    DIMS,
    LEVELS,
    MODES,
    at_waist,
    deltas,
    observed,
    per_mode,
    records,
    sections_summary,
    surface,
    template,
)


def box(x, width, depth):
    mesh = trimesh.creation.box([width, 1.8, depth])
    mesh.apply_translation([x, 0.9, 0])
    return mesh


class RawScanTest(unittest.TestCase):
    def test_allow_unreferenced_vertices_but_no_fabricated_measurements(self):
        data = b"v 9 21 5\nv 0 0 0\nv 0 1.8 0\nv 1 0 0\nf 2 3 4\n"
        m = surface(data)
        self.assertEqual(len(m.vertices), 3)
        self.assertEqual(np.ptp(m.vertices[:, 1]), 1.8)
        with self.assertRaises(ValueError):
            surface(data.replace(b"f 2 3 4", b"f 2 3 9"))
        self.assertEqual(
            records(b"OPTION UNITS=cm\r\nMEASURE A= *** Error ***\nMEASURE Height=170.8"),
            {"Height": 170.8},
        )
        for line in (
            b"OPTION UNITS=mm",
            b"OPTION UNITS=cm\nMEASURE A=nan",
            b"OPTION UNITS=cm\nMEASURE A=2\nMEASURE A=2",
        ):
            with self.assertRaises(ValueError):
                records(line)

    def test_require_both_arms_or_two_legs(self):
        trunk = box(0, 0.32, 0.22)
        left, right = box(-0.4, 0.10, 0.08), box(0.4, 0.12, 0.10)
        self.assertIsNone(observed(trunk, 0.8, "torso", raw=True))
        self.assertIsNone(observed(trunk, 0.8, "leg", raw=True))
        arm = trimesh.util.concatenate([trunk, left, right])
        leg = trimesh.util.concatenate([left, right])
        v = observed(arm, 0.8, "torso", raw=True)
        np.testing.assert_allclose(v[[0, 1, 7]], [1.08, 0.32, 0.22])
        np.testing.assert_allclose(v, observed(trunk, 0.8, "torso", raw=False))
        legs = observed(leg, 0.4, "leg", raw=True)
        np.testing.assert_allclose(legs[[0, 1, 7]], [0.4, 0.11, 0.09])
        self.assertIsNone(observed(arm, 0.8, "leg", raw=True))
        self.assertIsNone(
            observed(
                trimesh.util.concatenate([trunk, left, box(-0.6, 0.08, 0.1)]),
                0.9,
                "torso",
                raw=True,
            )
        )

    def test_exclude_input_views_from_other_directions(self):
        a = np.zeros(13)
        b = np.full(13, 0.003)
        b[[0, 1, 7]] = [-0.05, 0.12, -0.02]
        np.testing.assert_allclose(deltas(a, b), [-5, 12, -2, 3])
        with self.assertRaises(ValueError):
            per_mode(np.ones((3, 2)))

    def test_method_intersection_and_equal_subject_weight(self):
        def row(n, offset):
            size = len(LEVELS["torso"])
            values = np.full((size, len(MODES), len(DIMS)), np.nan)
            values[:n] = offset
            values[:n, 0] += 1
            return {"sections": {"torso": (np.arange(size) < n, values)}}

        a, b = row(1, 5), row(4, 1)
        b["sections"]["torso"][1][3, 1, 0] = np.nan
        result = sections_summary([a, b], "torso")
        total = result["all"]
        self.assertEqual(total["sections"], 4)
        self.assertEqual(total["people"], 2)
        self.assertEqual(total["girth_cm"]["calibrated"]["mae"], 3.0)
        self.assertEqual(total["width_cm"]["template_minus_calibrated"]["reduction"], 1.0)
        self.assertEqual(result["levels"]["0.65"]["matched"], 0)
        self.assertEqual(result["levels"]["0.65"]["raw_closed"], 1)
        self.assertNotIn("bias", total["other_directions_mm"]["geometry"])
        b["sections"]["torso"][0][0] = False
        with self.assertRaises(ValueError):
            sections_summary([b], "torso")

    def test_fixed_height_replay_and_template_scale(self):
        v, j, m = template(172)
        self.assertAlmostEqual(np.ptp(v[:, 1]), 1.72, places=6)
        self.assertAlmostEqual(m["height"], 1.72, places=6)
        b = body()
        x = b.for_height(1.72)
        v = b.vertices(x)
        v[:, 1] -= v[:, 1].min()
        waist = 1.061
        girth = 100 * torso_at(b, v, waist).area
        model = {"measurements": {"calibrated": {"waist": girth - 2}}, "ruler": (0.90, 1.15, x)}
        cases = [((None, None, {"waist": girth}, y), model) for y in (106.1, 20)]
        result = at_waist(cases, "waist")
        self.assertEqual(result["people"], 1)
        self.assertAlmostEqual(result["at_label_height"]["mae"], 0.0, places=5)
        self.assertAlmostEqual(result["named"]["mae"], 2.0)
        self.assertEqual(at_waist(cases[1:], "waist"), {"people": 0})
