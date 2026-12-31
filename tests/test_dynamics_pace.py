"""発馬時の希望速度と実際の先頭時計を合成入力だけで検査する。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/v4'))
from test_interaction import CODE, SEED, fixture, sm


class OpeningPace(unittest.TestCase):
    def test_opening_boundary(self):
        speed = np.array([[.8, .1, -.2, .4], [.1, .2, .5, .5]])
        peak = speed.max(axis=1, keepdims=True)
        # 1試行目の最大意向馬が S0 を抜けても、後続の基準は発馬時のまま。
        seg = np.array([[1, 0, 0, 0], [0, 1, 0, 0]])
        x = np.array([[605., 599.9, 600., 601.], [590., 599., 595., 596.]])
        expected = [[0., -.7, -.2, .4], [-.4, 0., 0., 0.]]
        np.testing.assert_allclose(sm.opening_adjustment(seg, x, speed, peak, 1.), expected)

    def test_pace_from_motion(self):
        sim, field = fixture(1600)
        first = []
        step = sm.Motion.step

        def observe(motion, target, urge, aim_lane, curvature):
            if not motion.x.any():
                first.append((target.copy(), urge.copy()))
            return step(motion, target, urge, aim_lane, curvature)

        def draw(name, change):
            sim.dynamics = name
            return sim.simulate(CODE, K=32, field=field, rng=np.random.default_rng(SEED), intervention=change)

        with patch.object(sm.Motion, "step", observe):
            base = draw("base", None)
            pace = draw("pace", None)
            other = draw("pace", (5, 2, 2.))
        (v0, u0), (vp, up), (vi, ui) = first
        np.testing.assert_array_equal(u0, up)
        np.testing.assert_array_equal(up, ui)
        np.testing.assert_array_equal(vp, vi)
        peak = ((u0 - .5) * 1.8).max(axis=1, keepdims=True)
        np.testing.assert_allclose(vp, v0 - peak)
        self.assertTrue(np.any(base['lead600'] != pace['lead600']))
        self.assertTrue(np.any(other['lead600'] != pace['lead600']))
        for result in (pace, other):
            np.testing.assert_array_equal(result['lead600'], result['lead'][:, 2])
