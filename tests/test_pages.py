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
