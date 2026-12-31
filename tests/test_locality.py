"""部分展開の伝わり方を、合成した学習列・競走・通過記録で照合する。

リポジトリのルートで python -I -B -X utf8 -m unittest discover -s tests -p test_locality.py
test_spread の隔離した合成入力が読み込んだモジュールを、同じ提出版のパスと照合する。
"""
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

# 発走前の548戦の入力から場・コース・距離だけを一意化。レースのID・時刻・成績は不要。
COURSES = {
    (1, 17): (1200, 1800, 2000), (2, 17): (1200, 1800, 2000), (3, 17): (1200, 1800, 2000),
    (4, 11): (1200, 1400), (4, 12): (1600, 1800, 2000), (4, 23): (1200, 1800),
    (5, 11): (1400, 1600, 1800, 2000), (5, 23): (1400, 1600),
    (6, 17): (1800, 2000), (6, 18): (1200, 1600), (6, 24): (1200, 1800),
    (7, 11): (1200, 1400, 1600, 2000), (7, 23): (1200, 1400, 1800),
    (8, 17): (1200, 1600, 2000), (8, 18): (1400, 1600, 1800), (8, 24): (1200, 1400, 1800),
    (9, 17): (1200, 1400, 2000), (9, 18): (1600, 1800), (9, 24): (1200, 1400, 1800, 2000),
    (10, 17): (1200, 1800, 2000),
}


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


