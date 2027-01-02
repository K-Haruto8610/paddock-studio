"""K2 事前登録 4〜6・8 節。出馬表と実出走歴を合成し、DB や学習物なしで検査する。"""
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import chain_first as cf  # noqa: E402


def card(day='20250901', ranks=(0., .125, .25, .125, .5, .75, np.nan, .5)):
    """馬番 1〜8 の出馬表。列の値だけを作り、結果列は持たない。"""
    p = np.asarray(ranks, dtype=np.float32)
    return pd.DataFrame(dict(
        RACE_CODE=day + '05010101', date=day, UMABAN=np.arange(1, 9),
        horse=[f'{i:010d}' for i in range(1, 9)], jockey=[f'{i:05d}' for i in range(1, 9)],
        jockey_changed=[False, True] + [False] * 6, minarai=[9, 0, 1, 2, 3, 4, 0, 0],
        blinker=[1, 0] * 4, waku=np.arange(1, 9), age=3, weight=55.,
        field=8, venue=5, track=24, distance=1600, surface=1, cls=4, going=1,
        rating_pre=np.arange(8) / 8, fig_pre_ctx=0., figure_sd=1.,
        past_first_rank=p, past_first_n=np.isfinite(p).astype(np.float32),
        past_r4=p, past_last3=32 + p, past_lead_rate=1 - p, pace_expected=0.))


def race(day, order, *, others=False, jockey_offset=0, distance=1200, t600=40.):
    """別の馬群は別場（場コード 01）で同じ騎手が乗った記録。"""
    venue = '01' if others else '05'
    first = 101 if others else 1
    return pd.DataFrame(dict(
        RACE_CODE=day + venue + '010101', date=day, UMABAN=np.arange(1, 9),
        horse=[f'{i:010d}' for i in range(first, first + 8)],
        jockey=[f'{i+jockey_offset:05d}' for i in range(1, 9)],
        field=8, distance=distance, surface=0, cls=2, blinker=[0, 1] * 4,
        c1_order=np.nan, c2_order=np.nan, c3_order=np.asarray(order, dtype=float), t600=t600))


def history():
    first = race('20250501', range(7, -1, -1), jockey_offset=10)
    second = race('20250620', range(8), t600=30.)
    last = race('20250830', range(8), jockey_offset=10, distance=1800, t600=80.)
    last['c1_order'] = np.arange(8, dtype=float)
    # 1 番は記録のある最初の角が抜けている。後の 3 角を代用してはならない。
    last.loc[0, 'c1_order'] = np.nan
    return pd.concat([last, first, second], ignore_index=True)


