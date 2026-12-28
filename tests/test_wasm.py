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
from gnm_model import body


class WasmTest(unittest.TestCase):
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
            self.assertEqual(inputs["joint_names"], list(b.g.joint_names))
            with model.open("rb") as src:
                self.assertEqual(
                    struct.unpack("<4s5I", src.read(24)), (b"GNM4", 1, 115, 37105, 64, 74000)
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
