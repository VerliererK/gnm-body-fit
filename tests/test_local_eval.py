"""自有皮尺 CSV 的隱私、欄位與成對比較測試。"""

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.spatial import ConvexHull
from trimesh import Trimesh
from trimesh.intersections import mesh_plane

from gnm_benchmark import MEASURES, _infer
from gnm_export import export_files
from gnm_local_eval import evaluate, jobs, matched_tapes, read_cohort, write_report
from gnm_model import body
from gnm_paths import EXAMPLES
from gnm_pipeline import from_photos

HEADER = "subject,front,side,height_cm,weight_kg,chest_cm,waist_cm,hip_cm,calf_cm\n"
FIRST = "private-1,f1.png,s1.png,175,70,90,72,95,33\n"
SECOND = "private-2,f2.png,s2.png,170,,89,70,95,\n"


def mock_run(offset):
    actual = {"chest": 90.0, "waist": 81.0, "natural_waist": 72.0, "hip": 95.0, "calf": 33.0}
    return {
        "cm": [actual.get(k, 45.0) + offset for k in MEASURES],
        "flags": [],
        "height_error": 0.0,
        "transfer": None,
        "source": ["mask", "mask"],
    }


class LocalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "cohort.csv"
        for name in ("f1", "f2", "s1", "s2"):
            (self.root / (name + ".png")).write_bytes(name.encode())

    def test_only_measured_people_enter_weight_comparison(self):
        self.path.write_text(HEADER + FIRST + SECOND, encoding="utf-8-sig")
        rows = read_cohort(self.path, "natural_waist")
        self.assertIsNone(rows[1].weight)
        self.assertNotIn("waist", rows[0].target)
        self.assertEqual(
            next(jobs(rows, False)),
            (self.root / "f1.png", self.root / "s1.png", 175.0, 70.0, False),
        )
        report = evaluate(
            rows, [[mock_run(3), mock_run(1)], [mock_run(5)]], "natural_waist", geometry=True
        )
        self.assertEqual(report["all"]["subjects"], 2)
        self.assertNotIn("height_weight", report["all"])
        self.assertEqual(report["paired"]["subjects"], 1)
        self.assertEqual(report["paired"]["optional_weight"]["reduction_cm"], 2.0)
        self.assertEqual(report["paired"]["height_weight"]["primary"]["macro_mae_cm"], 1.0)
        self.assertEqual(report["all"]["height"]["measurements"]["calf"]["people"], 1)
        self.assertNotIn("private", json.dumps(report))
        self.assertNotIn(".png", json.dumps(report))

    def test_reference_waist(self):
        self.path.write_text(HEADER + SECOND)
        rows = read_cohort(self.path, "waist")
        result = evaluate(rows, [[mock_run(0)]], "waist", geometry=True)
        self.assertNotIn("paired", result)
        self.assertEqual(result["all"]["height"]["measurements"]["waist"]["mae"], 11.0)

    def test_levels_are_optional_and_not_in_inference_jobs(self):
        header = HEADER.strip() + ",chest_height_cm,waist_height_cm,hip_height_cm\n"
        self.path.write_text(header + FIRST.strip() + ",,106.3,\n" + SECOND.strip() + ",,,\n")
        rows = read_cohort(self.path, "natural_waist")
        self.assertEqual(rows[0].target["waist_height_cm"], 106.3)
        self.assertEqual(
            next(jobs(rows, False)), (self.root / "f1.png", self.root / "s1.png", 175, 70, False)
        )
        for levels in (",,NaN,", ",180,,", ",,95,97", ",99,,99", ",,,-12"):
            self.path.write_text(header + FIRST.strip() + levels + "\n")
            with self.assertRaises(ValueError):
                read_cohort(self.path, "natural_waist")

    def test_missing_levels_never_extrapolate_or_change_the_main_cohort(self):
        header = HEADER.strip() + ",waist_height_cm\n"
        self.path.write_text(header + FIRST.strip() + ",103\n" + SECOND.strip() + ",101\n")
        rows = read_cohort(self.path, "natural_waist")
        runs = [[mock_run(3), mock_run(1)], "失敗"]
        with patch(
            "gnm_local_eval.matched_tapes", side_effect=[[np.nan, 71, np.nan], [np.nan] * 3]
        ):
            report = evaluate(rows, runs, "natural_waist", geometry=True)
        self.assertEqual(report["paired"]["height_weight"]["primary"]["macro_mae_cm"], 1.0)
        fixed = report.pop("at_measured_heights")
        self.assertEqual(set(fixed["all"]), {"waist"})
        item = fixed["all"]["waist"]
        self.assertEqual(
            (item["requested_pairs"], item["scored_pairs"], item["failed_fits"]), (2, 1, 1)
        )
        self.assertEqual(item["height"]["measured_height"]["mae"], 1.0)
        self.assertEqual(item["height"]["mae_reduction_cm"], 2.0)
        self.assertEqual(fixed["paired"]["waist"]["outside_torso"], 1)
        self.assertNotIn("height", fixed["paired"]["waist"])
        self.assertEqual(evaluate(rows[1:], runs[1:], "natural_waist", True)["all"]["success"], 0)

    def test_tapes_match_the_export_and_an_independent_non_grid_section(self):
        rows = read_cohort(EXAMPLES / "bodym" / "reference.csv", "waist")
        job = next(jobs(rows, False))
        runs = _infer(job, include_shape=True)
        before = evaluate(rows, [runs], "waist")
        levels = [128.0, 105.123, 90.0]
        rows[0].target.update(
            dict(zip(("chest_height_cm", "waist_height_cm", "hip_height_cm"), levels, strict=True))
        )
        self.assertEqual(next(jobs(rows, False)), job)
        after = evaluate(rows, [runs], "waist")
        fixed = after.pop("at_measured_heights")
        self.assertEqual(before, after)
        self.assertNotIn('"shape"', json.dumps(fixed))
        self.assertNotIn(rows[0].subject, json.dumps(fixed))
        front, side, height, weight, _ = job
        for mode, mass, run in zip(("height", "height_weight"), (None, weight), runs, strict=True):
            values = matched_tapes(run, levels)
            files = export_files(from_photos(front, side, height, mass), include_viewer=False)
            stream = io.StringIO(files["torso.csv"].decode("utf-8-sig"))
            table = {float(r["height_cm"]): float(r["girth_cm"]) for r in csv.DictReader(stream)}
            self.assertAlmostEqual(values[0], table[128], delta=0.12)
            self.assertAlmostEqual(values[2], table[90], delta=0.12)
            b = body()
            v = b.vertices(run["shape"])
            v[:, 1] -= v[:, 1].min()
            segments = mesh_plane(
                Trimesh(v, b.surface, process=False), [0, 1, 0], [0, levels[1] / 100, 0]
            )
            points = segments.reshape(-1, 3)
            # At this height the two arms sit well outside the central trunk.
            trunk = points[np.abs(points[:, 0]) < 0.22][:, [0, 2]]
            expect = 100 * ConvexHull(trunk).area
            self.assertAlmostEqual(values[1], expect, delta=0.001)
            metric = fixed["paired"]["waist"][mode]["measured_height"]
            self.assertAlmostEqual(
                metric["mae"], abs(expect - rows[0].target["waist"]), delta=0.001
            )
            self.assertTrue(all(np.isnan(matched_tapes(run, [2.0, 172.0]))))

    def test_reject_bad_input(self):
        for data in (
            HEADER,
            HEADER + FIRST + FIRST,
            HEADER + FIRST.replace("72", "nan"),
            HEADER + SECOND.replace("f2.png", "missing"),
            HEADER + FIRST.replace("70,", "0,"),
            HEADER + FIRST.replace("private-1", ""),
            "id\nx\n",
        ):
            self.path.write_text(data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                read_cohort(self.path, "waist")

    def test_output_does_not_overwrite(self):
        with patch("gnm_local_eval.output_dir", return_value=self.root):
            dest = write_report({"version": 1}, "trial")
            with self.assertRaises(FileExistsError):
                write_report({"version": 2}, "trial")
            self.assertEqual(json.loads(dest.read_text())["version"], 1)
            with self.assertRaises(ValueError):
                write_report({}, "../trial")
