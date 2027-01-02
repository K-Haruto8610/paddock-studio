"""K4 登録 §2 の 46 列を、合成した走と出馬表だけで検算する。"""
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import chain_strength as cs  # noqa: E402


REGISTERED = (
    'jockey_res jockey_res1y jockey_rel jockey_win jockey_n '
    'trainer_res trainer_res1y trainer_rel trainer_win trainer_n trainer_debut trainer_layoff '
    'sire_all sire_surf sire_sd sire_debut sire_n bms_all bms_surf bms_sd bms_debut bms_n '
    'F1 F2 F3 Fbest5 rel1 rel2 rel3 fn1 fn2 l3r1 l3r2 Ftrend resm3 '
    'fit_surf n_surf fit_dist n_dist fit_venue n_venue sexc month bw wt_bw bw_dev'
).split()


def card(day, *, venue=5, distance=1800, surface=1):
    return pd.DataFrame(dict(
        RACE_CODE=day + f'{venue:02d}010101', date=day, UMABAN=[1, 2, 3, 4],
        horse=[f'{i:010d}' for i in range(1, 5)], jockey=[f'{i:05d}' for i in range(1, 5)],
        trainer=[f'{i:05d}' for i in range(11, 15)],
        sire=['0000000000', '0000000022', '0000000000', '0000000024'],
        bms=['0000000031', '0000000031', '0000000033', '0000000034'],
        field=4, venue=venue, distance=distance, surface=surface,
        weight=[55., 56., 55., 57.], sex=[1, 2, 3, 1], bw_prior=[460., 480., 500., 520.]))


def race(day, value, figures, **kwargs):
    # 3 番は異常、4 番は着順なし。平均と順位には入らず、分母の頭数は 4 のまま。
    d = card(day, **kwargs).drop(columns=['weight', 'sex', 'bw_prior'])
    return d.assign(normal=[True, True, False, True], fin=[1., 2., 3., np.nan],
                    last3=[34., 34., 30., 31.], finish_gap=[0., 2. * value, 18., 20.],
                    Fadj_p_public=[*figures, 150., 160.], rho_p_public=[2. * value, 0., 99., 100.])


def history():
    # 12 月 31 日の 365 日前・364 日前。2→3 走目の間隔は 70 日、3→4 は 71 日。
    first = race('20240101', 1, (70, 50), distance=1400, surface=0)
    second = race('20240102', 2, (68, 70), distance=1400)
    third = race('20240312', 3, (80, 85), distance=1401, venue=1)
    third.loc[0, ['jockey', 'last3']] = ['00005', 35.]
    last = race('20240522', 4, (90, 70))
    return pd.concat([last, second, first, third], ignore_index=True)


