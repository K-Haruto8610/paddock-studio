"""初動の距離依存とコースの位置別曲率を実測なしの入力で検査する。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/v4'))
from test_interaction import CODE, SEED, WIDTHS, fixture, sm


def draw(name, change=None):
    sim, field = fixture(1600)
    # 架空の出走馬で、直線コースからカーブのあるコースへ替える。
    field.attrs['race']['venue'] = 5
    field.attrs['race']['track'] = 11
    for table in (sim.tmpl, sim.pace.norms[0]):
        table[5, 11, 1600] = table.pop((1, 10, 1600))
    sim.dynamics = name
    return sim.simulate(CODE, K=24, field=field, rng=np.random.default_rng(SEED),
                        intervention=change, trace_sample=0)


class Pack(unittest.TestCase):
    def test_local_turn(self):
        course = sm.local_course(5, 11, 1600.)
        self.assertTrue(np.any(course.turn))
        self.assertEqual(sm.cs.course(5, 'turf').source, 'alignment')
        for venue, kind, source in ((6, 'dirt', 'scaled'), (1, 'turf', 'stadium')):
            self.assertEqual(sm.cs.course(venue, kind).source, source)
        with patch.object(course, 'turn', np.array([-.01, .02] + [0.] * 158)):
            np.testing.assert_allclose(sm.local_curvature(course, np.array([[0., 9.99, 10., 1599., 1600.]])),
                                       [[.001, .001, .002, 0., 0.]])
        for x in (-1., np.nan, np.inf):
            with self.assertRaises(ValueError):
                sm.local_curvature(course, np.array([x]))
        with patch.object(course, 'turn', np.zeros(1)):
            with self.assertRaises(ValueError):
                sm.local_curvature(course, np.array([11.]))
        with patch.object(sm.cs, 'race_course', return_value=course), patch.object(course, 'turn', np.full(160, np.nan)):
            with self.assertRaises(ValueError):
                sm.local_course(5, 11, 1600.)
        for venue, track in ((99, 10), (5, 99)):
            with self.assertRaises(ValueError):
                sm.local_course(venue, track, 1600.)

    def test_fade_and_course(self):
        initial = {}
        step, adjust = sm.Motion.step, sm.opening_adjustment
        for name in ('base', 'curve', 'pack', 'early', 'full', 'sustain'):
            calls = []

            def observe(motion, target, urge, aim_lane, curvature):
                if not motion.x.any():
                    initial[name] = urge.copy()
                if name in ('curve', 'full', 'sustain'):
                    course = sm.cs.race_course(5, 11, 1600.)
                    active = motion.x < motion.distance
                    idx = (motion.x[active] // 10.).astype(int)
                    np.testing.assert_array_equal(curvature[active], abs(course.turn[idx]) / 10.)
                    self.assertTrue((curvature[~active] == 0.).all())
                return step(motion, target, urge, aim_lane, curvature)

            def inspect(seg, x, speed, peak, weight):
                if not calls:
                    calls.append(speed.copy())
                length = 400. if name == 'sustain' else 200.
                np.testing.assert_allclose(weight, 1. / (1. + (x / length) ** 2))
                np.testing.assert_array_equal(peak, 0. if name == 'pack' else speed.max(1, keepdims=True))
                return adjust(seg, x, speed, peak, weight)

            with patch.object(sm.Motion, 'step', observe), patch.object(sm, 'opening_adjustment', inspect):
                draw(name)
            np.testing.assert_array_equal(initial[name], initial['base'])
            if name in ('base', 'curve'):
                self.assertFalse(calls)
            else:
                u = initial[name] - .5
                inside = abs(u) < .5
                np.testing.assert_allclose(calls[0][inside], .9 * np.tanh(2. * u[inside]), atol=1e-14)
                self.assertTrue((abs(calls[0]) <= .9).all())

    def test_full_interaction(self):
        before, after = draw('full'), draw('full', (5, 2, 2.))
        a, b = before['trace']['steps'], after['trace']['steps']
        self.assertEqual(a[:5], b[:5])
        for key in ('toLane', 'reserve'):
            self.assertTrue(any(i['horses'][n][key] != j['horses'][n][key]
                                for i, j in zip(a, b) for n in (set(i['horses']) & set(j['horses'])) - {'2'}))
        self.assertTrue(np.any(before['lead600'] != after['lead600']))
        sim, _ = fixture(1600)
        for r in (before, after):
            finish = r['lead'][:, -1, None] + r['mark_gap'][1600.]
            start = r['lead'][:, -4, None] + r['mark_gap'][1000.]
            np.testing.assert_array_equal(r['last3'], finish - start)
            np.testing.assert_array_equal(r['T'], finish)
            with patch.object(sm.om, 'widths', return_value=WIDTHS):
                shown = sm.race_json(r, h=sim.h,
                                     scale=sim.pace_scale(r['race']))
            run = shown['v4']['runShown']
            self.assertEqual(run, sm.medoid(r))
            order = r['nums'][np.argsort(finish[run], kind='stable')]
            for rank, horse in enumerate(order, 1):
                self.assertEqual(shown['horses'][str(horse)]['finish']['rank'], rank)
