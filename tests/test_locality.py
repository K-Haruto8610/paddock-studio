"""部分展開の伝わり方を、合成した学習列・競走・通過記録で照合する。"""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from test_spread import inputs, sm


lc = sm.lc
replay = sys.modules['regime_replay']
for module, name in ((lc, 'locality'), (replay, 'regime_replay')):
    if Path(module.__file__).resolve() != Path(f'scripts/v4/{name}.py').resolve():
        raise RuntimeError(f'読み込み元が提出版と異なります {name}')

CONTROL = dict(dynamics='sustain', spread='intent')
PASSAGE = dict(**CONTROL, locality='passage')


def fake_policy(cls, weights):
    """学習ファイルを読まず、実際と同じ標準化・欠測指示・カテゴリ展開を行う。"""
    n = 120
    z = np.linspace(0., 1., n)
    table = pd.DataFrame({c: z for c in sm.ps.used_columns(cls)})
    table['date'] = '20010101'
    for col in sm.ps.CTX_CAT:
        table[col] = np.repeat([0, 1], n // 2)
    table['distance'] = 1200. + 1200. * z
    table['pace_expected'] = 4. * z - 2.
    table['field'] = 3. + 15. * z
    if cls != 'S0':
        table['seg_len'] = 100. + 900. * z
        table['dist_remaining'] = 200. + 2200. * z
        table['gap_start'] = 3. * z
        for name in lc.EXCLUDED:
            table.loc[0, name] = np.nan
        if cls == 'S1':
            table['gap_behind_prev'] = np.nan
    policy = sm.Policy.__new__(sm.Policy)
    policy.cls, policy.extra = cls, {'ability': list(sm.cc.ABILITY_C)}
    policy.scales = sm.ps.prepare_scales(table, cls)
    policy.w = np.zeros(len(policy.scales['names']))
    for name, value in weights.items():
        policy.w[policy.scales['names'].index(name)] = value
    policy.b0, policy.sigma, policy.nu = .12, .28, 7.
    policy.alpha, policy.gmean, policy.gsd, policy.tau_g = {}, {}, {}, .01
    return policy


def fixture(distance):
    sim, field = inputs.fixture(distance)
    field['venue'], field['track'] = 5, 11
    field.attrs['race']['venue'], field.attrs['race']['track'] = 5, 11
    for table in (sim.tmpl, sim.pace.norms[0]):
        table[5, 11, distance] = table.pop((1, 10, distance))
    for cls in sm.cc.CLASSES:
        weights = {'h:fig_mean': -.07, 'h:perf_rho': -.03, 'f:past_first_rank': .04}
        if cls != 'S0':
            weights.update({'f:seg_len': .1, 'f:rank_start[0]': -.06, 'f:gap_ahead': .1,
                            'miss:gap_ahead': .04, 'f:lane_start': .03, 'f:n_ahead_03': -.02})
        sim.pol[cls] = fake_policy(cls, weights)
    return sim, field


def simulate(sim, field, settings, *, K, **kwargs):
    vars(sim).update(settings)
    rng = np.random.default_rng([42, int(inputs.CODE)])
    result = sim.simulate(inputs.CODE, field=field, rng=rng, K=K, **kwargs)
    return result, rng.bit_generator.state


def course(turn):
    return SimpleNamespace(distance=1600., step=10., turn=turn)


def frame_of(field):
    frame = field[sm.STATIC].copy()
    for column in sm.DYN:
        frame[column] = 0.
    return frame


class Policy(unittest.TestCase):
    def test_common_only_and_keep(self):
        _, field = fixture(1600)
        for cls, col, name, a, b in (('S0', 'kind', 'g:kind=1', 0, 1), ('S1', 'seg_len', 'f:seg_len', 300., 700.)):
            policy = fake_policy(cls, {name: .25})
            frame = frame_of(field)
            results = []
            for value in (a, b):
                frame[col] = value
                policy.static(frame)
                lc.validate(policy, cls, frame)
                ref = lc.common_reference(policy, frame)
                independent = policy.mu(frame)
                self.assertNotEqual(ref, policy.b0)
                np.testing.assert_allclose(independent - ref, 0., atol=1e-10, rtol=0.)
                results.append((ref, independent))
                changed = frame.copy()
                changed.loc[0, 'past_l1'] = 20.
                self.assertEqual(ref, lc.common_reference(policy, changed))
                changed.loc[1, 'kind'] = 99
                with self.assertRaisesRegex(ValueError, '共通'):
                    lc.common_reference(policy, changed)
            self.assertNotEqual(results[0][0], results[1][0])
            if cls == 'S0':
                for ref, output in results:
                    urge, speed = lc.opening_intent(output, ref, 0.)
                    np.testing.assert_allclose(urge, .5, atol=1e-10, rtol=0.)
                    np.testing.assert_allclose(speed, 0., atol=1e-10, rtol=0.)
        # どの馬も同じ枠でも枠×ペースは共通項に分類しない。
        policy = fake_policy('S0', {'f:pace_expected*waku': .1, 'f:waku': -.2, 'h:past_l1': .01})
        frame['waku'], frame['pace_expected'] = 3, 1.
        policy.static(frame)
        self.assertEqual(lc.common_reference(policy, frame), policy.b0)
        self.assertTrue((policy.mu(frame) != policy.b0).all())
        with patch.dict(policy.scales, names=policy.scales['names'][::-1]), self.assertRaises(ValueError):
            lc.validate(policy, 'S0', frame)
        with patch.object(sm.ps, 'used_columns', return_value=['unclassified']), self.assertRaises(ValueError):
            lc.validate(policy, 'S0', frame)
        with patch.dict(policy.scales, dropped_all_nan=['field']), self.assertRaises(ValueError):
            lc.validate(policy, 'S0', frame)
        with self.assertRaises(ValueError):
            lc.exclusions(['f:n_ahead_03*gap_start'])

    def test_exclusions_are_contributions_not_raw_fills(self):
        _, field = fixture(1600)
        policy = fake_policy('S2', {'f:n_ahead_03': .2, 'miss:gap_ahead': -.4,
                                    'f:gap_behind_prev': -.3, 'f:lane_start': .5, 'f:seg_len': .1})
        frame = frame_of(field)
        policy.static(frame)
        lc.validate(policy, 'S2', frame)
        full = {col: frame[col].to_numpy() for col in sm.DYN}
        reduced = {k: v for k, v in full.items() if k not in lc.EXCLUDED}
        expected = policy.X(frame)[:, policy.scales['names'].index('f:seg_len')] * .1
        np.testing.assert_allclose(policy.dynamic(reduced, passage=True), expected, atol=1e-10, rtol=0.)
        original = policy.dynamic(full)
        full['n_ahead_03'] = np.arange(1, len(field) + 1)
        self.assertTrue((policy.dynamic(full) != original).all())
        np.testing.assert_allclose(policy.dynamic(reduced, passage=True), expected, atol=1e-10, rtol=0.)
        with self.assertRaises(ValueError):
            policy.dynamic(reduced)
        with self.assertRaises(ValueError):
            policy.dynamic(full, passage=True)
        with self.assertRaises(ValueError):
            policy.dynamic(reduced, passage={'rank_start'})
        del reduced['rank_start']
        with self.assertRaises(ValueError):
            policy.dynamic(reduced, passage=True)

    def test_d_segment_center_and_f_opening(self):
        for count in (4, 1, 3, 4):
            ref = np.full(count, .15)
            mu = ref.copy()
            mu[0] += .4
            shift = -np.clip(16. ** 2 * lc.rate(mu, ref, 0., 400.), -1.8, 1.8)
            self.assertAlmostEqual(shift[0], -.256, delta=1e-10)
            np.testing.assert_array_equal(shift[1:], 0.)
            all_shift = -16. ** 2 * lc.rate(ref + .4, ref, 0., 400.)
            np.testing.assert_allclose(all_shift, -.256, atol=1e-10, rtol=0.)
        seg = np.zeros(4, int)
        a = np.zeros(4)
        base = sm.opening_adjustment(seg, 100., a, .9, .5)
        a[0] = .6
        changed = sm.opening_adjustment(seg, 100., a, .9, .5)
        np.testing.assert_allclose(changed - base, [.3, 0., 0., 0.], atol=1e-10, rtol=0.)
        left = sm.opening_adjustment(seg, np.nextafter(600., 0.), a, .9, 1. / 37.)
        right = sm.opening_adjustment(seg, 600., a, .9, 1. / 37.)
        np.testing.assert_allclose(right - left, .9 / 37., atol=1e-10, rtol=0.)
        np.testing.assert_array_equal(sm.opening_adjustment(seg + 1, 601., a, .9, 1. / 37.), 0.)
        v1, v2 = np.arange(4) / 10., np.array([.5, .1, .2, .3])
        self.assertNotEqual(np.median(v1), np.median(v2))
        for x, y in zip(lc.opening_intent(v1, .2, 0.), lc.opening_intent(v2, .2, 0.)):
            self.assertNotEqual(x[0], y[0])
            np.testing.assert_array_equal(x[1:], y[1:])


class Movement(unittest.TestCase):
    def test_a_c_distant_group(self):
        for angle, expected in ((0., 8), (.02, 7)):
            results = []
            turn = np.zeros(160)
            turn[60] = angle
            for inner in (560., 560.2):
                for speed in (16., 18.):
                    motion = inputs.state([600., inner, 558.5, 557., 555.5, 554., 504., 490., 470., 450.],
                                          [1, 0, 2, 4, 6, 8, 3, 5, 7, 9], [16.] * 6 + [speed] + [16.] * 3)
                    theta = lc.signed_turn(course(turn), motion.x)
                    self.assertEqual(theta[0, 5], angle)
                    aim = lc.inward_target(motion.lane, theta)
                    event = motion.step(np.full((1, 10), 16.), np.full((1, 10), .5), aim, np.zeros((1, 10)))
                    self.assertEqual(event['wanted'][0, 5], expected)
                    self.assertEqual(motion.lane[0, 5], expected)
                    for name in ('rival', 'front', 'denied', 'brake'):
                        self.assertEqual(event[name][0, 5], -1)
                    results.append(tuple(v[0, 5] for v in (motion.x, motion.v, motion.reserve, *event.values())))
            self.assertTrue(all(item == results[0] for item in results))

    def test_b_and_braking_chain(self):
        # 後ろの馬は外端に置き、外抜けできなくする。先頭の速度だけを変更。
        for front in (0, 7):
            for speed in (16., 12.):
                m = inputs.state([104., 100.] + [1600.] * 6, [front, 7] + [0] * 6, [speed] + [16.] * 7)
                e = inputs.advance(m, [speed] + [16.] * 7, [.5] * 8, 0.)
                brake = front == 7 and speed == 12.
                self.assertEqual(e['brake'][0, 1], 0 if brake else -1)
                self.assertAlmostEqual(e['advance'][0, 1], 13.8 if brake else 16., delta=1e-10)
        advance, sources = sm.follow_limits(np.array([[109., 106., 103., 100.]]), np.zeros((1, 4), int),
                                            np.array([[12., 16., 16., 16.]]), np.ones((1, 4), bool), np.arange(1, 5))
        np.testing.assert_allclose(advance, [[12., 12.8, 13.6, 14.4]], rtol=0., atol=1e-10)
        np.testing.assert_array_equal(sources, [[-1, 0, 1, 2]])

    def test_e_finish_with_ties(self):
        stamps = np.array([[56., 56.4, 56.5, 56.5, 56.8, np.inf]])
        before = stamps.copy()
        for t in (56.6, 57., np.inf):
            stamps[0, 5] = t
            g, r = lc.passage_state(stamps, [0], [2])
            self.assertAlmostEqual(g[0], .5, delta=1e-10)
            self.assertEqual(r[0], 2.5 / 5.)
        np.testing.assert_array_equal(stamps, before)
        with self.assertRaises(ValueError):
            lc.passage_state(stamps, [0], [5])
        recorded = np.array([[60., 60.5, 60.7, 61.]])
        for lane in (0, 3):
            for x in (1599.99, 1600.):
                m = inputs.state([x, 1590., 1586., 1578.], [lane, 3, 1, 2], [7., 16., 16., 16.])
                event = inputs.advance(m, [7., 16., 16., 16.], [.5] * 4, 0.)
                ahead = lane == 3 and x < 1600.
                for name in ('front', 'brake'):
                    self.assertEqual(event[name][0, 1], 0 if ahead else -1)
                gap, rank = lc.passage_state(recorded, [0], [1])
                self.assertEqual((gap[0], rank[0]), (.5, 1. / 3.))
        np.testing.assert_array_equal(recorded, [[60., 60.5, 60.7, 61.]])

    def test_curve_direction_limits_and_lane_choice(self):
        angles = np.array([-.1, 0., .010, .011, .012])
        np.testing.assert_array_equal(lc.inward_target(np.array([1, 1, 1, 1, 0]), angles), [1, 1, 1, 0, 0])
        turn = np.zeros(160)
        turn[3], turn[5], turn[14], turn[-1] = .02, -.02, .033, .02
        positions = np.array([[20., 40., 45., 140., 1595., 1600.]])
        theta = lc.signed_turn(course(turn), positions)
        np.testing.assert_allclose(theta, [[0., -.02, -.0035, .033, .010, 0.]], rtol=0., atol=1e-10)
        turn = np.zeros(160)
        turn[11] = .1
        np.testing.assert_array_equal(lc.signed_turn(course(turn), np.array([[0., 0.]])), 0.)
        # 同じ空き列への競合。内側の番号が大きい場合も同点なら馬番で決まる。
        active = np.ones((1, 3), bool)
        for occupancy in (False, True):
            x = np.array([[500., 502., 501. if occupancy else 508.]])
            lanes, denied = sm.resolve_lanes(x, np.array([[0, 2, 1]]), np.ones((1, 3), int), active,
                                             np.ones((1, 3)), np.array([5, 2, 7]))
            np.testing.assert_array_equal(denied, [[2, 2, -1]] if occupancy else [[1, -1, -1]])
            np.testing.assert_array_equal(lanes, [[0, 2, 1]] if occupancy else [[0, 1, 1]])

    def test_sweep_competition_and_next_second(self):
        for pos in (199.9, 200., 200.1, 300.1):
            for energy in (.349, .35, .351):
                m = inputs.state([pos, pos - 1., 1500.], [1, 2, 0], [16., 17., 16.])
                m.reserve[0, 0] = energy
                urge = .5 + (.4 - .5) / (1. + (pos / 100.) ** 2)
                event = inputs.advance(m, [16.] * 3, [urge, .5, .5], 0.)
                self.assertEqual(sm.ACTIONS[event['action'][0, 0]], 'follow' if energy > .35 else 'wait')
            for initial in (0., 1.):
                m = inputs.state([pos] * 2, [0, 1], [16., 16.])
                urge = .5 + (initial - .5) / (1. + (pos / 100.) ** 2)
                e = inputs.advance(m, [16.] * 2, [urge, .5], 0.)
                self.assertEqual(sm.ACTIONS[e['action'][0, 0]],
                                 'cruise' if pos > 300. else ('ease' if initial == 0. else 'duel'))
        # 相手だけを加速。1秒後に追随で内への希望を撤回し、余力とその次の速度まで差が残る。
        results = []
        for boost in (0., 2.):
            m = inputs.state([400., 397., 1400.], [1, 2, 0], [16.] * 3)
            inputs.advance(m, [16., 16. + boost, 16.], [.5] * 3, 0.)
            event = m.step(np.full((1, 3), 16.), np.full((1, 3), .5),
                           lc.inward_target(m.lane, np.full((1, 3), .02)), np.full((1, 3), .005))
            self.assertEqual(event['action'][0, 0], sm.ACTIONS.index('follow' if boost else 'cruise'))
            self.assertEqual(m.lane[0, 0], int(bool(boost)))
            extra, reserve = m.extra[0, 0], m.reserve[0, 0]
            inputs.advance(m, [22.] * 3, [.5] * 3, 0.)
            results.append((extra, reserve, m.v[0, 0]))
        self.assertGreater(results[1][0], results[0][0])
        self.assertLess(results[1][1], results[0][1])
        self.assertNotEqual(results[0][2], results[1][2])


class Race(unittest.TestCase):
    def test_observation_and_control(self):
        sim, field = fixture(1600)
        original, end = simulate(sim, field, CONTROL, K=8)
        samples = []
        measured, state = simulate(sim, field, dict(**CONTROL, observer=samples.append, observe_passage=True), K=8)
        self.assertEqual(end, state)
        for key in ('gap', 'motion', 'lane', 'P', 'lead', 'lead600', 'T', 'last3', 't600'):
            np.testing.assert_equal(original[key], measured[key])
        candidate = []
        with (patch.object(sm, 'moving_field', side_effect=AssertionError),
              patch.object(sm, 'relations', side_effect=AssertionError),
              patch.object(sm, 'relative_rate', side_effect=AssertionError)):
            result, state = simulate(sim, field, dict(**PASSAGE, observer=candidate.append), K=8)
        self.assertEqual(end, state)
        self.assertFalse(np.array_equal(original['T'], result['T']))
        for key, value in samples[0]['shadow'].items():
            np.testing.assert_equal(value, candidate[0][key])
        self.assertNotIn('shadow', candidate[0])
        self.assertNotIn('policy', result)
        with self.assertRaises(ValueError):
            candidate[0]['target'][0, 0] = 0.
        for step in samples + candidate:
            self.assertTrue(all(v.shape == (8, 6) for v in step['policy'].values()))
            self.assertTrue(all(v.shape == (8, 6) for v in step['event'].values()))
            np.testing.assert_allclose(step['motion'].v * step['event']['duration'],
                                       step['event']['move'] + step['event']['outside'], rtol=0., atol=1e-10)

    def test_own_clock_and_last_marker(self):
        sim, field = fixture(1700)
        race = field.attrs['race']
        marks = sm.lead_marks(1700)
        lead = np.array([marks / 17. + 1.])
        for bound, expected in ((99.9999999, None), (100., 100.), (650., 500.), (699.9999999, 500.), (700., 700.)):
            pa, pmk, _ = lc.pace_at(sim.pace, race, marks, lead, bound)
            if expected is None:
                self.assertTrue(np.isnan(pa).all() and np.isnan(pmk))
            else:
                self.assertEqual(pmk, expected)
                self.assertAlmostEqual(pa[0], -.1, delta=1e-10)
        # 595・596・597m を同じ秒にまたぐ。600mは標識でも区間境界でもない。
        tm = sim.tmpl[5, 11, 1700]
        tm['points'][1:2] = [('c1', 595.), ('c2', 596.), ('c3', 597.)]
        tm['seg'][0:1] = [(.002, 0., 1)] * 3
        seen = set()

        def inspect(s):
            p, t = s['policy'], s['clocks']
            passed = np.isfinite(t[s['at'][600.]])
            current = np.where(passed, s['early'][:, None], s['pace_hint'][:, None])
            np.testing.assert_array_equal(p['current'], current)
            np.testing.assert_array_equal(p['final_hint'], s['late_hint'][:, None] + sim.pace.late['d2'] * current)
            if ((~passed) & np.isfinite(s['early'][:, None])).any():
                seen.add('late')
            if (np.isfinite(t[s['at'][597.]]) & ~passed).any():
                seen.add('before')
            if ((s['x'] < 595.) & (s['motion'].x >= 597.)).any():
                seen.add('multiple')
            for j in range(1, len(s['classes'])):
                k, h = np.nonzero((s['seg'] == j) & s['active'])
                if not len(k):
                    continue
                b = s['bounds'][j]
                at_b = t[s['at'][b], k, :]
                own = t[s['at'][b], k, h]
                gap = own - at_b.min(1)
                rank = ((at_b < own[:, None]).sum(1) + .5 * ((at_b == own[:, None]).sum(1) - 1)) / 5.
                np.testing.assert_array_equal(p['gap'][k, h], gap)
                np.testing.assert_array_equal(p['rank'][k, h], rank)
                np.testing.assert_array_equal(p['pmk'][k, h], marks[marks <= b][-1])
                if s['classes'][j] == 'S3':
                    np.testing.assert_array_equal(p['m2'][k, h], sim.m2_k * current[k, h] * (rank - .5))
                if j == 3 and (passed[k, h] & (s['x'][k, h] > 700.)).any():
                    seen.add('fixed')
                    np.testing.assert_array_equal(p['pmk'][k, h], 500.)

        simulate(sim, field, dict(**PASSAGE, observer=inspect), K=24)
        self.assertEqual(seen, {'late', 'multiple', 'before', 'fixed'})

    def test_clock_reconstruction_order_and_representative(self):
        for distance in (1600, 1700):
            sim, field = fixture(distance)
            cutoff = replay.first3_end(distance) / 17. + 1.
            prior = np.full((len(field), 3), 1. / (3 * len(field)))
            draw = SimpleNamespace(field=field.assign(lo=cutoff - .25, hi=cutoff + .25),
                                   probabilities=lambda _: prior)
            steps = []
            result, end = simulate(sim, field, dict(**PASSAGE, observer=steps.append), K=32, regime=draw)
            reversed_field = field.iloc[::-1].copy()
            second, state = simulate(sim, reversed_field, PASSAGE, K=32, regime=draw)
            self.assertEqual(end, state)
            for key in ('nums', 'gap', 'P', 'lead', 'lane', 'motion', 't600', 'T', 'last3'):
                np.testing.assert_equal(result[key], second[key])
            # 位置と前進量から各地点の通過を再構成。最終秒の前進量はゴールまでの距離で切らない。
            posts = steps[0]['posts']
            at = steps[0]['at']
            clocks = np.full_like(steps[0]['clocks'], np.inf)
            for tick, step in enumerate(steps):
                self.assertEqual(tick, step['tick_now'])
                np.testing.assert_array_equal(clocks, step['clocks'])
                before, after = step['x'], step['motion'].x
                d, k, h = np.nonzero((before < posts[:, None, None]) & (after >= posts[:, None, None]))
                clocks[d, k, h] = tick + (posts[d] - before[k, h]) / step['event']['advance'][k, h]
            self.assertTrue(np.isfinite(clocks).all() and (np.diff(clocks, axis=0) > 0.).all())
            lead = clocks[[at[m] for m in result['marks']]].min(2).T
            np.testing.assert_array_equal(result['lead'], lead)
            np.testing.assert_array_equal(result['lead600'], clocks[at[600.]].min(1))
            self.assertTrue((np.diff(clocks.argmin(2), axis=0) != 0).any())
            for name, pos in result['points'][1:]:
                time = clocks[at[pos]]
                np.testing.assert_array_equal(result['gap'][name], time - time.min(1)[:, None])
            goal, last = clocks[at[distance]], clocks[at[distance - 600.]]
            for key, expected in (('T', goal), ('t600', last), ('last3', goal - last)):
                np.testing.assert_allclose(result[key], expected, atol=1e-10, rtol=0.)
            np.testing.assert_array_equal(result['T'].argsort(kind='stable'), goal.argsort(kind='stable'))
            first = clocks[at[result['points'][1][1]]].argmin(1)
            bands = np.where(lead[:, 2] < cutoff - .25, 0, np.where(lead[:, 2] > cutoff + .25, 2, 1))
            np.testing.assert_array_equal(draw.ids, first * 3 + bands)
            with patch.object(sm.om, 'widths', return_value=inputs.WIDTHS):
                items, files = replay.summarize(result, draw, scale=sim.pace_scale(field.attrs['race']), h=sim.h, K=32)
            self.assertEqual(sum(row['samples'] for row in items), 32)
            self.assertAlmostEqual(sum(row['probability'] for row in items), 1., delta=1e-10)
            self.assertEqual(len(files), 3)
            for row in items[:3]:
                i = list(result['nums']).index(row['horse'])
                cell = 3 * i + ['fast', 'medium', 'slow'].index(row['pace'])
                chosen = np.flatnonzero(draw.ids == cell)
                sub = replay.subset(result, chosen)
                np.testing.assert_array_equal(sub['T'], result['T'][chosen])
                self.assertEqual(row['sample'], chosen[sm.medoid(sub)])
                self.assertEqual(draw.ids[row['sample']], cell)
                order = result['nums'][goal[row['sample']].argsort(kind='stable')]
                shown = files[row['file']]['horses']
                self.assertEqual([shown[str(n)]['finish']['rank'] for n in order], list(range(1, 7)))

    def test_one_trial_only(self):
        sim, field = fixture(1600)
        for settings in (CONTROL, PASSAGE):
            original, state = simulate(sim, field, settings, K=128)
            ticks = []

            def inspect(s):
                expected = s['target_before'].copy()
                if s['tick_now'] == 5:
                    expected[0, 1] += 2.
                    ticks.append(5)
                np.testing.assert_array_equal(s['target'], expected)
                np.testing.assert_array_equal(s['wish'], np.clip(expected, 10., 22.))

            changed, end = simulate(sim, field, dict(**settings, observer=inspect, intervention_sample=0),
                                    K=128, intervention=(5, 2, 2.))
            self.assertEqual(ticks, [5])
            self.assertEqual(state, end)
            for key in ('lead', 'P', 'T', 'last3', 't600', 'lead600'):
                np.testing.assert_array_equal(changed[key][1:], original[key][1:])
            for key in ('gap', 'mark_gap', 'lane', 'motion'):
                for name, values in original[key].items():
                    np.testing.assert_array_equal(changed[key][name][1:], values[1:])
            # 同じ馬が他の試行で既に完走していても、指定試行で走行中なら介入できる。
            # 合成入力の中から、その境界が実際に存在する試行・馬を1組取る。
            finish = original['T']
            last_tick = np.ceil(finish).astype(int) - 1
            choices = np.argwhere(finish.min(0) <= last_tick)
            self.assertGreater(len(choices), 0)
            k, h = map(int, choices[0])
            tick, number = int(last_tick[k, h]), int(original['nums'][h])
            late, end = simulate(sim, field, dict(**settings, intervention_sample=k),
                                 K=128, intervention=(tick, number, 2.))
            self.assertEqual(state, end)
            np.testing.assert_array_equal(late['t600'], original['t600'])
            others = np.arange(128) != k
            np.testing.assert_array_equal(late['T'][others], original['T'][others])
            with self.assertRaisesRegex(ValueError, 'ゴール|競走終了'):
                simulate(sim, field, dict(**settings, intervention_sample=k), K=128, intervention=(tick + 1, number, 2.))

    def test_rejections_and_consumption(self):
        sim, field = fixture(1600)
        before, _ = simulate(sim, field, {}, K=4)
        switches = set(PASSAGE) | {'slow', 'load', 'slow_prior', 'lane_bias', 'observer', 'observe_passage', 'intervention_sample'}
        for bad in (dict(locality='other'), dict(locality=None), dict(locality=[]), dict(dynamics='base'),
                    dict(spread='intent_overlap'), dict(spread=None), dict(load='r1'), dict(slow='mutual'),
                    dict(slow_prior=None), dict(lane_bias='no_sweep'), dict(observer=None), dict(observe_passage=True),
                    dict(intervention_sample=0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                simulate(sim, field, dict(PASSAGE, **bad), K=4)
            self.assertFalse(switches & vars(sim).keys())
        for sample in (-1, 4, 1., None, True):
            with self.assertRaises(ValueError):
                simulate(sim, field, dict(**PASSAGE, intervention_sample=sample), K=4, intervention=(1, 2, 2.))
        for name in ('simulate', '_rc_original'):
            with patch.object(sim, name, sim.simulate, create=True), self.assertRaises(ValueError):
                simulate(sim, field, PASSAGE, K=4)
        with patch.dict(field.attrs, track=None), self.assertRaisesRegex(ValueError, '馬場'):
            simulate(sim, field, PASSAGE, K=4)
        with patch.object(sim, 'late_prior', {}), self.assertRaisesRegex(ValueError, 'P2'):
            simulate(sim, field, PASSAGE, K=4)
        with self.assertRaises(ValueError):
            simulate(sim, field, PASSAGE, K=4, pe_override=0.)
        with self.assertRaises(ValueError):
            simulate(sim, field, {'locality': 'passage'}, K=4)
        with self.assertRaises(ValueError):
            simulate(sim, field, {'observer': lambda s: None}, K=4)
        simulate(sim, field, dict(**PASSAGE, observer=lambda s: None), K=4)
        self.assertFalse(switches & vars(sim).keys())
        after, _ = simulate(sim, field, {}, K=4)
        for key in ('T', 'lead', 'motion'):
            np.testing.assert_equal(before[key], after[key])
