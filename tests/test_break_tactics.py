"""発馬の終了、現在の相手への反応、既存の走行への接続を合成した多頭で検査する。"""
from hashlib import sha256
from pathlib import Path
import pickle
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from test_locality import PASSAGE, fixture, inputs, lc, replay, simulate, sm


bt = sm.bt
if Path(bt.__file__).resolve() != Path('scripts/v4/break_tactics.py').resolve():
    raise RuntimeError('分離の実装が対象ツリーと異なります')


def movement(x, lane, speed, strategy, *, arm='T', nums=None):
    """更新前の位置・列・実速。全条件で加減速、進路と余力の本体を使用する。"""
    if nums is None:
        nums = np.arange(1, len(x) + 1)
    m = sm.Motion(np.array(nums), 1, 1600., None)
    m.x[:], m.lane[:], m.v[:] = x, lane, speed
    m.excess_only = m._observe = True
    m.arm = arm
    if arm in bt.RESPOND:
        m.response = bt.Response(np.array([strategy]), 200., sm.limit_speed)
    return m


def update(m, *, base=None, desired=None, curve=None, urge=None):
    # 余力を消したり更新を巻き戻したりせず、登録した Y を得るための W を指定する。
    y = m.v if base is None else np.broadcast_to(base, m.v.shape)
    aim = m.lane if desired is None else np.broadcast_to(desired, m.lane.shape)
    motive = np.full_like(m.v, .5) if urge is None else np.broadcast_to(urge, m.v.shape)
    bend = np.zeros_like(m.x) if curve is None else np.broadcast_to(curve, m.x.shape)
    penalty = 1.4 * np.maximum(0., 1. - m.reserve - .42 * m.x / m.distance) ** 2
    return m.step(y + penalty, motive, aim, bend)


def reason(event, key='reason'):
    return bt.REASONS[int(event['response'][key][0, 0])]


def pair(sign, *, inward, arm='T'):
    d = (1.875 if inward else .625) * sign
    y = 16. + (.375 if inward else .125) * sign
    return movement([320., 320. - d], [1, 0], [y, 16.], [.55 if sign > 0 else .4, .5], arm=arm)


