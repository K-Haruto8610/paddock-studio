"""実競走、DB、学習ファイルを使わない v4 相互作用の機能検査。"""
import json
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import simulator as sm
import regime_card
import regime_trials
import whatif_server

CODE = '2099123100000001'
K = 64
SEED = 42
WIDTHS = {c: dict(zip(sm.om.SEPS, (0., .1, .2, .5, 1.))) for c in (3, 4)}


class Policy:
    """同じ形の固定方策。発走前の能力とばらつきだけを渡す。"""
    sigma, nu = .28, 7

    def static(self, f):
        return f.past_first_rank.to_numpy() * .2

    def effects(self, jockeys, horses, k, rng, sample):
        return np.zeros((k, len(horses)))

    def dynamic(self, values):
        return -.2 * values['fig_mean'] - .1 * values['perf_rho']


def fixture(distance):
    race = pd.Series(dict(venue=1, surface=0, track=10, cls=2, date=CODE[:8], distance=distance), name=CODE)
    n = 6
    field = pd.DataFrame({c: np.zeros(n) for c in sm.STATIC})
    field['UMABAN'] = field['waku'] = np.arange(1, n + 1)
    field['horse'] = field['jockey'] = list('ABCDEF')
    field['field'] = n
    field['distance'] = field['previous_distance'] = distance
    field['n_obs'] = 3
    field['fig_pre_ctx'] = np.linspace(-.2, .2, n)
    field['b_fast'] = .03
    field['past_first_rank'] = np.linspace(.25, .75, n)
    field['past_lead_rate'] = .1
    field.attrs['race'] = race
    sim = sm.Sim.__new__(sm.Sim)
    sim.window, sim.seed, sim.substeps = 'pub', SEED, True
    sim.pol = {cls: Policy() for cls in sm.cc.CLASSES}
    sim.h, sim.noise, sim.m2_k = sm.UNCALIBRATED_H, 1., .1
    sim.rho_pool, sim.rho_scale = np.array([-.2, 0., .2]), 1.
    sim.pgm = pd.DataFrame(columns=['horse', 'seg_cat', 'date', 'csum', 'cnt'])
    sim.thr, sim.fig_clip = {'turf': -.25}, (-1., 1.)
    sim.overseas_first = pd.Series(dtype=str)
    sim.late_prior = pd.Series({CODE: 36.})
    sim.tmpl = {(1, 10, distance): dict(
        points=[('start', 0.), ('c3', 650.), ('f600+c4', distance - 590.), ('goal', distance)],
        seg=[(.002, 0., 1), (.005, 0., 1), (0., 0., 1)], races=101, share=1.)}
    pace = sm.PaceModel.__new__(sm.PaceModel)
    standard = sm.lead_marks(distance) / 17. + 1.1
    pace.norms = ({(1, 10, distance): standard}, {}, {}, {})
    pace.c = {0: dict(c0=0., c1=1., sd=.55)}
    pace.late = dict(d0=0., d1=.3, d2=.1, sd=.25)
    pace.a = {(0, j): 1. for j in range(10)}
    pace.s = {(0, j): .2 for j in range(10)}
    sim.pace = pace
    return sim, field


def compare_clocks():
    """両版で使う合成入力と同じ問い。先頭時計の差と、表示着順と代表の不一致頭数を返す。"""
    result = {}
    for d in (1600, 1700):
        sim, f = fixture(d)
        def run():
            return sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED))
        before = run()
        f.loc[1, 'past_first_rank'] = 0.
        after = run()
        with patch.object(sm.om, 'widths', return_value=WIDTHS):
            shown = sm.race_json(before, h=sim.h, scale=sim.pace_scale(f.attrs['race']))
        k = shown['v4']['runShown']
        times = before['lead'][k, -1] + before['mark_gap'][d][k]
        order = before['nums'][np.argsort(times, kind='stable')]
        changed = int((abs(before['lead'] - after['lead']) > 1e-9).any(1).sum())
        mismatches = sum(shown['horses'][str(n)]['finish']['rank'] != i
                         for i, n in enumerate(order, 1))
        result[d] = (changed, mismatches)
        print(d, 'm 先頭時計が変わった本数', changed, '代表と表示の不一致頭数', mismatches)
    return result


