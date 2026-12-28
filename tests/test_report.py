"""離線報告的輸入範圍、版本和分母。"""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from gnm_report import MODEL_PATH, REQUIRED, read_reports, render

DIRECTORY = Path(__file__).resolve().parents[1] / "outputs" / "evaluation" / "photo"


@unittest.skipUnless(
    all((DIRECTORY / (key + ".json")).exists() for key in REQUIRED), "未附完整的公開研究彙總"
)
class ValidationReportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        for key in REQUIRED:
            shutil.copy(DIRECTORY / (key + ".json"), self.root)

    def mutate(self, stem, path, value):
        source = self.root / (stem + ".json")
        data = json.loads(source.read_text(encoding="utf-8"))
        entry = data
        for key in path[:-1]:
            entry = entry[key]
        entry[path[-1]] = value
        source.write_text(json.dumps(data), encoding="utf-8")

    def test_only_public_aggregates(self):
        (self.root / "local_private.json").write_text("do not process this file", encoding="utf-8")
        data = read_reports(self.root, self.digest)
        html = render(data, self.digest)
        self.assertEqual(set(data), set(REQUIRED))
        self.assertNotIn("local_private", html)
        self.assertNotIn("src=", html)
        self.assertNotIn("<script", html)
        self.assertIn("三圍 MAE", html)
        self.assertIn(self.digest, html)
        self.assertIn(MODEL_PATH.name, html)
        for section in (
            "repeat",
            "resolution",
            "gaps",
            "turns",
            "bodym-gaps",
            "raw-scans",
            "coverage",
            "photo-value",
            "boundary",
            "photo-changes",
            "landscape",
            "perspective",
            "envelope",
        ):
            self.assertIn(f'id="{section}"', html)
        for group in ("female", "male"):
            v = data["rendered_tape"][group]["clearBG"]["paired_primary"]["macro_mae_cm"]
            self.assertIn(f"{v:.2f}", html)
        wide = html.split('id="landscape"', 1)[1].split("</section>", 1)[0]
        self.assertIn("1,192", wide)
        self.assertIn("Vicon", wide)
        for method in ("original", "reframed"):
            iou = data["mads"]["all"]["per_frame"][method]["iou_pct"]
            mean = data["landscape"]["nomo"]["combined"]["mean_cm"][method]
            self.assertIn(f"{iou:.2f}%", wide)
            self.assertIn(f"{mean:.2f}", wide)

    def test_envelope_guard_bands_and_paired_people(self):
        for stem, path, value in (
            ("envelope_raw", ["scored_people"], 357),
            ("envelope_texel", ["version"], "older"),
            ("envelope_registered", ["calibrated_minus_refined", "profile", "improved"], 1000),
            ("envelope_raw", ["mae_mm", "refined", "profile"], 4.5),
            ("envelope_turns", ["part2", "tight", "scored_turns"], 146),
            ("envelope_sizes", ["splits", "testA", "height", "max_ruler_change_mm"], 5.01),
            (
                "envelope_sizes",
                ["splits", "testB", "height_weight", "max_site_height_change_mm"],
                10.01,
            ),
            ("envelope_simulation", ["bodies"], 127),
            ("envelope_hsrd", ["archive_sha256"], "private"),
            ("envelope_hsrd", ["results", "height", "ruler_levels"], 13),
            ("envelope_hsrd", ["used_ratios"], [0.50] * 16),
            ("envelope_simulation", ["mass_proxy"], "weight"),
            ("envelope_turns", ["part1", "correct_smaller", "front"], 11),
            ("envelope_turns", ["part2", "tight", "applied_turns"], 0),
            ("envelope_registered", ["calibrated_minus_refined", "profile", "improved"], 400),
        ):
            with self.subTest(stem=stem, path=path):
                self.mutate(stem, path, value)
                with self.assertRaises(ValueError):
                    read_reports(self.root, self.digest)
                shutil.copy(DIRECTORY / (stem + ".json"), self.root)

    def test_perspective_requires_independent_counts_and_digests(self):
        h = ["results", "above27", "height"]
        b = ["splits", "testB", "height_weight"]
        for cohort, fields, value in (
            ("gnm", ["detector_sha256"], "other"),
            ("gnm", ["strength"], 1.0),
            ("gnm", ["seed"], 123),
            ("gnm", ["cameras", "level", 1], 1.0),
            ("gnm", [*h, "status", "applied"], 999),
            ("gnm", [*h, "girths", "gain_cm"], -9.0),
            ("gnm", [*h, "lengths", "ci95_cm"], [1.0, 0.9]),
            ("gnm", [*h, "limbs", "optional_sites_cm", 0], -2.0),
            ("nomo", ["bodies"], 128),
            ("nomo", [*h, "female", "pairs"], 12),
            ("nomo", ["results", "level", "height_weight"], {}),
            ("photos", ["splits", "comfi", "height"], {}),
            ("photos", ["splits", "testB", "alert_pairs"], 999),
            ("photos", [*b, "scored", "unchanged"], 50),
            ("photos", [*b, "by_direction", "high", "people"], 3),
            ("studio", ["sections"], 15),
            ("studio", ["mask_iou"], 100.0),
            ("studio", ["photos", "worse"], 8),
        ):
            key = "perspective_" + cohort
            with self.subTest(key=key, fields=fields):
                self.mutate(key, fields, value)
                with self.assertRaises(ValueError):
                    read_reports(self.root, self.digest)
                shutil.copy(DIRECTORY / (key + ".json"), self.root)

    def test_landscape_matting_and_measurement_controls(self):
        for name, paths in {
            "mads": [
                (["protocol"], "old"),
                (["license"], "incorrect"),
                (["archive_sha256"], "partial"),
                (["shape"], [512, 384]),
                (["settings", "min_aspect"], 1.1),
                (["matting", "threshold"], 0.45),
                (["all", "frames"], 1191),
                (["all", "status"], {"available": 1191}),
                (["all", "iou_equal"], -1),
                (["all", "per_frame", "original", "iou_pct"], 0),
                (["all", "per_sequence", "reframed", "row_mae_px"], 0),
                (["motions", "Kata", "sequences"], 2),
                (["motions", "Jazz", "per_frame", "reframed", "iou_pct"], 101),
            ],
            "landscape": [
                (["model_sha256"], "old"),
                (["sources"], []),
                (["manifest_sha256"], "other"),
                (["seed"], 0),
                (["matting", "long_side"], 832),
                (["encoders", "jpeg640", 2], 600),
                (["settings", "min_iou"], 0.5),
                (["normalized_height_cm"], 178),
                (["comfi", "common"], 1),
                (["comfi", "versions", "mirror", "status"], {"unknown": 36}),
                (["comfi", "versions", "jpeg480", "success", "original", "height"], 0),
                (["comfi", "segments", "height", "smaller"], 2.5),
                (["comfi", "differences", "jpeg90", "height_weight", "reduction_cm"], 100),
                (["nomo", "common"], 257),
                (["nomo", "blurryBG", "success", "reframed", "normalized"], 0),
                (["nomo", "clearBG", "iou_pct", "reframed"], -1),
                (["nomo", "clearBG", "scan", "male", "people"], 256),
                (["nomo", "clearBG", "scan", "female", "per_site_cm", "original", "waist"], 10),
                (["nomo", "clearBG", "normalized", "tied"], -1),
                (["nomo", "combined", "ci95_cm"], [1, -1]),
                (["nomo", "combined", "mean_cm", "reframed"], 0),
            ],
            "comfi": [
                (["people"], 17),
                (["manifest_sha256"], "other"),
                (["modes", "height", "measurements", "upper_arm_length", "mae"], 0),
            ],
        }.items():
            for path, value in paths:
                with self.subTest(study=name, path=path):
                    self.mutate(name, path, value)
                    with self.assertRaises(ValueError):
                        read_reports(self.root, self.digest)
                    shutil.copy(DIRECTORY / (name + ".json"), self.root)

    def test_landscape_intermediate_results_match_independent_experiments(self):
        key = "landscape"

        def swap_sites(path, first, second):
            # Leave the MAE and all counts unchanged. Only the per-site baselines
            # or the pooled backgrounds can reveal the swapped measurements.
            scores = json.loads((DIRECTORY / (key + ".json")).read_text(encoding="utf-8"))
            for part in path:
                scores = scores[part]
            self.assertNotEqual(scores[first], scores[second])
            self.mutate(key, path, {**scores, first: scores[second], second: scores[first]})
            with self.assertRaises(ValueError):
                read_reports(self.root, self.digest)
            shutil.copy(DIRECTORY / (key + ".json"), self.root)

        swap_sites(
            ["comfi", "differences", "mirror", "height_weight", "per_site_cm", "original"],
            "chest",
            "hip",
        )
        swap_sites(["nomo", "combined", "per_site_cm", "original"], "waist", "hip")

    def test_photo_processing_paired_controls(self):
        stem = "photo_changes"
        q = ["rgb", "changes", "jpeg480"]
        w = [*q, "height_weight"]
        cases = [
            (["model_sha256"], "old"),
            (["matting", "threshold"], 0.0),
            (["manifest_sha256"], "other"),
            (["sites"], ["chest", "natural_waist", "hip"]),
            (["versions", "heif_encoder"], None),
            (["encoders", "jpeg480", 2], 320),
            (["comfi", "pairs"], 36),
            (["comfi", "changes", "mirror", "height", "against_labels"], {}),
            (["comfi", "success", "original"], 10),
            (["rgb", "common"], 22),
            (["rgb", "success", "original"], 22),
            ([*q, "lost"], 1.5),
            ([*q, "accepted_both"], 0),
            ([*w, "people"], 1),
            ([*w, "ci95_cm"], [3, 2]),
            ([*w, "p90_cm"], -1),
            ([*w, "mean_cm"], 40),
            ([*w, "signed_cm", "hip"], 99),
            ([*w, "any_over_2_cm"], 30),
            ([*w, "against_labels", "people"], 22),
            ([*w, "against_labels", "original_mae_cm"], 0),
            ([*w, "against_labels", "better"], -1),
            ([*w, "against_labels", "improvement_cm"], 100),
            ([*w, "against_labels", "ci95_cm"], [1, 0]),
        ]
        for path, value in cases:
            with self.subTest(path=path):
                self.mutate(stem, path, value)
                with self.assertRaises(ValueError):
                    read_reports(self.root, self.digest)
                shutil.copy(DIRECTORY / (stem + ".json"), self.root)

    def test_wrong_version(self):
        with self.assertRaises(ValueError):
            read_reports(self.root, "invalid")
        self.mutate("testB_geometry", ["model_sha256"], self.digest)
        with self.assertRaises(ValueError):
            read_reports(self.root, self.digest)

    def test_reject_mixed_runs(self):
        cases = [
            ("boundary", ["protocol"], "development"),
            ("boundary", ["model_sha256"], "old"),
            ("boundary", ["settings", "width"], 0.5),
            ("boundary", ["matting", "threshold"], 0.5),
            ("boundary", ["nhr", "sport_2", "images"], 112),
            ("boundary", ["nhr", "sport_3", "more"], -1),
            ("boundary", ["nhr", "all", "focus_pct"], 0),
            ("nhr", ["current", "sequences", "sport_2", "rejected"], 1),
            ("boundary", ["nomo", "people"], 64),
            ("boundary", ["nomo", "source_mae_cm", "female"], 0),
            ("boundary", ["nomo", "blurryBG", "success", "focus"], 255),
            ("boundary", ["nomo", "clearBG", "location", "located"], 513),
            ("boundary", ["nomo", "clearBG", "scan", "male", "people"], 126),
            ("boundary", ["nomo", "clearBG", "normalized", "mae_cm", "original"], 0),
            ("boundary", ["nomo", "combined", "mae_cm", "focus"], 0),
            ("boundary", ["nomo", "combined", "waist_minus_focus", "tied"], 257),
            ("boundary", ["nomo", "combined", "original_minus_focus", "ci95_cm"], [1, 0]),
            ("rgb", ["matting", "threshold"], 0.1),
            ("rendered_fixed", ["matting", "resolution_curve"], [[320, 0.23, 0]]),
            ("rendered_dev_fixed", ["total"], 256),
            ("rendered", ["matting", "resolution_curve", 0, 1], 0.2),
            ("rendered_tape_fixed", ["female", "paired_success"], 127),
            ("rendered_tape_fixed", ["male", "silh", "paired_primary", "macro_mae_cm"], 0),
            ("texel_repeat", ["weight_kg"], 65),
            ("texel_repeat", ["reference_girths"], True),
            ("texel_repeat", ["distinct_masks", "front"], 209),
            ("texel_repeat", ["groups", "tight", "matched", "front", "comparisons"], 20),
            ("texel_repeat", ["groups", "underwear", "side_minus_front_cm"], 0),
            ("resolution", ["evaluation"], ["sport_1", "sport_3"]),
            ("resolution", ["sizes", "800", "evaluation", "fixed", "iou"], 0.01),
            ("resolution", ["sizes", "640", "sport_2", "photos"], 112),
            ("gap_bodym", ["testA", "proposals"], 120),
            ("gap_bodym", ["testB", "matched_pairs"], 264),
            ("gap_bodym", ["testB", "height_weight", "mae", "mean_reduction_cm"], 0.0),
            ("gap", ["max_gap_width_fraction"], 0.1),
            ("gap", ["part1", "mae", "mean_reduction_cm"], 99),
            ("gap", ["part2", "groups", "tight", "success", "edited"], 144),
            ("turn_widths", ["normalized_height_mm"], 170),
            ("turn_widths", ["separated_rule", "min_other_turns"], 1),
            ("turn_widths", ["part1", "separated", "all", "sections"], 49),
            ("turn_widths", ["part2", "tight", "matched_people"], 30),
            ("turn_widths", ["part2", "tight", "geometry", "mean_mae_mm"], 1),
            (
                "turn_widths",
                [
                    "part2_separated",
                    "tight",
                    "all",
                    "template_minus_calibrated",
                    "mae_reduction_mm",
                ],
                0,
            ),
            ("turn_widths", ["part2_separated", "tight", "by_height", "0.675", "people"], 1),
            (
                "turn_widths",
                [
                    "part2_separated",
                    "underwear",
                    "by_height",
                    "0.6",
                    "edits",
                    "side_depth",
                    "bias_mm",
                ],
                500,
            ),
            ("testA", ["subject_weighted"], False),
            ("testB", ["height", "image_sources"], {"mask": 1}),
            ("nomo_mesh", ["height"], "Head_Top_Height"),
            ("nomo_scans", ["protocol"], "SMPL"),
            ("nomo_scans", ["weight"], 65),
            ("nomo_scans", ["groups", "male", "scans"], 3),
            ("nomo_scans", ["groups", "male", "waist_cm", "reference"], "NaturalWaist_Height"),
            ("nomo_scans", ["groups", "female", "waist_cm", "at_label_height", "mae"], 0),
            ("nomo_scans", ["groups", "female", "primary_cm", "geometry", "mae"], 20),
            ("nomo_scans", ["sections", "leg", "all", "sections"], 500),
            ("nomo_scans", ["sections", "torso", "levels", "0.5", "raw_closed"], 2),
            ("nomo_scans", ["sections", "leg", "all", "other_directions_mm", "people"], 355),
            ("nomo_geometry", ["female", "primary", "keys"], ["chest", "waist", "hip"]),
            ("texel", ["scanner"], "Free Fusion"),
            ("texel_geometry", ["weight"], 60),
            ("texel_sections", ["reference"], "Free Fusion"),
            ("texel_sections", ["directions"], 1),
            ("texel_sections", ["calibrated", "0.6", "depth_cm", "pairs"], 17),
            ("capture", ["testA", "cases", "two_fronts", "pairs"], 86),
            ("capture", ["testB", "cases", "correct", "rejected"], -1),
            ("coverage", ["model_sha256"], None),
            ("coverage", ["coverage_sha256"], "unverified"),
            ("coverage", ["thresholds", "side_feet"], 0.5),
            ("coverage", ["testB", "selected_people"], 400),
            (
                "coverage",
                ["testA", "ends", "side_head", "by_percent", "8", "straight", "alerted"],
                89,
            ),
            (
                "coverage",
                [
                    "testB",
                    "ends",
                    "front_feet",
                    "by_percent",
                    "6",
                    "irregular",
                    "height",
                    "original_mae_cm",
                ],
                12,
            ),
            (
                "coverage",
                [
                    "testA",
                    "ends",
                    "front_head",
                    "by_percent",
                    "8",
                    "straight",
                    "height_weight",
                    "mean_absolute_change_cm",
                ],
                0,
            ),
            ("coverage_controls", ["edge_band"], 0.002),
            ("coverage_controls", ["development_excluded"], 256),
            ("coverage_controls", ["views", "reference", 3], 900),
            ("coverage_controls", ["alerts", "small", "pairs"], 512),
            ("coverage_photos", ["manifest_sha256"], None),
            ("coverage_photos", ["edits", "feet", "both", "detected"], 0),
            ("coverage_photos", ["edits", "head", "both", "at_least_4pct"], 0),
            (
                "coverage_photos",
                ["edits", "interior_blur", "side", "mean_absolute_change_cm", "height"],
                6,
            ),
            ("photo_value", ["train_people"], 2019),
            ("photo_value", ["limits"], [2, 3]),
            ("photo_value", ["testB", "alternate", "recomputed_pairs"], 2),
            ("photo_value", ["testB", "alternate", "girth", "height", "tied"], 500),
            ("photo_value", ["testA", "alternate"], {}),
            ("photo_value", ["testA", "matched", "complete_blocks"], 25),
            ("photo_value", ["testB", "matched", "max_gap"], [2, 2.1]),
            ("photo_value", ["testB", "height_weight", "alerts", "other", "pairs"], 0),
            ("photo_value", ["testB", "height", "primary", "people"], 399),
            ("photo_value", ["testA", "height_weight", "chest", "reduction_cm"], -10),
            ("photo_value", ["testB", "matched", "centered", "height_weight", "improved"], 207),
            ("photo_value", ["rgb", "height", "primary", "ci95"], [2, -1]),
            ("photo_value", ["rgb", "height_weight", "primary", "images_cm"], 0),
            ("photo_value", ["matting"], None),
            ("sintef", ["A", "pairs"], 1),
            ("simulation", ["identities_per_scene"], 8),
            ("sensitivity", ["cases", "height_alone", "weight_supplied"], True),
            ("rendered_baseline", ["total"], 8),
            ("rendered_tape", ["weight"], 67),
            ("rendered_tape", ["male", "clearBG", "pairs"], 8),
            ("rendered_tape", ["male", "blurryBG", "paired_primary"], None),
            ("rendered_tape", ["female", "keys"], ["chest", "waist", "hip"]),
        ]
        for key, path, value in cases:
            with self.subTest(key=key, path=path):
                self.mutate(key, path, value)
                with self.assertRaises(ValueError):
                    read_reports(self.root, self.digest)
                shutil.copy(DIRECTORY / (key + ".json"), self.root)
