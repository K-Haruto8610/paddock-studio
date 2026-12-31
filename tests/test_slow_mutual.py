"""競りの相手の状態と、希望速度・余力への反映を架空の馬で確かめる。"""
import unittest

import numpy as np

from test_interaction import CODE, SEED, advance, fixture, sm, state


def pair(x, speed, urge, energy, threshold):
    m = state(x, [0, 1], speed)
    m.reserve[0] = energy
    m.mutual_min = threshold
    event = advance(m, [17., 17.], urge, 0.)
    return m, event['action'][0].tolist()


class MutualDuel(unittest.TestCase):
    def test_start_and_halfway(self):
        for x, expected in [([0., 0.], [0, 0]), ([19.9, 20.], [0, 0]), ([20., 20.], [1, 1]),
                            ([799., 799.], [1, 1]), ([799., 800.], [0, 0]), ([800., 800.], [0, 0])]:
            with self.subTest(x=x):
                self.assertEqual(pair(x, [17., 17.], [.55, .55], [1., 1.], .55)[1], expected)
        self.assertEqual(pair([0., 0.], [0., 0.], [.55, .55], [1., 1.], None)[1], [1, 1])

    def test_intent_and_reserve(self):
        for energy, urge, threshold, expected in [
                ([1., 1.], [.7, .4], .55, [0, 2]),
                ([1., 1.], [.7, .549], .55, [0, 0]),
                ([1., 1.], [.699, .7], .7, [0, 0]),
                ([1., 1.], [.7, .7], .7, [1, 1]),
                ([.4, 1.], [.7, .7], .7, [0, 0]),
                ([1., .401], [.7, .7], .7, [1, 1])]:
            with self.subTest(energy=energy, urge=urge, threshold=threshold):
                self.assertEqual(pair([100., 100.], [17., 17.], urge, energy, threshold)[1], expected)

    def test_closing_and_speed_boundaries(self):
        for x, v, expected in [([101., 100.], [17., 17.], [0, 1]),
                               ([101., 100.], [17., 17.5], [1, 1]),
                               ([100., 101.], [17.51, 17.], [0, 1]),
                               ([100., 102.5], [17., 17.], [0, 0])]:
            self.assertEqual(pair(x, v, [.8, .8], [1., 1.], .55)[1], expected)

    def test_neighbour_busy_with_outer_horse(self):
        # ③が②に対してのみ捲り。①の隣の②は既に③に反応している。
        m = state([100., 100., 99.], [0, 1, 2], [17.5, 17., 17.8])
        m.mutual_min = .55
        event = advance(m, [17.] * 3, [.8] * 3, 0.)
        self.assertEqual(event['action'][0, :2].tolist(), [0, 3])
        self.assertEqual(event['rival'][0, :2].tolist(), [1, 2])

    def test_energy_and_speed_follow_real_duel(self):
        def draw(u):
            return pair([100., 100.], [17., 17.], [.8, u], [1., 1.], .55)[0]
        quiet, duel = draw(.4), draw(.8)
        self.assertAlmostEqual(quiet.v[0, 0], 17.)
        self.assertAlmostEqual(quiet.reserve[0, 0], 1. - sm.BASE_EFFORT * 17. / 1600.)
        self.assertAlmostEqual(duel.v[0, 0], 17.45)
        self.assertAlmostEqual(duel.reserve[0, 0], 1. - (sm.BASE_EFFORT + .23) * 17.45 / 1600. - .013 * .45)

    def test_switch_reaches_motion_only_once(self):
        sim, f = fixture(1600)

        def draw():
            sim.dynamics = 'sustain'
            return sim.simulate(CODE, K=6, field=f, rng=np.random.default_rng(SEED))

        before = draw()
        sim.slow = 'mutual'
        changed = draw()
        after = draw()
        self.assertTrue(np.any(changed['lead600'] != before['lead600']))
        self.assertTrue(np.any(changed['motion']['reserve'] != before['motion']['reserve']))
        for key in ('P', 'lead', 'T', 't600', 'last3', 'motion', 'gap', 'lane'):
            np.testing.assert_equal(before[key], after[key])
