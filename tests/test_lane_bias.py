"""架空の競走で、馬番の診断の切替と試行別の記録を確かめる。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

from test_spread import inputs, sm


# 合成入力の初期化で regime_card が読み込んだ抽出処理を、提出版から直接照合する。
regime_replay = sys.modules['regime_replay']
if Path(regime_replay.__file__).resolve() != Path('scripts/v4/regime_replay.py').resolve():
    raise RuntimeError('読み込み元が提出版と異なります scripts/v4/regime_replay.py')

BASES = (dict(dynamics='sustain'), dict(dynamics='sustain', spread='intent'))
MODES = ('control', 'no_outside', 'no_sweep', 'neither')


class LaneBias(unittest.TestCase):
    def setUp(self):
        self.sim, self.field = inputs.fixture(1600)
        # 合成入力の既定コースは全区間の曲率が0。順2の検査と同じ東京芝で弧長も比べる。
        self.field.attrs['race']['venue'] = 5
        self.field.attrs['race']['track'] = 11
        for table in (self.sim.tmpl, self.sim.pace.norms[0]):
            table[5, 11, 1600] = table.pop((1, 10, 1600))
        self.end = None

    def race(self, settings, **options):
        vars(self.sim).update(settings)
        rng = np.random.default_rng([42, int(inputs.CODE)])
        try:
            result = self.sim.simulate(inputs.CODE, K=8, field=self.field, rng=rng, trace_sample=0, **options)
        finally:
            self.assertFalse({'dynamics', 'spread', 'load', 'slow', 'slow_prior', 'lane_bias'} & vars(self.sim).keys())
        if self.end is None:
            self.end = rng.bit_generator.state
        self.assertEqual(rng.bit_generator.state, self.end)
        return result

    def test_controls_and_draws(self):
        # 追加した欄を除き、両対照の全試行と記録対象の一走の各秒を照合する。
        self.assertEqual(tuple(sm.LANE_BIAS), MODES)
        for base in BASES:
            previous = self.race(base)
            self.assertNotIn('lane_bias', previous)
            for mode in MODES:
                with self.subTest(base=base, mode=mode):
                    result = self.race(dict(base, lane_bias=mode))
                    chosen = [7, 2, 4]
                    subset = regime_replay.subset(result, chosen)
                    records = result.pop('lane_bias')
                    self.assertEqual(set(records), {'outside600', 'denied600', 'denied'})
                    self.assertEqual(subset['K'], len(chosen))
                    for name, value in records.items():
                        np.testing.assert_array_equal(subset['lane_bias'][name], value[chosen])
                        self.assertEqual(value.shape, (8, 6))
                        self.assertTrue(np.isfinite(value).all() and (value >= 0).all())
                    self.assertTrue((records['denied600'] <= records['denied']).all())
                    self.assertTrue((records['outside600'] <= result['motion']['outside']).all())
                    np.testing.assert_array_equal(result['last3'], result['T'] - result['t600'])
                    if mode == 'control':
                        self.assertEqual(result.keys(), previous.keys())
                        for key, value in previous.items():
                            if key == 'race':
                                self.assertTrue(value.equals(result[key]))
                            else:
                                np.testing.assert_equal(value, result[key])
                    else:
                        self.assertFalse(np.array_equal(previous['T'], result['T']))
                    if mode in ('no_outside', 'neither'):
                        np.testing.assert_array_equal(result['motion']['outside'], 0.)
                    if mode in ('no_sweep', 'neither'):
                        for step in result['trace']['steps']:
                            for row in step['horses'].values():
                                self.assertIn(row['action'], ('cruise', 'duel', 'ease'))

    def test_switches_do_not_leak(self):
        for settings in ({}, *(dict(BASES[1], load=v) for v in ('r1', 'r1_load', 'r1_remove'))):
            original = self.race(settings)
            self.race(dict(BASES[1], lane_bias='neither'))
            after = self.race(settings)
            self.assertNotIn('lane_bias', after)
            for key in ('trace', 'lead', 't600', 'last3', 'T', 'motion'):
                np.testing.assert_equal(original[key], after[key])

    def test_rejected_combinations(self):
        for base in BASES:
            good = dict(base, lane_bias='control')
            for invalid in (dict(lane_bias=None), dict(lane_bias=[]), dict(lane_bias='unknown'),
                            dict(dynamics='base'), dict(spread='speed'), dict(spread=None),
                            dict(slow='mutual'), dict(slow_prior=None),
                            *(dict(load=v) for v in ('r1', 'r1_load', 'r1_remove'))):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '馬番'):
                    self.race(dict(good, **invalid))
            for name in ('_rc_original', 'simulate'):
                with patch.object(self.sim, name, self.sim.simulate, create=True), self.assertRaises(ValueError):
                    self.race(good)
            for options in (dict(pe_override=0.), dict(intervention=(5, 1, .1))):
                with self.assertRaises(ValueError):
                    self.race(good, **options)
            with patch.dict(self.field.attrs, track=None), self.assertRaisesRegex(ValueError, '馬場'):
                self.race(good)
            with patch.object(self.sim.pace, 'late', None), self.assertRaisesRegex(ValueError, 'P2'):
                self.race(good)
            with patch.object(self.sim, 'late_prior', {}), self.assertRaisesRegex(ValueError, 'P2'):
                self.race(good)
        with self.assertRaises(ValueError):
            self.race(dict(lane_bias='control'))


def state(mode, x, lane, speed):
    motion = inputs.state(np.zeros(len(x)), lane, speed)
    motion.start_lane_bias(mode)
    motion.x[0] = x
    return motion


class LaneStep(unittest.TestCase):
    def test_outside_speed_reserve_and_cutoff(self):
        # 同じ進路のまま、残り600mを5m後に通過する馬とゴールまで1mの馬。
        for mode in MODES:
            for bend in (0., -.01):
                motion = state(mode, [995., 1599., 1600.], [1, 2, 0], [15., 15., 15.])
                event = inputs.advance(motion, [16.] * 3, [.5] * 3, bend)
                for i, lane in enumerate((1, 2)):
                    ratio = 1. + abs(bend) * 1.05 * lane if mode in ('control', 'no_sweep') else 1.
                    advance = 16. / ratio
                    moved = min(advance, (605., 1.)[i])
                    self.assertAlmostEqual(event['advance'][0, i], advance)
                    self.assertAlmostEqual(motion.v[0, i], 16.)
                    self.assertAlmostEqual(motion.extra[0, i], moved * (ratio - 1.))
                    self.assertAlmostEqual(motion.lane_bias['outside600'][0, i], (5., 0.)[i] * (ratio - 1.))
                    spent = .42 * moved / 1600. + .004 * moved * (ratio - 1.) + .013 * moved / advance
                    self.assertAlmostEqual(motion.reserve[0, i], 1. - spent)
                self.assertEqual(motion.reserve[0, 2], 1.)

    def test_sweep_removal_restores_parallel_actions_and_inward_request(self):
        for urge, action, alternative, delta in ((.8, 'early', 'duel', .45), (.5, 'follow', 'cruise', 0.),
                                                  (.3, 'wait', 'ease', -.35)):
            for mode in MODES:
                motion = state(mode, [100., 99., 1600.], [1, 2, 0], [16., 17., 16.])
                event = motion.step(np.full((1, 3), 16.), np.array([[urge, .5, .5]]),
                                    np.array([[0, 2, 0]]), np.zeros((1, 3)))
                sweep = mode in ('control', 'no_outside')
                self.assertEqual(sm.ACTIONS[event['action'][0, 0]], action if sweep else alternative)
                self.assertEqual(motion.lane[0, 0], int(sweep and action != 'wait'))
                if not sweep:
                    self.assertAlmostEqual(motion.v[0, 0], 16. + delta)
                    effort = .42 + .23 * (alternative == 'duel')
                    spent = effort * (16. + delta) / 1600. + .013 * max(delta, 0.)
                    self.assertAlmostEqual(motion.reserve[0, 0], 1. - spent)

    def test_wait_prevents_passing_and_changes_inward_contest(self):
        # ①が待てば③が空き進路に入れる。待たなければ①の外抜けが優先される。
        for mode in MODES:
            motion = state(mode, [999., 1003., 998.], [0, 0, 2], [16., 14., 17.])
            event = motion.step(np.array([[16., 14., 17.]]), np.array([[.3, .5, .5]]),
                                np.zeros((1, 3), int), np.zeros((1, 3)))
            wait = mode in ('control', 'no_outside')
            self.assertEqual(event['wanted'][0, 0], int(not wait))
            self.assertEqual(event['denied'][0, 2], -1 if wait else 0)
            for key in ('denied600', 'denied'):
                np.testing.assert_array_equal(motion.lane_bias[key], [[0, 0, int(not wait)]])

    def test_occupied_at_cutoff_and_outward_refusal(self):
        for x in (999., 1000.):
            motion = state('control', [x, x + 4., x], [0, 0, 1], [16., 14., 16.])
            event = motion.step(np.array([[16., 14., 16.]]), np.full((1, 3), .5),
                                np.zeros((1, 3), int), np.zeros((1, 3)))
            np.testing.assert_array_equal(event['denied'], [[2, -1, 0]])
            np.testing.assert_array_equal(motion.lane_bias['denied'], [[0, 0, 1]])
            np.testing.assert_array_equal(motion.lane_bias['denied600'], [[0, 0, int(x < 1000.)]])
