"""Tests for numeric controls, equal inputs, and participant-level comparisons."""

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

import gnm_photo_value as value
from gnm_datasets import CIRC, Sample


def subject(i, height=170, weight=65, girths=(90, 75, 95)):
    return Sample(
        str(i),
        Path(f"{i}a.png"),
        Path(f"{i}b.png"),
        height,
        weight,
        dict(zip(CIRC, girths, strict=True)),
    )


def capture(girths):
    values = dict(zip(CIRC, girths, strict=True))
    return [{"cm": [values.get(k, 0) for k in value.MEASURES], "flags": []} for _ in value.MODES]


class FakePool:
    def __init__(self):
        self.jobs = []

    def imap(self, worker, jobs, chunksize):
        self.jobs = list(jobs)
        return (capture((90, 75, 95)) for _ in jobs)


class PhotoValueTest(unittest.TestCase):
    def test_pairing_maximizes_count_then_minimizes_distance(self):
        # Pairing the two nearest subjects first would leave the others unpaired.
        self.assertEqual(
            value.match([[169, 65], [170.5, 65], [171, 65], [172.5, 65]]), [(0, 1), (2, 3)]
        )
        self.assertEqual(
            value.match([[169, 65], [170.5, 65], [171, 65], [169.1, 65]]), [(0, 3), (1, 2)]
        )
        self.assertEqual(value.match([[170, 62.1], [172, 64.1], [171, 68]]), [(0, 1)])
        self.assertEqual(value.match([[170, 61], [172.01, 61], [170, 63.01]]), [])

    def test_tie_policy_and_only_refit_changed_inputs(self):
        # The two middle records have identical values. Endpoints are too far
        # apart to match each other. A tie affects two midpoint assignments.
        rows = [subject(0, 169), subject(1, 171), subject(2, 173), subject(3, 171)]
        x = value.numbers(rows)
        base = value.match(x)
        self.assertEqual(base, [(0, 1), (2, 3)])
        self.assertEqual(value.match(x, reverse_ties=True), [(0, 3), (1, 2)])
        common = {r.subject: [capture((90, 75, 95))] for r in rows}
        pool = FakePool()
        result = value.alternative(rows, base, common, pool)
        self.assertEqual((result["replaced_blocks"], result["recomputed_pairs"]), (2, 2))
        self.assertEqual(
            [(t[0], t[2]) for t in pool.jobs], [(rows[1].front, 172), (rows[3].front, 170)]
        )
        self.assertEqual((result["pairs"], result["complete_blocks"]), (4, 2))
        self.assertIsNone(value.alternative(rows[:2], [(0, 1)], common, pool))

    def test_matching_uses_numbers_and_each_capture_keeps_both_views(self):
        a, b, c = subject(1, 169, 61), subject(2, 171, 62), subject(3, 185, 87)
        extra = replace(a, side=Path("another.png"))
        pool = FakePool()
        with (
            patch.object(value, "_cases", return_value=[a, b, c, extra]),
            patch.object(value, "tqdm", side_effect=lambda x, **kw: x),
        ):
            rows, standard, pairs, common = value.evaluate("testB", None, pool)
        self.assertEqual((len(rows), len(standard), pairs), (4, 4, [(0, 1)]))
        self.assertEqual((len(common["1"]), len(common["2"])), (2, 1))
        self.assertNotIn("3", common)
        self.assertEqual(
            pool.jobs,
            [
                (a.front, a.side, 169, 61, False),
                (a.front, a.side, 170, 61.5, False),
                (b.front, b.side, 171, 62, False),
                (b.front, b.side, 170, 61.5, False),
                (c.front, c.side, 185, 87, False),
                (a.front, extra.side, 169, 61, False),
                (a.front, extra.side, 170, 61.5, False),
            ],
        )
        with self.assertRaises(ValueError):
            value.people([a, replace(extra, height=170)])

    def test_robust_regression_deduplicates_people_and_separates_modes(self):
        rng = np.random.default_rng(1989)
        rows = []
        for i in range(40):
            h = rng.uniform(150, 190)
            r = subject(i, h, rng.uniform(50, 95))
            target = {value.LENGTHS.get(k, k): 20 + j + 0.2 * h for j, k in enumerate(value.KEYS)}
            rows.append(replace(r, target=target))
        baseline = value.train_baseline(rows)
        repeated = value.train_baseline(rows + [rows[0]] * 6)
        x = value.numbers(rows)
        np.testing.assert_array_equal(value.basis(x, False), value.basis(x + [0, 8], False))
        self.assertFalse(np.array_equal(value.basis(x, True), value.basis(x + [0, 8], True)))
        for i, coeff in enumerate(baseline):
            np.testing.assert_array_equal(repeated[i], coeff)
            np.testing.assert_allclose(value.basis(x, i) @ coeff, value.references(rows), atol=1e-8)
        with self.assertRaises(ValueError):
            value.train_baseline([subject(i) for i in range(20)])

    def test_paired_omits_incomplete_blocks_and_averages_per_person(self):
        a, b = subject(1, girths=(90, 75, 95)), subject(2, girths=(100, 85, 105))
        c, d = subject(3), subject(4)
        first = capture((90, 75, 95))
        common = {"1": [first] * 4, "2": [capture((99, 84, 104))], "3": [first], "4": ["failed"]}
        x = value.paired([a, b, c, d], [(0, 1), (2, 3)], common)
        self.assertEqual(
            (x["blocks"], x["complete_blocks"], x["pairs"], x["success"]), (2, 1, 7, 6)
        )
        metric = x["girth"]["height_weight"]
        self.assertEqual((metric["baseline_cm"], metric["images_cm"]), (9.5, 0.5))
        self.assertEqual(
            (metric["reduction_cm"], metric["improved"], metric["ci95"]), (9, 1, [9, 9])
        )
        self.assertEqual(x["centered"]["height_weight"]["tied"], 1)

    def test_centered_contrast_and_reversal(self):
        a, b = (90, 75, 95), (95, 70, 95)
        rows = [subject(1, girths=a), subject(2, girths=b)]
        for first, second, sign in [(a, b, 1), (b, a, -1)]:
            x = value.paired(rows, [(0, 1)], {"1": [capture(first)], "2": [capture(second)]})
            for metric in ["girth", "centered"]:
                self.assertAlmostEqual(x[metric]["height"]["reduction_cm"], sign * 10 / 3)

    def test_alert_subgroups_are_disjoint_by_pair_with_people_in_both(self):
        coeff = [np.zeros((n, len(value.KEYS))) for n in (4, 10)]
        for c in coeff:
            c[0, :3] = [90, 75, 95]
        rows = [subject(i) for i in range(11)]
        good = capture((90, 75, 95))
        alerts = capture((100, 85, 105))
        for i in (0, 1):
            good[i]["flags"] = ["front_cropped"]
            alerts[i]["flags"] = ["arms"] if i else ["shape", "residual"]
        stats = value.ordinary(rows + rows, [good] * 11 + [alerts] * 11, coeff)
        for key in value.MODES:
            panel = stats[key]
            self.assertEqual((panel["primary"]["people"], panel["primary"]["pairs"]), (11, 22))
            for group, avg in [("pose_or_shape", 10), ("other", 0)]:
                cell = panel["alerts"][group]
                self.assertEqual((cell["people"], cell["pairs"], cell["images_cm"]), (11, 11, avg))

    def test_ordinary_paired_failures_and_missing_labels(self):
        coeff = [np.zeros((n, len(value.KEYS))) for n in (4, 10)]
        for c in coeff:
            c[0, :3] = [90, 75, 95]
        a, b = subject(1), subject(2, girths=(100, 85, 105))
        common = capture((90, 75, 95))
        results = [common] * 4 + [capture((100, 85, 105)), common, "rejected"]
        x = value.ordinary(
            [a] * 4 + [b, subject(3, girths=(94, np.nan, 100)), subject(4)], results, coeff
        )
        self.assertEqual((x["pairs"], x["people"], x["success"]), (7, 4, 6))
        row = x["height_weight"]["primary"]
        self.assertEqual((row["people"], row["pairs"], row["tied"], row["improved"]), (2, 5, 1, 1))
        self.assertEqual((row["baseline_cm"], row["images_cm"]), (5, 0))
        self.assertNotIn("chest", x["height_weight"])
