"""Published, anonymized participants with identical numeric inputs."""

import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import ConvexHull

import gnm_profiles as study
import gnm_web as web
from gnm_predict import MODEL_PATH


class MatchedTest(unittest.TestCase):
    def test_first_capture_per_subject_without_labels(self):
        ids = [
            {"subject_id": i, "height_cm": h, "weight_kg": w}
            for i, h, w in [("a", 160, 66), ("b", 160, 66.1), ("c", 160, 66), ("d", 160, 66)]
        ]
        order = [{"subject_id": k, "photo_id": str(i)} for i, k in enumerate("abaccd")]
        self.assertEqual(
            study.select(ids, order),
            [
                (160, 66, (("a", "0"), ("c", "3"))),
                (160, 66, (("a", "0"), ("d", "5"))),
                (160, 66, (("c", "3"), ("d", "5"))),
            ],
        )

    def test_refuse_other_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hwg_metadata.csv"
            path.write_text("private")
            with self.assertRaises(ValueError):
                study.collect(Path(tmp))

    @unittest.skipUnless(web.PROFILES.is_file(), "未附雙人案例")
    def test_embedded_glbs_tapes_and_common_scale(self):
        html = web.PROFILES.read_bytes().replace(b"\r\n", b"\n")
        payload = json.loads(html.split(b"const cases=", 1)[1].split(b";\nconst get=", 1)[0])
        self.assertNotIn(b"subject_id", html)
        self.assertEqual(study.render(payload), html)
        topology = base64.b64decode(payload["topology"])
        self.assertEqual(len(payload["groups"]), 3)
        digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        signed = []
        for group in payload["groups"]:
            self.assertEqual(len(group["people"]), 2)
            for p in group["people"]:
                signed.append(p["photo"])
                self.assertEqual(p["model"], digest)
                glb = base64.b64decode(p["head"]) + topology + base64.b64decode(p["tail"])
                self.assertEqual(hashlib.sha256(glb).hexdigest(), p["sha256"])
                self.assertEqual(study.split_glb(glb)[1], topology)
                mesh = trimesh.load(io.BytesIO(glb), file_type="glb", process=False, force="mesh")
                self.assertEqual(mesh.faces.shape, (74000, 3))
                self.assertEqual(mesh.vertices.shape, (37105, 3))
                self.assertAlmostEqual(100 * mesh.extents[1], group["height"], delta=1e-4)
                self.assertEqual(set(p["scan"]), set(study.CIRC))
                for k, points in p["paths"].items():
                    path = np.asarray(points)
                    self.assertLess(np.ptp(path[:, 1]), 1e-6)
                    xz = path[:, [0, 2]]
                    self.assertAlmostEqual(100 * ConvexHull(xz).area, p["cm"][k], delta=0.001)
                    plane = mesh.section([0, 1, 0], [0, path[0, 1], 0])
                    ring = max(plane.discrete, key=lambda x: np.ptp(x[:, 0]))
                    self.assertAlmostEqual(
                        100 * ConvexHull(ring[:, [0, 2]]).area, p["cm"][k], delta=0.005
                    )
        self.assertEqual(signed, list(study.PHOTOS))