class Actions(unittest.TestCase):
    def test_move_into_inner_lane(self):
        turns = np.zeros(160)
        turns[41:50] = .02
        course = SimpleNamespace(distance=1600., step=10., turn=turns)
        for s in (-1, 1):
            m = pair(s, inward=True)
            base = m.v.copy()
            for t in range(6):
                wish = lc.inward_target(m.lane, lc.signed_turn(course, m.x))
                self.assertEqual(wish[0, 0], 0)
                d = s * (m.x[0, 0] - m.x[0, 1])
                self.assertEqual(d, 1.875 + t * .625)
                e = update(m, base=base, desired=wish, curve=sm.local_curvature(course, m.x))
                r = e['response']
                self.assertEqual(r['count'][0, 0], 1)
                self.assertEqual(r['start'][0, 0], t == 0)
                self.assertEqual(r['peer'][0, 0], 1)
                self.assertEqual(e['action'][0, 1], 0)
                if t < 5:
                    self.assertEqual(e['delta'][0, 0], s * .25)
                    self.assertEqual(e['action'][0, 0], 1 if s > 0 else 2)
                    self.assertEqual(e['rival'][0, 0], 1)
                    self.assertEqual(e['side'][0, 0], 1 if not t else -1)
                    self.assertEqual(m.v[0, 0], 16. + s * .625)
                    self.assertEqual(e['denied'][0, 0], 1)
                    self.assertEqual(m.lane[0, 0], 1)
                    self.assertEqual(r['duration'][0, 0], t + 1)
                    self.assertEqual(r['release'][0, 0], 0)
                else:
                    self.assertEqual(reason(e, 'release'), 'elapsed')
                    self.assertEqual(e['delta'][0, 0], 0.)
                    self.assertEqual(m.lane[0, 0], 0)

    def test_occupancy_boundaries(self):
        for sign in (-1, 1):
            for size, expected in ((4.999, 'occupied'), (5., 'act')):
                j = 320. - sign * 1.875
                m = movement([320., j, j + sign * (5. + size)], [1, 0, 0],
                             [16. + sign * .375, 16., 16.], [.55 if sign > 0 else .4, .5, .5])
                e = update(m, desired=[0, 0, 0])
                self.assertEqual(reason(e), expected)
                self.assertEqual(bool(e['response']['clear'][0, 0]), size == 5.)
        for x in [np.nextafter(325.1, 0.), 325.1, np.nextafter(325.1, np.inf)]:
            m = movement([320.1, x], [1, 0], [16., 16.], [.4, .5])
            e = update(m, desired=[0, 0])
            self.assertEqual(e['denied'][0, 0] >= 0, x - 320.1 < 5.)
            self.assertEqual(m.lane[0, 0], int(x - 320.1 < 5.))

    def test_contested_entry_and_next_occupant(self):
        # 初めは内列の馬だけを意識。5m開いた後、さらに内から外抜けする馬が競合に勝つ。
        m = movement([320., 318.125, 255., 270.], [2, 1, 0, 0], [16.375, 16., 16., 16.],
                     [.55, .5, .5, .5])
        for _ in range(5):
            e = update(m, desired=[1, 1, 0, 0], base=[16.375, 16., 16., 16.])
            self.assertEqual(e['action'][0, 0], 1)
        self.assertEqual(m.x[0, 0] - m.x[0, 1], 5.)
        m.x[0, 2:] = [403.75, 408.25]
        m.v[0, 2:] = [17., 15.]
        e = update(m, desired=[1, 1, 0, 0])
        self.assertTrue(e['pass_out'][0, 2])
        self.assertEqual(e['denied'][0, 0], 2)
        self.assertEqual(m.lane[0, 2], 1)
        e = update(m, desired=[1, 1, 1, 0])
        self.assertEqual(e['denied'][0, 0], 2)
        self.assertEqual(m.lane[0, 0], 2)
        self.assertEqual(reason(e), 'cooldown')

    def test_tied_neighbors_mirror_and_locality(self):
        for sign in (-1, 1):
            for lane, nums, distant in (([1, 0, 2], [1, 2, 3], 600.), ([1, 2, 0], [3, 2, 1], 500.),
                                        ([1, 0, 2], [2, 1, 3], 100.)):
                m = movement([320., 320. - sign * .625, distant], lane, [16. + sign * .125, 16., 15.9],
                             [.55 if sign > 0 else .4, .5, .5], nums=nums)
                e = update(m)
                self.assertEqual(e['rival'][0, 0], 1)
                self.assertEqual(e['delta'][0, 0], sign * .25)
                self.assertEqual(m.v[0, 0], 16. + sign * .375)
                m = movement([320., 319.375, 320.625], lane, [16.125, 16., 16.], [.55, .5, .5], nums=nums)
                e = update(m)
                self.assertEqual(reason(e), 'tie')
                self.assertEqual(e['response']['peer'][0, 0], -1)
                self.assertEqual(e['action'][0, 0], 0)

    def test_start_limits_and_no_double_count(self):
        for target, why in ((16.375, 'sufficient'), (16.5, 'sufficient'), (15.9, 'unreachable')):
            m = pair(1, inward=False)
            e = update(m, base=[target, 16.])
            self.assertEqual(reason(e), why)
            self.assertEqual(e['delta'][0, 0], 0.)
        m = pair(-1, inward=False)
        self.assertEqual(reason(update(m, base=[15.625, 16.])), 'sufficient')
        # 目標自体を引き上げられても、余力による実加速制限で必要な速度には届かない。
        m = pair(1, inward=True)
        m.reserve[0, 0], m.v[0, 0] = .41, 15.65
        e = update(m, base=[16.375, 16.], desired=[0, 0])
        self.assertEqual(reason(e), 'unreachable')
        self.assertEqual(e['response']['required'][0, 0], 16.625)
        self.assertAlmostEqual(m.v[0, 0], 15.65 + .35 + .85 * .41)
        for d, u, why in ((2.5, .55, 'no_peer'), (6., .55, 'no_peer'), (.625, .45, 'neutral'),
                          (0., .55, 'direction')):
            m = movement([320., 320. - d], [1, 0], [16., 16.], [u, .5])
            self.assertEqual(reason(update(m)), why)
        for pos, why in ((199.999, 'opening'), (200., 'act'), (800., 'halfway')):
            m = pair(1, inward=False)
            m.x[:] += pos - 320.
            self.assertEqual(reason(update(m)), why)
        m = pair(1, inward=False)
        m.reserve[0, 0] = .4
        self.assertEqual(reason(update(m)), 'reserve')
        m = movement([320., 319.375, 325.], [1, 0, 1], [16.125, 16., 16.], [.55, .5, .5])
        e = update(m)
        self.assertEqual(reason(e), 'blocked')
        self.assertTrue(e['pass_out'][0, 0])

    def test_release_conditions(self):
        # 各例の1秒目だけ通常どおり進め、2秒目の相手・周囲・余力を独立に変更。
        for why in ('replacement', 'separated', 'occupied', 'lane_change', 'preference', 'reserve',
                    'unreachable', 'sufficient', 'sweep', 'halfway', 'blocked', 'direction', 'finished'):
            with self.subTest(why=why):
                m = movement([320., 318.125, 300.], [1, 0, 2], [16.375, 16., 16.], [.55, .5, .5])
                desired = [0, 0, 2]
                base = [16.375, 16., 16.]
                self.assertEqual(reason(update(m, base=base, desired=desired)), 'act')
                if why == 'replacement':
                    m.x[0, 2] = m.x[0, 0] + .5
                elif why == 'separated':
                    m.x[0, 1] = m.x[0, 0] - 5.
                elif why == 'occupied':
                    m.lane[0, 2] = 0
                    m.x[0, 2] = m.x[0, 1] + 8.
                    desired[2] = 0
                elif why == 'lane_change':
                    m.lane[0, 1] = desired[1] = 2
                elif why == 'preference':
                    desired[0] = 1
                elif why == 'reserve':
                    m.reserve[0, 0] = .4
                elif why == 'unreachable':
                    base[0] = 16.
                elif why == 'sufficient':
                    base[0] = 16.625
                elif why == 'sweep':
                    m.x[0, 2] = m.x[0, 0] - 3.
                    m.v[0, 2] = 18.
                elif why == 'halfway':
                    m.x[0, 0] = 800.
                elif why == 'blocked':
                    m.x[0, 2] = m.x[0, 0] + 5.
                    m.lane[0, 2] = desired[2] = 1
                elif why == 'direction':
                    m.v[0, 0] = 15.
                elif why == 'finished':
                    m.x[0, 1] = 1600.
                e = update(m, base=base, desired=desired)
                self.assertEqual(reason(e, 'release'), why)
                self.assertEqual(e['response']['peer'][0, 0], 1)
                self.assertFalse(e['response']['start'][0, 0])
                self.assertEqual(e['delta'][0, 0], 0.)
                if why == 'sweep':
                    self.assertEqual(e['action'][0, 0], 4)

    def test_cooldown_and_quota(self):
        m = pair(1, inward=False)
        for tick in range(23):
            # 反応の記憶だけを保持して同じ物理入力を繰り返す。発動後1秒で解除。
            m.x[:] = [320., 319.375]
            m.v[:] = [16.125, 16.]
            m.reserve[0, 0] = .4 if tick in (1, 12) else 1.
            e = update(m)
            why = ('act' if tick in (0, 11) else 'reserve' if tick in (1, 12)
                   else 'quota' if tick == 22 else 'cooldown')
            self.assertEqual(reason(e), why)
            self.assertEqual(e['response']['count'][0, 0], 1 if tick < 11 else 2)

    def test_same_physics_separate_signal(self):
        # B の旧発馬経由の信号は同じ物理状態と反応前の目標で新反応を変えない。
        for arm in ('B', 'T', 'N'):
            for signal in (0., 1.):
                m = pair(1, inward=False, arm=arm)
                e = update(m, urge=[signal, .5])
                self.assertEqual(e['delta'][0, 0], 0. if arm == 'N' else .25)
                self.assertEqual(e['priority'][0, 0], .5 * signal + .1)
        # A だけは旧信号で競りと控えを選び、捲り・優先度には渡さない。
        for u, expected in ((0., -.35), (1., .45)):
            m = pair(1, inward=False, arm='A')
            m.x -= 220.
            m.old_urge = np.array([[u, .5]])
            e = update(m)
            self.assertEqual(e['delta'][0, 0], expected)
            self.assertEqual(e['priority'][0, 0], .35)