class StrengthFeatures(unittest.TestCase):
    def test_no_eligible_history_and_invalid_input(self):
        q = card('20240101')
        h = history()
        z = cs.build_features(q, h)
        self.assertTrue(z.loc[:, 'jockey_res':'bms_n'].eq(0).all().all())
        self.assertTrue(z.loc[:, 'F1':'resm3'].isna().all().all())
        self.assertTrue(z.loc[:, 'fit_surf':'n_venue'].eq(0).all().all())
        np.testing.assert_array_equal(z.bw_dev, [-30, -10, 10, 30])
        for bad in (q.iloc[:-1], q.assign(bw_prior=0.), q.assign(UMABAN=1)):
            with self.assertRaises(ValueError):
                cs.build_features(bad, h)
        with self.assertRaises(ValueError):
            cs.build_features(card('20241231'), pd.concat([h, h], ignore_index=True))

    def test_denominators_follow_each_measure(self):
        h = history()
        h.loc[(h.UMABAN == 1) & (h.date == '20240522'), 'rho_p_public'] = np.nan
        h.loc[(h.UMABAN == 1) & (h.date == '20240102'), 'finish_gap'] = np.nan
        a = cs.build_features(card('20241231'), h).iloc[0]
        self.assertAlmostEqual(a.trainer_n, np.log(5))  # win は全 4 走
        self.assertAlmostEqual(a.sire_n, np.log(4))     # rel は 3 走
        self.assertAlmostEqual(a.trainer_res, 6/53)
        self.assertAlmostEqual(a.trainer_rel, -7/53)
        self.assertEqual(a.n_surf, 2)
        self.assertEqual(a.fit_surf, 5/4)
        self.assertEqual(a.resm3, 2.5)
        self.assertTrue(np.isnan(a.rel3))

    def test_every_column_and_order(self):
        q = card('20241231').iloc[[2, 0, 3, 1]]
        q.index = [37, 9, 15, 2]
        z = cs.build_features(q, history())
        self.assertEqual(cs.Z, REGISTERED)
        self.assertEqual(z.columns.tolist(), REGISTERED)
        pd.testing.assert_index_equal(z.index, q.index)
        # 1 番の res は古い順に 1,2,3,4、rel は −1,−2,−3,−3。3 走目だけ別騎手。
        ew = (90 + .8 * 80 + .8**2 * 68 + .8**3 * 70) / (1 + .8 + .8**2 + .8**3)
        expected = [
            7/53, 6/52, -6/53, 2.25/103, np.log(4),
            10/54, 9/53, -9/54, 3/104, np.log(5), -1/31, -3/31,
            -9/54, -8/53, -6/82, -1/31, np.log(5),
            0, 0, 0, 0, np.log(9),  # 母父は 1、2 番で共通
            10, -2.5, -1, 2.5, -3, -3, -2, 0, 0, 1/6, 1/3, 90-ew, 3,
            9/5, 3, 7/4, 2, 7/5, 3, 1, 12, 460, 55/460, -30,
        ]
        for name, value in zip(REGISTERED, expected, strict=True):
            with self.subTest(column=name):
                self.assertAlmostEqual(z.loc[9, name], value, places=12)
        self.assertAlmostEqual(z.loc[2, 'fn1'], 1/3)
        self.assertEqual(z.loc[2, 'rel1'], 3)
        # 3 番は初出走だが、全ゼロ番号の父は 1 番の過去走と同じ鍵。
        self.assertEqual(z.loc[37, 'sire_all'], z.loc[9, 'sire_all'])
        self.assertTrue(z.loc[37, 'F1':'resm3'].isna().all())
        self.assertTrue(z.loc[37, 'fit_surf':'n_venue'].eq(0).all())
        self.assertTrue(z.loc[15, 'jockey_res':'bms_n'].eq(0).all())

    def test_as_of_each_day(self):
        old = race('20240101', 1, (70, 50))
        other = race('20240102', 2, (68, 70), venue=1)
        other['horse'] = [f'{i:010d}' for i in range(101, 105)]
        own = race('20240102', 3, (82, 60))
        later = race('20240104', 4, (90, 70))
        full = pd.concat([own, later, old, other], ignore_index=True)
        q = pd.concat([card(day) for day in ('20240105', '20240102', '20240103')], ignore_index=True)
        batch = cs.build_features(q, full)
        for day in q.date.unique():
            rows = q.date == day
            # 対象日の本人、同日の他場、将来の走を物理的に除いた場合と比較する。
            expected = cs.build_features(q[rows], full[full.date < day])
            pd.testing.assert_frame_equal(batch[rows], expected, check_exact=True, check_dtype=False)
        self.assertAlmostEqual(batch.loc[4, 'jockey_res'], 1/51)
        self.assertAlmostEqual(batch.loc[8, 'jockey_res'], 6/53)
        self.assertAlmostEqual(batch.loc[8, 'trainer_debut'], -3/32)
        self.assertEqual(batch.loc[8, 'n_surf'], 2)
        self.assertEqual(batch.loc[8, 'F1'], 11)

    def test_five_run_window_and_missing_values_keep_their_slots(self):
        # 6 走前の最大値は窓外。2 走前の欠測を 3 走前で埋めない。
        pairs = [(200, 100), (95, 85), (70, 80), (68, 75), (np.nan, 60), (90, 50)]
        h = pd.concat([race(f'2024010{i}', i, pair) for i, pair in enumerate(pairs, 1)], ignore_index=True)
        h.loc[(h.date == '20240105') & (h.UMABAN == 1), 'last3'] = np.nan
        z = cs.build_features(card('20240201'), h)
        self.assertEqual(z.loc[0, 'Fbest5'], 5)
        self.assertTrue(np.isnan(z.loc[0, 'F2']))
        self.assertTrue(np.isnan(z.loc[0, 'l3r2']))
        self.assertEqual(z.loc[1, 'F2'], 0)
        self.assertEqual(z.loc[0, 'F3'], -3.5)
        self.assertEqual(z.loc[0, 'resm3'], 5)
        ew = (90 + .8**2 * 68 + .8**3 * 70 + .8**4 * 95 + .8**5 * 200)
        self.assertAlmostEqual(z.loc[0, 'Ftrend'], 90 - ew / (1 + .8**2 + .8**3 + .8**4 + .8**5))

    def test_distance_boundaries(self):
        lengths = [1200, 1400, 1401, 1800, 1801, 2200, 2201]
        h = pd.concat([race(f'2024010{i}', i, (80, 70), distance=d)
                       for i, d in enumerate(lengths, 1)], ignore_index=True)
        q = pd.concat([card(f'2024020{i}', distance=d) for i, d in enumerate(lengths, 1)], ignore_index=True)
        a = cs.build_features(q, h).iloc[::4]
        np.testing.assert_array_equal(a.n_dist, [2, 2, 2, 2, 2, 2, 1])
        np.testing.assert_allclose(a.fit_dist, [3/4, 3/4, 7/4, 7/4, 11/4, 11/4, 7/3])
        np.testing.assert_allclose(a.sire_sd, [-3/82, -3/82, -6/82, -6/82, -6/82, -6/82, -3/81])


