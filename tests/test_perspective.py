"""俯仰提醒、選用校正和原始座標中的反投影，使用本地的幾何測試圖。"""

import base64
import hashlib
import io
import json
import sys
import tarfile
import unittest
import zipfile
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image
from scipy.spatial import ConvexHull

import gnm_perspective as lens
import gnm_perspective_eval as research
from gnm_export import export_files, report
from gnm_model import body
from gnm_perspective_photos import summary as photo_summary
from gnm_perspective_studio import fetch, source_data
from gnm_perspective_train import save as save_detector
from gnm_photo_fit import main as cli
from gnm_photos import LEVELS, from_mask
from gnm_pipeline import reconstruct
from gnm_projection import PANEL_WIDTH, STATURE, TOP, projected_pair
from gnm_simulation import pose, project, raster
from gnm_web import create_app
from gnm_weight_check import weight_check


def capture(angle=36.0, distance=2.5):
    model = body()
    params = model.for_height(1.70)
    photos = []
    for i, (arm, leg) in enumerate(((30.0, 5.0), (6.0, 1.0))):
        xyz = pose(model, params, arm, leg)
        lens_height = 0.5 + np.tan(np.deg2rad(angle)) * distance / np.ptp(xyz[:, 1])
        photos.append(
            from_mask(raster(project(xyz, distance, 90 * i, lens_height), model.surface, 720))
        )
    return photos


def encode(v):
    data = io.BytesIO()
    Image.fromarray(v.mask).save(data, "PNG")
    return data.getvalue()