class PreRace(unittest.TestCase):
    def test_registered_columns(self):
        base = ('fig_pre_ctx_dev rating_pre_dev weight_dev age figure_sd field distance surface cls going '
                'past_first_rank_dev prior_rank past_first_rank past_r4_dev past_last3_dev past_lead_rate '
                'past_first_n pressure gate pace_expected').split()
        groups = {
            1: 'rider_front rider_switch rider_declared_change minarai_1 minarai_2 minarai_3 minarai_4 minarai_9',
            2: 'front_in_n front_out_n front_in_sum front_out_sum gap_first gap_second front_crowd',
            3: 'dist_delta surface_delta class_delta rest_days blink_on blink_off',
            4: 'corner_ew corner_lag1 corner_lag2 corner_lag3 corner_best corner_sd speed_600',
            5: 'corner_m turf_to_dirt frame frame_m frame_turf',
        }
        cross = ['class_p', 'class_prior', 'class_lead', 'class_gate']
        for subset in [(), (1,), (2, 4), (1, 2, 3, 4, 5)]:
            expected = base + [c for g in subset for c in groups[g].split()]
            for mode in range(5):
                self.assertEqual(cf.columns(subset, mode), expected + (cross if mode >= 2 else []))

    def test_nonstarters_and_interrupted_run(self):
        flags = pd.Series(['', '0', '1', '2', ' 3 ', '4', '5', '6', '7', None])
        self.assertEqual(cf.start_mask(flags).tolist(), [True, True, False, False, False] + [True] * 5)
        with self.assertRaises(ValueError):
            cf.start_mask(pd.Series(['8']))
        # 中止でも出走は数える。1〜3 角の記録が皆無なら、前走の条件だけが残る。
        past = race('20250830', [np.nan] * 8, t600=np.nan)
        x = cf.build_features(card(), past).iloc[0]
        self.assertEqual(x.rest_days, 2)
        self.assertEqual(x.rider_switch, 0)
        self.assertTrue(x[cf.GROUPS[4]].isna().all())

    def test_fold_boundaries(self):
        dates = pd.Series(['20221231', '20230101', '20231231', '20240101', '20241231',
                           '20250101', '20250531', '20250601', '20250715', '20250831', '20250901'])
        np.testing.assert_array_equal(cf.cv_fold(dates), [0, 1, 1, 2, 2, 3, 3, 0, 0, 0, 0])

    def test_history_through_summer(self):
        x = cf.build_features(card(), history()).set_index('UMABAN')
        a = x.loc[1]
        self.assertEqual((a.dist_delta, a.surface_delta, a.class_delta, a.rest_days), (-200, 1, 2, 2))
        self.assertEqual((a.blink_on, a.blink_off, x.loc[2, 'blink_off']), (1, 0, 1))
        self.assertEqual((a.rider_switch, a.rider_declared_change, x.loc[2, 'rider_declared_change']), (1, 0, 1))
        self.assertEqual((a.minarai_9, a.minarai_1, x.loc[3, 'minarai_1']), (1, 0, 1))
        self.assertAlmostEqual(a.rider_front, 1 / 51)
        self.assertTrue(np.isnan(a.corner_lag1))
        self.assertEqual((a.corner_lag2, a.corner_lag3, a.corner_best, a.corner_sd), (0, 1, 0, .5))
        self.assertAlmostEqual(a.corner_ew, .8 / 1.8)
        self.assertAlmostEqual(a.speed_600, (600 / 30 + .8 * 600 / 40) / 1.8)

    def test_same_day_and_future_are_invisible(self):
        # 競走コードが先の他場の騎乗も、当日には反映しない。
        prior = pd.concat([history(), race('20250815', range(7, -1, -1), others=True,
                                           jockey_offset=20)], ignore_index=True)
        same_day = race('20250901', range(8), others=True)
        future = race('20250903', range(8))
        own = race('20250901', range(8))
        both = pd.concat([prior, same_day, own, future], ignore_index=True)
        expected = cf.build_features(card(), prior)
        # 複数日を一括処理しても先の日の走や当日全場の成績を先取りしない。
        batch = pd.concat([card(), card('20250904')], ignore_index=True)
        for mutated in (False, True):
            if mutated:
                mask = both.date >= '20250901'
                both.loc[mask, 'c3_order'] = 7 - both.loc[mask, 'c3_order']
                both.loc[mask, 't600'] = 31.
            actual = cf.build_features(batch, both.iloc[::-1]).iloc[:8]
            pd.testing.assert_frame_equal(expected, actual, check_exact=True)
        # 翌日は他場の分も計上する。馬群を分けて騎手だけを共通にした。
        after = cf.build_features(card('20250902'), pd.concat([prior, same_day], ignore_index=True))
        self.assertAlmostEqual(expected.iloc[0].rider_front, 1 / 51)
        self.assertAlmostEqual(after.iloc[0].rider_front, 2 / 52)

    def test_competition_ties_and_missing_rivals(self):
        shuffled = card().iloc[::-1]
        x = cf.build_features(shuffled, history())
        self.assertEqual(x.UMABAN.tolist(), shuffled.UMABAN.tolist())
        x = x.set_index('UMABAN')
        self.assertEqual(x.loc[2, 'prior_rank'], 2.5 / 8)
        self.assertEqual(x.loc[3, 'pressure'], 3 / 8)  # ちょうど .25 は含めない
        self.assertEqual(x.loc[3, cf.GROUPS[2]].tolist(), [2, 1, 1.5, .5, .25, .125, 1])
        self.assertEqual(x.loc[1, ['gap_first', 'gap_second', 'front_crowd']].tolist(), [-.125, -.125, 2])
        self.assertTrue(np.isnan(x.loc[7, 'gap_first']))
        self.assertEqual(x.loc[7, 'front_in_n'], 3)
        self.assertAlmostEqual(x.loc[2, 'class_prior'], 4 / 7 * 2.5 / 8)
        empty = cf.build_features(card(ranks=[np.nan] * 8), race('20240801', range(8), others=True))
        self.assertTrue(empty[['rider_switch', 'prior_rank', 'gap_first', 'gap_second', 'class_p']
                              + cf.GROUPS[3] + cf.GROUPS[4]].isna().all().all())
        self.assertTrue((empty[['pressure', 'front_in_n', 'front_out_sum', 'front_crowd', 'rider_front']] == 0).all().all())

    def test_course_and_frame(self):
        x = cf.build_features(card(), history())
        self.assertTrue((x.turf_to_dirt == 1).all())  # 東京ダート 1600 m
        self.assertTrue(x.corner_m.between(0, 1600, inclusive='neither').all())
        np.testing.assert_allclose(x.frame, np.arange(8) / 7)
        np.testing.assert_allclose(x.frame_m, x.frame * x.corner_m)
        np.testing.assert_allclose(x.frame_turf, x.frame)
        self.assertEqual((x.iloc[0].gate, x.iloc[0].frame), (1 / 8, 0))
        y = cf.build_features(card().assign(distance=1400), history())
        self.assertTrue((y[['turf_to_dirt', 'frame_turf']] == 0).all().all())


