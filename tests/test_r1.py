"""順4 R1 の記帳、次の判断への反映、順3との切替を合成入力で検査する。"""
import unittest
from unittest.mock import patch

import numpy as np

from test_spread import inputs, sm


def midrace(x, speed, lane):
    """ここまで巡航超過・外回り・踏み直しがない時点から1秒単位の式を調べる。"""
    motion = sm.Motion(np.arange(1, len(x) + 1), 1, 1600., None)
    motion.start_r1()
    motion.x[0], motion.traveled[0], motion.v[0], motion.lane[0] = x, x, speed, lane
    motion.reserve = 1. - .42 * motion.traveled / motion.distance
    return motion


def step(motion, wishes, cruise, *, urge=.5, curve=0., lanes=None):
    def array(value):
        return np.broadcast_to(np.asarray(value, float), motion.x.shape)
    return motion.step(array(wishes), array(urge), motion.lane if lanes is None else array(lanes),
                       array(curve), cruise=array(cruise))


class RealizedLoad(unittest.TestCase):
    def test_cruise_and_launch_boundaries(self):
        for x in (19.99, 20.):
            for c in (16., 16.5, 17.):
                with self.subTest(x=x, cruise=c):
                    m = midrace([x], [16.], [0])
                    event = step(m, 16.5, c)
                    e, a = max(16.5 - c, 0.), .5 if x >= 20. else 0.
                    self.assertEqual(event['excess'].item(), e)
                    self.assertEqual(event['restart'].item(), a)
                    self.assertAlmostEqual(m.load.item(), .004 * e + .013 * a)
                    self.assertAlmostEqual(m.reserve.item(), 1. - .42 * (x + 16.5) / 1600. - m.load.item())

    def test_no_charge_for_action_or_blocked_acceleration(self):
        # 競りを含む希望と巡航が同速。行動名だけでは消耗しない。
        m = midrace([50., 50.], [16., 16.], [0, 1])
        duel = step(m, 15.55, 16., urge=.8)
        np.testing.assert_array_equal(duel['action'], sm.ACTIONS.index('duel'))
        np.testing.assert_allclose(m.reserve, 1. - .42 * 66. / 1600., rtol=0., atol=1e-15)
        # 前の②が減速し外は③が占有。①の希望にかかわらず実速は14m/s。
        for target in (15., 22.):
            m = midrace([50., 52.2, 50.], [16.] * 3, [0, 0, 1])
            event = step(m, [target, 14., 16.], 15.)
            self.assertEqual(event['brake'][0, 0], 1)
            if target == 22.:
                self.assertEqual(event['denied'][0, 0], 2)
                self.assertGreater(event['wantedSpeed'][0, 0], 16.)
            self.assertAlmostEqual(m.v[0, 0], 14.)
            self.assertEqual(m.load[0, 0], 0.)
            self.assertAlmostEqual(m.reserve[0, 0], 1. - .42 * 64. / 1600.)

    def test_lane_change_fractional_finish_and_freeze(self):
        m = midrace([1400., 1592.], [15.5] * 2, [0, 1])
        event = step(m, 16., 15., curve=.01, lanes=0)
        self.assertEqual(m.lane[0, 1], 0)
        q = 1. + .01 * 1.05 / 2.
        dt = 8. * q / 16.
        self.assertAlmostEqual(event['duration'][0, 1], dt)
        self.assertAlmostEqual(m.extra[0, 1], 8. * (q - 1.))
        self.assertAlmostEqual(m.excess[0, 1], dt)
        self.assertAlmostEqual(m.restart[0, 1], .5 * dt)
        self.assertAlmostEqual(m.traveled[0, 1], 1592. + 8. * q)
        expected = 1. - .42 * (1592. + 8. * q) / 1600. - (.004 + .013 * .5) * dt
        self.assertAlmostEqual(m.reserve[0, 1], expected)
        keys = ('extra', 'restart', 'traveled', 'excess', 'load', 'reserve')
        before = [getattr(m, key)[0, 1] for key in keys]
        again = step(m, 18., 14., curve=.02)
        self.assertEqual(again['duration'][0, 1], 0.)
        self.assertEqual(before, [getattr(m, key)[0, 1] for key in keys])

    def test_next_second_penalty_and_acceleration_limit(self):
        m = midrace([50.], [16.], [0])
        self.assertEqual(step(m, 17., 16.)['penalty'].item(), 0.)
        self.assertAlmostEqual(m.load.item(), .017)
        self.assertAlmostEqual(step(m, 17., 16.)['penalty'].item(), 1.4 * .017)
        self.assertAlmostEqual(m.v.item(), 17. - 1.4 * .017)
        expected = m.v.item() + .35 + .85 * m.reserve.item()
        step(m, 22., 16.)
        self.assertAlmostEqual(m.v.item(), expected)
        # 負荷が1を超えても記帳し、速度の減算だけに上限をかける。
        m = midrace([1500.], [17.], [0])
        m.excess.fill(300.)
        m.load.fill(1.2)
        m.reserve.fill(0.)
        self.assertEqual(step(m, 18.4, 16.)['penalty'].item(), 1.4)
        self.assertAlmostEqual(m.v.item(), 17.)
        self.assertGreater(m.load.item(), 1.2)
        self.assertEqual(m.reserve.item(), 0.)
        step(m, 22., 16.)
        self.assertAlmostEqual(m.v.item(), 17.35)

    def test_incompatible_or_missing_step_inputs(self):
        m = midrace([0.], [0.], [0])
        with self.assertRaises(ValueError):
            m.start_r1()
        args = (m.x, m.x, m.lane, m.x)
        for c in (None, np.ones(1), np.array([[0.]]), np.array([[np.nan]])):
            with self.assertRaises(ValueError):
                m.step(*args, cruise=c)
        with self.assertRaises(ValueError):
            m.step(*args, cruise=np.ones_like(m.x), policy_brake=m.x)
        with self.assertRaises(ValueError):
            sm.Motion(np.array([1]), 1, 1600., object()).start_r1()


