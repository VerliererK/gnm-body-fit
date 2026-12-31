"""研究分支的投影、標準姿勢回量與每人等權的配對指標。"""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import trimesh
from threadpoolctl import threadpool_limits

import pose_nomo_check as nomo_check
import pose_section_check as section_check
import pose_span_check as span_check
from gnm_measure import measure, torso_at
from gnm_model import body
from gnm_observations import observe
from gnm_perspective import Warp
from gnm_photos import LEVELS
from gnm_pipeline import reconstruct as published
from gnm_predict import load_models
from gnm_solver import Problem, profile_edges
from pose_sintef_check import summarize as tape_summary
from pose_study import contours, estimator, freeze, predict, scan_sections
from pose_study.analysis.headroom import feasible
from pose_study.analysis.views import effects
from pose_study.data import partition
from pose_study.evaluate import diagnostic
from pose_study.geometry.experiment import _render
from pose_study.geometry.projection import GUIDE, Pose, PosedProblem, Projection
from pose_study.metrics import compare
from pose_study.recipes import CONFIGS
from pose_study.sequence import (
    channels,
    coordinates,
    predict_sequence,
    register,
)
from pose_study.training.partners import pair_indices
from pose_study.validation import fallback
from pose_verify import check_output, check_summary


def example_profiles():
    values = np.stack(
        [
            0.145 + 0.03 * np.sin(7 * LEVELS),
            0.19 + 0.01 * LEVELS,
            0.2 + 0.02 * LEVELS,
            0.015 * np.sin(11 * LEVELS),
            np.ones_like(LEVELS),
        ]
    )
    return np.stack([values, values * 0.93])[None].repeat(3, axis=0)


def parameters():
    """A small deterministic export with the same layout as the trained weights."""
    rng = np.random.default_rng(103)
    width = 4
    outputs = 12
    params = {
        "mean": np.zeros(14),
        "std": np.ones(14),
        "m_mean": np.zeros(2),
        "m_std": np.ones(2),
        "unit": np.arange(1.0, 13.0),
        "trend": rng.normal(size=(6, 12)),
        "blocks": 1,
        "kernel": 4,
    }
    read = 48 * width + 2
    for name, n, m in (
        ("seq.0.proj", 14 * 4 + 2, width),
        ("dense", read, 8),
        ("head", 8, outputs),
        ("skip", read, outputs),
    ):
        params[name + ".weight"] = rng.normal(0, 0.2, (m, n))
        params[name + ".bias"] = rng.normal(0, 0.2, m)
    return params


