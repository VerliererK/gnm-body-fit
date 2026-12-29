"""拍攝指南的相機對照與剪影。"""

import hashlib
import io
import json
import re
import unittest
from base64 import b64decode

import numpy as np
from PIL import Image

from gnm_guide import STUDIES, examples, overlap, read_studies, render
from gnm_predict import MODEL_PATH
from gnm_web import GUIDE


class GuideTest(unittest.TestCase):
    def test_camera_illustrations_match_the_studies(self):
        folder = GUIDE.parent
        if not all((folder / f"{name}.json").is_file() for name in (*STUDIES, "testA", "testB")):
            self.skipTest("未附拍攝指南研究彙總")
        digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        studies = read_studies(folder, digest)
        html = render(studies, examples())
        state = json.loads(re.search(r'id="study">(.*?)</script>', html, re.DOTALL)[1])
        self.assertEqual(set(state["indexes"]), set(studies["camera"]))
        self.assertEqual(state["indexes"]["side_15"][0], state["indexes"]["reference"][0])
        self.assertNotEqual(state["indexes"]["side_15"][1], state["indexes"]["reference"][1])

    def test_centered_silhouettes(self):
        a = np.ones((125, 40), bool)
        t = np.pad(a, ((3, 2), (6, 17)))
        first = overlap(a, t)
        self.assertEqual(first, overlap(a, a))
        with Image.open(io.BytesIO(b64decode(first))) as im:
            self.assertEqual(im.size, (360, 510))
            self.assertEqual(im.getpixel((180, 255)), (38, 70, 84, 255))
