"""BodyM 比對只需測試剪影與身高體重。無需下載資料集、Rust 或 Node。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import gnm_wasm_bodym as sweep
from gnm_paths import EXAMPLES
from gnm_wasm_parity import check_pairs, references, write_cases


class BodyMParityTest(unittest.TestCase):
    def test_case_order_and_no_target_labels(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            directory = root / "testA"
            directory.mkdir()
            (directory / "hwg_metadata.csv").write_text(
                "subject_id,height_cm,weight_kg\nb,170,60\na,180,75\n"
            )
            (directory / "subject_to_photo_map.csv").write_text(
                "subject_id,photo_id\na,front1\nb,front2\n"
            )
            for view in ("mask", "mask_left"):
                (directory / view).mkdir()
                for i in [1, 2]:
                    img = Image.new("L", (60, 90))
                    # Disconnected pixels will be cleaned in each implementation.
                    img.putpixel((8, i), 255)
                    img.save(directory / view / f"front{i}.png")
            entries = list(sweep.records(root, "testA"))
            self.assertEqual(
                [(r[0], *r[2:]) for r in entries],
                [("testA_0001", 180, 75), ("testA_0002", 170, 60)],
            )
            self.assertNotEqual(sweep.fingerprint(entries), sweep.fingerprint(entries[::-1]))
            pairs = write_cases(root, sweep.cases(entries))
            self.assertEqual(pairs[0]["height_cm"], 180)
            self.assertEqual([j["weight_kg"] for j in pairs[0]["jobs"]], [75, None])
            self.assertEqual(
                [j["key"] for j in pairs[1]["jobs"]], ["fit_testA_0002_hw", "fit_testA_0002_h"]
            )
            raw = np.fromfile(root / "masks.bin", "u1").reshape(2, 2, 90, 60)
            self.assertEqual(np.sum(raw), 4)
            self.assertTrue(raw[0, 0, 1, 8])
            self.assertTrue(raw[1, 1, 2, 8])

    def test_alignment_is_checked_independently_and_missing_flag_fails(self):
        # Use the public masks. A non-blocking advisory emitted by the
        # Python exporter is included without changing the solver's flags.
        paths = tuple(EXAMPLES / "bodym" / f"{view}.png" for view in ("front", "side"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = write_cases(root, sweep.cases([("testA_0001", paths, 174, 56.7)]))
            with patch("gnm_wasm_parity.check_alignment", return_value=True) as alignment:
                samples, meshes = references(root, pairs, save=False)
            alignment.assert_called_once()
            ref = samples["testA_0001"]
            first = ref["fits"]["fit_testA_0001_hw"]
            self.assertIn("alignment", first["flags"])
            bad = {**first, "flags": [k for k in first["flags"] if k != "alignment"]}
            actual = {"testA_0001": {**ref, "fits": {**ref["fits"], "fit_testA_0001_hw": bad}}}
            with self.assertRaisesRegex(ValueError, "品質提醒不同"):
                check_pairs(None, (samples, meshes), {}, actual)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["masks.bin"])

    def test_resume_validates_source_and_complete_batches(self):
        items = [("testA_0001",), ("testB_0001",)]
        settings = {"batch_size": 1, "inputs_sha256": "abc"}
        passed = {
            **dict.fromkeys(sweep.METRICS, 0.0),
            "abs_cm": {"chest": 0.01, "ankle": 0.08},
            "max_primary_cm": 0.01,
            "max_all_cm": 0.08,
            "projection_px": {"tape": 0.007},
            "steps": 5,
            "python_steps": 6,
        }
        first = {"fit_testA_0001_h": passed, "fit_testA_0001_hw": passed}
        second = {"fit_testB_0001_h": passed, "fit_testB_0001_hw": {"error": "projection"}}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with (
                patch.object(sweep, "compare_batch", side_effect=[first, KeyboardInterrupt]),
                self.assertRaises(KeyboardInterrupt),
            ):
                sweep.evaluate(None, None, dest, settings, items)
            self.assertFalse((dest / "report.json").exists())
            with patch.object(sweep, "compare_batch", return_value=second) as compare:
                report = sweep.evaluate(None, None, dest, settings, items)
                compare.assert_called_once_with(None, None, settings, (items[1],))
            final = report["summary"]
            self.assertEqual((final["total"], final["passed"], final["different_steps"]), (4, 3, 3))
            self.assertEqual(final["max_abs_cm"]["ankle"], 0.08)
            self.assertEqual(report["splits"]["testA"]["failures"], {})
            self.assertEqual(
                report["splits"]["testB"]["failures"], {"fit_testB_0001_hw": "projection"}
            )
            self.assertEqual(json.loads((dest / "report.json").read_text()), report)
            with self.assertRaisesRegex(ValueError, "已改變"):
                sweep.evaluate(None, None, dest, {**settings, "inputs_sha256": "bad"}, items)
            (dest / "batch_00000.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "缺少案例"):
                sweep.evaluate(None, None, dest, settings, items)