def draw_for(field):
    cut = replay.first3_end(field.attrs['race'].distance) / 17. + 1.
    # 馬ごとの和も速・遅の比も異なる事前確率を使う。
    prior = np.arange(1., len(field) * 3 + 1).reshape(-1, 3)
    prior /= prior.sum()
    return SimpleNamespace(field=field.assign(lo=cut - .25, hi=cut + .25), probabilities=lambda _: prior)


def run(sim, field, arm, *, observe, count):
    draw = draw_for(field)
    options = dict(**PASSAGE)
    if arm is not None:
        options['break_tactics'] = arm
    if observe is not None:
        options['observer'] = observe
    res, rng = simulate(sim, field, options, K=count, regime=draw, trace_sample=0)
    return res, rng, draw.ids, draw.prob


def fingerprint(data):
    """NaNを含む全馬の観察記録も、丸めずに同じ型・形・値で照合する。"""
    return sha256(pickle.dumps(data, protocol=5)).digest()


class Handoff(unittest.TestCase):
    def test_taper_and_short_first_corner(self):
        for first in (130., 200., 650.):
            x = np.array([100., 130., 150., 200., np.nextafter(200., np.inf)])
            weight = 1. / (1. + (x / 100.) ** 2)
            seg = (x >= first).astype(int)
            original = bt.short_adjustment(seg, x, np.zeros_like(x), .9, weight)
            a = np.full_like(x, .6)
            new = bt.short_adjustment(seg, x, a, .9, weight)
            expected = [.3, 0., 0., 0., 0.] if first < 200. else [.3, .42 / 2.69, .3 / 3.25, 0., 0.]
            np.testing.assert_allclose(new - original, expected, atol=1e-10, rtol=0.)
            np.testing.assert_array_equal(a[x >= min(first, 200.)], 0.)
            np.testing.assert_array_equal(new[x >= min(first, 200.)], 0.)

            sim, field = fixture(1600)
            sim.tmpl[5, 11, 1600]['points'][1] = ('c3', first)
            steps = []
            run(sim, field, 'T', observe=steps.append, count=4)
            crossed = np.zeros_like(steps[0]['x'], dtype=bool)
            for step in steps:
                x, e, policy = step['x'], step['break_end'], step['policy']
                self.assertEqual(e, min(first, 200.))
                np.testing.assert_array_equal(x >= e, crossed)
                np.testing.assert_array_equal(policy['opening_adjustment'][crossed], 0.)
                crossed |= step['motion'].x >= e
                passed = np.isfinite(step['clocks'][step['at'][600.]])
                expected = np.where(passed, step['early'][:, None], step['pace_hint'][:, None])
                np.testing.assert_array_equal(policy['current'], expected)
            self.assertTrue(crossed.all())

    def test_each_horse_and_whole_field(self):
        # 650m の初角より前に各馬が別々に発馬を終える多頭走行。物理状態は変更しない。
        sim, field = fixture(1600)
        sim.pace.c[0]['sd'] = 0.
        original_noise = sim._noise

        def deterministic_start(cls, k, n, rng, sample):
            noise = original_noise(cls, k, n, rng, sample)
            if cls == 'S0':
                noise[:] = np.linspace(-1.5, 1.5, n)
            return noise

        def compare(arm, chosen):
            history = []
            changed = []
            choose = lc.Passage.choose

            def intervene(plan, x, lane, seg, *args, **kw):
                # 直接参照の有無を確かめるため、初期の控えと走行用の全ての派生発馬値を同時に変更。
                env = sys._getframe(1).f_locals
                self.assertIs(plan.urge, env['strategy'])
                self.assertIsNone(plan.eps[0])
                self.assertFalse(np.shares_memory(plan.speed, env['opening_speed']))
                if chosen and not changed and (x[0, list(chosen)] >= 200.).all():
                    h = list(chosen)
                    changed.append(env['tick_now'])
                    left = env['urge'][0, h] < .5
                    b = plan.reference[0]
                    value = b + np.where(left, -4., 4.)
                    # O=m+ε₀ の順を保つ。状態・戦法・他馬の抽選・他の時点の誤差は変えない。
                    env['eps'][0][0, h] = value - env['opening_mean'][0, h]
                    env['opening'][0, h] = env['opening_mean'][0, h] + env['eps'][0][0, h]
                    u, a = lc.opening_intent(env['opening'][0, h], b, env['intent'][h])
                    self.assertTrue((u != env['urge'][0, h]).all())
                    self.assertTrue((a != env['opening_speed'][0, h]).all())
                    env['urge'][0, h] = u
                    env['opening_speed'][0, h] = plan.speed[0, h] = a
                    on_start = seg == 0
                    np.testing.assert_array_equal(plan.base_mu[on_start], env['opening_mean'][on_start])
                    np.testing.assert_array_equal(plan.noise[on_start], 0.)
                out = choose(plan, x, lane, seg, *args, **kw)
                np.testing.assert_array_equal(plan.speed[x >= 200.], 0.)
                return out

            with patch.object(sim, '_noise', deterministic_start), patch.object(lc.Passage, 'choose', intervene):
                output = run(sim, field, arm, observe=history.append, count=1)
            self.assertNotIn('opening', history[-1])
            self.assertNotIn('eps', history[-1])
            self.assertNotIn('urge', history[-1])
            self.assertNotIn('opening_speed', history[-1])
            order = output[0]['T'].argsort(axis=1, kind='stable')
            ticks = np.argmax(np.stack([s['x'][0] for s in history]) >= 200., axis=0)
            self.assertGreater(len(set(ticks)), 1)
            if chosen:
                self.assertEqual(changed, [max(ticks[list(chosen)])])
            return fingerprint((output, order)), [fingerprint(step) for step in history]

        for arm in ('T', 'N'):
            before = compare(arm, ())
            for chosen in [(i,) for i in range(len(field))] + [tuple(range(len(field)))]:
                with self.subTest(arm=arm, targets=chosen):
                    self.assertEqual(before, compare(arm, chosen))

    def test_change_initial_noise(self):
        sim, field = fixture(1600)
        original = sim._noise

        def change(cls, k, n, rng, sample):
            noise = original(cls, k, n, rng, sample)
            if cls == 'S0':
                noise[0, 2] += 1.75
            return noise

        for arm in ('T', 'N'):
            before, after = [], []
            a = run(sim, field, arm, observe=before.append, count=4)
            with patch.object(sim, '_noise', change):
                b = run(sim, field, arm, observe=after.append, count=4)
            self.assertEqual(a[1], b[1])
            np.testing.assert_array_equal(before[0]['strategy'], after[0]['strategy'])
            target = before[0]['target'] != after[0]['target']
            np.testing.assert_array_equal(np.argwhere(target), [[0, 2]])
            np.testing.assert_array_equal(before[0]['x'], after[0]['x'])
            # 初期の同一状態での検査と、実現した状態を介する後続の影響は区別する。
            self.assertFalse(np.array_equal(a[0]['T'][0], b[0]['T'][0]))
            np.testing.assert_array_equal(a[0]['T'][1:], b[0]['T'][1:])

    def test_legacy_reference_and_seed(self):
        sim, field = fixture(1600)
        initial = []
        reference, rng, ids, probs = run(sim, field, None, observe=initial.append, count=8)
        original = initial[0]
        o = original['opening']
        med = np.median(o, axis=1, keepdims=True)
        t = -.65 * (o - med)
        shift = .13 * original['intent'][None, :]
        fixed = np.clip(.5 + (-.65 * (o - original['policy']['reference']) + shift), 0., 1.)
        legacy = np.clip(.5 + t + shift, 0., 1.)
        self.assertTrue((fixed != legacy).any())
        speed = .9 * np.tanh(2. * (t + shift))
        peak = speed.max(axis=1, keepdims=True)
        strategy = None
        for arm in bt.ARMS:
            steps = []

            def check_step(s):
                if arm == 'A':
                    # 動作部へ実際に渡された旧信号を検査。照合用の控えを時系列に加えない。
                    motion = sys._getframe(1).f_locals['motion']
                    np.testing.assert_array_equal(motion.old_urge, fixed)
                    self.assertTrue((fixed != s['strategy']).any())
                steps.append(s)

            r, end, shape, prob = run(sim, field, arm, observe=check_step, count=8)
            self.assertEqual(rng, end)
            if arm == 'P':
                for key in ('gap', 'T', 'lead', 'motion', 'last3', 'trace', 'lane', 'mark_gap'):
                    np.testing.assert_equal(reference[key], r[key])
                np.testing.assert_equal(ids, shape)
                np.testing.assert_equal(probs, prob)
            if strategy is None:
                start = steps[0]
                u = -.65 * (start['policy']['mu'] - start['policy']['reference']) + shift
                strategy = np.clip(.5 + u, 0., 1.)
            for s in steps:
                np.testing.assert_array_equal(s['strategy'], strategy)
                p, x = s['policy'], s['x']
                weight = 1. / (1. + (x / 100.) ** 2)
                if arm in ('LQ', 'B'):
                    expected = np.where(s['seg'] == 0, weight * (speed - np.where(x < 600., peak, 0.)), 0.)
                    np.testing.assert_array_equal(p['opening_adjustment'], expected)
                    signal = legacy
                else:
                    signal = strategy if arm in ('T', 'A', 'N') else original['urge']
                np.testing.assert_array_equal(s['step_urge'], .5 + (signal - .5) * weight)
                np.testing.assert_array_equal(p['cruise'] + p['opening_adjustment'] + p['adjustment'], s['target'])
                if arm == 'N':
                    np.testing.assert_array_equal(s['event']['delta'], 0.)
                self.assertEqual('response' in s['event'], arm in ('T', 'B'))


