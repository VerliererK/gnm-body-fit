"""測試閉合截面、前後朝向、平移、同人配對與保留轉身。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import trimesh

import gnm_envelope as e
import gnm_web
from gnm_envelope_case import chart_data
from gnm_envelope_eval import compare, summarize
from gnm_turn_profile import score as score_turn
from gnm_turn_profile import summarize as summarize_turns
from gnm_turn_widths import held_out


def cylinder(radius=0.18, shift=0.0):
    transform = trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0])
    transform[:3, 3] = [shift, 0.85, 0]
    return trimesh.creation.cylinder(radius=radius, height=1.7, sections=48, transform=transform)


class EnvelopeTests(unittest.TestCase):
    def test_arm_separation(self):
        trunk = cylinder()
        self.assertFalse(
            np.isfinite(e.sections(trunk.vertices, trunk.faces, 1.7, reference=True)).any()
        )
        mesh = trimesh.util.concatenate((trunk, cylinder(0.04, -0.31), cylinder(0.055, 0.3)))
        values = e.sections(mesh.vertices, mesh.faces, 1.7, reference=True)
        np.testing.assert_allclose(values[:, 1:], 0.18, atol=1e-10)
        np.testing.assert_allclose(values[:, 0], 2 * 48 * 0.18 * np.sin(np.pi / 48))
        one_side = trimesh.util.concatenate((trunk, cylinder(0.04, 0.32), cylinder(0.04, 0.45)))
        values = e.sections(one_side.vertices, one_side.faces, 1.7, reference=True)
        self.assertTrue(np.isnan(values).all())

    def test_open_reference_cannot_be_closed_by_a_convex_hull(self):
        mesh = cylinder()
        v = mesh.vertices
        labels = np.ptp(v[mesh.faces, 1], axis=1) > 1.0
        drop = np.flatnonzero(labels)[0]
        faces = np.delete(mesh.faces, drop, axis=0)
        self.assertEqual(len(e.outlines(v, mesh.faces, 0.83)), 1)
        self.assertEqual(e.outlines(v, faces, 0.83), [])

    def test_sign_and_ambiguous_foot(self):
        pts = np.repeat(
            np.array([[0, 0, 0], [0, 0.03, 0.06], [0, 0.13, 0], [0, 1.7, 0]]), 20, axis=0
        )
        np.testing.assert_allclose(e.facing(pts, None), np.eye(2))
        pts[:, 2] *= -1
        np.testing.assert_allclose(e.facing(pts, None), -np.eye(2))
        pts[:, 2] *= 0.05
        self.assertIsNone(e.facing(pts, None))

    def test_common_shift_and_bending(self):
        a = np.zeros((2, 25))
        b = a.copy()
        b[:, 1:] += np.array([0.25, -0.33]) @ e.AXES
        np.testing.assert_allclose(e.score(a, b), 0.0, atol=1e-10)
        b[:, 1:] += np.array([[0.0, 0.01], [0.0, -0.01]]) @ e.AXES
        metrics = dict(zip(e.METRICS, e.score(a, b), strict=True))
        for k in ("width", "depth", "perimeter", "shape"):
            self.assertAlmostEqual(metrics[k], 0.0)
        for k in ("profile", "centre", "front", "back"):
            self.assertAlmostEqual(metrics[k], 10.0)
        b[:, 1:] += 0.003
        out = dict(zip(e.METRICS, e.score(a, b), strict=True))
        self.assertAlmostEqual(out["shape"], 3.0)
        self.assertAlmostEqual(out["depth"], 6.0)
        self.assertAlmostEqual(out["width"], 6.0)

    def test_same_levels_and_subject_weighting(self):
        ref = np.ones((19, 25))
        pred = np.ones((4, 19, 25))
        pred[2, :, 1:] += 0.01
        pred[1, 3] = np.nan
        raw = compare((pred, {"applied": True, "max_size_change_mm": 0.0009}), ref)
        self.assertNotEqual(raw["closed"][3], raw["common"][3])
        other = compare((np.ones_like(pred), {"applied": False}), ref)
        bad = compare((pred, {"applied": False}), np.full_like(ref, np.nan))
        self.assertNotIn("scores", bad)
        rows = summarize(["a", "a", "a", "b", "c", "d"], [raw, raw, raw, other, bad, None])
        self.assertEqual(rows["built"], 5)
        self.assertEqual(rows["scored_people"], 2)
        self.assertEqual(rows["scored_pairs"], 4)
        self.assertEqual(rows["used_by_level"][3], 1)
        self.assertAlmostEqual(rows["mae_mm"]["calibrated"]["profile"], 5.0)
        self.assertAlmostEqual(rows["calibrated_minus_refined"]["profile"]["mean_mm"], 5.0)
        self.assertEqual(rows["calibrated_minus_refined"]["profile"]["improved"], 1)
        self.assertFalse(e.eligible(np.arange(19) >= 5))
        self.assertFalse(e.eligible(np.arange(19) < 12))

    def test_one_offset_preserves_front_back_depth_and_curvature(self):
        ref = np.ones((3, 25))
        pred = ref.copy()
        pred[:, 1:] += np.array([0.11, 0.27]) @ e.AXES
        pred[0, 1:] += 0.01 * e.AXES[1]
        pred[1, 1:] -= 0.01 * e.AXES[1]
        pred[2, 1:] += 0.022
        sample = chart_data(ref, {"calibrated": pred})
        a, b = np.array(sample["scan"]), np.array(sample["calibrated"])
        np.testing.assert_allclose(b[:, 0] - a[:, 0], [10, -10, 22])
        np.testing.assert_allclose(b[:, 1] - a[:, 1], [10, -10, -22])
        np.testing.assert_allclose(b[:, 0] - b[:, 1], b[:, 2])

    def test_public_profile_chart_has_reproducible_errors_and_valid_digest(self):
        path = gnm_web.ENVELOPE_PAGE
        if not path.is_file():
            self.skipTest("未附 HSRD-100 互動對照圖。")
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        meta = json.loads(raw.split(b"const data=", 1)[1].split(b";\nconst $=", 1)[0])
        self.assertEqual(
            meta["study"], json.loads(path.with_name("envelope_hsrd.json").read_bytes())
        )
        for mode, group in meta["curves"].items():
            target = np.asarray(group["scan"])
            self.assertEqual(target.shape, (16, 5))
            for key in ("calibrated", "refined"):
                series = np.asarray(group[key])
                np.testing.assert_allclose(
                    series[:, 0] - series[:, 1], series[:, 2], atol=2e-6, rtol=0
                )
                truth = meta["study"]["results"][mode]["mae_mm"][key]
                for i, field in enumerate(("front", "back", "depth", "width", "perimeter")):
                    self.assertAlmostEqual(
                        abs(series[:, i] - target[:, i]).mean(), truth[field], places=5
                    )
        client = gnm_web.create_app(research_pages=True).test_client()
        for url in ("/envelope", "/envelope.html"):
            with client.get(url) as response:
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.data == raw)
                self.assertIn("script-src 'sha256-", response.headers["Content-Security-Policy"])
        with TemporaryDirectory() as folder:
            bad = Path(folder) / "invalid.html"
            bad.write_bytes(raw + b"<script>bad()</script>")
            with patch.object(gnm_web, "ENVELOPE_PAGE", bad):
                self.assertEqual(client.get("/envelope").status_code, 404)

    def test_turns_exclude_current_capture(self):
        sensor = np.repeat(np.arange(19)[:, None], 2, axis=1).astype(float)
        model = sensor + np.array([200.0, -190.0])
        np.testing.assert_allclose(score_turn(model, sensor), 0.0, atol=1e-10)
        trials = np.stack([sensor] * 5)
        trials[2] += 234.0
        np.testing.assert_array_equal(held_out(trials, 2, separate=True), sensor)
        trials[:2, 0, :] = np.nan
        trials[-1, 0, :] = np.nan
        self.assertTrue(np.isnan(held_out(trials, 2, separate=True)[0]).all())
        empty = np.full((4, 19, 25), np.nan)
        with self.assertRaises(ValueError):
            summarize_turns([{k: ((empty, {"applied": False}), sensor) for k in range(4)}])
        full = np.ones_like(empty)
        observed = {k: ((full, {"applied": False}), sensor) for k in range(5)}
        row = summarize_turns([observed])
        self.assertEqual((row["scored_people"], row["scored_turns"]), (1, 5))
        self.assertEqual(row["applied_turns"], 0)
