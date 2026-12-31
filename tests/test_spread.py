"""順3の5案を、実績・学習資産・DBを使わない架空の6頭で照合する。"""
from importlib import import_module
import os
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

import numpy as np

from check_interaction import NoDatabase


def synthetic_inputs():
    # 既存の合成入力を読み込む間だけ、DB設定の代わりに接続を拒否する設定を渡す。
    config = ModuleType('backend.config')
    config.settings = NoDatabase()
    with patch.dict(os.environ, KEIBA_SOURCE='tests'):
        sys.modules.setdefault('backend.config', config)
        try:
            inputs = import_module('test_interaction')
        finally:
            if sys.modules.get('backend.config') is config:
                del sys.modules['backend.config']
    for module, file in ((inputs, 'tests/test_interaction.py'), (inputs.sm, 'scripts/v4/simulator.py')):
        if Path(module.__file__).resolve() != Path(file).resolve():
            raise RuntimeError(f'読み込み元が提出版と異なります {file}')
    return inputs


inputs = synthetic_inputs()
sm = inputs.sm
NAMES = ('speed', 'intent', 'overlap', 'speed_overlap', 'intent_overlap')


class Spread(unittest.TestCase):
    def setUp(self):
        self.sim, self.field = inputs.fixture(1600)

    def run_race(self, **settings):
        rng = np.random.default_rng(inputs.SEED)
        race = self.sim.simulate(inputs.CODE, field=self.field, rng=rng, K=8, **settings)
        self.assertFalse({'dynamics', 'spread', 'slow', 'slow_prior'} & vars(self.sim).keys())
        return race, rng.bit_generator.state

    def test_isolation_and_same_draws(self):
        self.assertEqual(tuple(sm.SPREAD), NAMES)
        plain, _ = self.run_race()
        self.sim.dynamics = 'sustain'
        control, rng = self.run_race()
        for name in NAMES:
            with self.subTest(candidate=name):
                self.sim.dynamics, self.sim.spread = 'sustain', name
                result, end = self.run_race()
                self.assertEqual(rng, end)
                self.assertTrue(np.any(control['T'] != result['T']))
                finish = result['lead'][:, -1, None] + result['mark_gap'][1600.]
                at600 = result['lead'][:, -4, None] + result['mark_gap'][1000.]
                np.testing.assert_array_equal(result['T'], finish)
                np.testing.assert_array_equal(result['t600'], at600)
                np.testing.assert_array_equal(result['last3'], finish - at600)
                with patch.object(sm.om, 'widths', return_value=inputs.WIDTHS):
                    shown = sm.race_json(result, h=self.sim.h, scale=self.sim.pace_scale(result['race']))
                index = sm.medoid(result)
                self.assertEqual(index, shown['v4']['runShown'])
                order = result['nums'][np.argsort(finish[index], kind='stable')]
                self.assertEqual([shown['horses'][str(h)]['finish']['rank'] for h in order], list(range(1, 7)))
        np.testing.assert_array_equal(plain['T'], self.run_race()[0]['T'])
        self.sim.dynamics = 'sustain'
        np.testing.assert_array_equal(control['T'], self.run_race()[0]['T'])

    def test_reject_mixed_settings_even_when_previous_run_failed(self):
        for invalid in (dict(spread=None), dict(spread=[]), dict(spread='bad'), dict(dynamics='base'),
                        dict(dynamics='full'), dict(slow='mutual'), dict(slow_prior=None)):
            self.sim.dynamics, self.sim.spread = 'sustain', 'intent'
            vars(self.sim).update(invalid)
            with self.assertRaisesRegex(ValueError, '残り600m'):
                self.run_race()
            self.assertFalse({'dynamics', 'spread', 'slow', 'slow_prior'} & vars(self.sim).keys())
        for key in ('_rc_original', 'simulate'):
            with patch.object(self.sim, key, self.sim.simulate, create=True):
                self.sim.dynamics, self.sim.spread = 'sustain', 'speed'
                with self.assertRaisesRegex(ValueError, '残り600m'):
                    self.run_race()
        self.sim.dynamics, self.sim.spread = 'sustain', 'overlap'
        with self.assertRaisesRegex(ValueError, '残り600m'):
            self.run_race(pe_override=0.)
        self.sim.spread = 'intent'
        with self.assertRaisesRegex(ValueError, '残り600m'):
            self.run_race()

    def test_distance_weights_and_overlap_switches(self):
        original, adjust = sm.Motion.step, sm.opening_adjustment
        for name in NAMES:
            initial, seen = [], set()
            half = 400. if name == 'overlap' else 100.

            def opening(seg, x, speed, peak, weight):
                expected = 1. / (1. + (x / half) ** 2)
                np.testing.assert_array_equal(weight, expected)
                delta = adjust(seg, x, speed, peak, weight)
                np.testing.assert_array_equal(delta, np.where(seg == 0, expected * (speed - np.where(x < 600., peak, 0.)), 0.))
                return delta

            def observe(motion, target, urge, lane, bend, **options):
                if not initial:
                    initial.append(urge.copy())
                x = motion.x
                expected = initial[0]
                if name.startswith('intent'):
                    expected = .5 + (expected - .5) / (1. + (x / 100.) ** 2)
                np.testing.assert_allclose(urge, expected, rtol=0., atol=2e-16)
                self.assertEqual('policy_brake' in options, name.endswith('overlap'))
                if options:
                    brake = options['policy_brake']
                    np.testing.assert_array_equal(brake[x < 650.], 0.)
                    if (brake > 0.).any():
                        seen.add('brake')
                if (x >= 650.).any():
                    seen.add('later')
                return original(motion, target, urge, lane, bend, **options)

            self.sim.dynamics, self.sim.spread = 'sustain', name
            with self.subTest(candidate=name), patch.object(sm, 'opening_adjustment', opening), \
                    patch.object(sm.Motion, 'step', observe):
                self.run_race()
                self.assertIn('later', seen)
                self.assertEqual('brake' in seen, name.endswith('overlap'))

    def test_overlap_clips_both_wishes_after_same_intervention(self):
        # S1で方策の減速を1.8に固定し、介入で上限・下限をまたがせる。
        original = sm.Motion.step
        for cruise, tick, change, want, brake in ((20.5, 43, 3., 21.7, .3), (12.5, 65, -2., 10., .5)):
            self.sim.pace.norms[0][1, 10, 1600] = sm.lead_marks(1600) / cruise + 1.
            self.sim.dynamics, self.sim.spread = 'sustain', 'overlap'
            measured = []

            def capture(motion, target, urge, lane, bend, *, policy_brake):
                measured.append((motion.x[0, 1], target[0, 1], policy_brake[0, 1]))
                return original(motion, target, urge, lane, bend, policy_brake=policy_brake)

            with patch.object(sm, 'relative_rate', return_value=1.), patch.object(sm.Motion, 'step', capture):
                self.run_race(sample=False, intervention=(tick, 2, change))
            x, target, effective = measured[tick]
            self.assertTrue(650. <= x < 1000.)
            self.assertAlmostEqual(target, want)
            self.assertAlmostEqual(effective, brake)

    def test_overlap_retains_larger_penalty_and_realized_cost(self):
        # 800m地点で基礎消耗0.21、超過0.5、余力減速0.35。加速・減速なし・重なりの両側を確認。
        for policy in (-.1, 0., .1, .35, .6):
            motion = inputs.state([800.], [0], [16.])
            motion.excess_only = True
            motion.reserve.fill(.29)
            event = motion.step(np.array([[16. - policy]]), np.array([[.5]]), motion.lane.copy(),
                                np.zeros_like(motion.x), policy_brake=np.array([[max(0., policy)]]))
            expected = 16. - min(policy, 0.) - max(policy, .35)
            self.assertAlmostEqual(event['wantedSpeed'][0, 0], expected)
            self.assertAlmostEqual(motion.reserve[0, 0], .29 - .42 * expected / 1600.)

    def test_one_neighbour(self):
        def draw(change):
            self.sim.dynamics, self.sim.spread = 'sustain', 'intent_overlap'
            return self.run_race(intervention=change, trace_sample=0)[0]

        before, after = draw(None), draw((5, 2, 2.))
        self.assertEqual(before['trace']['steps'][:5], after['trace']['steps'][:5])
        other = before['nums'] != 2
        self.assertTrue(np.any(before['motion']['reserve'][:, other] != after['motion']['reserve'][:, other]))
        self.assertTrue(np.any(before['t600'][:, other] != after['t600'][:, other]))
