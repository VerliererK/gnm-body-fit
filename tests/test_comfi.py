"""真人影格、關節形態、兩種肩點評分與示例的可重現性。"""

import base64
import hashlib
import io
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from gnm_comfi import (
    EXAMPLE,
    MEASURES,
    MODES,
    PARTS,
    PILOT,
    distances,
    marker_check,
    positions,
    summarize,
)
from gnm_comfi_data import (
    MANIFEST_SHA256,
    TRACKS,
    VIEWS,
    _cache,
    _remote,
    decode_frame,
    decompress,
    inputs,
    manifest,
    prepare,
)
from gnm_model import body
from gnm_predict import MODEL_PATH
from gnm_web import COMFI, COMFI_SHA256, create_app


class SourceTest(unittest.TestCase):
    def test_fixed_case_coverage_and_no_implicit_dataset_download(self):
        plan = manifest()
        self.assertEqual(len(plan["cases"]), 18)
        self.assertEqual(plan["cases"][EXAMPLE]["side.mp4"]["frame"], 636)
        hashes = set()
        for person, spec in plan["cases"].items():
            self.assertRegex(person, r"^\d{4}$")
            self.assertRegex(spec["videos"], r"^videos[1-6]$")
            self.assertEqual(set(spec), {"videos", *VIEWS, *TRACKS})
            for name in (*VIEWS, *TRACKS):
                info = spec[name]
                self.assertRegex(info["sha256"], r"^[0-9a-f]{64}$")
                hashes.add(info["sha256"])
                archive = spec["videos"] if name in VIEWS else "mocap"
                self.assertLess(info["compressed"] + info["offset"], plan["archives"][archive])
        self.assertEqual(len(hashes), 72)
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_comfi_data.urlopen") as request:
            with self.assertRaises(FileNotFoundError):
                prepare(Path(tmp), plan)
            with self.assertRaises(ValueError):
                _remote("videos2", 10_000_000_000, 0, 10_000_000_000)
            request.assert_not_called()

    def test_bounded_single_member_and_stale_cache(self):
        b = io.BytesIO()
        buf = b"test" * 100
        with zipfile.ZipFile(b, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("x.mp4", buf)
            n = z.getinfo("x.mp4").compress_size
        raw = b.getvalue()
        self.assertEqual(decompress(raw, "x.mp4", n, len(buf)), buf)
        for item in (
            (raw, "x.mp4", n, 1),
            (raw, "a.mp4", n, len(buf)),
            (raw[:28], "x.mp4", n, len(buf)),
            (raw, "x.mp4", n + 1, len(buf)),
            (raw, "x.mp4", n - 1, len(buf)),
        ):
            with self.assertRaises(ValueError):
                decompress(*item)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache"
            digest = hashlib.sha256(buf).hexdigest()
            with self.assertRaises(ValueError):
                _cache(path, len(buf), digest, True, lambda: bytes(len(buf)))
            self.assertFalse(path.exists())
            path.write_bytes(b"old")
            with self.assertRaises(ValueError):
                _cache(path, len(buf), digest, True, lambda: buf)
            self.assertEqual(path.read_bytes(), b"old")

    def test_inputs_and_decoder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root / "metadata.zip", "w") as f:
                f.writestr("metadata/0011.yaml", "gender: anything\nheight: 1.75\nweight: 82\n")
                f.writestr("metadata/0012.yaml", "height: 1.75\nweight: 82\nweight: 67\n")
            self.assertEqual(inputs(root, "0011"), (175.0, 82.0))
            with self.assertRaises(ValueError):
                inputs(root, "0012")
        with patch("gnm_comfi_data.subprocess.check_output", return_value=b"") as run:
            with self.assertRaises(ValueError):
                decode_frame("video.mp4", -1)
            run.assert_not_called()
            with self.assertRaises(ValueError):
                decode_frame("video.mp4", 427)
            self.assertIn(r"select=eq(n\,427)", run.call_args.args[0])

    def test_column_names_and_mm_to_cm(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "joint.csv"
            path.write_text("J_Z[mm],K_Y[mm],J_Y[mm],J_X[mm]\n30,8,20,10\n")
            np.testing.assert_equal(positions(path, ("J",)), [[[1.0, 2.0, 3.0]]])
            path.write_text("J_X[mm],J_X[mm],J_Z[mm]\n10,2,3\n")
            with self.assertRaisesRegex(ValueError, "重複"):
                positions(path, ("J",))


class ReferenceTest(unittest.TestCase):
    def test_3d_distances_and_shift_invariance(self):
        j = np.array(
            [
                [-15, 110, 0],
                [15, 110, 0],
                [15, 80, 0],
                [15, 80, 25],
                [-9, 60, 0],
                [9, 60, 0],
                [9, 20, 0],
                [9, -16, 0],
            ],
            dtype=float,
        )
        expected = np.array([30, 25, 40, 36, 55, 76, 30, 50])
        np.testing.assert_allclose(distances(j), expected)
        np.testing.assert_allclose(distances(np.stack([j, -j + 120])), [expected, expected])
        from gnm_comfi import gnm_lengths
        from gnm_measure import measure

        b = body()
        actual = gnm_lengths(b, b.joints)
        exported, _ = measure(b, b.base, b.joints)
        for key, value in zip(MEASURES, actual, strict=True):
            if key in exported:
                self.assertAlmostEqual(value, 100 * exported[key])

    def test_shoulder_convention_never_changes_other_centres(self):
        m = np.zeros((3, 10, 3))
        m[:, 0, 0] = -20
        m[:, 1, 0] = 20
        m[:, :2, 2] = 30
        m[:, 6:8] = [20, 50, 30]
        m[:, 8:10] = [21, 55, 30]
        j = np.zeros((3, 8, 3))
        j[:, :2] = m[:, :2]
        j[:, 2] = m[:, 6]
        j[:, 3] = m[:, 8]
        alt, gap, control = marker_check(j, m)
        self.assertAlmostEqual(gap, 6.8)
        self.assertEqual(control, 0)
        np.testing.assert_equal(j[:, :2, 2], 30.0)
        np.testing.assert_allclose(alt[:, :2, 2], 23.2)
        np.testing.assert_equal(alt[:, 2:], j[:, 2:])
        with self.assertRaisesRegex(ValueError, "不一致"):
            marker_check(j, m[:1])
        m[:, 6, 1] += 1
        with self.assertRaisesRegex(ValueError, "未對齊"):
            marker_check(j, m)

    def test_people_weighting_and_exclusion_of_double_counted_lengths(self):
        flags = {name: [] for name in MODES[1:]}
        predictions, references = {}, {}
        for tag, num in ((PILOT, 1), ("person", 100)):
            pred = {name: np.array([num, 0, 0, 0, 145, 145, 145, 145]) for name in MODES}
            pred["height_weight"][0] = 0
            predictions[tag] = (pred, flags)
            references[tag] = (np.zeros(8), num, num)
        report = summarize(predictions, references)
        self.assertEqual(report["modes"]["height"]["four_segments_mae_cm"], 101 / 8)
        self.assertEqual(report["modes"]["height"]["excluding_pilot_mae_cm"], 25)
        self.assertEqual(report["paired"]["height_to_height_weight"]["improved_people"], 2)
        with self.assertRaises(ValueError):
            summarize(predictions, {})


class PublicCaseTest(unittest.TestCase):
    @unittest.skipUnless(
        COMFI.is_file() and COMFI.with_suffix(".json").is_file(), "需先建立 COMFI 報告"
    )
    def test_page_is_limited_to_expected_sample_and_fixed_aggregate_results(self):
        raw = COMFI.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), COMFI_SHA256)
        data = json.loads(
            re.search(rb"const payload = (.*?)\nconst get=", raw, re.DOTALL)[1].rstrip(b";")
        )
        study = json.loads(COMFI.with_suffix(".json").read_bytes())
        public = data["comparison"]
        self.assertEqual(public["study"], study)
        self.assertEqual(study["manifest_sha256"], MANIFEST_SHA256)
        self.assertEqual(study["model_sha256"], hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest())
        self.assertEqual(study["example"]["subject"], EXAMPLE)
        self.assertEqual(study["people"], 18)
        self.assertEqual(study["failures"], {})
        alt = study["shoulder_sensitivity"]
        self.assertLess(alt["max_elbow_wrist_control_cm"], 1e-6)
        for source in (study, alt):
            self.assertEqual(source["finite_frames"], 2018)
            for mode in MODES:
                results = source["modes"][mode]
                parts = [results["measurements"][key]["mae"] for key in PARTS]
                self.assertAlmostEqual(np.mean(parts), results["four_segments_mae_cm"])
        for mode, model in (("height_weight", data), ("height", public["height"])):
            for key in PARTS:
                self.assertEqual(
                    model["data"]["measurements_cm"][key],
                    study["example"]["predictions_cm"][mode][key],
                )
            for key in ("forearm_length", "thigh_length", "shin_length"):
                self.assertEqual(
                    study["modes"][mode]["measurements"][key],
                    alt["modes"][mode]["measurements"][key],
                )
        for item, xy in zip(public["images"], [(132, 61), (117, 85)], strict=True):
            image = Image.open(io.BytesIO(base64.b64decode(item["photo"])))
            mask = Image.open(io.BytesIO(base64.b64decode(item["mask"])))
            self.assertEqual(image.size, mask.size)
            self.assertLess(image.width, 275)
            self.assertFalse(image.getexif())
            np.testing.assert_allclose(image.getpixel(xy), (36, 58, 67), atol=5)

    @unittest.skipUnless(COMFI.is_file(), "需先建立 COMFI 報告")
    def test_loopback_public_route_csp(self):
        client = create_app(research_pages=True).test_client()
        self.assertIn(b'href="/comfi"', client.get("/").data)
        response = client.get("/comfi")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Security-Policy"].count("'sha256-"), 2)

    def test_loopback_public_route_blocks_substitution(self):
        client = create_app(research_pages=True).test_client()
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_web.COMFI", Path(tmp) / "comfi.html"):
            self.assertEqual(client.get("/comfi").status_code, 404)
            self.assertNotIn(b'href="/comfi"', client.get("/").data)
            (Path(tmp) / "comfi.html").write_text("private")
            self.assertEqual(client.get("/comfi").status_code, 404)
