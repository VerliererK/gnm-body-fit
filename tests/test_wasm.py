"""Python 匯出與數值驗證不依賴 Rust、Node.js 或瀏覽器。"""

import json
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from threadpoolctl import threadpool_limits

import gnm_wasm as wasm
import gnm_wasm_parity as parity
from gnm_model import body


class WasmTest(unittest.TestCase):
    def test_projection_compares_visible_and_hidden_arcs_separately(self):
        def pair(near):
            view = {
                "image_rect": [0, 0, 360, 540],
                "boundary": [[[0, 0], [0, 1]], [[1, 0], [1, 1]]],
                "lines": {"waist": {"near": near, "far": [[0, 0], [1, -1], [2, 0]]}},
            }
            return {"width": 720, "height": 640, "views": [view, view]}

        reference = pair([[0, 0], [1, 1], [2, 0]])
        resampled = pair([[2, 0], [1, 1], [0.5, 0.5], [0, 0]])
        self.assertEqual(parity.projection_errors(resampled, reference)["tape"], 0)
        for points in ([[0, 0], [1, -1], [2, 0]], [[0, 0], [2, 0]], [[0, 0], [1, np.nan]]):
            with self.assertRaises(ValueError):
                parity.projection_errors(pair(points), reference)

    def test_verified_public_inputs_and_replay(self):
        b = body()
        with TemporaryDirectory() as tmp, threadpool_limits(limits=1, user_api="blas"):
            folder = Path(tmp)
            with patch.object(wasm, "public_file", wraps=wasm.public_file) as read:
                wasm.fixtures(b, folder)
            self.assertEqual(
                [call.args[1] for call in read.call_args_list],
                ["sample.json", "front.png", "side.png"],
            )
            model = folder / "model.bin"
            inputs = json.loads((folder / "parameters.json").read_text())
            self.assertEqual(inputs["model_sha256"], wasm.sha256(model))
            self.assertEqual(inputs["coefficients_sha256"], wasm.sha256(folder / "calibration.bin"))
            self.assertEqual(inputs["schema"], 2)
            (pair,) = inputs["pairs"]
            self.assertEqual(pair["key"], "bodym")
            self.assertEqual([job["weight_kg"] for job in pair["jobs"]], [56.7, None])
            regions = [pair["front"], pair["side"]]
            sizes = [spec["width"] * spec["height"] for spec in regions]
            self.assertEqual([spec["offset"] for spec in regions], [0, sizes[0]])
            masks = np.fromfile(folder / "masks.bin", dtype="u1")
            self.assertEqual(masks.size, sum(sizes))
            np.testing.assert_array_equal(np.unique(masks), [0, 1])
            self.assertEqual(inputs["joint_names"], list(b.g.joint_names))
            with model.open("rb") as src:
                self.assertEqual(
                    struct.unpack("<4s11I", src.read(48)),
                    (b"GNM4", 2, 115, 37105, 64, 74000, 31750, 21, 14884, 23610, 7698, 8174),
                )
                src.seek(-b.faces.size * 2, 2)
                np.testing.assert_array_equal(np.fromfile(src, "<u2"), b.faces.ravel())
            xs = inputs["parameters"]
            self.assertEqual(set(xs), {"bodym", "bodym_height", "zero", "synthetic"})
            self.assertNotEqual(xs["bodym"], xs["bodym_height"])
            with np.load(folder / "reference.npz", allow_pickle=False) as reference:
                np.testing.assert_array_equal(reference["faces"], b.faces)
                for name, x in xs.items():
                    self.assertEqual(len(x), 115)
                    coords = np.vstack(wasm.project(b, np.asarray(x)))
                    np.testing.assert_allclose(reference[name], coords, atol=1e-9, rtol=0)
                    if name.startswith("bodym"):
                        self.assertAlmostEqual(float(np.ptp(coords[: len(b.base), 1])), 1.74, 6)

    def test_stress_seeds_cover_all_camera_conditions_and_both_weight_modes(self):
        with TemporaryDirectory() as tmp, threadpool_limits(limits=1, user_api="blas"):
            cases = parity.simulation_cases([791165])
            pairs = parity.write_cases(Path(tmp), cases)
            self.assertEqual(
                [p["key"] for p in pairs],
                ["791165_guided", "791165_near", "791165_low", "791165_arms"],
            )
            self.assertEqual(len({p["height_cm"] for p in pairs}), 1)
            self.assertEqual(len({p["jobs"][0]["weight_kg"] for p in pairs}), 1)
            for p in pairs:
                self.assertEqual(len(p["jobs"]), 2)
                self.assertGreater(p["jobs"][0]["weight_kg"], 0)
                self.assertIsNone(p["jobs"][1]["weight_kg"])
                self.assertFalse(any(job["geometry"] for job in p["jobs"]))

    def test_fit_limits_in_centimetres_for_each_dimension(self):
        values = {key: 0.9 for key in (*parity.PRIMARY, *range(16))}
        for key in values:
            limit = 0.1 if key in parity.PRIMARY else 0.2
            at_limit = {**values, key: 0.9 + limit / 100}
            self.assertAlmostEqual(parity.measurement_errors(at_limit, values)[key], limit)
            for delta in ((limit + 0.0001) / 100, np.nan):
                with self.assertRaises(ValueError):
                    parity.measurement_errors({**values, key: 0.9 - delta}, values)
        with self.assertRaises(ValueError):
            parity.measurement_errors({"chest": 0.9}, values)

    def test_tape_distance_independent_of_polygon_origin_and_sampling(self):
        square = np.array([[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
        path = np.vstack((square, [[0, 0.5, 0]]))[::-1]
        self.assertEqual(wasm.path_error(path, square), 0)
        self.assertEqual(wasm.path_error(square, np.roll(path, 2, axis=0)), 0)
        path[0, 2] = 0.15
        self.assertAlmostEqual(wasm.path_error(path, square), 0.15)

    def test_error_is_3d_distance_in_mm(self):
        expected = np.zeros((2, 3))
        result = wasm.errors(np.array([[0, 0, 0], [0.003, 0, -0.004]]), expected)
        self.assertEqual(result["worst_index"], 1)
        self.assertAlmostEqual(result["max_mm"], 5)
        self.assertAlmostEqual(result["rms_mm"], 5 / np.sqrt(2))
        for invalid in (np.zeros((1, 3)), np.full_like(expected, np.nan)):
            with self.assertRaises(ValueError):
                wasm.errors(invalid, expected)

    def test_corrupt_topology_or_coordinates_fail(self):
        b = body()
        coords = np.vstack(wasm.project(b, np.zeros(b.n)))
        reference = {"faces": b.faces, "zero": coords}
        with self.assertRaisesRegex(ValueError, "三角形"):
            wasm.compare(b, reference, {"faces": b.faces[:, ::-1], "zero": coords})
        for index in (0, len(b.base)):
            actual = coords.copy()
            actual[index, 2] += 2 * wasm.LIMIT_MM / 1000
            with self.assertRaisesRegex(ValueError, "超過"):
                wasm.compare(b, reference, {"faces": b.faces, "zero": actual})

    def test_binary_transport_checks_exact_length(self):
        reference = {"faces": np.array([[2, 1, 0]]), "one": np.array([[0.1, 0.2, 0.3]])}
        raw = struct.pack("<3H3d", 2, 1, 0, 0.1, 0.2, 0.3)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "mesh.bin"
            path.write_bytes(raw)
            actual = wasm.read_mesh(path, reference)
            for key, expected in reference.items():
                np.testing.assert_array_equal(actual[key], expected)
            for bad in (raw[:-1], raw + b"x"):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    wasm.read_mesh(path, reference)

    def test_fp16_model_format_and_header(self):
        b = body()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            v2_path = folder / "model_v2.bin"
            v3_path = folder / "model_v3.bin"
            wasm.write_model(v2_path, b)
            wasm.write_model(v3_path, b, fp16=True)
            self.assertEqual(v2_path.stat().st_size, 52_489_920)
            self.assertEqual(v3_path.stat().st_size, 26_887_470)
            with v3_path.open("rb") as src:
                self.assertEqual(
                    struct.unpack("<4s11I", src.read(48)),
                    (b"GNM4", 3, 115, 37105, 64, 74000, 31750, 21, 14884, 23610, 7698, 8174),
                )
                src.seek(48 + b.base.size * 4)
                jac_f16 = np.fromfile(src, "<f2", count=b.jac_v.size).reshape(b.jac_v.shape)
                np.testing.assert_array_equal(
                    jac_f16.view(np.uint16), b.jac_v.astype("<f2").view(np.uint16)
                )
                src.seek(-b.faces.size * 2, 2)
                np.testing.assert_array_equal(np.fromfile(src, "<u2"), b.faces.ravel())
