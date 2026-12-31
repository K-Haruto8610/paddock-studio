"""前半の希望速度に追加秒を反映する接続だけを、架空の方策・追加秒で検査する。"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from test_interaction import CODE, SEED, fixture, sm


class SlowIntent(unittest.TestCase):
    def setUp(self):
        self.sim, self.field = fixture(1600)
        self.prior = object()
        self.field['pace_expected'] = .125

    def draw(self, **kwargs):
        return self.sim.simulate(CODE, K=6, field=self.field.iloc[::-1], rng=np.random.default_rng(SEED), **kwargs)

    def test_prior_changes_only_the_center(self):
        sim = self.sim

        def extra(prior, code, field):
            self.assertIs(prior, self.prior)
            self.assertEqual(code, CODE)
            self.assertEqual(field.UMABAN.tolist(), list(range(1, 7)))
            np.testing.assert_array_equal(field.pace_expected, .125)
            return .375

        with patch.dict(sys.modules, slow_prior=SimpleNamespace(adjustment=extra)):
            sim.dynamics = 'sustain'
            reference = self.draw()
            sim.dynamics, sim.slow, sim.slow_prior = 'sustain', 'intent', self.prior
            adjusted = self.draw()
            self.assertTrue(np.any(reference['lead600'] != adjusted['lead600']))
            # 乱数、S0 への pe、ほかの条件を変えず c0 だけに同じ秒を加えた場合と一致。
            sim.dynamics = 'sustain'
            with patch.dict(sim.pace.c[0], c0=.375):
                expected = self.draw()
            for key in ('pe', 'P', 'lead', 'T', 't600', 'last3', 'motion', 'gap', 'lane'):
                np.testing.assert_equal(adjusted[key], expected[key])
            sim.dynamics = 'sustain'
            np.testing.assert_equal(self.draw()['T'], reference['T'])

    def test_registered_settings_consumed_once(self):
        names = ('intent', 'mutual', 'chase', 'pair', 'field', 'track', 'balanced', 'mild', 'firm', 'quiet')
        self.assertEqual(tuple(sm.SLOW), names)
        sim = self.sim
        old = self.draw()
        with patch.dict(sys.modules, slow_prior=SimpleNamespace(adjustment=lambda *args: .5)):
            for name in names:
                a, _, _ = sm.SLOW[name]
                sim.dynamics, sim.slow = 'sustain', name
                if a is not None:
                    sim.slow_prior = self.prior
                self.draw()
                self.assertFalse({'dynamics', 'slow', 'slow_prior'} & vars(sim).keys())
        np.testing.assert_equal(old['T'], self.draw()['T'])
        # 同じ B・C のまま全量と半量を比較する。
        def run(name, seconds):
            sim.dynamics, sim.slow, sim.slow_prior = 'sustain', name, self.prior
            with patch.dict(sys.modules, slow_prior=SimpleNamespace(adjustment=lambda *args: seconds)):
                return self.draw()['lead']
        for full, half in [('balanced', 'mild'), ('firm', 'quiet')]:
            np.testing.assert_equal(run(full, .25), run(half, .5))

    def test_reject_mixed_or_unregistered(self):
        sim = self.sim
        for settings in (dict(slow='mutual'), dict(dynamics='full', slow='mutual'),
                         dict(dynamics='sustain', slow=None), dict(dynamics='sustain', slow='unknown'),
                         dict(dynamics='sustain', slow='intent'), dict(slow_prior=self.prior),
                         dict(dynamics='sustain', slow='chase', slow_prior=self.prior)):
            vars(sim).update(settings)
            with self.assertRaises(ValueError):
                self.draw()
            self.assertFalse({'dynamics', 'slow', 'slow_prior'} & vars(sim).keys())
        for key in ('_rc_original', 'simulate'):
            with patch.object(sim, key, sim.simulate, create=True):
                sim.dynamics, sim.slow = 'sustain', 'mutual'
                with self.assertRaises(ValueError):
                    self.draw()
        sim.dynamics, sim.slow = 'sustain', 'mutual'
        with self.assertRaises(ValueError):
            self.draw(pe_override=0.)
        sim.dynamics, sim.slow, sim.slow_prior = 'sustain', 'intent', self.prior
        with patch.dict(sys.modules, slow_prior=SimpleNamespace(adjustment=lambda *args: np.nan)):
            with self.assertRaises(ValueError):
                self.draw()
        self.assertFalse({'dynamics', 'slow', 'slow_prior'} & vars(sim).keys())
