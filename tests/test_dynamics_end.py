"""研究用の切替と、区間内の方策・余力の速度換算。架空の入力だけで検査する。"""
import unittest
from unittest.mock import patch

import numpy as np

from test_interaction import CODE, K, SEED, WIDTHS, advance, fixture, sm, state


class ClosingDynamics(unittest.TestCase):
    def test_relative_rate(self):
        # 他の試行、抜けた試行番号、区間内に1頭しかいない場合を含む。
        trial = np.array([0, 0, 2, 5, 5])
        mu = np.array([.5, 1.5, 4., 4., 8.])
        noise = np.array([.2, .4, .9, 0., .5])
        expected = (np.array([-.5, .5, 0., -2., 2.]) + noise) / 450.
        for offset in (0., np.array([3., 3., 8., -1., -1.])):
            np.testing.assert_allclose(sm.relative_rate(trial, mu + offset, noise, 450.), expected)

    def test_reserve(self):
        # 半分の地点で基礎消耗は .21。超過のないときも余力の更新はそのまま。
        for used in (0., .21, .36, 1.):
            for excess_only in (True, False):
                m = state([800.], [0], [16.])
                m.reserve.fill(1. - used)
                m.excess_only = excess_only
                event = advance(m, [16.], [.5], 0.)
                spent = max(0., used - .21) if excess_only else used
                speed = 16. - 1.4 * spent ** 2
                self.assertAlmostEqual(event['wantedSpeed'][0, 0], speed)
                self.assertAlmostEqual(m.reserve[0, 0], max(0., 1. - used - speed * .42 / 1600.))

    def test_switches(self):
        self.assertEqual(sm.DYNAMICS, dict(base='', relative='R', reserve='E', late='RE',
                                         pace='P', pack='G', curve='C', early='PG',
                                         full='REPGC', sustain='REPGC'))
        sim, field = fixture(1600)
        def draw():
            return sim.simulate(CODE, K=6, field=field, rng=np.random.default_rng(SEED))
        sim.dynamics = 'unknown'
        with self.assertRaisesRegex(ValueError, '未登録'):
            draw()
        original = draw()
        for name in ('relative', 'reserve', 'late', 'base'):
            sim.dynamics = name
            r = draw()
            self.assertNotIn('dynamics', vars(sim))
            self.assertEqual(np.array_equal(r['last3'], original['last3']), name == 'base')
            if name == 'base':
                for key in ('T', 'lead', 't600', 'P'):
                    np.testing.assert_array_equal(r[key], original[key])
                for key in ('gap', 'lane', 'mark_gap', 'motion'):
                    for label, values in original[key].items():
                        np.testing.assert_array_equal(r[key][label], values)
        np.testing.assert_array_equal(draw()['T'], original['T'])

    def test_training_distance_and_dynamic_state(self):
        sim, field = fixture(1600)
        sim.dynamics = 'relative'
        dynamic = sim.pol['S3'].dynamic
        observed = []
        def capture(vals):
            np.testing.assert_array_equal(vals['seg_len'], 590.)
            np.testing.assert_array_equal(vals['dist_remaining'], 590.)
            observed.append(vals['gap_start'].copy())
            return dynamic(vals)
        with patch.object(sim.pol['S3'], 'dynamic', capture):
            sim.simulate(CODE, K=6, field=field, rng=np.random.default_rng(SEED))
        self.assertGreater(len(observed), 1)
        self.assertGreater(np.ptp(np.concatenate(observed)), 0.)

    def test_neighbour_and_same_run(self):
        sim, field = fixture(1600)
        def draw(change):
            sim.dynamics = 'late'
            return sim.simulate(CODE, K=K, field=field, rng=np.random.default_rng(SEED),
                                intervention=change, trace_sample=0)
        before, after = draw(None), draw((5, 2, 2.))
        a, b = before['trace']['steps'], after['trace']['steps']
        self.assertEqual(a[:5], b[:5])
        self.assertTrue(any(i['horses'][n]['toLane'] != j['horses'][n]['toLane']
                            for i, j in zip(a, b) for n in (set(i['horses']) & set(j['horses'])) - {'2'}))
        self.assertTrue(np.any(before['lead600'] != after['lead600']))
        for r in (before, after):
            finish = r['lead'][:, -1, None] + r['mark_gap'][1600.]
            start = r['lead'][:, -4, None] + r['mark_gap'][1000.]
            np.testing.assert_array_equal(r['last3'], finish - start)
            np.testing.assert_array_equal(r['T'], finish)
            with patch.object(sm.om, 'widths', return_value=WIDTHS):
                shown = sm.race_json(r, h=sim.h, scale=sim.pace_scale(field.attrs['race']))
            order = r['nums'][np.argsort(finish[shown['v4']['runShown']], kind='stable')]
            for rank, horse in enumerate(order, 1):
                self.assertEqual(shown['horses'][str(horse)]['finish']['rank'], rank)
