"""Check the public package without downloading ONNX Runtime or compiling WASM."""

import base64
import hashlib
import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import numpy as np

import gnm_pages as pages


class Shell(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.urls = []
        self.policy = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.ids.append(values["id"])
        if tag != "a":
            for key in ("src", "href", "action"):
                if key in values:
                    self.urls.append(values[key])
        if values.get("http-equiv") == "Content-Security-Policy":
            self.policy = values["content"]


class PagesTest(unittest.TestCase):
    def test_large_binaries_round_trip_and_reuse_unchanged_parts(self):
        def pack(data):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            site = Path(tmp.name)
            path = site / "model.bin"
            path.write_bytes(data)
            assets, bundles = {}, {}
            with patch.object(pages, "PART_BYTES", 8):
                pages.package_binary(path, "body", assets, bundles)
            self.assertEqual(set(site.iterdir()), {site / a["url"] for a in assets.values()})
            self.assertFalse(path.exists())
            pieces = {}
            for name, item in assets.items():
                part = site / item["url"]
                self.assertEqual(item, pages.describe(part))
                self.assertIn(item["sha256"][:16], item["url"])
                self.assertLessEqual(item["bytes"], 8)
                pieces[name] = part.read_bytes()
            if len(data) <= 8:
                self.assertEqual(bundles, {})
                self.assertEqual(pieces, {"body": data})
            else:
                bundle = bundles["body"]
                self.assertEqual(b"".join(pieces[k] for k in bundle["parts"]), data)
                self.assertEqual(bundle["bytes"], len(data))
                self.assertEqual(bundle["sha256"], hashlib.sha256(data).hexdigest())
            return list(assets.values())

        self.assertEqual(len(pack(bytes(range(8)))), 1)
        self.assertEqual(len(pack(bytes(range(16)))), 2)
        first = pack(bytes(range(18)))
        second = pack(bytes(range(17)) + b"x")
        self.assertEqual(first[:-1], second[:-1])
        self.assertNotEqual(first[-1]["url"], second[-1]["url"])

    def test_review_bundle_matches_both_verified_detectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.bin"
            config = pages.write_review(path)
            values = np.fromfile(path, "<f8")
            cursor = 0
            for source in (pages.coverage, pages.lens):
                model = source.load_detector()
                for view in source.ORDER:
                    for part in source.PARTS:
                        row = model[view][part].ravel()
                        offset, size = config["layout"][view][part]
                        self.assertEqual((offset, size), (cursor, len(row)))
                        cursor += size
                        np.testing.assert_array_equal(values[offset:cursor], row)
            self.assertEqual(values.size, cursor)
            self.assertEqual(config["coverage"], pages.coverage.detector_settings())
            self.assertEqual(config["tilt"]["singleLow"], pages.lens.SINGLE_LOW)
            self.assertEqual(set(config["excluded"]), pages.lens.EXCLUDE_FLAGS)
            with (
                patch.object(pages.lens, "load_detector", return_value=None),
                self.assertRaisesRegex(ValueError, "unverified"),
            ):
                pages.write_review(path)

    def test_shell_loads_only_own_scripts_without_inline_execution(self):
        shell = Shell()
        shell.feed((pages.SOURCE / "index.html").read_text())
        self.assertEqual(len(shell.ids), len(set(shell.ids)))
        self.assertIn("default-src 'none'", shell.policy)
        self.assertIn("form-action 'none'", shell.policy)
        self.assertIn("connect-src 'self'", shell.policy)
        self.assertNotIn("'unsafe-eval'", shell.policy)
        self.assertNotIn("'unsafe-inline'", shell.policy)
        for name in shell.urls:
            self.assertNotIn(":", name)
            self.assertNotIn("//", name)
            self.assertIn(name.removeprefix("./"), {*pages.STATIC, "icon-180.png", "viewer.js"})

    def test_examples_are_authenticated_and_contain_no_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            info = pages.write_examples(site)
            self.assertEqual(set(info), {"bodym", "comfi"})
            for k, item in info.items():
                self.assertEqual(set(item), {"height_cm", "weight_kg", "front", "side"})
                for view in ("front", "side"):
                    if k == "comfi":
                        original = pages.public_bytes(pages.DIRECTORY, view + ".png")
                    else:
                        original = pages.public_file(pages.SAMPLE, view + ".png")
                    self.assertEqual(original, (site / item[view]).read_bytes())
            self.assertEqual(len(list(site.iterdir())), 4)

    def test_unknown_source_files_are_excluded_from_the_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "public"
            site.mkdir()
            source = Path(tmp) / "browser"
            source.mkdir()
            for name in (*pages.STATIC, "sw.js"):
                (source / name).write_text("static")
            (source / "personal.png").write_bytes(b"private")
            (source / "fit.json").write_bytes(b"private")
            asset = site / "model.bin"
            asset.write_bytes(b"public")
            with patch.object(pages, "SOURCE", source):
                pages.finish(site, {"body": pages.describe(asset)}, {})
                script = (site / "sw.js").read_text()
                self.assertEqual(
                    {p.name for p in site.iterdir()}, {*pages.STATIC, "sw.js", "model.bin"}
                )
                lines = script.splitlines()
                shell = json.loads(lines[1].partition(" = ")[2].removesuffix(";"))
                self.assertEqual(set(shell), set(pages.STATIC))
                integrity = json.loads(lines[3].partition(" = ")[2].removesuffix(";"))
                self.assertEqual(set(integrity), set(shell))
                for name in shell:
                    digest = hashlib.sha256((site / name).read_bytes()).digest()
                    expected = "sha256-" + base64.b64encode(digest).decode("ascii")
                    self.assertEqual(integrity[name], expected)
                self.assertNotIn("private", script)
                self.assertIn(hashlib.sha256(b"public").hexdigest(), script)
                (source / "app.mjs").write_text("changed")
                pages.finish(site, {"body": pages.describe(asset)}, {})
                self.assertNotEqual(lines[0], (site / "sw.js").read_text().splitlines()[0])
                (source / "app.mjs").unlink()
                (source / "app.mjs").symlink_to(source / "fit.json")
                with self.assertRaisesRegex(ValueError, "symlink"):
                    pages.finish(site, {"body": pages.describe(asset)}, {})

    def test_public_app_uses_local_runtime_and_licences(self):
        self.assertEqual(
            set(pages.RUNTIME_FILES),
            {"ort.wasm.min.mjs", "ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"},
        )
        self.assertEqual(
            {name for name, _, _ in pages.NOTICES}, {"LICENSE", "ThirdPartyNotices.txt"}
        )
        for name in pages.STATIC:
            self.assertTrue((pages.SOURCE / name).is_file())
        self.assertEqual(len(pages.STATIC), len(set(pages.STATIC)))
        self.assertNotIn("model.bin", pages.STATIC)
        self.assertNotIn("sw.js", pages.STATIC)
        self.assertEqual(
            json.loads((pages.SOURCE / "manifest.webmanifest").read_text())["scope"], "./"
        )

    def test_write_onnx_fp16_folds_bn_and_is_deterministic(self):
        import onnx
        import onnxruntime as ort
        from onnx import TensorProto, helper, numpy_helper

        rng = np.random.default_rng(7)
        conv_w = rng.normal(0, 0.2, (64, 3, 3, 3)).astype(np.float32)
        bn_scale = rng.uniform(0.5, 1.5, 64).astype(np.float32)
        bn_bias = rng.normal(0, 0.1, 64).astype(np.float32)
        bn_mean = rng.normal(0, 0.1, 64).astype(np.float32)
        bn_var = rng.uniform(0.5, 2.0, 64).astype(np.float32)
        overflow_w = np.full((1, 64, 1, 1), 1.0e5, dtype=np.float32)
        overflow_w = np.broadcast_to(overflow_w, (8, 64, 1, 1)).copy()

        nodes = [
            helper.make_node("Constant", [], ["w1"], value=numpy_helper.from_array(conv_w, "w1_t")),
            helper.make_node("Conv", ["x", "w1"], ["c1"], pads=[1, 1, 1, 1]),
            helper.make_node(
                "BatchNormalization", ["c1", "bn_s", "bn_b", "bn_m", "bn_v"], ["bn1"]
            ),
            helper.make_node("Conv", ["bn1", "w_big"], ["y"]),
        ]
        inits = [
            numpy_helper.from_array(bn_scale, "bn_s"),
            numpy_helper.from_array(bn_bias, "bn_b"),
            numpy_helper.from_array(bn_mean, "bn_m"),
            numpy_helper.from_array(bn_var, "bn_v"),
            numpy_helper.from_array(overflow_w, "w_big"),
        ]
        graph = helper.make_graph(
            nodes,
            "tiny_bn_overflow",
            [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 3, 8, 8])],
            [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 8, 8, 8])],
            initializer=inits,
        )
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
        model.ir_version = 7
        onnx.checker.check_model(model)

        source_name = "Test Model (test.onnx)"
        source_sha = "a" * 64
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "orig.onnx"
            out1 = root / "fp16_1.onnx"
            out2 = root / "fp16_2.onnx"
            onnx.save(model, str(src))
            pages.write_onnx_fp16(src, out1, source_name=source_name, source_sha256=source_sha)
            pages.write_onnx_fp16(src, out2, source_name=source_name, source_sha256=source_sha)

            self.assertEqual(pages.sha256(out1), pages.sha256(out2))
            self.assertLess(out1.stat().st_size, src.stat().st_size)

            converted = onnx.load(str(out1))
            onnx.checker.check_model(converted)
            self.assertIn("Modified by VerliererK/gnm-body-fit", converted.doc_string)
            self.assertIn(source_sha, converted.doc_string)
            props = {prop.key: prop.value for prop in converted.metadata_props}
            self.assertEqual(props["modified_by"], "VerliererK/gnm-body-fit")
            self.assertEqual(props["upstream_source"], source_name)
            self.assertEqual(props["upstream_sha256"], source_sha)
            self.assertIn("BatchNormalization", props["modification_notice"])
            op_types = [node.op_type for node in converted.graph.node]
            self.assertNotIn("BatchNormalization", op_types)
            self.assertIn("Cast", op_types)
            init_types = {init.name: init.data_type for init in converted.graph.initializer}
            self.assertIn(TensorProto.FLOAT16, init_types.values())
            self.assertEqual(init_types["w_big"], TensorProto.FLOAT)

            x = rng.normal(0, 1, (1, 3, 8, 8)).astype(np.float32)
            s0 = ort.InferenceSession(str(src), providers=["CPUExecutionProvider"])
            s1 = ort.InferenceSession(str(out1), providers=["CPUExecutionProvider"])
            y0 = s0.run(None, {"x": x})[0]
            y1 = s1.run(None, {"x": x})[0]
            self.assertLess(float(np.max(np.abs(y1 - y0)) / np.max(np.abs(y0))), 1e-3)

    def test_write_notice_reflects_fp16_and_fp32_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            notice_path = Path(tmp) / "NOTICE.md"
            pages.write_notice(
                notice_path, fp16=True, matte_sha="1" * 64, pose_sha="2" * 64
            )
            fp16_text = notice_path.read_text(encoding="utf-8")
            self.assertIn("**FP16**", fp16_text)
            self.assertIn("1" * 64, fp16_text)
            self.assertIn("2" * 64, fp16_text)
            self.assertIn(pages.MATTE.sha256, fp16_text)
            self.assertIn(pages.POSE.sha256, fp16_text)

            pages.write_notice(
                notice_path,
                fp16=False,
                matte_sha=pages.MATTE.sha256,
                pose_sha=pages.POSE.sha256,
            )
            fp32_text = notice_path.read_text(encoding="utf-8")
            self.assertIn("**FP32**", fp32_text)
            self.assertIn("未修改之上游原始", fp32_text)

            with self.assertRaisesRegex(ValueError, "摘要與上游原始檔不符"):
                pages.write_notice(
                    notice_path, fp16=False, matte_sha="0" * 64, pose_sha=pages.POSE.sha256
                )

    def test_anchor_error_uses_euclidean_distance_for_fp16(self):
        import gnm_browser_check as browser_check

        origin = np.zeros((2, 3))
        diagonal_over = np.array([[0.0, 0.0, 0.0], [0.0008, 0.0008, 0.0008]])
        diagonal_ok = np.array([[0.0, 0.0, 0.0], [0.0005, 0.0005, 0.0005]])
        with self.assertRaisesRegex(ValueError, "歐氏距離"):
            browser_check.check_anchor_error(diagonal_over, origin, fp16=True)
        self.assertAlmostEqual(
            browser_check.check_anchor_error(diagonal_ok, origin, fp16=True),
            np.sqrt(3) * 0.5,
            places=6,
        )
        with self.assertRaises(AssertionError):
            browser_check.check_anchor_error(diagonal_ok, origin, fp16=False)
        self.assertLessEqual(
            browser_check.check_anchor_error(
                np.array([[0.0, 0.0, 0.0], [1e-6, 1e-6, 1e-6]]), origin, fp16=False
            ),
            0.003,
        )
