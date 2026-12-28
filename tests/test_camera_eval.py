"""相機實驗的配對、方向、量法、身高與留出樣本。"""

import unittest

import numpy as np

from gnm_camera_eval import DEFAULT, KEYS, MEASURES, screen, selection, settings, summarize
from gnm_simulation import project


class CameraStudyTest(unittest.TestCase):
    def test_only_one_camera_parameter_changes(self):
        configurations = dict(settings())
        self.assertEqual(configurations["reference"], [DEFAULT])
        self.assertEqual(sum(len(x) for x in configurations.values()), 25)
        self.assertEqual([x["side"] for x in configurations["side_5"]], [85, 95])
        for key, views in configurations.items():
            for variant in views:
                self.assertEqual(set(DEFAULT), set(variant))
                count = sum(DEFAULT[k] != variant[k] for k in DEFAULT)
                self.assertEqual(count, int(key != "reference"))
        v = np.array([[0.2, 1.0, 0.1], [0.15, 0.0, 0.8], [-0.1, 0.17, 0.2]])
        uv = project(v, 3.5, 90, 0.5)
        np.testing.assert_allclose(screen(v, 3.5, 0.5, 90, 0), uv)
        np.testing.assert_allclose(screen(v, 3.5, 0.5, 90, 90), np.c_[-uv[:, 1], uv[:, 0]])

    def test_body_ids_are_disjoint_from_rendered_study(self):
        records = [(g, f"source/{g}_{i}.obj") for g in MEASURES for i in range(8)]
        exclude = {g + "_2" for g in MEASURES}
        rows = selection(records, exclude, 7)
        self.assertEqual(len(set(rows)), 14)
        self.assertEqual(rows, selection(records, exclude, 7))
        self.assertFalse(any(k.endswith("_2.obj") for _, k in rows))

    def test_equal_sign_weighting_and_missing_pairs(self):
        self.assertEqual(KEYS, ("chest", "waist", "hip", "natural_waist"))
        targets = {"chest": 92, "waist": 85, "hip": 94, "natural_waist": 72}
        rows = [(g, "", 160, targets) for g in ("male", "female", "female")]

        def cases():
            ref = ([92, 85, 94, 72], False)
            d = {k: [ref] * len(v) for k, v in settings()}
            d["side_10"] = [([92, 79, 94, 72], False), ([92, 91, 94, 72], True)]
            return d

        data = [cases() for _ in rows]
        data[-1]["side_10"][0] = "攔截"
        report = summarize(rows, data)
        self.assertEqual(report["reference"]["macro_change_cm"], 0.0)
        metric = report["side_10"]
        self.assertEqual(
            (metric["attempted_pairs"], metric["success"], metric["warned"]), (6, 5, 3)
        )
        self.assertEqual(metric["paired_people"], 2)
        self.assertEqual(metric["macro_change_cm"], 2.0)
        self.assertEqual(metric["change_ci95_cm"], [2.0, 2.0])
        self.assertEqual(metric["change_cm"]["waist"], 6.0)
        self.assertEqual(metric["against_labels"]["female"]["changed_mae_cm"], 0)
        self.assertEqual(metric["against_labels"]["male"]["changed_mae_cm"], 2)
        self.assertEqual(metric["against_labels"]["female"]["people"], 1)
        data[0]["reference"] = ["失敗"]
        self.assertEqual(summarize(rows, data)["side_10"]["paired_people"], 1)
