"""Protect descriptor units, person splits and the three-member V3 ensemble."""

import unittest
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from gnm_augment import SYNTHETIC_COUNT, TRAIN_SEED, training_pair
from gnm_features import COMPACT_WIDTHS, FULL_WIDTHS, GIRTH_TARGETS, TARGETS, descriptors
from gnm_observations import observe
from gnm_photos import read_view
from gnm_predict import VARIANTS, load_models, predict, regress, transform
from gnm_simulation import SEED

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bodym"


class CalibrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = tuple(read_view(SAMPLE / name).profile for name in ("front.png", "side.png"))
        cls.obs = observe(*cls.pair)
        cls.full, cls.compact = descriptors(cls.obs)

    def test_width_columns(self):
        self.assertEqual(self.full.shape, (1367,))
        self.assertEqual(self.compact.shape, (236,))
        a, b = self.pair
        expected = [gaussian_filter1d(p.total, 1.45)[95:155].mean() for p in self.pair]
        expected.extend([a.total[22:78].mean(), b.total[22:78].mean()])
        np.testing.assert_allclose(self.full[FULL_WIDTHS], expected)
        expected = [
            gaussian_filter1d(a.total, 1.9)[96:145].mean(),
            self.obs.trunk_depth[96:145].mean(),
        ]
        np.testing.assert_allclose(self.compact[COMPACT_WIDTHS], expected)

    def test_normalization_units(self):
        self.assertEqual(TARGETS[:9], GIRTH_TARGETS)
        h = np.array([170.0, 185.0])
        w = np.array([65.0, 96.0])
        for compact, x in enumerate((self.full, self.compact)):
            values = np.stack([x, x])
            _, meta, scale = transform(values, h, None, compact)
            np.testing.assert_allclose(scale[:, 0], h / 170 * meta[:, 1])
            np.testing.assert_allclose(scale[:, 8], scale[:, 0])
            np.testing.assert_allclose(scale[:, 9], h / 170)
            norm, meta, scale = transform(values, h, w, compact)
            np.testing.assert_allclose(norm[0], x)
            np.testing.assert_allclose(meta[:, 1], np.sqrt((w / 65) * (170 / h) ** 3))
            np.testing.assert_allclose(scale, np.broadcast_to(h[:, None] / 170, scale.shape))

    def test_deterministic_perturbations(self):
        self.assertLess(TRAIN_SEED + SYNTHETIC_COUNT, SEED)
        variants = []
        for v in VARIANTS:
            first = training_pair(self.pair, 4, v)
            repeat = training_pair(self.pair, 4, v)
            for raw, a, b in zip(self.pair, first, repeat, strict=True):
                np.testing.assert_array_equal(a.total, b.total)
                self.assertFalse(np.shares_memory(raw.width, a.width))
                self.assertTrue(np.all(np.isfinite(a.width)))
            variants.append(first[1].span.tobytes())
        self.assertEqual(len(set(variants)), len(VARIANTS))
        with self.assertRaises(ValueError):
            training_pair(self.pair, 4, "unknown")

    def test_all_modes_use_three_members(self):
        models = load_models()
        self.assertEqual(len(models), 12)
        h = np.array([174.0])
        for mode, x in (("full", self.full), ("compact", self.compact)):
            obs = observe(*self.pair)
            if mode == "compact":
                obs.flags.append("arms")
            for key, w in (("h", None), ("hw", 56.7)):
                result, _ = predict(obs, 1.74, w, models)
                raw = []
                for v in VARIANTS:
                    block = models[f"{key}_{mode}_{v}"]
                    self.assertEqual(bool(block["compact"]), mode == "compact")
                    raw.append(
                        regress(x[None, :], h, None if w is None else np.array([w]), block)[0]
                    )
                np.testing.assert_allclose([result[k] * 100 for k in TARGETS], np.mean(raw, axis=0))
