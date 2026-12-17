"""Test the pre-race section independently from the films on the production drive."""
from pathlib import Path
import tempfile
import unittest

import cv2 as cv
import numpy as np

from film37 import encode


class IntroTest(unittest.TestCase):
    def test_start_and_finish(self):
        rows = [{'i': i, 'src': j} for i, j in enumerate([*range(0, 5648, 10), 5648])]
        pts = encode.timeline(rows, 2824)
        self.assertEqual(len(pts), 626)
        self.assertEqual(pts[:61], list(range(0, 301, 5)))
        self.assertEqual(pts[-3:], [3115, 3120, 3124])
        self.assertEqual(pts[-1] + 1, 3125)
        for row, k in zip(rows, pts[60:], strict=True):
            self.assertEqual((k - 300) * 2, row['src'])
        with self.assertRaises(ValueError):
            encode.timeline(rows[:-1], 2824)
        rows[12]['src'] += 1
        with self.assertRaises(ValueError):
            encode.timeline(rows, 2824)

    def test_chapters_use_leader(self):
        rows = [{'field': [{'at': x - 8}, {'at': x}]} for x in [0, 399, 400, 810, 1001, 1202, 1403, 1504, 1600]]
        chapters = encode.chapters(rows, list(range(0, 345, 5)))
        self.assertEqual(list(chapters.values()), [0, 300, 310, 315, 320, 325, 330, 335])

    def test_keep_approved_version(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            with self.assertRaisesRegex(ValueError, 'preserve the approved'):
                encode.check_inputs(path, path)

    def test_inset_begins_on_gate_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            race = root / 'race'
            for path in (root / 'intro', root / 'inset', race / 'clean'):
                path.mkdir(parents=True)
            image = np.full((1080, 1920, 3), 51, np.uint8)
            panel = np.full((248, 560, 4), 255, np.uint8)
            self.assertTrue(cv.imwrite(str(root / 'intro/0059.png'), image))
            self.assertTrue(cv.imwrite(str(root / 'inset/0000.png'), panel))
            self.assertTrue(cv.imwrite(str(race / 'clean/0000.png'), image))
            for arr in encode.layout(root, race, 59):
                self.assertTrue(np.array_equal(arr, image))
            program, clean = encode.layout(root, race, 60)
            self.assertTrue(np.array_equal(clean, image))
            image[808:1056, 1336:1896] = 255
            self.assertTrue(np.array_equal(program, image))
