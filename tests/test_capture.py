"""View mix-ups and independent external camera validation."""

import io
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from gnm_capture_eval import summarize
from gnm_observations import observe, view_direction
from gnm_photos import read_view
from gnm_texel import FRAMES, MEASURES, binary_foreground, references

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


def as_depth(values):
    buf = io.BytesIO()
    Image.fromarray(values.astype(np.uint16)).save(buf, "PNG")
    return buf.getvalue()


class ViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a, cls.s = [read_view(SAMPLE / name).profile for name in ("front.png", "side.png")]

    def test_direction(self):
        self.assertEqual(view_direction(self.a), "front")
        self.assertEqual(view_direction(self.s), "side")
        for original, label in ((self.a, "正面照"), (self.s, "側面照")):
            from dataclasses import replace

            changed = replace(original, total=original.total * 1.12, span=original.span * 1.12)
            obs = observe(original, changed)
            self.assertNotIn("duplicate", obs.flags)
            with self.assertRaisesRegex(ValueError, label):
                obs.validate_pair()

    def test_first_two_pairs_only(self):
        report = summarize([("person1", self.a, self.s)] * 4 + [("person2", self.a, self.s)])
        self.assertEqual(report["people"], 2)
        q = report["cases"]
        self.assertEqual(q["correct"], {"pairs": 5, "rejected": 0})
        self.assertEqual(q["duplicate"], {"pairs": 10, "rejected": 10})
        self.assertEqual(q["swapped"], {"pairs": 5, "rejected": 5})
        self.assertEqual(q["two_fronts"]["pairs"], 1)
        self.assertEqual(q["two_sides"]["pairs"], 1)

    def test_only_validity_and_aspect_used(self):
        grid = np.zeros((130, 90), np.uint16)
        grid[4:125, 21:60] = 1
        lens = {"fx": 40.0, "fy": 60.0}
        fixed = binary_foreground(as_depth(grid * 1800), lens)
        varied = binary_foreground(
            as_depth(grid * np.random.default_rng(42).integers(500, 3200, grid.shape)), lens
        )
        self.assertEqual(fixed.getvalue(), varied.getvalue())
        with Image.open(fixed) as im:
            self.assertEqual(im.size, (135, 130))
            self.assertEqual(im.mode, "1")

    def test_distinct_texel_waists(self):
        self.assertEqual(len(FRAMES), 10)
        self.assertTrue(all(len(set(ids)) == 4 for ids in FRAMES.values()))
        text = "ID,Measurement,ISO 8559-1,sample\n" + "".join(
            f"{code},unused,,{i + 1}\n" for i, code in enumerate(MEASURES.values())
        )
        height, values = references(text.encode())
        self.assertNotIn("height", values)
        self.assertEqual(height, 1.0)
        self.assertNotEqual(values["waist"], values["natural_waist"])
        self.assertEqual(MEASURES["waist"], "m16")
        self.assertEqual(MEASURES["natural_waist"], "m102")