R1 = dict(dynamics='sustain', spread='intent', load='r1')


class Race(unittest.TestCase):
    def setUp(self):
        self.sim, self.field = inputs.fixture(1600)

    def race(self, settings, **options):
        vars(self.sim).update(settings)
        rng = np.random.default_rng(inputs.SEED)
        try:
            result = self.sim.simulate(inputs.CODE, K=8, field=self.field, rng=rng, **options)
        finally:
            self.assertFalse({'dynamics', 'slow', 'slow_prior', 'spread', 'load'} & vars(self.sim).keys())
        return result, rng.bit_generator.state

    def test_error_does_not_leave_settings(self):
        for invalid in (dict(load=None), dict(load=[]), dict(load='R1'), dict(dynamics='base'),
                        dict(spread='intent_overlap'), dict(slow='mutual'), dict(slow_prior=None)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.race({**R1, **invalid})
        for missing in ('spread', 'dynamics'):
            with self.assertRaises(ValueError):
                self.race({k: v for k, v in R1.items() if k != missing})
        for key in ('_rc_original', 'simulate'):
            with patch.object(self.sim, key, self.sim.simulate, create=True), self.assertRaises(ValueError):
                self.race(R1)
        with self.assertRaises(ValueError):
            self.race(R1, pe_override=0.)
        with patch.dict(self.field.attrs, track=None), self.assertRaisesRegex(ValueError, '馬場'):
            self.race(R1)
        self.sim.late_prior[inputs.CODE] = np.nan
        with self.assertRaisesRegex(ValueError, 'P2'):
            self.race(R1)

    def test_same_draws_and_no_old_pace_responses(self):
        intent = dict(dynamics='sustain', spread='intent')
        before, end = self.race(intent)
        result, rng = self.race(R1)
        self.assertEqual(rng, end)
        self.assertFalse(np.array_equal(before['T'], result['T']))
        self.assertEqual(set(before['motion']), {'reserve', 'outside', 'restart'})
        for change in (patch.object(self.sim, 'm2_k', -10.), patch.dict(self.sim.pace.late, d2=10.)):
            with change:
                np.testing.assert_array_equal(result['T'], self.race(R1)[0]['T'])
                self.assertFalse(np.array_equal(before['T'], self.race(intent)[0]['T']))
        for key in ('d0', 'd1', 'sd'):
            with self.subTest(coefficient=key), patch.dict(self.sim.pace.late, {key: 2.}):
                changed, state = self.race(R1)
                self.assertEqual(state, end)
                self.assertFalse(np.array_equal(result['T'], changed['T']))
        np.testing.assert_array_equal(before['T'], self.race(intent)[0]['T'])

    def test_trace_and_finish_share_one_path(self):
        for distance in (1600, 1700):
            self.sim, self.field = inputs.fixture(distance)
            # 同じ巡航速度を全区間に流用しても通らないよう、区間ごとに標準を変える。
            marks = sm.lead_marks(distance)
            cruise = np.linspace(16., 18., len(marks))
            standard = np.cumsum(np.diff(np.r_[0., marks]) / cruise) + 1.
            self.sim.pace.norms[0][1, 10, distance] = standard
            r, _ = self.race(R1, trace_sample=1)
            course = sm.local_course(1, 10, distance)
            for col, num in enumerate(r['nums']):
                total = outside = excess = restart = load = elapsed = 0.
                reserve = 1.
                for step_record in r['trace']['steps']:
                    row = step_record['horses'].get(str(num))
                    if row is None:
                        break
                    x, v, dt = row['startM'], row['speed'], row['duration']
                    move = row['endM'] - x
                    c = cruise[np.searchsorted(marks, x, side='right')]
                    k = abs(course.turn[int(x // 10)]) / 10.
                    extra = move * k * 1.05 * (row['fromLane'] + row['toLane']) / 2.
                    a = max(v - row['startSpeed'], 0.) * dt if x >= 20. else 0.
                    e = max(v - c, 0.) * dt
                    self.assertAlmostEqual(row['before'], reserve)
                    self.assertAlmostEqual(row['penalty'], 1.4 * min(load, 1.))
                    self.assertAlmostEqual(row['cruise'], c)
                    self.assertAlmostEqual(row['outside'], extra)
                    self.assertAlmostEqual(row['traveled'], move + extra)
                    self.assertAlmostEqual(row['traveled'], v * dt)
                    self.assertAlmostEqual(row['excess'], e)
                    self.assertAlmostEqual(row['restart'], a)
                    total += v * dt
                    outside += extra
                    excess += e
                    restart += a
                    elapsed += dt
                    load = .004 * excess + .013 * restart
                    reserve = max(0., 1. - .42 * total / distance - load)
                    self.assertAlmostEqual(row['load'], load)
                    self.assertAlmostEqual(row['reserve'], reserve)
                self.assertAlmostEqual(total, distance + outside)
                self.assertAlmostEqual(elapsed, r['T'][1, col])
                expected = dict(reserve=reserve, outside=outside, restart=restart,
                                traveled=total, excess=excess, load=load)
                for key, value in expected.items():
                    self.assertAlmostEqual(r['motion'][key][1, col], value)
            finish = r['lead'][:, -1, None] + r['mark_gap'][distance]
            at600 = r['lead'][:, -4, None] + r['mark_gap'][distance - 600]
            np.testing.assert_array_equal(r['T'], finish)
            np.testing.assert_array_equal(r['t600'], at600)
            np.testing.assert_array_equal(r['last3'], finish - at600)
            with patch.object(sm.om, 'widths', return_value=inputs.WIDTHS):
                shown = sm.race_json(r, h=self.sim.h, scale=self.sim.pace_scale(r['race']))
            sample = sm.medoid(r)
            self.assertEqual(shown['v4']['runShown'], sample)
            order = r['nums'][np.argsort(finish[sample], kind='stable')]
            self.assertEqual([shown['horses'][str(n)]['finish']['rank'] for n in order], list(range(1, 7)))

    def test_neighbour_intervention(self):
        before, start = self.race(R1, trace_sample=0)
        after, end = self.race(R1, trace_sample=0, intervention=(5, 2, 2.))
        self.assertEqual(start, end)
        self.assertEqual(before['trace']['steps'][:5], after['trace']['steps'][:5])
        others = before['nums'] != 2
        for k in ('load', 'reserve'):
            self.assertTrue(np.any(before['motion'][k][:, others] != after['motion'][k][:, others]))
        self.assertTrue(np.any(before['t600'][:, others] != after['t600'][:, others]))