class StrengthPrediction(unittest.TestCase):
    def test_training_layout(self):
        base = cs.goal.goal_columns('B')
        self.assertEqual(len(base), 41)
        self.assertEqual(cs.columns('first'), base + REGISTERED)
        self.assertEqual(cs.columns('direct'), base + REGISTERED)
        self.assertEqual(cs.columns('goal'), base + REGISTERED + ['first_in'])
        self.assertEqual(len(set(cs.columns('goal'))), 88)
        with self.assertRaises(ValueError):
            cs.columns('Q3')

    def test_scenarios_match_and_permutation(self):
        # 8 頭なら 0〜2, 3〜5, 6〜7。最後の 8 本は先頭と最後尾を入れ替える。
        ranks = np.tile(np.arange(8), (1, 32, 1))
        ranks[:, 24:, [0, 7]] = [7, 0]
        raw = -ranks / 4.
        b = np.array([[.3, .2, .1, .1, .1, .1, .05, .05]])
        a, _, _ = cs.goal.match_win(raw, b)
        scores = raw + a[:, None, :]
        n, total = cs.scenarios(scores, ranks)
        np.testing.assert_array_equal(n[0, 0], [24, 0, 8])
        np.testing.assert_array_equal(n[0, 3], [0, 32, 0])
        np.testing.assert_array_equal(n[0, 6], [0, 0, 32])
        np.testing.assert_allclose(total.sum(axis=2) / 32, b, atol=1e-10, rtol=0.)
        expected = np.exp(scores[0, 0, 0]) / np.exp(scores[0, 0]).sum()
        self.assertAlmostEqual(total[0, 0, 0] / 24, expected)
        self.assertGreater(total[0, 0, 0] / 24, total[0, 0, 2] / 8)
        with self.assertRaises(ValueError):
            cs.scenarios(scores, ranks * 0)
        with self.assertRaises(ValueError):
            cs.scenarios(scores[:, :-1], ranks[:, :-1])

    def test_decile_threshold_order_and_remainder(self):
        # 各区分 11 頭が同じ予測。馬番 12 の勝ち馬は 3 本なので除く。
        rows = pd.DataFrame([
            (f'R{band}', horse, band, 3 if horse == 12 else 4, 1., 1 if horse in (1, 12) else 2)
            for band in range(3) for horse in range(12, 0, -1)
        ], columns=['RACE_CODE', 'UMABAN', 'band', 'draws', 'total', 'fin'])
        d = cs.deciles(rows)
        self.assertEqual(len(d), 30)
        self.assertTrue(d.forecast.eq(.25).all())
        for band in range(3):
            z = d[d.band == band]
            self.assertEqual(z.n.tolist(), [2] + [1] * 9)
            self.assertEqual(z.observed.tolist(), [.5] + [0.] * 9)
        with self.assertRaises(ValueError):
            cs.deciles(rows.assign(draws=3))


if __name__ == '__main__':
    unittest.main()
