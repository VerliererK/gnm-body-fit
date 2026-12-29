"""離線報告只使用同一版本的公開彙總。"""

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path

from gnm_report import MODEL_PATH, REQUIRED, read_reports, render

DIRECTORY = Path(__file__).resolve().parents[1] / "outputs" / "evaluation" / "photo"


@unittest.skipUnless(
    all((DIRECTORY / (key + ".json")).is_file() for key in REQUIRED), "未附完整的公開研究彙總"
)
class ValidationReportTest(unittest.TestCase):
    def test_only_public_aggregates(self):
        digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key in REQUIRED:
                shutil.copy(DIRECTORY / (key + ".json"), root)
            (root / "local_private.json").write_text("private, not JSON")
            data = read_reports(root, digest)
        self.assertEqual(set(data), set(REQUIRED))
        html = render(data, digest)
        self.assertNotIn("local_private", html)
        self.assertNotIn("src=", html)
        self.assertNotIn("<script", html)
        self.assertIn(digest, html)
        for group in ("female", "male"):
            value = data["rendered_tape"][group]["clearBG"]["paired_primary"]["macro_mae_cm"]
            self.assertIn(f"{value:.2f}", html)

    def test_wrong_model(self):
        with self.assertRaisesRegex(ValueError, "校正權重"):
            read_reports(DIRECTORY, "invalid")
