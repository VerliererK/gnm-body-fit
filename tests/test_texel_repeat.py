"""Texel Part 2 重拍統計。用人工陣列測試，不讀真實深度影像。"""

import io
import unittest

import numpy as np
from PIL import Image

from gnm_texel_repeat import KEYS, REPEATS, changes, choose, comparison, side_cost, tags


def record(amount):
    return {"cm": [80.0 + amount] * len(KEYS), "warned": False}


def matrix(f=1, s=3):
    return [[record(i * f + j * s) for j in range(REPEATS)] for i in range(REPEATS)]


class RepeatTest(unittest.TestCase):
    def test_consent_and_clothing_are_explicit(self):
        xml = b"<group>adult</group><shoes>barefoot</shoes><clothing>tight</clothing><make_depth_maps_publicly_available>yes</make_depth_maps_publicly_available>"
        self.assertEqual(tags(xml), "tight")
        self.assertEqual(tags(xml.replace(b"tight", b"underwear")), "underwear")
        for key in (b"yes", b"adult", b"barefoot", b"tight"):
            with self.assertRaises(ValueError):
                tags(xml.replace(key, b"unknown"))

    def test_selection_depends_on_binary_mask_only(self):
        wide = np.zeros((270, 220), dtype=np.uint16)
        wide[18:255, 50:166] = 1
        narrow = wide.copy()
        narrow[:, :80] = narrow[:, 136:] = 0
        self.assertLess(side_cost(narrow), side_cost(wide))
        self.assertTrue(np.isinf(side_cost(np.zeros_like(narrow))))

        def encode(mask):
            stream = io.BytesIO()
            Image.fromarray(mask).save(stream, format="PNG")
            return stream.getvalue()

        a, b = encode(wide * 1157), encode(narrow * 1600)
        frames = dict.fromkeys(reversed(range(101)), a)
        # Ignore a narrower frame in the second half of the turn.
        frames[35] = b
        frames[80] = encode(narrow * 3)
        self.assertEqual(choose(frames), (0, 35))
        frames[35] = encode(narrow * 2800)
        self.assertEqual(choose(frames), (0, 35))
        with self.assertRaises(ValueError):
            choose({0: a, 35: b})

    def test_combinations_and_swap_semantics(self):
        # Over unordered pairs from 0..4 the mean step is 2.
        x = comparison([matrix()])
        self.assertEqual(x["observed"], 5)
        self.assertEqual(x["fits"], 25)
        self.assertEqual(x["repeat"]["comparisons"], 10)
        self.assertEqual(x["repeat"]["p90_change_cm"], 12)
        for name, scale in [("both", 4), ("front", 1), ("side", 3)]:
            group = x["matched"][name]
            self.assertEqual(group["mean_absolute_change_cm"], 2 * scale)
            self.assertEqual(group["by_site_cm"]["waist"], 2 * scale)
        self.assertEqual(x["contrast_ci95_cm"], [4.0, 4.0])
        self.assertEqual(x["side_minus_front_cm"], 4.0)

    def test_failed_swap_preserves_original_pairs_and_subject_weights(self):
        a = matrix()
        a[0][1] = "bad side"
        a[2][2]["warned"] = True
        x = comparison([a])
        self.assertEqual(x["all_failures"], {"bad side": 1})
        self.assertEqual(x["observed_success"], 5)
        self.assertEqual(x["observed_warned"], 1)
        self.assertEqual(x["repeat"]["comparisons"], 10)
        self.assertEqual(x["matched"]["front"]["comparisons"], 9)
        a[2][2] = "bad pose"
        x = comparison([a])
        self.assertEqual(x["observed_success"], 4)
        self.assertEqual(x["observed_warned"], 0)
        self.assertEqual(x["observed_failures"], {"bad pose": 1})
        self.assertEqual(x["repeat"]["comparisons"], 6)
        self.assertEqual(x["matched"]["both"]["comparisons"], 5)
        tests = [(0, np.full(len(KEYS), 7))] + [(1, np.full(len(KEYS), 1))] * 8
        self.assertEqual(changes(tests)["mean_absolute_change_cm"], 4)
        with self.assertRaises(ValueError):
            changes([(0, np.full(len(KEYS), np.nan))])
        with self.assertRaises(ValueError):
            comparison([a[:-1]])


if __name__ == "__main__":
    unittest.main()
