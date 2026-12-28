"""獨立網格檢查與皮尺標註對應測試，無需下載外部資料。"""

import unittest

import numpy as np
import trimesh

from gnm_mesh_eval import differences, section, slices
from gnm_nomo import summarize, value
from gnm_sintef import camera_frame
from gnm_texel_sections import RATIOS, reference_sections


class ScanEvaluationTest(unittest.TestCase):
    def test_portal_axes_come_from_the_scan_alone(self):
        trunk = trimesh.creation.box(extents=(0.4, 1.8, 0.2))
        arm = trimesh.creation.box(extents=(0.12, 1.1, 0.08))
        right = arm.copy().apply_translation([0.35, 0.2, 0])
        left = arm.copy().apply_translation([-0.35, 0.2, 0])
        for degrees in (-76, 0, 34, 155):
            mesh = trimesh.util.concatenate([trunk, left, right])
            mesh.apply_transform(
                trimesh.transformations.rotation_matrix(np.deg2rad(degrees), [0, 1, 0])
            )
            mesh.apply_translation([0.05, -0.8, 0.25])
            parts = reference_sections(mesh)
            self.assertEqual(len(parts), len(RATIOS))
            for length, widths in parts:
                self.assertAlmostEqual(length, 1.2)
                self.assertAlmostEqual(widths[0], 0.4)
                self.assertAlmostEqual(widths[6], 0.2)
        with self.assertRaisesRegex(ValueError, "分離"):
            reference_sections(trunk)

    def test_slice_disconnect_and_scale(self):
        trunk = trimesh.creation.box(extents=(0.40, 1.8, 0.20))
        left = trimesh.creation.box(extents=(0.12, 1.0, 0.08))
        left.apply_translation([0.36, 0.15, 0])
        right = left.copy()
        right.apply_translation([-0.72, 0.0, 0.0])
        whole = trimesh.util.concatenate([trunk, left, right])
        perimeter, calipers = section(whole.vertices, whole.faces, 0.15)
        self.assertAlmostEqual(perimeter, 1.2)
        self.assertAlmostEqual(calipers[0], 0.4)
        self.assertAlmostEqual(calipers[6], 0.2)
        a = slices(whole.vertices, whole.faces)
        b = slices(whole.vertices * 1.1 + [8, 1.2, 6], whole.faces)
        delta = differences(a, b)
        self.assertEqual(delta.shape, (3, 4))
        np.testing.assert_allclose(delta[:, 0], 12.0)
        np.testing.assert_allclose(delta[:, 1], 4.0)
        np.testing.assert_allclose(delta[:, 2], 2.0)
        self.assertTrue(np.all(delta[:, 3] > 20.0))
        with self.assertRaises(ValueError):
            section(whole.vertices, whole.faces, 5.0)

    def test_curved_section(self):
        mesh = trimesh.creation.icosphere(subdivisions=4, radius=0.18)
        perimeter, calipers = section(mesh.vertices, mesh.faces, 0.0)
        self.assertAlmostEqual(perimeter, 0.36 * np.pi, delta=0.001)
        np.testing.assert_allclose(calipers, 0.36, atol=0.0005)

    def test_nomo_waist_protocols_are_separate(self):
        rows = [
            ("female", "file1", 169.0, {"natural_waist": 65.0, "chest": 85.0, "hip": 97.0}),
            ("male", "file2", 179.0, {"waist": 82.0, "chest": 88.0, "hip": 98.0}),
            ("female", "file3", 161.0, {}),
        ]
        from gnm_nomo import AUX

        for row in rows:
            row[3].update(dict.fromkeys(AUX, np.nan))
        cm = {"chest": 86.0, "waist": 80.0, "natural_waist": 66.0, "hip": 96.0}
        cm.update(dict.fromkeys(AUX, 50.0))
        case = {"cm": cm, "height_cm": 170.0, "flags": [], "sections": [[1.0, 2.0, 3.0, 4.0]] * 3}
        result = summarize(rows, [case, case, "bad"])
        self.assertNotIn("primary", result["all"])
        self.assertEqual(result["all"]["success"], 2)
        self.assertEqual(result["female"]["primary"]["mae_cm"], 1.0)
        self.assertEqual(result["male"]["primary"]["mae_cm"], 2.0)
        self.assertEqual(result["all"]["failures"], {"bad": 1})
        self.assertEqual(value({"k": 1873}, "k"), 187.3)
        for x in [-999, None, np.nan, "missing", -1, 0]:
            self.assertTrue(np.isnan(value({"k": x}, "k")))

    def test_scan_height_excludes_raised_hands(self):
        cloud = np.array(
            [
                [0, 0.0, 0],
                [0.0, 1.7, 0.01],
                [0.0, 0.95, 0.0],
                [0.0, 1.1, -0.02],
                [-0.45, 1.93, 0.0],
                [0.45, 1.93, 0.02],
            ]
        )
        v, height = camera_frame(cloud + np.array([1.4, 0.15, 0.25]))
        self.assertAlmostEqual(height, 1.7)
        self.assertGreater(np.max(v[:, 1]), height / 2)
