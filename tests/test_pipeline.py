"""以隨附公開剪影驗證實際推論、匯出格式與讀回後的幾何。"""

import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh

from gnm_export import LABELS, bundle, export_files, report
from gnm_measure import length_guides, measure
from gnm_model import body
from gnm_photo_fit import save_run
from gnm_photos import from_mask, read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_projection import PANEL_WIDTH, SITES, STATURE, TOP, projected_pair, tape_arcs
from gnm_simulation import synthetic_case

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = body()
        cls.a = read_view(SAMPLE / "front.png")
        cls.s = read_view(SAMPLE / "side.png")
        cls.result = reconstruct(cls.a, cls.s, 174.0, 56.7)
        cls.files = export_files(cls.result)
        cls.info = json.loads(cls.files["measurements.json"])

    def test_measurements_and_height(self):
        mesh = self.result.fit
        self.assertAlmostEqual(float(mesh.vertices[:, 1].min()), 0.0, places=6)
        self.assertAlmostEqual(self.info["measurements_cm"]["height"], 174.0, places=3)
        self.assertEqual(self.info["inputs"]["weight_kg"], 56.7)
        self.assertEqual(set(self.info["measurements_cm"]), set(LABELS))
        self.assertEqual(self.info["mesh"]["units"], "m")
        self.assertGreaterEqual(
            self.info["section_heights_cm"]["natural_waist"],
            self.info["section_heights_cm"]["waist"],
        )
        for k in ("chest", "waist", "hip"):
            self.assertLess(abs(mesh.measurements[k] - self.result.constraints[k]), 0.005)

    def test_length_guides_follow_the_measured_mesh_and_joint_chains(self):
        fit = self.result.fit
        lines = length_guides(self.b, fit)
        self.assertEqual(set(lines), set(LABELS) - set(fit.tapes))
        self.assertEqual(len(lines), 8)
        for key, line in lines.items():
            points = np.array(line["points"])
            self.assertEqual(points.shape, (3 if key == "arm_length" else 2, 3))
            if key in ("height", "crotch_height"):
                expected = points[1, 1] - points[0, 1]
                self.assertEqual(points[0, 1], fit.vertices[:, 1].min())
            else:
                expected = np.linalg.norm(np.diff(points, axis=0), axis=1).sum()
            self.assertAlmostEqual(100 * expected, line["cm"], places=10)
            self.assertAlmostEqual(line["cm"], self.info["measurements_cm"][key], places=4)
        arm = lines["arm_length"]["points"]
        self.assertEqual(arm[:2], lines["upper_arm_length"]["points"])
        self.assertEqual(arm[1:], lines["forearm_length"]["points"])
        self.assertEqual(arm[0], fit.joints[self.b.jid["left_arm"]].tolist())
        self.assertEqual(lines["height"]["points"][1][1], fit.vertices[:, 1].max())
        self.assertIn(lines["crotch_height"]["points"][1], fit.vertices[self.b.crotch].tolist())
        self.assertNotIn("lengths.json", self.files)
        self.assertNotIn("lengths", self.info)
        self.assertEqual(len(self.info["section_heights_cm"]), 11)

    def test_projected_tapes_use_the_fitted_camera_and_exact_masks(self):
        from gnm_export import _overlay

        data = projected_pair(self.result)
        self.assertEqual(_overlay(self.result, data), self.files["overlay.png"])
        self.assertEqual(data["width"], 2 * PANEL_WIDTH)
        self.assertEqual(len(data["views"]), 2)
        self.assertTrue(json.dumps(data, allow_nan=False))
        for i, view in enumerate((self.a, self.s)):
            p = view.profile
            projected = data["views"][i]
            x, y, w, h = projected["image_rect"]
            self.assertAlmostEqual(y + p.top * h / view.mask.shape[0], TOP)
            self.assertAlmostEqual(h * p.height_px / view.mask.shape[0], STATURE)
            self.assertAlmostEqual(x + p.left * w / view.mask.shape[1], PANEL_WIDTH * (i + 0.5))
            rows = {}
            for key in SITES:
                parts = projected["lines"][key]
                near, far = parts["near"], parts["far"]
                self.assertEqual(near[0], far[-1])
                self.assertEqual(near[-1], far[0])
                path = self.result.fit.tapes[key].path
                self.assertEqual(len(near) + len(far) - 2, len(path))
                camera = projected["camera"]
                coords = path[:, [camera["axis"], 1]].copy()
                coords[:, 1] -= camera["height"]
                depth = path[:, 2 - camera["axis"]]
                ref = (
                    coords * camera["scale"] / (1 - depth[:, None] / camera["distance"])
                    + camera["centre"]
                )
                actual = np.asarray(near[:-1] + far[:-1])
                for point in ref:
                    self.assertLess(np.linalg.norm(actual - point, axis=1).min(), 0.0008)
                points = np.array(near + far)
                self.assertTrue(np.all((points[:, 0] // PANEL_WIDTH) == i))
                rows[key] = np.mean(points[:, 1])
            self.assertLess(rows["chest"], rows["natural_waist"])
            self.assertLess(rows["natural_waist"], rows["waist"])
            self.assertLess(rows["waist"], rows["hip"])

    def test_projected_arc_depth_grounding_and_mirror(self):
        # A horizontal tape 20 cm above the camera, after the 1 cm ground correction.
        path = np.array(
            [[-0.2, 1.19, 0], [0, 1.19, 0.1], [0.2, 1.19, 0], [0, 1.19, -0.1], [-0.2, 1.19, 0]]
        )
        args = path, 0, 0.01, 2.0, 2.5, 2.0, 0.0, 0.0
        forward = tape_arcs(*args, 1, 180)
        self.assertEqual(forward, tape_arcs(path[:-1], *args[1:], 1, 180))
        reverse = tape_arcs(*args, -1, 180)
        near = np.array(forward["near"])
        far = np.array(forward["far"])
        self.assertAlmostEqual(
            near[1, 1], TOP + STATURE * (0.5 - 0.2 / (2 * (1 - 0.1 / 2.5))), places=3
        )
        self.assertGreater(far[1, 1], near[1, 1])
        np.testing.assert_allclose(near[:, 0] + np.array(reverse["near"])[:, 0], 360)
        np.testing.assert_allclose(near[:, 1], np.array(reverse["near"])[:, 1])

    def test_without_weight_both_orientations(self):
        base = reconstruct(self.a, self.s, 174.0)
        reverse = reconstruct(self.a, from_mask(np.fliplr(self.s.mask)), 174.0)
        self.assertIsNone(base.weight_kg)
        self.assertTrue(base.constraints)
        for k in ("chest", "waist", "hip"):
            self.assertLess(abs(base.fit.measurements[k] - reverse.fit.measurements[k]), 0.005)
        self.assertNotEqual(self.result.constraints, base.constraints)
        check = self.info["diagnostics"]["weight_check"]
        self.assertFalse(check["review"])
        for key in ("chest", "waist", "hip"):
            blank = base.fit.measurements[key] * 100
            self.assertAlmostEqual(check["without_weight_cm"][key], blank, places=4)
            self.assertAlmostEqual(
                check["weighted_minus_blank_cm"][key],
                self.result.fit.measurements[key] * 100 - blank,
                places=4,
            )
        self.assertNotIn("weight_check", report(base)["diagnostics"])
        self.assertIn(b"renderWeightCheck(payload.data)", self.files["viewer.html"])

    def test_provenance_follows_loaded_coefficients(self):
        expected = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        self.assertEqual(self.info["calibration_sha256"], expected)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("weight file replaced")):
            self.assertEqual(report(self.result)["calibration_sha256"], expected)

    def test_geometry_and_camera(self):
        views, source, weight, _, _ = synthetic_case(870123, "guided")
        for mass in (None, weight):
            result = reconstruct(*views, source["height"] * 100, mass, geometry_only=True)
            self.assertFalse(result.constraints)
            self.assertIsNone(report(result)["calibration_sha256"])
            self.assertAlmostEqual(result.fit.measurements["height"], source["height"], places=5)
            for k in ("chest", "waist", "hip"):
                self.assertLess(abs(source[k] - result.fit.measurements[k]), 0.065)

    def test_glb_obj_readback(self):
        for ext in ("glb", "obj"):
            with self.subTest(type=ext):
                f = io.BytesIO(self.files["model." + ext])
                mesh = trimesh.load(f, file_type=ext, force="mesh", process=False)
                self.assertEqual(len(mesh.faces), len(self.b.faces))
                np.testing.assert_allclose(mesh.vertices, self.result.fit.vertices, atol=1e-6)
                values, _ = measure(self.b, np.asarray(mesh.vertices), self.result.fit.joints)
                for k in ("chest", "natural_waist", "waist", "hip", "thigh", "bicep"):
                    self.assertAlmostEqual(
                        100 * values[k], self.info["measurements_cm"][k], places=3
                    )

    def test_npz_replay(self):
        with np.load(io.BytesIO(self.files["parameters.npz"]), allow_pickle=False) as params:
            restored = self.b.g(
                identity=params["identity"],
                expression=params["expression"],
                rotations=params["rotations"],
                translation=params["translation_m"],
            )
            self.assertEqual(tuple(params["identity_names"]), tuple(self.b.g.identity_names))
            np.testing.assert_allclose(restored, self.result.fit.vertices, atol=3e-6)

    def test_csv_zip_and_lines(self):
        with zipfile.ZipFile(io.BytesIO(bundle(self.files))) as zipped:
            self.assertIsNone(zipped.testzip())
            self.assertEqual(set(zipped.namelist()), set(self.files))
            for key, data in self.files.items():
                self.assertEqual(zipped.read(key), data)
        csv_data = self.files["measurements.csv"].decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(csv_data)))
        self.assertEqual(len(rows), len(LABELS))
        for row in rows:
            key = row["measurement"]
            self.assertAlmostEqual(
                float(row["cm"]), self.info["measurements_cm"][key], delta=0.0051
            )
        self.assertNotIn(b"<script src", self.files["viewer.html"])
        self.assertIn(b'id="tape-check"', self.files["viewer.html"])
        self.assertIn(b'id="tape-reset"', self.files["viewer.html"])
        self.assertNotIn(b"localStorage", self.files["viewer.html"])
        self.assertNotIn(b"sessionStorage", self.files["viewer.html"])
        self.assertNotIn(b"fetch(", self.files["viewer.html"])
        self.assertNotIn(b"/*PAYLOAD*/", self.files["viewer.html"])
        for key, pts in json.loads(self.files["sections.json"]).items():
            line = np.array(pts)
            length = np.linalg.norm(line - np.roll(line, 1, axis=0), axis=1).sum()
            self.assertAlmostEqual(length * 100, self.info["measurements_cm"][key], places=3)

    def test_movable_tape_uses_grounded_mesh_sections(self):
        from scipy.spatial import ConvexHull

        rows = json.loads(self.files["torso.json"])
        records = list(csv.DictReader(io.StringIO(self.files["torso.csv"].decode("utf-8-sig"))))
        self.assertEqual(len(rows), len(records))
        self.assertGreater(len(rows), 60)
        levels = [r["height_cm"] for r in rows]
        bottom, top = self.info["ruler_range_cm"]
        self.assertTrue(0 <= levels[0] - bottom < 0.5)
        self.assertTrue(0 <= top - levels[-1] < 0.5)
        self.assertLessEqual(self.info["section_heights_cm"]["chest"], top + 0.1)
        np.testing.assert_array_equal(np.diff(levels), 0.5)
        self.assertLess(levels[0], self.info["section_heights_cm"]["hip"])
        self.assertGreater(levels[-1], self.info["section_heights_cm"]["natural_waist"])
        for row, record in zip(rows, records, strict=True):
            self.assertEqual({k: float(v) for k, v in record.items()}, {k: row[k] for k in record})
            xy = np.array(row["path_xz_m"])
            self.assertAlmostEqual(ConvexHull(xy).area * 100, row["girth_cm"], delta=0.001)
            np.testing.assert_allclose(
                np.ptp(xy, axis=0) * 100, [row["width_cm"], row["depth_cm"]], atol=0.001
            )
        # Cut a separately decoded GLB at a level with no arm intersection.
        mesh = trimesh.load(
            io.BytesIO(self.files["model.glb"]), file_type="glb", force="mesh", process=False
        )
        row = min(
            rows, key=lambda r: abs(r["height_cm"] - self.info["section_heights_cm"]["waist"])
        )
        plane = mesh.section([0, 1, 0], [0, row["height_cm"] / 100, 0])
        torso = max(plane.discrete, key=lambda v: np.ptp(v[:, 0]))
        self.assertAlmostEqual(ConvexHull(torso[:, (0, 2)]).area * 100, row["girth_cm"], places=3)

    def test_run_folder_is_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("gnm_photo_fit.output_dir", return_value=root):
                folder = save_run({"example": b"private"}, "example")
                self.assertEqual((folder / "example").read_bytes(), b"private")
                for name in ("../x", "/tmp", ".", "", "example", r"..\other"):
                    with self.assertRaises(ValueError):
                        save_run({}, name)
                self.assertEqual((folder / "example").read_bytes(), b"private")