class ConnectedRace(unittest.TestCase):
    def test_explicit_standalone_settings(self):
        sim, field = fixture(1600)
        before = run(sim, field, None, observe=None, count=4)
        draw = draw_for(field)
        settings = dict(**PASSAGE, break_tactics='T')
        bad = (dict(break_tactics=''), dict(break_tactics=None), dict(break_tactics=['P']), dict(locality=None),
               dict(locality='other'), dict(dynamics='base'), dict(spread=None), dict(spread='speed'),
               dict(load='r1'), dict(slow='mutual'), dict(slow_prior={}), dict(lane_bias='no_sweep'),
               dict(observer=3), dict(observe_passage=True))
        for override in bad:
            with self.subTest(override=override), self.assertRaises(ValueError):
                simulate(sim, field, dict(settings, **override), K=4, regime=draw)
            self.assertFalse((settings.keys() | override.keys()) & vars(sim).keys())
        with self.assertRaises(ValueError):
            simulate(sim, field, dict(break_tactics='T'), K=4, regime=draw)
        with self.assertRaises(ValueError):
            simulate(sim, field, settings, K=4)
        with self.assertRaises(ValueError):
            simulate(sim, field, settings, K=4, regime=draw, pe_override=0.)
        for name in ('simulate', '_rc_original'):
            with patch.object(sim, name, sim.simulate, create=True), self.assertRaises(ValueError):
                simulate(sim, field, settings, K=4, regime=draw)
        with patch.dict(field.attrs, track=None), self.assertRaises(ValueError):
            simulate(sim, field, settings, K=4, regime=draw)
        run(sim, field, 'T', observe=lambda _: None, count=4)
        self.assertFalse((settings.keys() | {'observer'}) & vars(sim).keys())
        self.assertEqual(fingerprint(before), fingerprint(run(sim, field, None, observe=None, count=4)))

    def test_reconstruct_all_arms(self):
        for distance in (1600, 1700):
            sim, field = fixture(distance)
            for arm in bt.ARMS:
                with self.subTest(distance=distance, arm=arm):
                    steps = []
                    r, rng, ids, prob = run(sim, field, arm, observe=steps.append, count=32)
                    copy, state, ids2, prob2 = run(sim, field.iloc[::-1].copy(), arm, observe=None, count=32)
                    self.assertEqual(rng, state)
                    np.testing.assert_equal(ids2, ids)
                    np.testing.assert_equal(prob2, prob)
                    for key in ('T', 't600', 'last3', 'lead', 'gap', 'motion', 'mark_gap', 'lane', 'trace'):
                        np.testing.assert_equal(r[key], copy[key])
                    posts = steps[0]['posts']
                    at = steps[0]['at']
                    with self.assertRaises(ValueError):
                        steps[0]['strategy'][0, 1] = 0.
                    clocks = np.full_like(steps[0]['clocks'], np.inf)
                    starts = 0
                    for t, s in enumerate(steps):
                        self.assertEqual(s['tick_now'], t)
                        np.testing.assert_array_equal(s['clocks'], clocks)
                        e, moved = s['event'], s['motion']
                        d, k, h = np.nonzero((s['x'] < posts[:, None, None]) & (moved.x >= posts[:, None, None]))
                        clocks[d, k, h] = t + (posts[d] - s['x'][k, h]) / e['advance'][k, h]
                        np.testing.assert_allclose(moved.v * e['duration'], e['move'] + e['outside'],
                                                   rtol=0., atol=1e-10)
                        # 希望分ではなく実現距離で消耗する。余力減速を1度だけ適用。
                        share = .42 + .23 * (e['action'] == 1) + .18 * np.isin(e['action'], [3, 4])
                        spent = share * e['move'] / distance + .004 * e['outside'] + .013 * e['restart']
                        np.testing.assert_array_equal(moved.reserve, np.maximum(0., s['energy'] - spent))
                        if 'response' in e:
                            z = e['response']
                            active = z['duration'] > 0
                            np.testing.assert_array_equal(z['start'], z['duration'] == 1)
                            self.assertTrue((s['x'][active] >= s['break_end']).all())
                            starts += int(z['start'].sum())
                            np.testing.assert_array_equal(active, np.isin(e['action'], [1, 2]))
                            np.testing.assert_array_equal(e['rival'][active], z['peer'][active])
                            np.testing.assert_array_equal(z['base'], s['wish'] - e['penalty'])
                            self.assertTrue((z['count'] <= 2).all() and (z['duration'] <= 5).all())
                    if arm in ('B', 'T'):
                        self.assertGreater(starts, 0)
                    self.assertTrue(np.isfinite(clocks).all())
                    lead = clocks[[at[m] for m in r['marks']]].min(2).T
                    np.testing.assert_array_equal(lead, r['lead'])
                    np.testing.assert_array_equal(clocks[at[600.]].min(1), r['lead600'])
                    for name, place in r['points'][1:]:
                        seconds = clocks[at[place]]
                        np.testing.assert_array_equal(r['gap'][name], seconds - seconds.min(1)[:, None])
                    goal, last = clocks[at[distance]], clocks[at[distance - 600.]]
                    for key, expected in (('T', goal), ('t600', last), ('last3', goal - last)):
                        np.testing.assert_allclose(r[key], expected, rtol=0., atol=1e-10)
                    first = clocks[at[r['points'][1][1]]].argmin(1)
                    draw = draw_for(field)
                    lo, hi = draw.field.lo.iloc[0], draw.field.hi.iloc[0]
                    draw.ids = first * 3 + np.where(lead[:, 2] < lo, 0, np.where(lead[:, 2] > hi, 2, 1))
                    draw.prob = (np.bincount(draw.ids, minlength=18).reshape(-1, 3) + draw.probabilities(field)) / 33
                    np.testing.assert_array_equal(ids, draw.ids)
                    np.testing.assert_array_equal(prob, draw.prob)
                    with patch.object(sm.om, 'widths', return_value=inputs.WIDTHS):
                        items, files = replay.summarize(r, draw, scale=sim.pace_scale(field.attrs['race']), h=sim.h, K=32)
                    self.assertEqual(sum(item['samples'] for item in items), 32)
                    self.assertAlmostEqual(sum(item['probability'] for item in items), 1., delta=1e-10)
                    for item in items[:3]:
                        if not item['samples']:
                            self.assertNotIn('file', item)
                            continue
                        cell = (item['horse'] - 1) * 3 + ('fast', 'medium', 'slow').index(item['pace'])
                        selected = np.flatnonzero(ids == cell)
                        subset = replay.subset(r, selected)
                        np.testing.assert_array_equal(subset['T'], r['T'][selected])
                        self.assertEqual(item['sample'], selected[sm.medoid(subset)])
                        order = goal[item['sample']].argsort(kind='stable') + 1
                        shown = files[item['file']]['horses']
                        self.assertEqual([shown[str(h)]['finish']['rank'] for h in order], list(range(1, 7)))
