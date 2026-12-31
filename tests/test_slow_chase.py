"""4角までの追走と余力を架空の出走馬で確認する。"""
import unittest
from unittest.mock import patch

import numpy as np

from test_interaction import CODE, SEED, WIDTHS, fixture, sm


class SlowChase(unittest.TestCase):
    def test_front_group_excludes_finishers_by_trial(self):
        # 5頭なら2番手、4頭になれば先頭を追う。完走馬は参照にも追走にも入らない。
        x = np.array([[140., 108., 100., 103., 104.],
                      [1600., 108., 100., 103., 104.],
                      [1600., 1600., 101., 1600., 1600.],
                      [1600.] * 5])
        delta = sm.chase_adjustment(x, np.ones_like(x), x < 1600., 1010.)
        np.testing.assert_allclose(delta, [[0., 0., .17, 0., 0.], [0., 0., .17, 0., 0.],
                                           [0.] * 5, [0.] * 5])
        x[1, 1] = 120.
        self.assertAlmostEqual(sm.chase_adjustment(x, np.ones_like(x), x < 1600., 1010.)[1, 2], .85)

    def test_start_turn_and_energy_boundaries(self):
        x = np.array([[200., 99.99, 100., 120.], [130., 125., 117.5, 110.],
                      [130., 100., 100., 100.]])
        e = np.ones_like(x)
        e[2, 1:] = [.20, .45, .70]
        delta = sm.chase_adjustment(x, e, x < 1600., 120.)
        np.testing.assert_allclose(delta, [[0., 0., .85, 0.], [0., 0., .425, .85],
                                           [0., 0., .425, .85]])
        for col in (5., 20.):
            x = np.array([[150., 150. - col]])
            self.assertAlmostEqual(sm.chase_adjustment(x, np.ones_like(x), x < 1600., 200.)[0, 1],
                                   0. if col == 5. else .85)

    def test_unique_turn_required(self):
        for name in ('f600+c3', 'f600+c4'):
            sim, f = fixture(1600)
            points = next(iter(sim.tmpl.values()))['points']
            points[1:3] = [('c4' if name == 'f600+c4' else 'c3', 650.), (name, 1010.)]
            sim.dynamics, sim.slow = 'sustain', 'chase'
            with self.assertRaisesRegex(ValueError, '4角'):
                sim.simulate(CODE, K=3, field=f)

    def test_chase_and_interaction(self):
        sim, f = fixture(1600)

        def draw(change=None):
            sim.dynamics = 'sustain'
            return sim.simulate(CODE, K=16, field=f, rng=np.random.default_rng(SEED),
                                intervention=change, trace_sample=0)

        reference = draw()
        sim.slow = 'chase'
        before = draw()
        sim.slow = 'chase'
        after = draw((5, 2, 2.))
        np.testing.assert_array_equal(draw()['T'], reference['T'])
        self.assertTrue(np.any(reference['gap']['f600+c4'] != before['gap']['f600+c4']))
        self.assertTrue(np.any(reference['motion']['reserve'] != before['motion']['reserve']))
        self.assertEqual(before['trace']['steps'][:5], after['trace']['steps'][:5])
        other = before['nums'] != 2
        self.assertTrue(np.any(before['motion']['reserve'][:, other] != after['motion']['reserve'][:, other]))
        self.assertTrue(np.any(before['gap']['c3'][:, other] != after['gap']['c3'][:, other]))
        self.assertTrue(np.any(before['lead600'] != after['lead600']))
        for race in (before, after):
            clocks = race['lead'][:, -1, None] + race['mark_gap'][1600.]
            np.testing.assert_array_equal(clocks, race['T'])
            np.testing.assert_array_equal(clocks - race['t600'], race['last3'])
            with patch.object(sm.om, 'widths', return_value=WIDTHS):
                shown = sm.race_json(race, h=sim.h, scale=sim.pace_scale(race['race']))
            k = shown['v4']['runShown']
            self.assertEqual(k, sm.medoid(race))
            order = race['nums'][np.argsort(clocks[k], kind='stable')]
            self.assertEqual([shown['horses'][str(n)]['finish']['rank'] for n in order], list(range(1, 7)))