class PlackettLuce(unittest.TestCase):
    def test_race_average_and_tau_a(self):
        # 同値は 0 として、全 3 組を分母に残す。先行順の欠測は比較相手だけ 0.5。
        class ZeroNoise:
            def gumbel(self, size):
                return np.zeros(size)

        scores = np.array([[0., 0., 0.], [0., np.log(2.), np.log(3.)]])
        actual = np.array([[0, 1, 2], [2, 1, 0]])
        past = np.array([[0., np.nan, .5], [0., .25, .5]])
        loss, tau, ref = cf.race_metrics(scores, actual, past, ZeroNoise())
        np.testing.assert_allclose(loss, [np.log(6.) / 3, -np.log((3 / 6) * (2 / 3)) / 3])
        np.testing.assert_array_equal(tau, [1., 1.])
        np.testing.assert_allclose(ref, [2 / 3, -1.])
        with self.assertRaises(ValueError):
            cf.race_metrics(scores, np.zeros_like(actual), past, ZeroNoise())

    def test_mixed_field_lengths(self):
        x = card('20240106').assign(first=np.arange(8))
        y = card('20240107').iloc[:5].copy().assign(field=5, first=np.arange(4, -1, -1))
        frame = pd.concat([x, y], ignore_index=True)
        g, h = cf.pl_objective(frame, 0)(np.zeros(len(frame)), None)
        for race, start in [(x, 0), (y, 8)]:
            n = len(race)
            one = 1 / np.arange(n, 0, -1, dtype=float)
            order = start + np.argsort(race['first'].to_numpy())
            np.testing.assert_allclose(g[order], one.cumsum() - 1)
            np.testing.assert_allclose(h[order], (one * (1 - one)).cumsum())
        with self.assertRaises(ValueError):
            cf.pl_objective(frame.iloc[:-1], 0)

    def test_derivatives_and_op_weight(self):
        races = [card('20240301').assign(first=[4, 6, 1, 7, 3, 5, 0, 2], cls=3),
                 card('20240302').assign(first=[0, 1, 2, 7, 6, 5, 4, 3], cls=4)]
        frame = pd.concat(races, ignore_index=True)
        score = np.linspace(-1., 1., len(frame))

        def loss(values):
            total = 0.
            for race, v in zip(races, values.reshape(2, 8)):
                ordered = v[np.argsort(race['first'].to_numpy())]
                total += sum(np.logaddexp.reduce(ordered[k:]) - ordered[k] for k in range(8))
            return total

        g, h = cf.pl_objective(frame, 0)(score, None)
        eps = 1e-4
        for i, delta in enumerate(eps * np.eye(len(frame))):
            up, down = loss(score + delta), loss(score - delta)
            self.assertAlmostEqual(g[i], (up - down) / (2 * eps), delta=1e-7)
            self.assertAlmostEqual(h[i], (up + down - 2 * loss(score)) / eps**2, delta=3e-6)
        for mode in (1, 2, 3, 4):
            weight = np.where(frame.cls >= 4, 2 if mode in (1, 3, 4) else 1, 1)
            gm, hm = cf.pl_objective(frame, mode)(score, None)
            np.testing.assert_allclose(gm, weight * g)
            np.testing.assert_allclose(hm, weight * h)

    def test_draws_are_zero_based_reproducible_permutations(self):
        scores = np.arange(16).reshape(2, 8) * .1
        first = cf.draw_first(scores, np.random.default_rng(42))
        self.assertEqual(first.shape, (2, 32, 8))
        expected = np.broadcast_to(np.arange(8), first.shape)
        np.testing.assert_array_equal(np.sort(first, axis=-1), expected)
        np.testing.assert_array_equal(first, cf.draw_first(scores, np.random.default_rng(42)))
        noise = np.random.default_rng(42).gumbel(size=first.shape)
        order = np.argsort(-(scores[:, None, :] + noise), axis=-1)
        np.testing.assert_array_equal(np.take_along_axis(first, order, axis=-1), expected)

        class ZeroNoise:
            def gumbel(self, size):
                return np.zeros(size)

        tied = cf.draw_first(np.zeros_like(scores), ZeroNoise())
        np.testing.assert_array_equal(tied, expected)


if __name__ == '__main__':
    unittest.main()
