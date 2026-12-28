"""驗證局部導數、尺寸保留、匯出與拒絕細修的條件。"""

import base64
import io
import json
import sys
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image

import gnm_refine as r
from gnm_export import export_files
from gnm_labels import LABELS
from gnm_measure import horizontal, measure
from gnm_model import body
from gnm_observations import observe
from gnm_photo_fit import main as cli
from gnm_photos import from_mask
from gnm_pipeline import reconstruct
from gnm_refine_eval import reading
from gnm_simulation import synthetic_case
from gnm_solver import Problem, profile_edges
from gnm_web import create_app


class SideFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = body()
        cls.views, measurements, cls.weight, _, _ = synthetic_case(7500000, "guided")
        cls.h = measurements["height"] * 100
        cls.obs = observe(*(v.profile for v in cls.views))
        cls.raw = reconstruct(*cls.views, cls.h, cls.weight)
        cls.new = reconstruct(*cls.views, cls.h, cls.weight, refine_side=True)

    def test_unrequested_refinement_is_inert(self):
        self.assertIsNone(self.raw.refinement)
        files = export_files(self.raw, include_viewer=False)
        self.assertNotIn("side_refinement", json.loads(files["measurements.json"])["diagnostics"])
        with self.assertRaisesRegex(ValueError, "分開試算"):
            reconstruct(*self.views, self.h, perspective=True, refine_side=True)

    def test_preserves_all_sizes_on_measured_mesh(self):
        original, refined = self.raw.fit, self.new.fit
        info = self.new.refinement
        self.assertTrue(info["applied"])
        self.assertGreaterEqual(info["side_rows"], 8)
        self.assertLess(info["midpoint_residual_mm"][1], info["midpoint_residual_mm"][0])
        self.assertGreater(info["max_vertex_change_mm"], 0.01)
        self.assertLessEqual(info["max_vertex_change_mm"], 15.0)
        self.assertGreater(np.linalg.norm(refined.x - original.x), 0.01)
        np.testing.assert_array_equal(original.cameras, refined.cameras)
        self.assertEqual(self.raw.constraints, self.new.constraints)
        self.assertEqual(self.raw.calibration_sha256, self.new.calibration_sha256)
        actual, lines = measure(self.b, refined.vertices, refined.joints)
        self.assertEqual(len(actual), 19)
        self.assertEqual(set(LABELS), set(actual))
        for name, x in actual.items():
            self.assertEqual(x, refined.measurements[name])
            self.assertLessEqual(abs(x - original.measurements[name]), r.TOLERANCE)
        for key, line in lines.items():
            np.testing.assert_array_equal(line.path, refined.tapes[key].path)
        self.assertAlmostEqual(actual["height"] * 100, self.h, 4)

    def test_refined_mesh_still_uses_native_gnm_parameters(self):
        out = export_files(self.new)
        with np.load(io.BytesIO(out["parameters.npz"]), allow_pickle=False) as params:
            world = (
                self.b.g(identity=params["identity"], rotations=params["rotations"])
                + params["translation_m"]
            )
        np.testing.assert_allclose(world, self.new.fit.vertices, atol=3e-6)
        meta = json.loads(out["measurements.json"])["diagnostics"]
        self.assertEqual(meta["side_refinement"], self.new.refinement)
        self.assertIn(r.APPLIED, meta["capture_advice"])
        self.assertIn("mean_absolute_change_cm", meta["weight_check"])
        self.assertIn(r.APPLIED, out["viewer.html"].decode())

    def test_diagnostics_match_fresh_measurement_at_shared_heights(self):
        detail = self.new.refinement
        values = reading(self.raw.fit, self.new.fit)
        self.assertAlmostEqual(values[0], detail["max_size_change_mm"])
        self.assertLessEqual(values[1], values[2])
        self.assertAlmostEqual(values[2], detail["max_ruler_change_mm"])
        self.assertAlmostEqual(values[3], detail["max_site_shift_mm"])

    def test_cli_and_http_outputs_match_and_bad_options_fail(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            args = [
                "gnm_photo_fit.py",
                "--refine-side",
                "--height-cm",
                str(self.h),
                "--weight-kg",
                str(self.weight),
                "--name",
                "trial",
            ]
            images = {}
            for key, view in zip(("front", "side"), self.views, strict=True):
                source = folder / ("private_" + key + ".png")
                Image.fromarray(view.mask).save(source)
                args.extend(["--" + key, str(source)])
                images[key] = source.read_bytes()
            for option in ("--perspective", "--geometry-only"):
                with (
                    patch.object(sys, "argv", [*args, option]),
                    patch("gnm_photo_fit.save_run") as save,
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as exit_status,
                ):
                    cli()
                self.assertEqual(exit_status.exception.code, 2)
                save.assert_not_called()
            output = io.StringIO()
            with (
                patch.object(sys, "argv", args),
                patch("gnm_photo_fit.output_dir", return_value=folder),
                redirect_stdout(output),
            ):
                cli()
            self.assertIn(r.APPLIED, output.getvalue())
            client = create_app().test_client()

            def fit(**fields):
                imgs = {
                    k: (io.BytesIO(data), "private_" + k + ".png") for k, data in images.items()
                }
                return client.post(
                    "/api/fit",
                    data={"height": str(self.h), "weight": str(self.weight), **fields, **imgs},
                    headers={"X-GNM-Client": "1", "Origin": "http://localhost"},
                )

            bad = fit(refine_side="true", perspective="true")
            self.assertEqual(bad.status_code, 400)
            self.assertIn("分開試算", bad.json["error"])
            result = fit(refine_side="true")
            self.assertEqual(result.status_code, 200)
            data = result.json
            self.assertFalse(data["can_refine"])
            self.assertTrue(data["data"]["diagnostics"]["side_refinement"]["applied"])
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(data["zip"]))) as archive:
                self.assertEqual(len(archive.namelist()), 10)
                for name in archive.namelist():
                    self.assertTrue(
                        archive.read(name) == (folder / "trial" / name).read_bytes(), name
                    )
                self.assertNotIn(b"private_side", archive.read("measurements.json"))
                self.assertNotIn(b"private_front", archive.read("viewer.html"))
            flags = {"side_source": "edited", "side_multiple": "true"}
            original = fit(**flags).json
            self.assertFalse(original["can_refine"])
            kept = fit(**flags, refine_side="true").json
            self.assertEqual(kept["glb"], original["glb"])
            self.assertEqual(kept["data"]["measurements_cm"], original["data"]["measurements_cm"])
            diag = kept["data"]["diagnostics"]
            self.assertFalse(diag["side_refinement"]["applied"])
            self.assertIn(r.INELIGIBLE, diag["capture_advice"])

    def test_fail_closed(self):
        for flag in (
            "raised",
            "side_pose",
            "order",
            "side_cropped",
            "side_multiple",
            "limit",
            "side_gap",
        ):
            f = replace(self.raw.fit, flags=[flag])
            kept, info = r.refine(self.obs, f)
            self.assertIs(kept, f)
            self.assertFalse(info["applied"])
        profile = self.obs.side
        for view in (
            replace(profile, facing=-profile.facing),
            replace(profile, height_px=249),
            replace(profile, count=np.full_like(profile.count, 2)),
        ):
            self.assertFalse(r.usable(replace(self.obs, side=view), self.raw.fit))
        self.assertIsNone(r.candidate(self.raw.fit, np.full(self.b.n, np.nan)))
        self.assertIsNone(r.candidate(self.raw.fit, np.full(self.b.n, 20.0)))
        with patch("gnm_refine.step", side_effect=np.linalg.LinAlgError("singular")):
            base, detail = r.refine(self.obs, self.raw.fit)
            self.assertIs(base, self.raw.fit)
            self.assertFalse(detail["applied"])
        with patch("gnm_refine.step", return_value=np.zeros(self.b.n)):
            base, detail = r.refine(self.obs, self.raw.fit)
            self.assertIs(base, self.raw.fit)
            self.assertFalse(detail["applied"])

    def test_fixed_height_and_site_movement_guard(self):
        raw = self.raw.fit
        detail = self.new.refinement
        self.assertLessEqual(detail["max_ruler_change_mm"], 5)
        self.assertLessEqual(detail["max_site_shift_mm"], 10)
        self.assertEqual(detail["ruler_levels"], 17)
        moved = raw.tapes.copy()
        line = raw.tapes["hip"]
        moved["hip"] = replace(line, path=line.path + np.array([0.0, 0.011, 0.0]))
        self.assertIsNone(r.stability(raw, replace(raw, tapes=moved)))
        widened = raw.vertices.copy()
        widened[:, 0] *= 1.12
        self.assertIsNone(r.stability(raw, replace(raw, vertices=widened)))
        with patch("gnm_refine.stability", return_value=None) as verify:
            kept, info = r.refine(self.obs, raw)
            self.assertIs(kept, raw)
            self.assertFalse(info["applied"])
            self.assertEqual(verify.call_count, 3)
        stability = r.stability

        def block_initial(a, b):
            if np.linalg.norm(a.x - b.x) > 0.75 * np.linalg.norm(raw.x - self.new.fit.x):
                return None
            return stability(a, b)

        with patch("gnm_refine.stability", side_effect=block_initial):
            _, info = r.refine(self.obs, raw)
            self.assertTrue(info["applied"])
            self.assertEqual(info["step_scale"], 0.5)

    def test_reversed_direction_uses_a_consistent_coordinate(self):
        reversed_profile = from_mask(self.views[1].mask[:, ::-1]).profile
        self.assertEqual(reversed_profile.facing, -self.obs.side.facing)
        obs = replace(self.obs, side=reversed_profile)
        f = self.raw.fit
        problem = Problem(self.obs, f.measurements["height"])
        target = r.contour(f, self.obs, problem, gradient=False)
        mirrored = r.contour(f, obs, problem, gradient=False)
        np.testing.assert_allclose(mirrored, target, atol=1e-9)

    def test_measurement_and_camera_jacobians(self):
        fit = self.raw.fit
        v, j = fit.vertices, fit.joints
        d = np.random.default_rng(95).normal(size=self.b.n)
        d /= np.linalg.norm(d)
        dv, dj = self.b.jac_v @ d, self.b.jac_j @ d
        eps = 1.0e-6
        keys, jac = r.gradients(fit)
        self.assertEqual(len(keys), 18)

        def sizes(t):
            a, _ = measure(self.b, v + t * dv, j + t * dj)
            return np.array([a[key] for key in keys])

        numeric = (sizes(eps) - sizes(-eps)) / (2 * eps)
        np.testing.assert_allclose(jac @ d, numeric, atol=4.0e-7)
        vertices = v.copy()
        vertices[:, 1] -= self.h / 200
        edges = self.b.edges["torso"]
        y = np.linspace(0.06, 0.37, 12)
        *_, mid, jmid = profile_edges(vertices, self.b.jac_v, edges, y, 2, 3.5, centres=True)

        def centres(t):
            _, a, b = profile_edges(vertices + t * dv, None, edges, y, 2, 3.5, bounds_only=True)
            return (a + b) / 2

        np.testing.assert_allclose(mid, centres(0))
        np.testing.assert_allclose(jmid @ d, (centres(eps) - centres(-eps)) / (2 * eps), atol=5e-8)

    def test_shape_penalty_ignores_a_horizontal_translation(self):
        b, fit = self.b, self.raw.fit
        y = fit.vertices[:, 1]
        floor = b.jac_v[y.argmin(), 1]
        level = 0.61 * np.ptp(y)
        direction = np.random.default_rng(841).normal(size=b.n)
        direction /= np.linalg.norm(direction)
        delta = b.jac_v @ direction
        sec = horizontal(fit.vertices, b.edges["torso"], level, floor)
        analytic = r.shape_penalty(sec) @ direction
        theta = np.arange(12) * np.pi / 6
        axes = np.stack([np.cos(theta), np.sin(theta)])

        def interp(t):
            changed = fit.vertices + t * delta
            changed[:, 2] += t * 0.27
            z = horizontal(changed, b.edges["torso"], level + changed[:, 1].min(), floor)
            support = (z.points[:, [0, 2]] @ axes).max(0)
            return support - axes.T @ (axes @ support) / 6

        eps = 1.0e-6
        numeric = (interp(eps) - interp(-eps)) / (2 * eps)
        np.testing.assert_allclose(analytic, numeric, atol=2.0e-7)