class RecordedPassage(unittest.TestCase):
    def setUp(self):
        sim, field = fixture(1600)
        # 区間長400m、巡航16m/s、S1のμは切片だけ。S3には通常の合成係数を残す。
        sim.pol['S1'] = fake_policy('S1', {})
        field = field.iloc[:4].copy()
        field['field'] = 4
        self.sim, self.frame, self.race = sim, frame_of(field), field.attrs['race']
        self.effects = {cls: pol.static(self.frame)[None, :] for cls, pol in sim.pol.items()}

    def exercise(self, *, fourth_at_boundary, fourth_at_goal, change_opening, change_section,
                 at_sixty=(990., 989., 988., 991.), extend=False):
        """4頭の合成軌跡を1秒ずつ補間・記録し、直後の Passage の判断を比較できる形で返す。"""
        sim, frame = self.sim, self.frame
        bounds = np.array([0., 600., 1000., 1600.])
        segs = [(0., 0., 1)] * 3
        zeros = np.zeros((1, 4))
        eff = {cls: arr.copy() for cls, arr in self.effects.items()}
        if change_opening:
            eff['S0'][0, 3] -= 1.
        if change_section:
            eff['S1'][0, 0] += .4
        rho, fig = zeros.copy(), np.zeros(4)
        vals = sim._seg_vals(segs[0], 1600., 0., 600., 4)
        vals.update(fig_mean=fig, perf_rho=rho.ravel())
        opening = sim.pol['S0'].dynamic(vals) + eff['S0']
        plan = lc.Passage(sim, self.race, frame, bounds, ['S0', 'S1', 'S3'], segs, eff, [zeros] * 3, rho,
                          {cls: np.zeros(4) for cls in sim.pol}, opening, np.zeros(4), fig, np.zeros(4), -.25,
                          np.zeros(1), np.zeros(1))
        marks = sm.lead_marks(1600.)
        clocks = np.full((len(marks), 1, 4), np.inf)
        at = {p: i for i, p in enumerate(marks)}
        lead = np.full((1, len(marks)), np.inf)
        early, pa, pmk, pz = (np.full(1, np.nan) for _ in range(4))
        record = sm.crossings.recorder(posts=marks, mark_ix=np.arange(len(marks)), clocks=clocks,
                                       lateral=np.zeros_like(clocks, int), lead=lead, early=early,
                                       std600=sim.pace._std(self.race)[at[600.]], pa=pa, pmk=pmk, pz=pz,
                                       pace=sim.pace, race=self.race)
        # 4番だけ600mの通過が同じ秒の後着か1秒後。1000mの先着有無は60秒の位置で指定。
        ticks = [0, 7, 35, 36, 37, 60, 61, 95, 96]
        positions = np.array([[0.] * 4, [100.] * 4, [590., 589., 588., 585.],
                              [606., 605., 604., fourth_at_boundary], [622., 621., 620., 617.],
                              at_sixty, [1006., 1005., 1004., 1007.],
                              [1574., 1570., 1562., 1584.], [1590., 1586., 1578., fourth_at_goal]])
        if extend:
            # 1～3番は99秒まで走行。4番だけが96秒で完走する組と、全頭が走行中の組。
            last = positions[-1].copy()
            positions[-2:, :3] -= 48.
            if fourth_at_goal < 1600.:
                positions[-2:, 3] -= 48.
            positions = np.vstack([positions, last])
            ticks.append(99)
        trajectory = np.array([np.interp(np.arange(ticks[-1] + 1), ticks, col) for col in positions.T]).T
        motion = inputs.state([0.] * 4, [0, 1, 2, 3], [16.] * 4)
        results = []
        for tick in range(1, len(trajectory)):
            x = motion.x
            motion.x = trajectory[tick][None, :]
            record(tick - 1, x, x < 1600., motion, {'advance': motion.x - x})
            seg = np.minimum(np.searchsorted(bounds[1:], motion.x, side='right'), 2)
            current = plan.update(seg, motion.x < 1600., clocks, at, marks, lead, early)
            _, urge, _, policy = plan.choose(motion.x, motion.lane, seg, np.full_like(zeros, 16.), zeros,
                                             current, sm.opening_adjustment, observe=True)
            results.append(np.stack([urge, policy['adjustment'], policy['opening_adjustment'], policy['gap'],
                                     policy['rank'], policy['reference'], policy['mu']])[:, 0])
        return np.array(results), opening, clocks[:, 0]

    def test_d_e_f_through_updates(self):
        params = dict(fourth_at_boundary=599., fourth_at_goal=1599.99, change_opening=False, change_section=False)
        base, opening, stamps = self.exercise(**params)
        self.assertTrue(stamps[2, 3] > 36. and np.isinf(stamps[-1, 3]))
        # 600mに入った1番のμだけ変更。4番が入る前後で、他馬の速度加算に差が出ない。
        adjusted, _, _ = self.exercise(**dict(params, change_section=True))
        np.testing.assert_array_equal(base[:, :, 1:], adjusted[:, :, 1:])
        np.testing.assert_allclose(adjusted[35:60, 1, 0] - base[35:60, 1, 0], -.256, atol=1e-10, rtol=0.)
        # 同じ秒の後着を含む4頭の場合と、3頭が先に入り1秒後に4頭になる場合。
        four, _, times = self.exercise(**dict(params, change_section=True, fourth_at_boundary=601.))
        self.assertTrue(times[2, 2] < times[2, 3] < 36.)
        np.testing.assert_array_equal(four[:, :, :3], adjusted[:, :, :3])
        # 先頭交代後、4番のゴールだけが変わる。1番の記録済み始点順位1/3も保つ。
        finished, _, times = self.exercise(**dict(params, fourth_at_goal=1600.))
        self.assertEqual(times[-1, 3], 96.)
        np.testing.assert_array_equal(times[:-1], stamps[:-1])
        np.testing.assert_array_equal(finished[:, :, :3], base[:, :, :3])
        self.assertEqual(finished[-1, 4, 0], 1. / 3.)
        self.assertEqual(finished[-1, 3, 0], stamps[4, 0] - stamps[4, 3])
        # 4番だけの発馬効果を変更。中央値と本人の意向・発馬分は変わる。
        new, other, _ = self.exercise(**dict(params, change_opening=True))
        self.assertNotEqual(np.median(other), np.median(opening))
        np.testing.assert_array_equal(other[0, :3], opening[0, :3])
        self.assertNotEqual(new[6, 0, 3], base[6, 0, 3])
        self.assertNotEqual(new[6, 2, 3], base[6, 2, 3])
        np.testing.assert_array_equal(new[:, :, :3], base[:, :, :3])

    def test_others_leave_one_horse_in_section(self):
        params = dict(fourth_at_boundary=599., fourth_at_goal=1599.99, change_opening=False)
        controls, _, original = self.exercise(**params, change_section=True)
        self.assertTrue((original[4] > 60.).all())
        for at_sixty, remain in (((990., 989., 988., 1001.), 3), ((990., 1001., 1002., 1003.), 1)):
            # 60秒の判断時に4番だけが既に通過、次に1番だけが区間に残る場面を別々に作る。
            baseline, _, _ = self.exercise(**params, at_sixty=at_sixty, change_section=False)
            changed, _, stamps = self.exercise(**params, at_sixty=at_sixty, change_section=True)
            np.testing.assert_array_equal(stamps[4] > 60., np.arange(4) < remain)
            self.assertTrue((stamps[2] < 60.).all())
            np.testing.assert_array_equal(changed[35:60, :, :remain], controls[35:60, :, :remain])
            np.testing.assert_array_equal(changed[:, :, 1:], baseline[:, :, 1:])
            np.testing.assert_allclose(changed[35:60, 1, 0] - baseline[35:60, 1, 0], -.256, rtol=0., atol=1e-10)

    def test_later_seconds_after_first_finish(self):
        params = dict(fourth_at_boundary=599., change_opening=False, change_section=False, extend=True)
        moving, _, before = self.exercise(**params, fourth_at_goal=1599.99)
        after, _, stamps = self.exercise(**params, fourth_at_goal=1600.)
        self.assertTrue(np.isinf(before[-1]).all() and np.isinf(stamps[-1, :3]).all())
        self.assertEqual(stamps[-1, 3], 96.)
        np.testing.assert_array_equal(before[4], stamps[4])
        self.assertEqual(after[95:].shape[0], 4)
        # 96、97、98、99秒の各判断でも始点での先行馬を分母から外さない。
        np.testing.assert_array_equal(after[95:, :, :3], moving[95:, :, :3])
        np.testing.assert_array_equal(after[95:, 4, 0], 1. / 3.)
        np.testing.assert_array_equal(after[95:, 3, 0], stamps[4, 0] - stamps[4, 3])


