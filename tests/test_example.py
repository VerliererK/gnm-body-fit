"""公開範例、私人檔案和建模後才讀取的評分標註。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gnm_example as demo
from gnm_web import SCAN_OUTPUT, create_app


class ExampleTest(unittest.TestCase):
    def test_scan_photos_and_page_are_separate_public_assets(self):
        client = create_app(research_pages=True).test_client()
        with patch("gnm_web.public_scan", wraps=demo.public_scan) as read:
            self.assertEqual(client.get("/").status_code, 200)
            read.assert_not_called()
            for name in ("front.jpg", "side.jpg"):
                with client.get("/projection/" + name) as resp:
                    self.assertEqual(resp.mimetype, "image/jpeg")
                    self.assertEqual(resp.data, (demo.SCAN / name).read_bytes())
            self.assertEqual(
                [args[0][1] for args in read.call_args_list], ["front.jpg", "side.jpg"]
            )
        self.assertEqual(client.get("/projection/case.json").status_code, 404)
        self.assertEqual(client.get("/projection/case.html").status_code, 404)

    @unittest.skipUnless((SCAN_OUTPUT / "case.html").is_file(), "需先建立 HSRD-100 對照頁")
    def test_scan_page_csp(self):
        client = create_app(research_pages=True).test_client()
        page = client.get("/scan")
        self.assertEqual(page.data, (SCAN_OUTPUT / "case.html").read_bytes())
        csp = page.headers["Content-Security-Policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertEqual(csp.count("'sha256-"), 2)
        self.assertNotIn("script-src 'unsafe-inline'", csp)
        self.assertNotIn("sha256-", client.get("/").headers["Content-Security-Policy"])

    def test_substituted_scan_assets_stay_private(self):
        client = create_app(research_pages=True).test_client()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("gnm_web.SCAN", Path(tmp)),
            patch("gnm_web.SCAN_OUTPUT", Path(tmp)),
        ):
            self.assertNotIn(b'href="/scan"', client.get("/").data)
            self.assertEqual(client.get("/scan").status_code, 404)
            for name in demo.SCAN_FILES:
                (Path(tmp) / name).write_bytes(b"private")
                url = "/scan" if name == "case.html" else "/projection/" + name
                response = client.get(url)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn(b"private", response.data)
            with self.assertRaises(ValueError):
                demo.public_scan(Path(tmp), "../side.jpg")

    def test_substituted_example_is_never_served(self):
        client = create_app(research_pages=True).test_client()
        with tempfile.TemporaryDirectory() as tmp, patch("gnm_web.SAMPLE", Path(tmp)):
            root = Path(tmp)
            for name in demo.PUBLIC_FILES:
                (root / name).write_bytes((demo.SAMPLE / name).read_bytes() + b"private")
                url = "/api/example-reference" if name == "reference.csv" else "/sample/" + name
                response = client.get(url)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn(b"private", response.data)
            with self.assertRaises(ValueError):
                demo.public_file(root, "../front.png")
            for name in ("sample.json", "front.png", "side.png"):
                with self.subTest(name=name), patch.object(demo, "reconstruct") as fit:
                    with self.assertRaisesRegex(ValueError, "變更"):
                        demo.comparison_page(root)
                    fit.assert_not_called()
                    (root / name).write_bytes((demo.SAMPLE / name).read_bytes())

    def test_ground_truth_is_read_after_both_predictions(self):
        events = []
        original_reconstruct, original_labels = demo.reconstruct, demo.reference_labels
        viewers = []

        def fit(front, side, height, weight=None):
            events.append((height, weight))
            return original_reconstruct(front, side, height, weight)

        def labels(path):
            events.append("labels")
            return original_labels(path)

        original_viewer = demo.viewer_html

        def build(files, *, comparison):
            viewers.append(original_viewer(files))
            return original_viewer(files, comparison=comparison)

        with (
            patch.object(demo, "reconstruct", fit),
            patch.object(demo, "reference_labels", labels),
            patch.object(demo, "viewer_html", build),
        ):
            output = demo.comparison_page(demo.SAMPLE)
        self.assertEqual(events, [(174.0, 56.7), (174.0, None), "labels"])
        self.assertEqual(len(viewers), 1)
        for token in (b'"comparison":', b'"reference":', b"73.152466", b'id="references"'):
            self.assertTrue(token in output, token)
            self.assertFalse(token in viewers[0], token)

    def test_text_hash_ignores_crlf_but_checks_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("sample.json", "reference.csv"):
                target = Path(tmp) / name
                lf = (demo.SAMPLE / name).read_bytes().replace(b"\r\n", b"\n")
                for value in (lf, lf.replace(b"\n", b"\r\n")):
                    target.write_bytes(value)
                    self.assertEqual(demo.public_file(Path(tmp), name), value)
                target.write_bytes(lf + b"other")
                with self.assertRaises(ValueError):
                    demo.public_file(Path(tmp), name)