def state(x, lane, velocity):
    m = sm.Motion(np.arange(1, len(x) + 1), 1, 1600., None)
    m.x[0], m.lane[0], m.v[0] = x, lane, velocity
    return m


def advance(m, wish, urge, curve):
    return m.step(np.array([wish], float), np.array([urge]), m.lane.copy(), np.full_like(m.x, curve))


class Interactions(unittest.TestCase):
    def test_clock_comparison(self):
        self.assertEqual(compare_clocks(), {1600: (58, 0), 1700: (57, 0)})

    def test_lanes_and_active_field(self):
        # 通り道 17・5・8 が0.05秒ずつ離れて一群。4番は単独。1頭はゴール済み。
        x = np.array([[1599., 1598., 1597., 1593., 1600.]])
        v = np.array([[20., 20., 20., 20., 30.]])
        lane = np.array([[17, 5, 8, 16, 0]])
        gap, rank, relative = sm.moving_field(x, v, lane, x < 1600.)
        np.testing.assert_allclose(gap, [[0., .05, .1, .3, np.nan]], atol=1e-9, rtol=0)
        np.testing.assert_allclose(rank, [[0., 1/3, 2/3, 1., np.nan]], atol=1e-9, rtol=0)
        np.testing.assert_array_equal(relative, [[2., 0., 1., 0., np.nan]])
        ga, nn, _ = sm.relations(gap)
        self.assertTrue(np.isnan(ga[0, 0]))
        self.assertEqual(nn[0, 0], 0)
        self.assertEqual(nn[0, 1], 1)
        np.testing.assert_array_equal(sm.policy_lanes('f600+c4', relative), relative)
        self.assertTrue(np.isnan(sm.policy_lanes('f600', relative)).all())
        alone = np.array([[True, False, False, False, False]])
        gap, rank, rel = sm.moving_field(x, v, lane, alone)
        for values in (gap, rank, rel):
            np.testing.assert_array_equal(values, [[0., np.nan, np.nan, np.nan, np.nan]])

    def test_previous_gap_survives_overtake_and_finish(self):
        # 通過を確認するまで最後の馬は後続に数えない。
        stamps = np.array([[36., 36.2, 36.6, np.inf]])
        np.testing.assert_allclose(sm.previous_gap_behind(stamps), [[.2, .4, np.nan, np.nan]],
                                   atol=1e-9, rtol=0)
        stamps[0, 3] = 37.
        np.testing.assert_allclose(sm.previous_gap_behind(stamps), [[.2, .4, .4, np.nan]],
                                   atol=1e-9, rtol=0)

        # 最終区間の方策に渡った値と、毎秒の位置から復元した直前の観測点の記録を照合。
        sim, f = fixture(1600)
        motion, policy = sm.moving_field, Policy.dynamic
        previous = np.zeros((K, len(f)))
        recorded = np.full_like(previous, np.nan)
        tick, passed, relative_used = 0, False, False

        def capture(x, speed, lane, active):
            nonlocal previous, tick, selected, relative, relative_used
            hit = (previous < 650.) & (x >= 650.)
            recorded[hit] = tick - 1 + (650. - previous[hit]) / (x[hit] - previous[hit])
            previous = x
            tick += 1
            gap, rank, relative = motion(x, speed, lane, active)
            selected = np.nonzero((x >= 1010.) & active)
            relative_used |= bool(np.any(relative[selected] != lane[selected]))
            return gap, rank, relative

        def check(values):
            nonlocal passed
            k, h = selected
            np.testing.assert_array_equal(values['lane_start'], relative[k, h])
            delta = recorded[k] - recorded[k, h, None]
            behind = np.where(delta > 0., delta, np.inf)
            nearest = behind.argmin(1)
            expected = behind.min(1)
            passed |= bool(np.any(np.isfinite(expected) & (previous[k, nearest] == 1600.)))
            np.testing.assert_allclose(values['gap_behind_prev'], np.where(np.isfinite(expected), expected, np.nan),
                                       atol=1e-9, rtol=0)
            return policy(sim.pol['S3'], values)

        selected = relative = None
        with patch.object(sm, 'moving_field', capture), patch.object(sim.pol['S3'], 'dynamic', check):
            sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED))
        self.assertTrue(passed, '前の地点で後ろだった馬が追い抜いて先にゴールする例が必要')
        self.assertTrue(relative_used, '仮想の通り道と異なる群内位置の照合が必要')

    def test_policy_sees_nan_outside_corners(self):
        sim, f = fixture(1600)
        course = sim.tmpl[(1, 10, 1600)]
        course['points'][2:3] = [('f600', 1000.), ('c4', 1200.)]
        course['seg'].insert(2, (.005, 0., 1))
        endpoints = set()
        original = Policy.dynamic
        def observe(policy, values):
            if 'lane_start' in values:
                # 区間の終点が1200mのときだけ、始点は角と結合されていない f600。
                end = np.rint(1600 - values['dist_remaining'] + values['seg_len']).astype(int)
                endpoints.update(end.tolist())
                np.testing.assert_array_equal(np.isnan(values['lane_start']), end == 1200)
            return original(policy, values)
        with patch.object(Policy, 'dynamic', observe):
            sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED))
        self.assertEqual(endpoints, {1000, 1200, 1600})

    def test_duel_and_yield(self):
        def pair(eagerness):
            m = state([100., 100., 90.], [0, 1, 2], [16., 16., 16.])
            e = advance(m, [16.] * 3, [eagerness] * 3, 0.)
            np.testing.assert_array_equal(e['rival'][0, :2], [1, 0])
            return m, [sm.ACTIONS[j] for j in e['action'][0, :2]]
        duel, pushing = pair(.8)
        ease, holding = pair(.2)
        self.assertEqual(pushing, ['duel'] * 2)
        self.assertEqual(holding, ['ease'] * 2)
        self.assertTrue((duel.v[0, :2] > 16.).all() and (ease.v[0, :2] < 16.).all())
        self.assertTrue((duel.reserve[0, :2] < ease.reserve[0, :2]).all())

    def test_sweep_responses(self):
        speeds = []
        for urge, name in ((.85, 'early'), (.5, 'follow'), (.2, 'wait')):
            m = state([400., 399., 380.], [0, 1, 2], [16., 17., 16.])
            e = advance(m, [16.] * 3, [urge, .5, .5], 0.)
            self.assertEqual(e['rival'][0, 0], 1)
            self.assertEqual(sm.ACTIONS[e['action'][0, 0]], name)
            speeds.append(m.v[0, 0])
        self.assertGreater(speeds[0], speeds[1])
        self.assertGreater(speeds[1], speeds[2])

    def test_lane_conflict_and_order(self):
        # 同じレーンに2頭。空き枠の同点は先に処理した列ではなく馬番で決める。
        for order in (np.array([0, 1, 2]), np.array([2, 0, 1])):
            nums = np.arange(1, 4)[order]
            lane, denied = sm.resolve_lanes(
                np.array([[100., 101., 115.]])[:, order], np.array([[0, 2, 1]])[:, order],
                np.ones((1, 3), int), np.ones((1, 3), bool), np.ones((1, 3)), nums)
            np.testing.assert_array_equal(lane[:, np.argsort(order)], [[1, 2, 1]])
            self.assertEqual(nums[denied[0, list(nums).index(2)]], 1)
            m = sm.Motion(nums, 1, 1600., None)
            m.x.fill(100.)
            m.v.fill(16.)
            e = advance(m, [16.] * 3, [.5] * 3, .005)
            self.assertEqual(nums[e['rival'][0, list(nums).index(2)]], 1)

    def test_braking_wave_and_finished(self):
        # 同じ進路上で前から1,2,3番。最初の馬の速度だけが変化。
        x = np.array([[100., 97.7, 95.4]])
        lane = np.zeros_like(x)
        move, source = sm.follow_limits(x, lane, np.array([[14., 16., 16.]]),
                                        np.ones_like(x, bool), np.arange(1, 4))
        np.testing.assert_allclose(move, [[14., 14.1, 14.2]], atol=1e-9, rtol=0)
        np.testing.assert_array_equal(source, [[-1, 0, 1]])
        m = state([1600., 1597., 1594.], [0, 0, 0], [30., 16., 16.])
        e = advance(m, [16.] * 3, [.5] * 3, 0.)
        self.assertEqual(e['front'][0, 1], -1)
        np.testing.assert_array_equal(e['brake'], [[-1, -1, -1]])
        self.assertEqual(m.reserve[0, 0], 1.)

    def test_bend_and_restart_carry(self):
        m = state([100., 100., 100.], [0, 1, 2], [16.] * 3)
        advance(m, [16.] * 3, [.5] * 3, .005)
        self.assertGreater(m.extra[0, 2], m.extra[0, 0])
        self.assertLess(m.reserve[0, 2], m.reserve[0, 0])
        m = state([150., 140., 130.], [0, 1, 2], [16., 15., 16.])
        advance(m, [16.] * 3, [.5] * 3, 0.)
        self.assertGreater(m.restart[0, 1], m.restart[0, 0])
        self.assertLess(m.reserve[0, 1], m.reserve[0, 0])
        advance(m, [18.] * 3, [.5] * 3, 0.)
        self.assertLess(m.v[0, 1], m.v[0, 0])

    def test_same_start_one_neighbour_changes_action(self):
        sim, f = fixture(1600)
        def draw(change):
            return sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED),
                                intervention=change, trace_sample=0)
        baseline, changed = draw(None), draw((5, 2, 2.))
        a, b = [r['trace']['steps'] for r in (baseline, changed)]
        self.assertEqual(a[:5], b[:5])
        self.assertEqual(a[5]['horses']['1'], b[5]['horses']['1'])
        self.assertEqual(a[5]['horses']['1']['rival'], 2)
        self.assertGreater(b[5]['horses']['2']['speed'], a[5]['horses']['2']['speed'])
        self.assertGreater(abs(a[6]['horses']['1']['speed'] - b[6]['horses']['1']['speed']), 1e-9)
        self.assertGreater(abs(a[6]['horses']['1']['reserve'] - b[6]['horses']['1']['reserve']), 1e-9)
        self.assertTrue(any(i['horses'][n]['toLane'] != j['horses'][n]['toLane']
                            for i, j in zip(a, b) for n in set(i['horses']) & set(j['horses']) - {'2'}))
        count = int((abs(baseline['lead600'] - changed['lead600']) > 1e-9).sum())
        self.assertEqual(count, 52)
        print('②への介入で先頭600mが変わった本数', count)
        # 反実仮想の具体例。直前の2番の動きで3番の希望進路が塞がれる。
        def example(change):
            return sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED),
                                intervention=change, trace_sample=1)
        a, b = example(None), example((5, 2, 2.))
        self.assertEqual(a['trace']['steps'][:5], b['trace']['steps'][:5])
        expected = [(16.705127, 1, 1, None, .056316, .954705, 34.869718),
                    (17.538803, 1, 2, 2, .075009, .954638, 34.871892)]
        for r, row in zip((a, b), expected, strict=True):
            at = r['trace']['steps']
            horse = at[6]['horses']['3']
            observed = (round(at[5]['horses']['2']['speed'], 6), horse['wanted'], horse['toLane'],
                        horse['denied'], round(horse['outside'], 6), round(horse['reserve'], 6),
                        round(float(r['lead600'][1]), 6))
            self.assertEqual(observed, row)
            print('試行1　5秒 ②速度', round(at[5]['horses']['2']['speed'], 6),
                  '6秒 ③希望・実現・競合相手', horse['wanted'], horse['toLane'], horse['denied'],
                  '外の距離', round(horse['outside'], 6), '余力', round(horse['reserve'], 6),
                  '先頭600m', round(float(r['lead600'][1]), 6))
        left, right = (r['trace']['steps'][6]['horses']['3'] for r in (a, b))
        self.assertEqual(left['wanted'], right['wanted'])
        self.assertEqual(left['toLane'], 1)
        self.assertEqual(right['denied'], 2)
        self.assertEqual(right['toLane'], 2)
        self.assertGreater(right['outside'] - left['outside'], 1e-9)
        self.assertGreater(left['reserve'] - right['reserve'], 1e-9)
        self.assertGreater(abs(a['lead600'][1] - b['lead600'][1]), 1e-9)

    def test_one_run_and_row_order(self):
        for d in (1600, 1700):
            sim, f = fixture(d)
            def run(field):
                return sim.simulate(CODE, K=K, field=field, rng=np.random.default_rng(SEED))
            r = sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED), trace_sample=0)
            other = run(f.iloc[::-1])
            # 毎秒の移動距離から独立に各通過秒を復元する。端数距離でも600mは補間元の標識と分ける。
            def crossing(mark, n):
                for step in r['trace']['steps']:
                    horse = step['horses'][str(n)]
                    if horse['endM'] >= mark:
                        dx = horse['speed'] - horse['outside']
                        if horse['endM'] == d:
                            # 最終秒の outside はゴール到達までのみ加算されている。
                            return step['second'] + (mark - horse['startM'] + horse['outside']) / horse['speed']
                        return step['second'] + (mark - horse['startM']) / dx
                raise AssertionError((mark, n))
            for post in r['marks']:
                actual = [crossing(post, n) for n in r['nums']]
                self.assertAlmostEqual(min(actual), r['lead'][0, list(r['marks']).index(post)], delta=1e-9)
                np.testing.assert_allclose(np.array(actual) - min(actual), r['mark_gap'][post][0], atol=1e-9, rtol=0)
            sec600 = min(crossing(600., n) for n in r['nums'])
            self.assertAlmostEqual(sec600, r['lead600'][0], delta=1e-9)
            self.assertAlmostEqual(sec600 - (600. / 17. + 1.1), r['P'][0], delta=1e-9)
            np.testing.assert_array_equal(r['T'], other['T'])
            np.testing.assert_array_equal(r['motion']['reserve'], other['motion']['reserve'])
            first = r['lead'][:, :, None]
            times = first + np.stack(list(r['mark_gap'].values()), 1)
            self.assertTrue(np.isfinite(times).all() and (np.diff(times, axis=1) > 0).all())
            np.testing.assert_allclose(times.min(2), r['lead'], atol=1e-9, rtol=0)
            np.testing.assert_allclose(times[:, -1], r['T'], atol=1e-9, rtol=0)
            np.testing.assert_allclose(times[:, -1] - times[:, -4], r['last3'], atol=1e-9, rtol=0)
            self.assertTrue((r['T'] - r['T'].min(1, keepdims=True) >= 0).all())
            with patch.object(sm.om, 'widths', return_value=WIDTHS):
                shown = sm.race_json(r, h=sim.h, scale=sim.pace_scale(r['race']))
                rec = sm.per_horse(r)
            k = shown['v4']['runShown']
            self.assertAlmostEqual(rec.lead600.iloc[0] - sm.time_at(sim.pace._std(r['race']), d, 600.),
                                   r['P'][k], delta=1e-9)
            check_display(self, shown, times[k], r['nums'])
            self.assertAlmostEqual(sm.dist_summary(r, sim.h)['winProb'].sum(), 1., delta=1e-9)

    def test_actual_regimes(self):
        for distance in (1600, 1700):
            sim, f = fixture(distance)
            names = {str(n): str(n) for n in f.UMABAN}
            f.attrs['track'] = dict(raceId=CODE, load=.6, moistureContrast=.1, offsetSec600=.1,
                                    inputSHA256='a'*64, estimateSHA256='b'*64,
                                    horses={n: dict(sensitivity=.05) for n in names})
            end = sm.lead_marks(distance)[2]
            history = pd.DataFrame(dict(date='20240101', distance=distance, surface=0, venue=1,
                                        early3=np.linspace(end / 17. - 1., end / 17. + 2., 101)))
            with (patch.object(sm.om, 'widths', return_value=WIDTHS), patch.object(pd, 'read_pickle', return_value=history)):
                result, data = regime_card.regimes(sim, CODE, f, 'models/regime/regime-model.json',
                                                   K=K, seed=SEED, names=names)
                pair, cells = regime_card.generate(sim, CODE, f, 'models/regime/regime-model.json',
                                                   K=K, seed=SEED, leader=2)
            regime_trials.validate(data)
            self.assertEqual(data['trackSummary']['motionVersion'], 1)
            self.assertEqual(sum(c['samples'] for c in data['cells']), K)
            self.assertTrue(all(c['probability'] > 0 for c in cells))
            self.assertTrue(any(c['samples'] == 0 for c in cells))
            self.assertEqual(pair['samples'], K)
            self.assertAlmostEqual(sum(c['probability'] for c in data['cells']), 1., delta=1e-9)
            self.assertEqual(len(result['top']), 3)
            for cell in data['cells']:
                key = f"{cell['horse']}-{cell['pace']}"
                hits = sum(row['shape'] == key for row in data['trials'])
                self.assertEqual(hits, cell['samples'])
                self.assertTrue(0 < (K + 1) * cell['probability'] - hits < 1.)
                if hits == 0:
                    self.assertIsNone(regime_trials.summarize(data, shape=key, winner=1)['winnerProbability'])
            for item in result['top']:
                row = data['trials'][item['sample']]
                self.assertEqual(row['shape'], f"{item['horse']}-{item['pace']}")
                self.assertEqual(item['samples'], item['race']['v4']['samples'])
                check_display(self, item['race'], np.array(row['splits']), data['nums'])

    def test_no_silent_clipping_of_run(self):
        sim, f = fixture(1600)
        r = sim.simulate(CODE, K=K, field=f, rng=np.random.default_rng(SEED))
        with patch.object(sm.om, 'widths', return_value=WIDTHS):
            for key, bad in [('last3', 27.9), ('last3Free', 50.1), ('finish', 80.1)]:
                race = sm.race_json(r, h=sim.h, scale=sim.pace_scale(r['race']))
                h = race['horses']['1']
                if key == 'finish':
                    h[key]['gap'] = bad
                else:
                    h[key] = bad
                with self.assertRaisesRegex(ValueError, '表示範囲外'):
                    sm.clip_race(race)

    def test_stop_and_legacy_request(self):
        sim, f = fixture(1600)
        self.assertEqual(whatif_server.reply(dict(k=1000, condition=None), b'base'), (200, b'base'))
        for size in (200, 1000):
            status, raw = whatif_server.reply(dict(k=size, condition=dict(horse=2)), b'base')
            self.assertEqual(status, 422)
            self.assertIn('途中固定', json.loads(raw)['error'])
        legacy = type('Legacy', (), {'conditional_s0': True})()
        with self.assertRaisesRegex(ValueError, 'conditional_s0'):
            sim.simulate(CODE, field=f, K=K, regime=legacy)
        with self.assertRaisesRegex(ValueError, '上書き'):
            sim.simulate(CODE, field=f, K=K, condition=dict(horse=1))
        with self.assertRaises(ValueError):
            sim.simulate(CODE, field=f, K=K, intervention=(1, 99, 1.))
        with self.assertRaises(ValueError):
            sim.simulate(CODE, field=f.iloc[:-1], K=K)
        f.loc[1, 'pace_expected'] = np.nan
        with self.assertRaises(ValueError):
            sim.simulate(CODE, field=f, K=K)


def check_display(test, shown, times, nums):
    last = times[-1]
    for rank, i in enumerate(np.argsort(last, kind='stable'), start=1):
        h = shown['horses'][str(nums[i])]
        test.assertEqual(h['v4']['split200'], [round(float(t), 2) for t in times[:, i]])
        test.assertEqual(h['last3'], round(float(last[i] - times[-4, i]), 1))
        test.assertEqual(h['finish']['rank'], rank)
        test.assertEqual(h['finish']['gap'], round(float((last[i] - last.min()) * 5.7), 2))


if __name__ == '__main__':
    unittest.main()