class LensTests(unittest.TestCase):
    def test_rejection_boundaries_and_ambiguous_pair(self):
        for values, expected in [
            ((14.9, 14.9), None),
            ((15, 15), "high"),
            ((-11, -11), "low"),
            ((-10.8, -11), None),
            ((25, -8), "high"),
            ((8, -20), "low"),
            ((-25, 26), None),
            ((26, -22), None),
        ]:
            with self.subTest(values=values):
                self.assertEqual(lens.review(*values), expected)
                self.assertEqual(lens.review(*reversed(values)), expected)

    def test_warp_matches_independent_pinhole_projection(self):
        # A row of points on a vertical plane, including the floor and crown.
        h, d = 1.76, 2.7
        t = np.linspace(0.0, 1.0, 45)
        xyz = np.column_stack((np.full(len(t), 0.35), t * h, np.zeros(len(t))))
        for angle in (-24.0, 0.0, 18.0, 33.0):
            r = np.deg2rad(angle)
            uv = project(xyz, d, 0, 0.5 + d * np.tan(r) / h)
            dy = np.ptp(uv[:, 1])
            coeff = lens.Warp(np.cos(r), h / d * np.sin(r) * np.cos(r))
            y, mag = coeff.to_photo(t)
            np.testing.assert_allclose(y, (uv[:, 1] - uv[0, 1]) / dy, atol=1e-12)
            np.testing.assert_allclose(mag * 0.35 / h, uv[:, 0] / dy, atol=1e-12)
            panel = np.column_stack(
                (np.full(len(t), 180 + 0.35 / h * STATURE), TOP + (1 - t) * STATURE)
            )
            xy = coeff.panel(panel, 180, TOP, STATURE)
            np.testing.assert_allclose(xy[:, 0], 180 + uv[:, 0] / dy * STATURE)
            np.testing.assert_allclose(xy[:, 1], TOP + (uv[-1, 1] - uv[:, 1]) / dy * STATURE)

    def test_limited_per_view_rectification(self):
        for direction, sign in (("high", 1), ("low", -1)):
            w1, w2 = lens.parameters(
                direction, [(80 * sign, 0.7 * sign), (-15 * sign, -0.2 * sign)]
            ).views
            self.assertGreaterEqual(w1.cosine, np.cos(np.deg2rad(40.0)))
            self.assertEqual(w1.q, 0.34 * sign)
            self.assertEqual(w2, lens.Warp(1.0, 0.0))
            y, mag = w1.to_photo(LEVELS)
            self.assertTrue(np.all(np.diff(y) > 0) and (mag > 0).all())
            self.assertTupleEqual(w1.to_photo(0)[:1], (0.0,))
            self.assertAlmostEqual(w1.to_photo(1)[0], 1.0)
        weak = lens.parameters("high", [(5, 1), (6, 0.2)]).views
        self.assertEqual(weak[0], lens.Warp(1.0, 0.0))
        self.assertAlmostEqual(weak[1].q, 0.034)

    def test_eligibility_and_model_integrity(self):
        a, b = capture()
        self.assertIsNotNone(lens.preview(a.profile))
        for bad in [replace(a.profile, height_px=249)] + [
            replace(a.profile, flags=(flag,)) for flag in lens.EXCLUDE_FLAGS
        ]:
            self.assertIsNone(lens.preview(bad))
            self.assertIsNone(lens.suggested(bad, b.profile))
        self.assertTrue(lens.eligible(replace(a.profile, height_px=250)))
        with TemporaryDirectory() as root, patch.object(lens, "WEIGHTS", Path(root) / "absent"):
            lens.load_detector.cache_clear()
            self.addCleanup(lens.load_detector.cache_clear)
            self.assertIsNone(lens.load_detector())
            lens.WEIGHTS.write_bytes(b"random bytes")
            lens.load_detector.cache_clear()
            self.assertIsNone(lens.load_detector())
            with self.assertRaisesRegex(RuntimeError, "透視權重"):
                reconstruct(a, b, 170, perspective=True)
            self.assertIsNone(lens.suggested(a.profile, b.profile))

    def test_save_requires_matching_weights_and_preserves_existing_files(self):
        with TemporaryDirectory() as root, redirect_stdout(io.StringIO()):
            dest = Path(root) / "detector.npz"
            with patch("gnm_perspective_train.WEIGHTS", dest), self.assertRaises(ValueError):
                save_detector({"v": np.array([0])}, dest)
            self.assertFalse(dest.exists())
            save_detector({"v": np.array([1])}, dest)
            data = dest.read_bytes()
            save_detector({"v": np.array([1])}, dest)
            with self.assertRaises(ValueError):
                save_detector({"v": np.array([2])}, dest)
            self.assertEqual(dest.read_bytes(), data)

    def test_direction_change_and_source_profiles(self):
        f, s = capture(-18.0, 2.0)
        proposal = lens.suggested(f.profile, s.profile)
        self.assertEqual(proposal.direction, "low")
        self.assertLess(proposal.views[1].q, 0)
        old = f.profile.width.copy()
        result = proposal.apply(f.profile, s.profile)
        np.testing.assert_array_equal(f.profile.width, old)
        self.assertFalse(np.array_equal(result[0].width, old))
        self.assertEqual(result[0].height_px, f.profile.height_px)
        self.assertEqual(result[1].facing, s.profile.facing)

    def test_no_signal_and_no_extra_features_in_geometry_mode(self):
        f, s = capture(0.0, 3.5)
        with patch("gnm_pipeline.suggested", side_effect=AssertionError("no hint")):
            raw = reconstruct(f, s, 170)
        adjusted = reconstruct(f, s, 170, perspective=True)
        self.assertIsNone(adjusted.perspective)
        np.testing.assert_array_equal(raw.fit.vertices, adjusted.fit.vertices)
        self.assertEqual(report(raw), report(adjusted))
        with patch.object(lens, "load_detector", side_effect=AssertionError("no research model")):
            geometry = reconstruct(f, s, 170, geometry_only=True)
            self.assertNotIn(
                "perspective",
                json.loads(export_files(geometry)["measurements.json"])["diagnostics"],
            )
            with self.assertRaisesRegex(ValueError, "純幾何"):
                reconstruct(f, s, 170, perspective=True, geometry_only=True)


class TiltIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a, cls.b = capture()
        cls.original = reconstruct(cls.a, cls.b, 170, 64)
        cls.trial = reconstruct(cls.a, cls.b, 170, 64, perspective=True)

    def test_trial_is_explicit_and_keeps_original(self):
        self.assertIsNotNone(self.original.capture_score)
        self.assertIsNone(self.original.perspective)
        self.assertIsNone(self.trial.capture_score)
        self.assertIs(self.trial.front, self.original.front)
        self.assertIs(self.trial.side, self.original.side)
        self.assertEqual(self.trial.perspective.direction, "high")
        self.assertEqual(self.trial.calibration_sha256, self.original.calibration_sha256)
        self.assertAlmostEqual(np.ptp(self.trial.fit.vertices[:, 1]), 1.7, places=5)
        self.assertGreater(
            abs(self.trial.fit.measurements["chest"] - self.original.fit.measurements["chest"]),
            0.01,
        )
        info = json.loads(export_files(self.original)["measurements.json"])["diagnostics"]
        self.assertFalse(info["perspective"]["applied"])
        self.assertNotIn("views", info["perspective"])
        self.assertIn(lens.MESSAGES["high"], info["capture_advice"])
        self.assertNotIn("perspective", report(self.original)["diagnostics"])
        check = report(self.trial)["diagnostics"]["perspective"]
        self.assertTrue(check["applied"])
        self.assertEqual(check["detector_sha256"], lens.EXPECTED_SHA256)
        self.assertEqual(set(check["views"]), set(lens.ORDER))

    def test_either_both_weights_or_neither(self):
        check = weight_check(self.trial)
        alt = reconstruct(self.a, self.b, 170, perspective=True)
        for name, cm in check["without_weight_cm"].items():
            self.assertAlmostEqual(cm, 100 * alt.fit.measurements[name], places=4)
        with patch("gnm_weight_check.reconstruct", return_value=replace(alt, perspective=None)):
            self.assertIsNone(weight_check(self.trial)["review"])

    def test_boundary_static_lines_and_ruler_share_original_image_coordinates(self):
        out = projected_pair(self.trial)
        baseline = projected_pair(self.original)
        off = projected_pair(self.trial, with_tapes=False)
        for i, view in enumerate(out["views"]):
            self.assertEqual(view["image_rect"], baseline["views"][i]["image_rect"])
            self.assertEqual(view["boundary"], off["views"][i]["boundary"])
            self.assertNotIn("warp", baseline["views"][i]["camera"])
            camera = view["camera"]
            transform = self.trial.perspective.views[i]
            self.assertEqual(
                camera["warp"], transform.payload((i + 0.5) * PANEL_WIDTH, TOP, STATURE)
            )
            for key, parts in view["lines"].items():
                path = self.trial.fit.tapes[key].path
                # Use the exported dynamic camera and project each 3D landmark
                # directly, independently of the static line generation code.
                axis = camera["axis"]
                mag = 1 / (1 - path[:, 2 - axis] / camera["distance"])
                xy = np.column_stack((path[:, axis], path[:, 1] - camera["height"]))
                xy = xy * mag[:, None] * camera["scale"] + camera["centre"]
                expected = transform.panel(xy, (i + 0.5) * PANEL_WIDTH, TOP, STATURE)
                pts = np.asarray(parts["near"] + parts["far"])
                distances = np.linalg.norm(expected[:, None] - pts[None, :], axis=2)
                self.assertLess(max(distances.min(0).max(), distances.min(1).max()), 0.002)
                self.assertAlmostEqual(
                    ConvexHull(path[:, (0, 2)]).area, self.trial.fit.measurements[key], places=5
                )

    def test_cli_and_web_same_trial_zip(self):
        client = create_app().test_client()

        def post(route, **fields):
            data = {
                k: (io.BytesIO(v), "anonymous.png") if isinstance(v, bytes) else v
                for k, v in fields.items()
            }
            res = client.post(
                "/api/" + route,
                data=data,
                headers={"X-GNM-Client": "1", "Origin": "http://localhost"},
            )
            self.assertEqual(res.status_code, 200)
            return res.json

        masks = {}
        scores = []
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            argv = [
                "gnm_photo_fit.py",
                "--perspective",
                "--height-cm",
                "170",
                "--weight-kg",
                "64",
                "--name",
                "trial",
            ]
            for name, v in zip(lens.ORDER, [self.a, self.b], strict=True):
                data = encode(v)
                response = post("segment", image=data, view=name)
                scores.append(response["perspective"][name])
                masks[name] = base64.b64decode(response["mask"])
                source = folder / (name + ".png")
                source.write_bytes(data)
                argv.extend(["--" + name, str(source)])
            self.assertEqual(lens.review(*scores), "high")
            current = post("fit", height="170", weight="64", perspective="true", **masks)
            self.assertIsNone(current["capture_score"])
            self.assertTrue(current["data"]["diagnostics"]["perspective"]["applied"])
            stream = io.StringIO()
            with (
                patch.object(sys, "argv", argv),
                patch("gnm_photo_fit.output_dir", return_value=folder),
                redirect_stdout(stream),
            ):
                cli()
            self.assertIn(lens.APPLIED, stream.getvalue())
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(current["zip"]))) as z:
                self.assertEqual(len(z.namelist()), 10)
                for name in z.namelist():
                    self.assertTrue(z.read(name) == (folder / "trial" / name).read_bytes(), name)
                self.assertIn(lens.APPLIED.encode(), z.read("viewer.html"))
                self.assertNotIn(b"anonymous.png", z.read("measurements.json"))