class Movement(unittest.TestCase):
    def test_every_corner_and_backstretch(self):
        corners, straight, curved = [], [], []
        for (venue, track), lengths in COURSES.items():
            for distance in lengths:
                key = (venue, track, distance)
                path = sm.local_course(*key)
                with self.subTest(course=key):
                    # 各競走に存在する角だけを対象にする。1、2角も含む。
                    pos = np.array(list(path.corner_x.values())) - 50.
                    self.assertTrue((pos >= 0.).all())
                    angle = lc.signed_turn(path, pos)
                    self.assertTrue((angle > .010).all())
                    np.testing.assert_array_equal(lc.inward_target(np.full(len(pos), 2), angle), 1)
                    corners.extend(path.corner_x)
                    # 2角（なければ発走）と3角の中点の前方100m。既に3角の曲がりが入る場合もある。
                    start, end = path.corner_x.get(2, 0.), path.corner_x[3]
                    left = np.arange(len(path.turn)) * 10.
                    mid = (start + end) / 2.
                    overlap = np.maximum(0., np.minimum(left + 10., mid + 100.) - np.maximum(left, mid))
                    expected = float((path.turn * overlap / 10.).sum())
                    theta = lc.signed_turn(path, np.array([mid]))
                    self.assertAlmostEqual(theta[0], expected, delta=1e-10)
                    self.assertEqual(lc.inward_target(np.array([2]), theta)[0], 1 if expected > .010 else 2)
                    # 向正面で実際に直線が続く最長区間の中央100mも別に照合する。
                    flat = (left >= start) & (left + 10. <= end) & (path.turn == 0.)
                    limits = np.flatnonzero(np.diff(np.r_[0, flat, 0])).reshape(-1, 2)
                    ranges = [(a, b) for a, b in limits if b - a >= 10]
                    if ranges:
                        a, b = max(ranges, key=lambda pair: pair[1] - pair[0])
                        middle = (a + b) * 5. - 50.
                        theta = lc.signed_turn(path, np.array([middle]))
                        self.assertAlmostEqual(theta[0], 0., delta=1e-10)
                        self.assertEqual(lc.inward_target(np.array([2]), theta)[0], 2)
                        straight.append(key)
                    else:
                        # 中山外はこの範囲全体が曲線。各セル始まりの100mで正の角度が続く。
                        grid = left[(left >= start) & (left + 100. <= end)]
                        self.assertTrue(len(grid) and (lc.signed_turn(path, grid) > .010).all())
                        curved.append(key)
        self.assertEqual([corners.count(c) for c in range(1, 5)], [19, 23, 56, 56])
        self.assertEqual(len(straight), 54)
        self.assertEqual(curved, [(6, 18, 1200), (6, 18, 1600)])

    def test_real_course_turn_signs(self):
        keys = {(v, t, d) for (v, t), lengths in COURSES.items() for d in lengths}
        self.assertEqual(len(keys), 56)
        self.assertEqual({v for v, _, _ in keys}, set(range(1, 11)))
        for venue, track, distance in sorted(keys):
            with self.subTest(venue=venue, track=track, distance=distance):
                path = sm.local_course(venue, track, distance)
                self.assertFalse(path.straight)
                kyoto_outer = (venue, track) == (8, 18)
                # 京都外はゴール近くのS字を直線に含めない。両角は対応する角の50m手前を使う。
                straight = distance - (350. if kyoto_outer else 200.)
                self.assertTrue((path.turn[int(straight / 10):int(straight / 10) + 10] == 0.).all())
                pos = np.array([path.corner_x[3] - 50., path.corner_x[4] - 50., straight])
                angle = lc.signed_turn(path, pos)
                self.assertTrue((angle[:2] > .010).all())
                self.assertAlmostEqual(angle[2], 0., delta=1e-10)
                np.testing.assert_array_equal(lc.inward_target(np.full(3, 2), angle), [1, 1, 2])
                # 開始位置をセルの内側にも置き、全セルを直接按分した結果と照合。
                left = 10. * np.arange(len(path.turn))
                x = left[:, None] + 3.75
                overlap = np.maximum(0., np.minimum(x + 100., left + 10.) - np.maximum(x, left))
                direct = (overlap * path.turn / 10.).sum(1)
                np.testing.assert_allclose(lc.signed_turn(path, x[:, 0]), direct, rtol=0., atol=1e-10)
                if kyoto_outer:
                    reverse = lc.signed_turn(path, np.array([distance - 130.]))
                    self.assertLess(reverse[0], 0.)
                    self.assertEqual(lc.inward_target(np.array([2]), reverse)[0], 2)
        # 対象56組にはない新潟の直線のみのコース。
        straight = sm.local_course(4, 10, 1000.)
        self.assertTrue(straight.straight)
        self.assertEqual(straight.corner_x, {})
        np.testing.assert_array_equal(lc.signed_turn(straight, np.arange(1001.)), 0.)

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
    def test_mid_segment_recomputed_from_full_policy(self):
        """600m前後で同じ区間に残る馬のμを、差分更新を使わず全項から再計算する。"""
        sim, field = fixture(1700)
        race = field.attrs['race']
        tm = sim.tmpl[5, 11, 1700]
        tm['points'][1] = ('c3', 450.)
        switched = []

        def inspect(s):
            stamps = s['clocks'][s['at'][600.]]
            # 前の秒に本人が600mを通過し、この秒の判断で初めて切り替える。
            first = np.isfinite(stamps) & (stamps > s['tick_now'] - 1)
            for j, cls in enumerate(s['classes'][1:], 1):
                b, end = s['bounds'][j:j + 2]
                at_b = s['clocks'][s['at'][b]]
                mask = (s['seg'] == j) & s['active'] & np.isfinite(stamps)
                k, h = np.nonzero(mask)
                if not len(k):
                    continue
                current = stamps[k].min(1) - s['std600']
                changed = (s['pace_hint'][k] <= s['edge']) != (current <= s['edge'])
                first_switch = first[k, h] & (at_b[k, h] <= s['tick_now'] - 1) & changed
                switched.extend(zip(k[first_switch], h[first_switch]))
                own = at_b[k, h]
                gap = own - at_b[k].min(1)
                rank = ((at_b[k] < own[:, None]).sum(1) + .5 * ((at_b[k] == own[:, None]).sum(1) - 1)) / (s['n'] - 1)
                pa, pmk, pz = sim.pace.actual(race, s['lead'][k], b)
                values = sim._seg_vals(tm['seg'][j], 1700., b, end, len(k))
                values.update(gap_start=gap, rank_start=rank, effort_proxy=gap - s['pmean'][cls][h],
                              pace_actual=pa, pace_mark=np.full(len(k), pmk), pace_actual_z=pz,
                              fig_mean=s['fig_pre'][h] + (current <= s['edge']) * s['b_fast'][h],
                              perf_rho=s['rho'][k, h])
                independent = sim.pol[cls].dynamic(values, passage=True) + s['eff'][cls][k, h]
                if cls == 'S3':
                    independent += sim.m2_k * current * (rank - .5)
                np.testing.assert_allclose(s['policy']['mu'][k, h], independent, rtol=0., atol=1e-10)
                if first_switch.any():
                    # 区分が変わるだけでなく、fig_mean を据え置いたときのμとの差も必要。
                    old_fig = s['fig_pre'][h] + (s['pace_hint'][k] <= s['edge']) * s['b_fast'][h]
                    stale = sim.pol[cls].dynamic(dict(values, fig_mean=old_fig), passage=True) + s['eff'][cls][k, h]
                    if cls == 'S3':
                        stale += sim.m2_k * current * (rank - .5)
                    self.assertTrue((np.abs(stale[first_switch] - independent[first_switch]) > 1e-6).all())

        simulate(sim, field, dict(**PASSAGE, observer=inspect), K=32)
        self.assertTrue(switched, '区間の途中で速い流れの区分まで変わる例が必要')

    def test_opening_draw_fixed_within_long_s0(self):
        """S0が650mまで続くとき、発走時の意向は固定し、600mで控除だけを外す。"""
        sim, field = fixture(1600)
        checked = set()

        def inspect(s):
            p = s['policy']
            k, h = np.nonzero((s['seg'] == 0) & (s['x'] >= 600.))
            if not len(k):
                return
            changed = (s['pace_hint'][k] <= s['edge']) != (p['current'][k, h] <= s['edge'])
            checked.update(zip(k[changed], h[changed]))
            u = -.65 * (s['opening'][k, h] - p['reference'][k, h]) + .13 * s['intent'][h]
            weight = 1. / (1. + (s['x'][k, h] / 100.) ** 2)
            urge = .5 + (np.clip(.5 + u, 0., 1.) - .5) * weight
            np.testing.assert_array_equal(s['step_urge'][k, h], urge)
            np.testing.assert_allclose(p['opening_adjustment'][k, h], weight * .9 * np.tanh(2. * u),
                                       rtol=0., atol=1e-10)

        simulate(sim, field, dict(**PASSAGE, observer=inspect), K=32)
        self.assertTrue(checked)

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
