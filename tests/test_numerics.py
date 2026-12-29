"""對照獨立切面、有限差分和 GNM 的原始參數重建。"""

import unittest

import numpy as np
import trimesh
from scipy.spatial import ConvexHull

from gnm_measure import GIRTHS, between, horizontal, limb_cut, measure, tapes
from gnm_model import body
from gnm_solver import profile_edges, volume


class NumericTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = body()
        cls.x = cls.b.for_height(1.723)
        cls.v = cls.b.vertices(cls.x)
        cls.j = cls.b.skeleton(cls.x)

    def test_identity_map(self):
        b = self.b
        x = np.random.default_rng(4).normal(size=b.n) * 0.37
        identity = (x @ b.mapping).astype(np.float32)
        np.testing.assert_allclose(b.vertices(x), b.g(identity=identity), atol=3e-6)
        np.testing.assert_allclose(
            b.skeleton(x), b.g.joint_positions_bind_pose(identity), atol=3e-6
        )

    def test_project_height(self):
        b = self.b
        for h in (1.42, 1.70, 1.97):
            x = b.for_height(h, self.x)
            self.assertAlmostEqual(float(np.ptp(b.vertices(x)[:, 1])), h, places=5)

    def test_tape_matches_trimesh(self):
        b = self.b
        mesh = trimesh.Trimesh(self.v, b.surface, process=False)
        self.assertTrue(mesh.is_watertight)
        sizes, paths = measure(b, self.v, self.j)
        self.assertEqual(set(paths), set(GIRTHS))
        self.assertGreaterEqual(sizes["waist"], sizes["natural_waist"])
        for key, tape in paths.items():
            with self.subTest(key=key):
                origin = tape.path.mean(0)
                normal = np.linalg.svd(tape.path - origin, full_matrices=False)[2][-1]
                section = mesh.section(plane_normal=normal, plane_origin=origin)
                nearest = min(
                    section.discrete, key=lambda loop: np.linalg.norm(loop.mean(0) - origin)
                )
                hull = ConvexHull(np.delete(nearest, np.argmax(abs(normal)), axis=1))
                loop = nearest[hull.vertices]
                perimeter = np.linalg.norm(loop - np.roll(loop, 1, axis=0), axis=1).sum()
                self.assertAlmostEqual(sizes[key], perimeter, places=5)

    def test_neck_follows_axis_under_rotation(self):
        b = self.b
        reference = tapes(b, self.v, self.j, ["neck"])["neck"]
        rotation = np.array([[1, 0, 0], [0, 0.6, 0.8], [0, -0.8, 0.6]])
        joints = self.j @ rotation
        neck = tapes(b, self.v @ rotation, joints, ["neck"])["neck"]
        start, end = joints[b.jid["neck"]], joints[b.jid["head"]]
        axis = end - start
        fractions = (neck.path - start) @ axis / (axis @ axis)
        np.testing.assert_allclose(fractions, fractions[0], atol=1e-12)
        self.assertGreaterEqual(fractions[0], 0.46 - 1e-12)
        self.assertLessEqual(fractions[0], 0.72 + 1e-12)
        self.assertAlmostEqual(neck.value, reference.value, places=10)

    def test_limb_planes_on_both_sides(self):
        for side in ("left", "right"):
            for first, last, names in (
                ("arm", "elbow", ("bicep",)),
                ("elbow", "hand", ("forearm", "wrist")),
                ("leg", "knee", ("thigh",)),
                ("knee", "foot", ("calf", "ankle")),
            ):
                a, b = (self.j[self.b.jid[f"{side}_{joint}"]] for joint in (first, last))
                for name in names:
                    with self.subTest(side=side, name=name):
                        path = limb_cut(self.b, self.v, self.j, name, side).tape(self.b).path
                        np.testing.assert_allclose((path - path[0]) @ (b - a), 0, atol=1e-12)

    def test_gradients(self):
        b, v, j = self.b, self.v, self.j
        direction = np.random.default_rng(1921).normal(size=b.n)
        direction /= np.linalg.norm(direction)
        dv = b.jac_v @ direction
        dj = b.jac_j @ direction
        epsilon = 1e-6

        def check(fn, tolerance=2e-7):
            value, jac = fn(v, j)
            upper = fn(v + epsilon * dv, j + epsilon * dj)[0]
            lower = fn(v - epsilon * dv, j - epsilon * dj)[0]
            self.assertTrue(np.all(np.isfinite(value)))
            np.testing.assert_allclose(
                jac @ direction, (upper - lower) / (2 * epsilon), atol=tolerance, rtol=1e-5
            )

        def sliced(values, joints):
            point, derivative = between(b, joints, "spine_1", "spine_3", 0.125)
            tape = horizontal(values, b.edges["torso"], point[1], derivative[1]).tape(b)
            return tape.value, tape.gradient

        def arm(values, joints):
            tape = limb_cut(b, values, joints, "bicep").tape(b)
            return tape.value, tape.gradient

        def neck(values, joints):
            tape = tapes(b, values, joints, ["neck"])["neck"]
            return tape.value, tape.gradient

        check(neck)
        check(sliced)
        check(arm)
        check(lambda values, _: volume(b, values))
        for axis in (0, 2):

            def width(values, _, axis=axis):
                heights = np.array([0.87, 1.045, 1.175, 1.213])
                _, result, gradient, _ = profile_edges(
                    values, b.jac_v, b.edges["torso"], heights, axis, 3.5
                )
                return result, gradient

            check(width)

    def test_bounds_and_width(self):
        for axis in (0, 2):
            args = (
                self.v,
                self.b.jac_v,
                self.b.edges["torso"],
                np.array([-0.05, 0.886, 1.01, 1.25, 1.91]),
                axis,
                3.5,
            )
            keep, lo, hi = profile_edges(*args, bounds_only=True)
            valid, width, grad, slope = profile_edges(*args)
            np.testing.assert_array_equal(valid, keep)
            np.testing.assert_allclose(width, hi - lo)
            self.assertEqual(grad.shape, (len(width), self.b.n))
            self.assertEqual(len(width), 3)
            self.assertEqual(len(width), len(slope))
