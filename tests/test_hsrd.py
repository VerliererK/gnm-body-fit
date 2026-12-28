"""HSRD-100 離線示範與投影的獨立幾何檢查，不需下載掃描。"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh

import gnm_hsrd as hsrd
from gnm_example import SCAN
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_texel_sections import RATIOS


class ScanCaseTest(unittest.TestCase):
    def test_renderer_chooses_front_and_interpolates_in_3d(self):
        xy = np.array([[0, 0], [4, 0], [0, 4]] * 2, float)
        z = np.array([1, 2, 4, 9, 9, 9.0])
        for order in ([[0, 1, 2], [5, 4, 3]], [[3, 4, 5], [0, 1, 2]]):
            faces = np.array(order)
            mask, triangle, weights = hsrd.rasterize(xy, z, faces, (5, 5))
            rr, cc = np.indices((5, 5))
            np.testing.assert_array_equal(mask, rr + cc <= 4)
            self.assertTrue((faces[triangle, 0] == 0).all())
            np.testing.assert_allclose(weights.sum(1), 1, atol=1e-6)
            contact = weights[np.flatnonzero(((rr == 1) & (cc == 1))[mask])[0]]
            # Pixel at (1,1) has affine weights (1/2,1/4,1/4).
            np.testing.assert_allclose(contact, np.array([8, 2, 1]) / 11, rtol=1e-6)

    def test_camera_coordinates_and_front_to_side(self):
        points = np.array([[0, 0, 0], [0.1, 0, 0.2], [0, 0.1, 0]])
        for yaw, depth, sign in ((0, 0.2, 1), (90, 0.1, -1)):
            xy, z = hsrd.project(points, yaw)
            np.testing.assert_allclose(xy[0] + 0.5, np.array(hsrd.FRAME) / 2)
            self.assertAlmostEqual(z[1], hsrd.DISTANCE - depth)
            self.assertGreater((xy[1, 0] - xy[0, 0]) * sign, 0)
            self.assertLess(xy[2, 1], xy[0, 1])

    def test_coplanar_sections_exclude_arms_and_preserve_scale(self):
        torso = trimesh.creation.box((0.34, 1.8, 0.2))
        with self.assertRaisesRegex(ValueError, "分離"):
            hsrd.sections(torso, reference=True)
        arm = trimesh.creation.box((0.08, 1.2, 0.07))
        mesh = trimesh.util.concatenate(
            [
                torso,
                arm.copy().apply_translation([0.35, 0.2, 0]),
                arm.copy().apply_translation([-0.35, 0.2, 0]),
            ]
        )
        mesh.apply_translation([2.0, 0.9, 3.0])
        rows, paths = hsrd.sections(mesh, reference=True)
        for i, ratio in enumerate(RATIOS):
            self.assertEqual(rows[i]["girth_cm"], 108)
            self.assertEqual(rows[i]["width_cm"], 34)
            self.assertEqual(rows[i]["depth_cm"], 20)
            np.testing.assert_allclose(np.asarray(paths[f"layer{i}"])[:, 1], 1.8 * ratio)

    def test_missing_or_inconsistent_scan_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_hsrd.urlopen") as get:
            d = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                hsrd.download_scan(d, False)
            (d / hsrd.NAME).write_bytes(b"local data")
            with self.assertRaisesRegex(ValueError, "版本"):
                hsrd.download_scan(d, True)
            self.assertEqual((d / hsrd.NAME).read_bytes(), b"local data")
            get.assert_not_called()

    def test_published_jpegs_replay_from_scratch(self):
        folder = Path(__file__).resolve().parents[1] / "outputs" / "samples" / "hsrd"
        if not (folder / "case.json").is_file():
            self.skipTest("需先建立 HSRD-100 掃描對照")
        example = json.loads((folder / "case.json").read_bytes())
        self.assertEqual(example["people"], 1)
        self.assertEqual(example["matting"], hsrd.MATTING)
        self.assertEqual(example["archive_sha256"], hsrd.SHA256)
        self.assertEqual(example["revision"], hsrd.REVISION)
        self.assertEqual(len(example["reference"]), len(RATIOS))
        views = [read_view(SCAN / p) for p in ("front.jpg", "side.jpg")]
        self.assertEqual([v.source for v in views], ["ppmattingv2", "ppmattingv2"])
        model = Path(__file__).resolve().parents[1] / "models" / "bodym_v3.npz"
        if example["model_sha256"] != hashlib.sha256(model.read_bytes()).hexdigest():
            self.skipTest("已更換權重，須重新建立研究報告。")
        for mode, w in (("height", None), ("both", 112)):
            fit = reconstruct(*views, 179, w)
            self.assertEqual(fit.calibration_sha256, example["model_sha256"])
            row = example["estimates"][mode]["rgb"]
            for key, expected in row["measurements_cm"].items():
                self.assertAlmostEqual(100 * fit.fit.measurements[key], expected, delta=0.12)
            errors = []
            for estimate, reference in zip(row["sections"], example["reference"], strict=True):
                errors.append(abs(estimate["girth_cm"] - reference["girth_cm"]))
                for ring in (estimate, reference):
                    path = np.asarray(ring["path_xz_cm"])
                    girth = np.linalg.norm(path - np.roll(path, -1, axis=0), axis=1).sum()
                    self.assertAlmostEqual(girth, ring["girth_cm"], delta=0.003)
            self.assertAlmostEqual(float(np.mean(errors)), row["girth_mae_cm"], delta=0.0001)