class PerspectiveStudyTests(unittest.TestCase):
    def test_one_vote_per_person_and_explicit_rejections(self):
        before = np.array([[10.0, 1], [10.0, 1], [3.0, 5.0], [1.0, 10.0]])
        after = np.array([[6.0, 1], [6.0, 1], [7.0, 4.0], [0.0, 0.0]])
        labels = np.array([[0, 0], [0, 0], [3, 5], [np.nan, 0.0]])
        report = research.compare(before, after, labels, ["a", "a", "b", "c"])
        self.assertEqual((report["people"], report["pairs"]), (2, 3))
        self.assertEqual(report["better"], 1)
        self.assertEqual(report["worse"], 1)
        self.assertAlmostEqual(report["gain_cm"], -0.25)
        self.assertEqual(report["original_mae_cm"], 2.75)
        with self.assertRaises(ValueError):
            research.compare(before, after[:1], labels)
        with self.assertRaises(ValueError):
            research.compare(before, after, labels, [0, 1])
        self.assertIsNone(research.compare(before, after, np.full_like(before, np.nan)))
        z = np.zeros(3)
        rows = [
            {
                "check": "high",
                **{k: {"status": "applied", "before": z + 1, "after": z} for k in research.MODES},
            }
            for _ in range(6)
        ]
        rows += [
            {"check": "low", **{k: {"status": "rejected"} for k in research.MODES}},
            {"check": "none"},
        ]
        out = photo_summary(rows, ["a", "a", "b", "c", "d", "e", "f", "f"], np.zeros((8, 3)))
        self.assertEqual(out["height"]["scored_people"], 5)
        self.assertEqual(out["height"]["scored_pairs"], 6)
        self.assertEqual(out["height"]["by_direction"], {"high": out["height"]["scored"]})
        self.assertEqual(out["alert_people"], 6)
        self.assertEqual(out["alert_pairs"], 7)
        self.assertEqual(out["height"]["status"]["rejected"], 1)
        small = photo_summary(rows[:5], ["a"] * 5, np.zeros((5, 3)))
        self.assertNotIn("scored", small["height_weight"])

    def test_streaming_uses_allowlist_validates_before_write_and_ignores_links(self):
        raw = io.BytesIO()
        name = "images/Camera3_0000.jpg"
        data = b"named bytes"
        manifest = {name: hashlib.sha256(data).hexdigest()}
        with tarfile.open(fileobj=raw, mode="w:gz") as z:
            link = tarfile.TarInfo(name)
            link.type = tarfile.SYMTYPE
            link.linkname = "../unexpected"
            z.addfile(link)
            for filename in ("../unexpected", "images/other.jpg", name):
                item = tarfile.TarInfo(filename)
                item.size = len(data)
                z.addfile(item, io.BytesIO(data))
        with TemporaryDirectory() as root:
            folder = Path(root) / "test"
            folder.mkdir()
            with self.assertRaises(ValueError):
                fetch(io.BytesIO(raw.getvalue()), folder, {name: "0" * 64})
            self.assertFalse((folder / name).exists())
            self.assertFalse((Path(root) / "unexpected").exists())
            fetch(io.BytesIO(raw.getvalue()), folder, manifest)
            self.assertEqual((folder / name).read_bytes(), data)
            self.assertFalse((folder / "images/other.jpg").exists())
            self.assertEqual((folder / name).stat().st_mode & 0o777, 0o600)
            with (
                patch("gnm_perspective_studio.urlopen", side_effect=AssertionError("no downloads")),
                self.assertRaises(FileNotFoundError),
            ):
                source_data(folder, "T_swing", False)


if __name__ == "__main__":
    unittest.main()
