"""Check the standalone demo without using any research reports."""

import unittest
from unittest.mock import patch

from gnm_demo import demo_page
from gnm_example import public_file


class DemoTest(unittest.TestCase):
    def test_only_verified_inputs(self):
        with patch("gnm_demo.public_file", wraps=public_file) as read:
            page = demo_page()
        self.assertEqual(
            [call.args[1] for call in read.call_args_list],
            ["sample.json", "front.png", "side.png"],
        )
        self.assertEqual(page.count('data-site="'), 19)
        self.assertEqual(page.count('data-level="'), 11)
        self.assertIn('data-site="height"', page)
        self.assertEqual(page.count('src="data:image/png;base64,'), 2)
        self.assertIn("CC BY-NC 4.0", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("<script src=", page)
        self.assertNotIn('type="file"', page)
        self.assertNotIn("reference.csv", page)
        self.assertNotIn("diagnostics", page)
        self.assertNotIn('href="/validation"', page)