class PoseStudyTest(unittest.TestCase):
    def test_convex_mixing_bound_distinguishes_site_specific_selection(self):
        # A common interpolation can cancel opposite errors in case two,
        # but cannot simultaneously get below 3 in both sites of case three.
        error = np.array(
            [
                [[3.0, -3.0, 1.0], [4.0, 3.0, 0.0]],
                [[4.0, 0.0, -4.0], [-4.0, 0.0, 4.0]],
                [[7.0, 0.0, 0.0], [0.0, 7.0, 0.0]],
                [[3.1, 0.0, 0.0], [4.0, 0.0, 0.0]],
            ]
        )
        single, shared, independent = feasible(error)
        np.testing.assert_array_equal(single, [1, 0, 0, 0])
        np.testing.assert_array_equal(shared, [1, 1, 0, 0])
        np.testing.assert_array_equal(independent, [1, 1, 1, 0])

    def test_subject_partitions_are_exhaustive_and_keep_all_repeats_together(self):
        ids = np.repeat(np.arange(2018), 1 + np.arange(2018) % 8)
        np.random.default_rng(400).shuffle(ids)
        pool, dev = partition(ids, "dev")
        self.assertEqual(len(set(ids[dev])), 400)
        self.assertFalse(set(ids[pool]) & set(ids[dev]))
        counts = np.zeros(len(ids), int)
        for i in range(4):
            train, hold = partition(ids, f"fold-{i}")
            self.assertFalse(set(ids[train]) & set(ids[hold]))
            np.testing.assert_array_equal(train | hold, pool)
            counts += hold
        np.testing.assert_array_equal(counts, pool)
        full, empty = partition(ids, "full")
        self.assertTrue(full.all() and not empty.any())

    def test_convex_minimax_handles_repeated_predictions_at_the_threshold(self):
        # Equal mixing puts the first case exactly on the inclusive boundary.
        error = np.array([[[6.0, 0, 0], [0, 6.0, 0]], [[6.001, 0, 0], [0, 6.001, 0]]])
        _, shared, independent = feasible(np.repeat(error, 4, axis=1))
        np.testing.assert_array_equal(shared, [1, 0])
        np.testing.assert_array_equal(independent, [1, 1])

    def test_one_view_substitution_is_balanced_and_stays_within_person(self):
        ids = np.array([3, 2, 3, 2, 1, 8, 2, 8, 2])
        partner = pair_indices(ids, np.random.default_rng(9))
        np.testing.assert_array_equal(ids[partner], ids)
        np.testing.assert_array_equal(np.sort(partner), np.arange(len(ids)))
        np.testing.assert_array_equal(partner == np.arange(len(ids)), ids == 1)

    def test_front_and_side_contrasts_use_both_original_photos(self):
        # 2 cm due to the front, 3 cm due to the side, 0.5 cm interaction.
        values = np.array([90.0, 93.0, 92.0, 95.5])[:, None, None] * np.ones((1, 1, 3))
        stats = effects(values)
        self.assertEqual(stats["front_cm"][0], 2.25)
        self.assertEqual(stats["side_cm"][0], 3.25)
        self.assertEqual(stats["original_pair_change_cm"][0], 5.5)
        self.assertEqual(stats["interaction_contrast_cm"][0], 0.5)

    def test_inverse_perspective_separately_in_each_view(self):
        p = example_profiles()
        p[:, :, 4] = np.where((LEVELS > 0.13) & (LEVELS < 0.62), 3.0, 1.0)
        before = p.copy()
        q = np.array([[0.20, -0.11], [0.0, 0.0], [-0.17, 0.22]])
        with patch.object(contours, "perspective", return_value=q):
            rectified = contours.correct(p, {})
        for i, j in np.ndindex(q.shape):
            warp = Warp(np.cos(q[i, j] / 0.77), q[i, j])
            reference = contours.pack(warp.rectify(contours.unpack(p[i, j], 1)))
            np.testing.assert_allclose(rectified[i, j], reference, atol=1.0e-8)
        np.testing.assert_array_equal(p, before)

    def test_monotone_interpolation_preserves_endpoints_and_separates_views(self):
        # Opposite limiting offsets in the two views. All channels of one
        # view should move in unison, in *unstandardized* coordinates.
        knots = [0, 16, 33, 43, 52, 61, 69, 78, 87, 95]
        levels = np.arange(96)
        basis = np.stack([np.interp(levels, knots, v) for v in np.eye(10)[1:-1]])
        view = np.array([0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 1, 1, 0, 1])
        par = {
            "warp.basis": basis,
            "warp.view": view,
            "warp.offset.weight": np.zeros((16, 242)),
            "warp.offset.bias": np.tile([5.0, -5.0], 8),
            "mean": levels[:, None] * 0.05,
            "std": 1.0 + levels[:, None] * 0.01,
        }
        for k, a, b in ((0, 86, 24), (1, 98, 24), (2, 98, 20)):
            par[f"warp.layers.{k}.proj.weight"] = np.zeros((b, a))
            par[f"warp.layers.{k}.proj.bias"] = np.zeros(b)
        x = np.zeros((2, 96, 14))
        m = np.zeros((2, 2))
        grid = coordinates(par, x, m)
        self.assertGreater(np.diff(grid, axis=1).min(), 0.0)
        np.testing.assert_array_equal(grid[:, 0], np.zeros((2, 2)))
        np.testing.assert_array_equal(grid[:, -1], np.full((2, 2), 95.0))
        par["warp.offset.bias"][8:] *= -1
        result = register(par, x, m) * par["std"] + par["mean"]
        expected = np.interp(levels, knots, np.r_[0.0, np.tile([1.0, -1.0], 4), 0.0])
        signed = 3.45 * np.tanh(5.0) * expected[:, None] * (1 - 2 * view)
        np.testing.assert_allclose(result[0], 0.05 * (levels[:, None] + signed), atol=1.0e-8)
        np.testing.assert_allclose(result[0], result[1])

    def test_numpy_single_and_batch_and_weight_isolation(self):
        p = example_profiles()
        f = np.ones((3, 2))
        h = np.array([161.0, 176.0, 182.0])
        w = np.array([56.0, 73.0, 91.0])
        a = channels(p, f, h, w)
        h_only = channels(p, f, h, None)
        self.assertFalse(np.array_equal(h_only[1], a[1]))
        for mode, seq in enumerate((h_only, a)):
            members = estimator.SELECTED[mode].members
            self.assertTrue(all(CONFIGS[key].mode == mode for key in members))
            params = {key: parameters() for key in members}
            raw = np.full((len(h), 12), 70.0)
            mass = w if mode else None
            batch = estimator.branch(params, mode, raw, p, f, h, mass)
            net = predict_sequence(params[members[0]], *seq)
            alpha = estimator.SELECTED[mode].aligned_weight
            np.testing.assert_allclose(batch, raw * (1 - alpha) + alpha * net)
            for i in range(len(h)):
                j = slice(i, i + 1)
                single = estimator.branch(
                    params, mode, raw[j], p[j], f[j], h[j], w[j] if mode else None
                )
                np.testing.assert_allclose(single[0], batch[i])

    def test_averages_all_weighted_members_before_blending(self):
        spec = estimator.SELECTED[1]
        base = np.full((3, 12), 80.0)
        a, b, c = spec.members
        value = estimator.combine(base, {a: base + 3, b: base - 1, c: base + 1}, spec)
        np.testing.assert_allclose(value, base + spec.aligned_weight)

    def test_rejected_correction_falls_back_for_the_complete_photo(self):
        raw = np.full((3, 12), 80.0)
        estimate = raw + 4.0
        estimate[1, 7] = np.nan
        result = fallback(raw, estimate, np.array([False, True, True]))
        np.testing.assert_array_equal(raw[:2], result[:2])
        np.testing.assert_array_equal(estimate[2], result[2])
        with threadpool_limits(limits=1, user_api="blas"):
            views, h, w, _, _ = _render(1000, "guided")
            with (
                patch.object(estimator, "load", return_value=object()),
                patch.object(estimator, "estimate", side_effect=ValueError("invalid")),
                patch.object(estimator, "reference") as original,
            ):
                result = estimator.reconstruct(*views, 100 * h, w)
                self.assertIs(result, original.return_value)
                self.assertEqual(original.call_args.args[-1], "calibration")
            with (
                patch.object(estimator, "load", return_value=object()),
                patch.object(estimator, "estimate", return_value=({"chest": 0.98}, None, None)),
                patch.object(estimator, "solve", side_effect=ValueError("fit failed")),
                patch.object(estimator, "reference") as original,
            ):
                result = estimator.reconstruct(*views, 100 * h, w)
                self.assertIs(result, original.return_value)
                self.assertEqual(original.call_args.args[-1], "fit")

    def test_raised_arms_retain_geometric_fallback_in_both_arms(self):
        obs = SimpleNamespace(flags=["raised"], validate_pair=lambda: None)
        view = SimpleNamespace(profile=None)
        with (
            patch.object(estimator, "load", return_value=object()),
            patch.object(estimator, "observe", return_value=obs),
            patch.object(estimator, "estimate") as calibration,
            patch.object(estimator, "solve") as solve,
        ):
            for reference in (True, False):
                estimator.reconstruct(view, view, 175.0, 63.0, baseline=reference)
                solve.assert_called_with(obs, 175.0, 63.0, {}, None, "raised")
            calibration.assert_not_called()

    def test_common_shift_bound_and_paired_transitions(self):
        people = np.array([0, 0, 1, 2])
        y = np.full((4, 3), 80.0)
        before = y + np.array([[3, -3, 0], [4, 0, 0], [0, 0, 0], [0, 0, 0]])
        after = y + np.array([[3, -3, 0], [1, 1, 1], [3.01, -3, 1], [np.nan] * 3])
        runs = [SimpleNamespace(flags=[])] * 4
        rows = [SimpleNamespace(height=170.0, weight=65.0)] * 4
        result = diagnostic(people, y, before, after, runs, rows)
        self.assertEqual(
            result["transitions_pct"],
            {"both_pass": 25.0, "gain": 25.0, "loss": 50.0, "both_miss": 0.0},
        )
        self.assertEqual(result["candidate"]["signed_error_span_over_6_pct"], 50.0)
        self.assertEqual(result["baseline"]["signed_error_span_over_6_pct"], 0.0)

    def test_reported_gaps_and_camera_strata_recover_the_overall_denominator(self):
        # Each person has both small- and large-tilt images, in different ratios.
        ids = np.repeat(np.arange(20), np.tile([2, 4], 10))
        n = len(ids)
        q = np.zeros(n)
        q[np.unique(ids, return_index=True)[1]] = 0.10
        gaps = {"height": np.where(ids < 10, -3.0, 2.9), "mass": np.zeros(n)}
        gaps["mass"][ids == 0] = 4.0
        y = np.full((n, 3), 90.0)
        pred = y + np.where(q[:, None] >= 0.10, 3.1, 3.0)
        result = diagnostic(
            ids,
            y,
            y,
            pred,
            [SimpleNamespace(flags=[])] * n,
            [SimpleNamespace(height=170, weight=65)] * n,
            gaps=gaps,
            max_q=q,
        )
        self.assertEqual(result["height"]["at_least_3_pct"], 50.0)
        self.assertEqual(result["mass"]["at_least_3_pct"], 5.0)
        self.assertEqual(result["perspective_at_least_0.10"]["share_pct"], 37.5)
        for a, b in [
            ("both_gaps_below_3", "either_gap_at_least_3"),
            ("perspective_below_0.10", "perspective_at_least_0.10"),
        ]:
            self.assertEqual(result[a]["share_pct"] + result[b]["share_pct"], 100.0)
            self.assertEqual(
                sum(result[k]["candidate"]["contribution_to_miss_pp"] for k in (a, b)), 37.5
            )

    def test_retake_outcomes_do_not_count_cancelling_or_moved_errors_as_persistent(self):
        ids = np.array([0, 0, 0, 0, 1, 1, 2, 2])
        labels = np.full((8, 3), 90.0)
        pred = labels + np.array(
            [
                [4, 0, 0],
                [5, 0, 0],
                [4, 0, 0],
                [-4, 0, 0],
                [0, 3, 0],
                [0, -3, 0],
                [0, 6, 0],
                [0, 0, 5],
            ]
        )
        trials = np.arange(8).reshape(-1, 2)
        result = compare(ids, labels, labels, pred, trials)["retakes"]
        self.assertEqual(result["paired_labeled_people"], 3)
        outcomes = result["outcomes"]["candidate"]
        self.assertAlmostEqual(outcomes["both_pass_pct"], 100.0 / 3.0)
        self.assertAlmostEqual(outcomes["both_miss_pct"], 200.0 / 3.0)
        self.assertAlmostEqual(outcomes["same_site_and_sign_miss_pct"], 100.0 / 6.0)
        self.assertAlmostEqual(outcomes["any_change_over_6_pct"], 100.0 / 6.0)

    def test_scale_conflict_requires_both_regions_in_the_same_direction(self):
        hw = np.full((6, 12), 80.0)
        h = hw.copy()
        h[0, :3] *= 1.35
        h[1, 3:9] *= 1.35
        h[2, :3] *= 1.35
        h[2, 3:9] *= 0.65
        h[3, :9] *= np.exp(np.mean(estimator.SCALE_LIMITS))
        h[4, :9] *= 1.3
        h[5, :9] *= 0.7
        cues = np.array([[0.3, 0.3, 0.2]] * 5 + [[-0.3, -0.3, 0.2]])
        actual, share = estimator.reconcile(h, hw, cues)
        np.testing.assert_allclose(share.ravel(), [0.0, 0.0, 0.0, 0.5, 1.0, 1.0])
        np.testing.assert_allclose(actual[:3], hw[:3])
        np.testing.assert_allclose(actual[3], (hw[3] + h[3]) / 2)
        np.testing.assert_allclose(actual[4:], h[4:])

    def test_weight_change_needs_independent_views_and_a_complete_head(self):
        profiles = example_profiles()
        profiles[:, :, 1] = np.array([0.35, 0.24])[None, :, None]
        profiles[:, :, 0, -1] = 0.03
        profiles[1, 1, 1] = 0.08
        profiles[2, 0, 0, -1] = profiles[2, 0, 0, 190]
        cues = estimator.scale_cues(profiles, np.full(3, 170.0), np.full(3, 70.0))
        hw = np.full((3, 12), 80.0)
        height = hw * 1.35
        pred, share = estimator.reconcile(height, hw, cues)
        np.testing.assert_array_equal(share.ravel(), [1.0, 0.0, 0.0])
        np.testing.assert_allclose(pred[0], height[0])
        np.testing.assert_allclose(pred[1:], hw[1:])

    def test_manifest_does_not_allow_modified_weights_or_scoring(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(freeze, "directory", return_value=Path(tmp)),
            patch.object(freeze, "stage", return_value=Path(tmp)),
            patch.object(freeze, "bundle"),
            redirect_stdout(StringIO()),
        ):
            model = Path(tmp) / "candidate.npz"
            model.write_bytes(b"research")
            with self.assertRaises(ValueError):
                freeze.verify()
            freeze.freeze()
            self.assertEqual(len(freeze.verify()), 64)
            with (
                patch.dict(freeze.SPLITS, testB=[50, 100]),
                self.assertRaisesRegex(ValueError, "splits"),
            ):
                freeze.verify()
            with (
                patch.object(freeze, "runtime", return_value={"numpy": "changed"}),
                self.assertRaisesRegex(ValueError, "runtime"),
            ):
                freeze.verify()
            model.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "candidate_sha256"):
                freeze.verify()

    def test_prediction_by_default_does_not_save_or_return_private_input_metadata(self):
        fit = SimpleNamespace(measurements={"chest": 0.93, "waist": 0.71, "hip": 0.96}, flags=[])
        with (
            patch.object(freeze, "verify", return_value="manifest"),
            patch.object(predict, "read_view"),
            patch.object(estimator, "reconstruct", return_value=estimator.Result(fit, {})),
            patch.object(estimator, "load", return_value=SimpleNamespace(digest="model")),
            patch("gnm_photo_fit.save_run") as save,
        ):
            payload = predict.run(Path("private-front.png"), Path("private-side.png"), 175.4, 63.1)
            save.assert_not_called()
            result = json.loads(payload)
            self.assertEqual(result["measurements"], {"chest": 93, "waist": 71, "hip": 96})
            self.assertEqual(result["mode"], "height_weight")
            for value in ("private", "175.4", "63.1"):
                self.assertNotIn(value, payload)

    def test_mass_is_removed_from_fit_only_on_full_fallback(self):
        fit = SimpleNamespace(measurements={}, flags=[])
        with patch.object(estimator, "fit", return_value=fit) as solver:
            for reason, kg in (("weight_discounted", 64.0), ("weight_ignored", None)):
                fit.flags.clear()
                result = estimator.solve("observation", 165.0, 64.0, {}, None, reason)
                solver.assert_called_with("observation", 1.65, kg, {})
                self.assertEqual(result.fit.flags, ["weight"])
                self.assertEqual(result.fallback, reason)

    def test_reference_matches_published_path_offline_with_and_without_weight(self):
        with (
            threadpool_limits(limits=1, user_api="blas"),
            patch("socket.socket.connect", side_effect=AssertionError("offline")),
        ):
            views, h, mass, _, _ = _render(1000, "guided")
            model = SimpleNamespace(baseline=load_models())
            with patch.object(estimator, "load", return_value=model):
                for w in (None, mass):
                    current = published(*views, 100 * h, w)
                    control = estimator.reconstruct(*views, 100 * h, w, baseline=True)
                    self.assertEqual(current.constraints, control.constraints)
                    self.assertEqual(current.fit.flags, control.fit.flags)
                    np.testing.assert_array_equal(current.fit.x, control.fit.x)
                    np.testing.assert_array_equal(current.fit.vertices, control.fit.vertices)

    def test_posed_basis_matches_gnm_and_canonical_measurement(self):
        b = body()
        pose = Pose(21, 2, 5, -11, 14)
        with threadpool_limits(limits=1, user_api="blas"):
            camera = Projection(pose)
            rotations = b.g.world_aligned_to_bone_aligned_rotations(
                pose.rotations(b).astype(np.float32)
            )
            for seed in (304, 305):
                x = np.random.default_rng(seed).normal(size=b.n) * 0.65
                v = b.g(identity=(x @ b.mapping).astype(np.float32), rotations=rotations)
                np.testing.assert_allclose(camera.vertices(x), v[camera.ids], atol=2e-6)
            views, h, w, _, _ = _render(1000, "limbs")
            obs = observe(*(v.profile for v in views))
            zero = PosedProblem(obs, h, w, {}, (Pose(), Pose())).solve(3)
            original = Problem(obs, h, w).solve(3)
            np.testing.assert_array_equal(zero.x, original.x)
            fit = PosedProblem(obs, h, w, {}, GUIDE).solve(3)
            self.assertGreater(np.linalg.norm(fit.x - zero.x), 1e-5)
            canonical, _ = measure(b, b.vertices(fit.x), b.skeleton(fit.x))
            for key in ("chest", "waist", "hip"):
                self.assertAlmostEqual(canonical[key], fit.measurements[key], places=9)

    def test_tape_comparison_keeps_matting_and_method_effects_separate(self):
        def run(error):
            if error is None:
                return [np.nan] * 3, "fit", None
            return [80 + error] * 3, None, None

        def pair(person, mask, grayscale):
            return person, {
                source: {"baseline": run(a), "candidate": run(b)}
                for source, (a, b) in (("mask", mask), ("grayscale", grayscale))
            }

        rows = [
            pair("a", (0, 1), (2, 4)),
            pair("a", (3, 5), (7, 4)),
            pair("b", (6, 1), (3, None)),
        ]
        labels = {s: {"chest": 80, "waist": 80, "hip": 80} for s in ("a", "b")}
        report = tape_summary(rows, labels)
        self.assertEqual(report["mask"]["metrics"]["pass_pct"]["delta"], 25)
        self.assertEqual(report["grayscale"]["paired"], {"people": 1, "pairs": 2})
        self.assertEqual(report["grayscale"]["candidate_notes"]["failures"], {"fit": 1})
        change = report["grayscale_minus_mask"]
        self.assertEqual(change["baseline"]["metrics"]["pass_pct"]["delta"], 25)
        self.assertEqual(change["candidate"]["metrics"]["pass_pct"]["delta"], -50)
        self.assertEqual(change["candidate"]["failure_as_miss_pct"]["delta"], -75)

    def test_camera_change_requires_both_methods_in_both_scenes(self):
        def fit(error):
            # The female TC² schema uses natural_waist for scoring.
            return nomo_check.Outcome(
                {
                    "chest": 100 + error,
                    "natural_waist": 100 + error,
                    "waist": 120,
                    "hip": 100 + error,
                }
            )

        truth = {"chest": 100, "natural_waist": 100, "hip": 100}
        rows = [(None, 170, truth, 90)] * 2
        runs = [
            {"level": [fit(0), fit(4)], "down": [fit(6), fit(0)]},
            {"level": [fit(0), fit(0)], "down": [fit(0), nomo_check.Outcome({}, failure="fit")]},
        ]
        with patch.object(nomo_check, "CAMERAS", ("level", "down")):
            report = nomo_check.accuracy(rows, runs, "female")
        self.assertEqual(report["level"]["metrics"]["pass_pct"]["baseline"], 100)
        self.assertEqual(report["down"]["candidate_notes"]["failures"], {"fit": 1})
        self.assertEqual(report["down"]["failure_as_miss_pct"]["candidate"], 50)
        effect = report["down"]["change_from_level"]
        self.assertEqual(effect["paired_people"], 1)
        self.assertEqual(effect["pass_pct"]["delta"], 200)
        self.assertEqual(effect["large_pct"]["delta"], -100)
        self.assertEqual(effect["macro_mae_cm"]["delta"], -10)

    def test_raw_waist_comparison_preserves_signed_residuals_until_subtraction(self):
        report = nomo_check.waist_evidence([([3, -4], [1, -1], 2), ([-3, 2], [-1, 1], -2)])
        self.assertEqual(report["raw_vs_tc2_bias_cm"], 0)
        self.assertEqual(report["raw_vs_tc2_mae_cm"], 2)
        self.assertEqual(report["fixed_vs_tc2_cm"]["delta"], 0)
        self.assertEqual(report["fixed_vs_raw_cm"]["baseline"], 1)
        self.assertEqual(report["fixed_vs_raw_cm"]["candidate"], 3)
        self.assertEqual(report["candidate_height_effect_cm"]["delta"], -2)

    def test_cross_section_spans_and_normalized_outline_are_independent(self):
        square = np.array([[0, 0], [2, 0], [2, 2], [0, 2]], float)
        diamond = np.array([[0, 1], [1, 2], [2, 1], [1, 0]], float)
        rectangle = square * [2, 3] + [10, -5]
        errors = section_check.contrasts(square, (rectangle, diamond), (2, 2))
        self.assertAlmostEqual(errors["ellipse_scan"], 2 * np.pi - 8)
        self.assertAlmostEqual(errors["ellipse_profile"], 2 * np.pi - 8)
        self.assertEqual(errors["baseline"], 12)
        self.assertEqual(errors["baseline_scan_width"], 8)
        self.assertEqual(errors["baseline_scan_depth"], 4)
        self.assertEqual(errors["baseline_scan_spans"], 0)
        self.assertEqual(errors["baseline_scan_outline"], 12)
        self.assertAlmostEqual(errors["candidate_scan_spans"], 4 * np.sqrt(2) - 8)
        self.assertEqual(errors["candidate_scan_outline"], 0)
        self.assertAlmostEqual(errors["candidate_interaction"], 0)

    def test_cross_section_comparison_counts_incomplete_rings_and_equal_people(self):
        polygon = np.array([[0, 0], [2, 0], [2, 2], [0, 2]], float)
        first = section_check.contrasts(polygon, (polygon, polygon * 2), (2, 2))
        second = section_check.contrasts(polygon, (polygon, polygon), (2, 2))
        runs = [(None, None, {"torso": [first, first, None]}), (None, None, {"torso": [second]})]
        out = section_check.summarize(runs, "torso")
        self.assertEqual(out["people"], 2)
        self.assertEqual(out["raw_closed"], 4)
        self.assertEqual(out["paired"], 3)
        self.assertEqual(out["errors"]["candidate"]["mae_cm"], 4)
        self.assertEqual(out["mae_changes_cm"]["candidate_minus_baseline"]["delta"], 4)

    def test_projected_tape_rows_on_a_prism_preserve_camera_shift_units_and_order(self):
        h, floor, d = 1.75, -0.04, 3.5
        levels = np.array([1.24, 1.05, 0.84])
        half = np.array([0.18, 0.11])
        corners = np.array([[1, -1], [1, 1], [-1, 1], [-1, -1]]) * half

        def ring(y):
            return np.column_stack((corners[:, 0], np.full(4, y), corners[:, 1]))

        prism = SimpleNamespace(
            vertices=lambda _: np.vstack((ring(floor), ring(floor + h))),
            edges={"torso": np.arange(8).reshape(2, 4).T},
        )
        lens = SimpleNamespace(
            apparent=np.array([1.03, 1.02]), shift=np.array([-0.01, -0.006]), distance=d
        )
        mesh = SimpleNamespace(
            x=None,
            cameras=np.array([[0.02, 0.01], [-0.005, -0.01]]),
            tapes={k: SimpleNamespace(path=ring(y)) for k, y in zip(span_check.CIRC, levels)},
            measurements=dict.fromkeys(span_check.CIRC, 4 * sum(half)),
        )
        obs = SimpleNamespace(trunk_width=0.1 + 0.16 * LEVELS, trunk_depth=0.16 - 0.05 * LEVELS)
        with (
            patch.object(span_check, "body", return_value=prism),
            patch.object(span_check, "Problem", return_value=lens),
        ):
            factors, missing = span_check.ratios(obs, mesh, h)
        self.assertEqual(missing, 0)
        # On a rectangular prism the near corners determine the silhouette.
        # Mean projected height of the near and far edges has a closed form.
        origin = floor - h / 2
        y = (levels[:, None] + origin) / (1 - (half[::-1] / d) ** 2)
        scale = h * np.array([1.05, 1.015])
        row = (y - h * np.array([0, -0.016])) / scale + 0.5
        visible = (np.array([0.1, 0.16]) + row * [0.16, -0.05]) * scale
        spans = visible * (1 - half[::-1] / d)
        np.testing.assert_allclose(factors, spans / (2 * half), atol=1e-12)
        initial, direct, control, gaps = span_check.readout(mesh, factors, 100 * h)
        np.testing.assert_allclose(initial, 400 * sum(half))
        np.testing.assert_allclose(direct, 200 * spans.sum(1))
        np.testing.assert_allclose(control[4:7], levels * 100)
        np.testing.assert_allclose(gaps.reshape(3, 2), 100 * (spans - 2 * half))

    def test_span_refit_changes_only_three_targets_and_preserves_failed_attempts(self):
        constraints = np.linspace(110, 33, 12)
        job = (example_profiles()[0], (1, 1), 172, None, constraints)
        change = np.array([1, -2, 3])
        original = constraints.copy()
        with patch.object(span_check, "fit", side_effect=ValueError("fit")) as mock:
            result, fallback = span_check.refit((job, change, original[:3]))
        _, h, mass, targets = mock.call_args.args
        self.assertEqual(h, 1.72)
        self.assertIsNone(mass)
        expected = original.copy()
        expected[:3] += change
        np.testing.assert_allclose(list(targets.values()), expected / 100)
        np.testing.assert_array_equal(constraints, original)
        np.testing.assert_array_equal(result, original[:3])
        self.assertEqual(fallback, "unmodified")

    def test_replay_checks_local_manifest_before_normalizing_and_preserves_failures(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text('{"failures":{},"people":10}')
            expected = {freeze.sha256(path)}
            path.write_text('{"people": 10, "manifest_sha256": "local", "failures": {}}')
            result = check_output(path, expected, "local")
            check_summary({"people": 10}, result, "group")
            with self.assertRaises(ValueError):
                check_output(path, expected, "different")
            with self.assertRaises(ValueError):
                check_summary({"failures": {}}, {"failures": {"fit": 1}}, "group")
            path.write_text('{"people": 11, "manifest_sha256": "local", "failures": {}}')
            with self.assertRaises(ValueError):
                check_output(path, expected, "local")

    def test_sections_and_known_waist_height_measure_the_same_ground_aligned_mesh(self):
        with threadpool_limits(limits=1, user_api="blas"):
            views, h, _, _, _ = _render(1000, "guided")
            fit = published(*views, 100 * h).fit
            mesh = trimesh.Trimesh(fit.vertices, body().surface, process=False)
            sections = scan_sections.sections(mesh, [fit, fit], 100 * h)
            for found, count, avg in sections.values():
                self.assertGreater(count, 0)
                self.assertEqual(count, found)
                np.testing.assert_allclose(avg, 0.0, atol=1e-10)
            ruler = scan_sections.ruler(fit)
            level = np.mean(ruler[0])
            label = torso_at(body(), fit.vertices, level).area * 100
            row = (None, 100 * h, {"waist": label}, level * 100)
            report = scan_sections.waist("male", [(row, {"rulers": [ruler, ruler]})])
            self.assertEqual(report["people"], 1)
            self.assertAlmostEqual(report["at_label_height_cm"]["candidate"], 0.0, places=9)
            self.assertAlmostEqual(
                report["named_cm"]["candidate"], abs(100 * fit.measurements["waist"] - label)
            )

    def test_posed_profile_derivative_agrees_with_finite_differences(self):
        with threadpool_limits(limits=1, user_api="blas"):
            b = body()
            rng = np.random.default_rng(5792)
            camera = Projection(Pose(29, 4, 3, -7, 9), envelope=True)
            x = rng.normal(size=b.n) * 0.45
            d = rng.normal(size=b.n)
            d /= np.linalg.norm(d)
            # Keep the level fixed when differentiating the identity component.
            v = camera.vertices(x)
            v[:, 1] -= 0.85
            levels = np.linspace(-0.01, 0.39, 12)
            tangent = camera.basis @ d

            def project(step):
                return profile_edges(
                    v + step * tangent, camera.basis, camera.edges["torso"], levels, 2, 2.45
                )

            ok, _, jac, _ = project(0.0)
            self.assertTrue(ok.all())
            eps = 1.0e-5
            measured = (project(eps)[1] - project(-eps)[1]) / (2.0 * eps)
            np.testing.assert_allclose(jac @ d, measured, atol=2.0e-7, rtol=1.0e-4)

    def test_paired_thresholds_repeats_and_failures(self):
        # First person contributes two pairs. Third has no valid fit in one arm.
        ids = [0, 0, 1, 2]
        y = np.zeros((4, 3))
        baseline = [[3, -3, 3], [0, 4, 0], [3, 0, 0], [0, 0, 0]]
        candidate = [[5, 0, 0], [0, -5.01, 0], [2, 0, 0], [np.nan] * 3]
        out = compare(ids, y, baseline, candidate, [(0, 1)])
        self.assertEqual(out["paired"], {"people": 2, "pairs": 3})
        self.assertEqual(out["metrics"]["pass_pct"]["baseline"], 75)
        self.assertEqual(out["metrics"]["pass_pct"]["delta"], -25)
        self.assertEqual(out["metrics"]["large_pct"]["candidate"], 25)
        self.assertAlmostEqual(out["failure_as_miss_pct"]["candidate"], 100 / 3)
        self.assertAlmostEqual(out["retakes"]["mean_abs_change_cm"]["candidate"], 10.01 / 3)
