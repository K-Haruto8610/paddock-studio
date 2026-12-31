"""架空の6頭で、負荷式の変更と終盤2項の除去が独立であることを検査する。"""
import unittest
from unittest.mock import patch

import numpy as np

from test_spread import inputs


A = dict(dynamics='sustain', spread='intent')
B = dict(A, load='r1_load')
C = dict(A, load='r1_remove')
D = dict(A, load='r1')


class Split(unittest.TestCase):
    def setUp(self):
        self.sim, self.field = inputs.fixture(1600)
        self.end = None

    def run_race(self, settings, **options):
        vars(self.sim).update(settings)
        rng = np.random.default_rng([42, int(inputs.CODE)])
        try:
            result = self.sim.simulate(inputs.CODE, K=8, field=self.field, rng=rng, trace_sample=0, **options)
        finally:
            self.assertFalse({'dynamics', 'spread', 'load', 'slow', 'slow_prior'} & vars(self.sim).keys())
        if self.end is None:
            self.end = rng.bit_generator.state
        self.assertEqual(rng.bit_generator.state, self.end)
        return result

    def test_remove_is_exactly_two_terms_with_either_load(self):
        # 補正を残す側で両係数だけを0にすれば、実走負荷の有無を問わず全経路が一致する。
        for with_terms, without_terms in ((A, C), (B, D)):
            removed = self.run_race(without_terms)
            with patch.dict(self.sim.pace.late, d2=0.), patch.object(self.sim, 'm2_k', 0.):
                neutral = self.run_race(with_terms)
            self.assertEqual(neutral['trace'], removed['trace'])
            for key in ('lead', 'P', 't600', 'last3', 'T', 'motion', 'mark_gap', 'lane'):
                np.testing.assert_equal(neutral[key], removed[key])
            original = self.run_race(with_terms)
            for change in (patch.dict(self.sim.pace.late, d2=2.), patch.object(self.sim, 'm2_k', -2.)):
                with change:
                    self.assertFalse(np.array_equal(original['T'], self.run_race(with_terms)['T']))
                    np.testing.assert_array_equal(removed['T'], self.run_race(without_terms)['T'])

    def test_load_and_clocks(self):
        for legacy, realized in ((A, B), (C, D)):
            before, after = self.run_race(legacy), self.run_race(realized)
            self.assertEqual(set(before['motion']), {'outside', 'restart', 'reserve'})
            m = after['motion']
            np.testing.assert_array_equal(m['load'], .004 * m['excess'] + .013 * m['restart'])
            np.testing.assert_allclose(m['traveled'], 1600. + m['outside'], rtol=0., atol=1e-10)
            np.testing.assert_array_equal(m['reserve'], np.maximum(0., 1. - .42 * m['traveled'] / 1600. - m['load']))
            self.assertFalse(np.array_equal(before['t600'], after['t600']))
            for result in (before, after):
                at = result['lead'][:, -4, None] + result['mark_gap'][1000]
                finish = result['lead'][:, -1, None] + result['mark_gap'][1600]
                np.testing.assert_array_equal(result['t600'], at)
                np.testing.assert_array_equal(result['T'], finish)
                np.testing.assert_array_equal(result['last3'], finish - at)

    def test_common_level_and_residual_draw_still_apply(self):
        for variant in (B, C):
            original = self.run_race(variant)
            for coefficient in ('d0', 'd1', 'sd'):
                with patch.dict(self.sim.pace.late, {coefficient: 2.}):
                    self.assertFalse(np.array_equal(original['T'], self.run_race(variant)['T']))

    def test_rejected_inputs_also_consume_switches(self):
        for variant in (B, C):
            for settings in (dict(load=variant['load']), dict(variant, spread='speed'),
                             dict(variant, dynamics='full'), dict(variant, slow='mutual'),
                             dict(variant, slow_prior=None), dict(variant, load=variant['load'] + 's')):
                with self.subTest(settings=settings), self.assertRaises(ValueError):
                    self.run_race(settings)
            with self.assertRaises(ValueError):
                self.run_race(variant, pe_override=0.)
            for name in ('simulate', '_rc_original'):
                with patch.object(self.sim, name, self.sim.simulate, create=True), self.assertRaises(ValueError):
                    self.run_race(variant)
            with patch.dict(self.field.attrs, track=None), self.assertRaisesRegex(ValueError, '馬場'):
                self.run_race(variant)
            with patch.object(self.sim.pace, 'late', None), self.assertRaisesRegex(ValueError, 'P2'):
                self.run_race(variant)
            with patch.object(self.sim, 'late_prior', {}), self.assertRaisesRegex(ValueError, 'P2'):
                self.run_race(variant)
