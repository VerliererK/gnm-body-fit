"""模型從離線專案、既有快取或固定版本下載後，載入前一律驗證。"""

import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gnm_weights import Weights


class WeightTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.package = self.folder / "local"
        self.data = b"public weights"
        self.model = Weights(
            "sample",
            "https://example.test/v1",
            "v1/test.npz",
            hashlib.sha256(self.data).hexdigest(),
            len(self.data),
            self.folder / "cache",
        )
        self.cache_file = self.model.cache_dir / self.model.filename
        context = patch("gnm_weights.PRETRAINED", self.package)
        context.start()
        self.addCleanup(context.stop)

    def test_package_wins_without_any_network_request(self):
        local = self.package / self.model.filename
        local.parent.mkdir(parents=True)
        local.write_bytes(self.data)
        with patch("gnm_weights.urlopen") as get:
            self.assertEqual(self.model.resolve(), local)
            get.assert_not_called()
            local.write_bytes(b"X" * len(self.data))
            with self.assertRaises(RuntimeError):
                self.model.resolve()
            get.assert_not_called()
            self.assertEqual(local.read_bytes(), b"X" * len(self.data))

    def test_download_then_offline(self):
        with patch("gnm_weights.urlopen", return_value=io.BytesIO(self.data)) as get:
            self.assertEqual(self.model.resolve(), self.cache_file)
            self.assertEqual(self.model.resolve(), self.cache_file)
            self.assertEqual(self.cache_file.read_bytes(), self.data)
            get.assert_called_once_with(self.model.url, timeout=120)

    def test_rejected_before_storing(self):
        for content in (b"short", self.data + b"x", b"?" * len(self.data)):
            with (
                patch("gnm_weights.urlopen", return_value=io.BytesIO(content)),
                self.assertRaises(RuntimeError),
            ):
                self.model.resolve()
            self.assertFalse(self.cache_file.exists())
        with patch("gnm_weights.urlopen", side_effect=OSError), self.assertRaises(RuntimeError):
            self.model.resolve()
        self.assertFalse(self.cache_file.exists())
