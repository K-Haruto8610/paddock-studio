"""The pre-start and post-finish clocks belong to the output, not the source race."""
from pathlib import Path
import tempfile
import unittest

import cv2 as cv
import numpy as np

from film38.sequence import schedule
from film38.encode import expression, image_pair


class ChampionsTest(unittest.TestCase):
    def setUp(self):
        self.plan=dict(fps=60,speed=1,start=0,goal=6353,end=6593)
        self.rows=[dict(i=i,src=j) for i,j in enumerate(
            [*range(-360,10,10),14,*range(20,6350,10),*range(6353,6593,10)])]

    def test_output_clock(self):
        pts,finish=schedule(self.plan,self.rows)
        self.assertEqual(len(pts),755)
        self.assertEqual(pts[:60],list(range(0,300,5)))
        self.assertEqual(pts[60:96],list(range(300,480,5)))
        self.assertEqual(pts[96:100],[480,487,490,495])
        self.assertEqual(finish,3657)
        self.assertEqual(pts[730:733],[3650,3657,3662])
        self.assertEqual(pts[-1]+5-finish,120)
        self.assertEqual(pts[-1]+5,3777)
        self.assertEqual(expression(pts),'5*N+2*gte(N,97)-2*gte(N,98)+2*gte(N,731)')
        for frame,k in zip(self.rows,pts[60:],strict=True):
            self.assertIn(2*(k-480)-frame['src'],(0,1))

    def test_no_holds_or_omissions(self):
        for i in (0,36,37,671,694):
            with self.assertRaises(ValueError):
                schedule(self.plan,self.rows[:i]+self.rows[i+1:])
        with self.assertRaises(ValueError):
            schedule(dict(self.plan,end=6353),self.rows)
        self.rows[37]['src']=10
        with self.assertRaises(ValueError):
            schedule(self.plan,self.rows)

    def test_display_starts_on_gate_open_and_continues_after_finish(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for sub in ('intro','clean','inset'):
                (root/sub).mkdir()
            blank=np.full((1080,1920,3),96,np.uint8)
            hud=np.full((248,560,4),255,np.uint8)
            for i in (0,59,60,95,96,731,754):
                name=f"{(i if i<60 else i-60):04}.png"
                self.assertTrue(cv.imwrite(str(root/('intro' if i<60 else 'clean')/name),blank))
                if i>=96:
                    self.assertTrue(cv.imwrite(str(root/'inset'/name),hud))
                visible,clean=image_pair(root,i)
                self.assertTrue(np.array_equal(clean,blank))
                expected=blank.copy()
                if i>=96:
                    expected[808:1056,1336:1896]=255
                self.assertTrue(np.array_equal(visible,expected))
