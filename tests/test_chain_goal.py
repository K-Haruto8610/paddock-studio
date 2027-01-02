"""K2 2 回目の合成試験。着順の学習・抽選と勝率の調整を実データなしで検査する。"""
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import chain_first as first  # noqa: E402
import chain_goal as goal  # noqa: E402


class GoalModel(unittest.TestCase):
    def test_columns_and_order(self):
        old = first.columns((), 0)
        new = first.columns((1, 3, 4), 0)
        self.assertEqual((len(old), len(new)), (20, 41))
        for tag, names in [('A', old[:10]), ('B0', old), ('B', new),
                           ('D1', old + ['first_in']), ('P1', new + ['first_in']),
                           ('P2', new + ['first_in'])]:
            self.assertEqual(goal.goal_columns(tag), names)
        with self.assertRaises(ValueError):
            goal.goal_columns('P3')

    def test_top_three_derivatives_with_ties(self):
        # 競走ごとの頭数は異なる。1 着同着と 3 着同着は馬番順で学習する。
        frame = pd.DataFrame(dict(RACE_CODE=['a'] * 4 + ['b'] * 5,
                                  UMABAN=[1, 2, 3, 4, 1, 2, 3, 4, 5],
                                  field=[4] * 4 + [5] * 5, fin=[4, 1, 3, 1, 3, 5, 2, 3, 1]))
        score = np.linspace(-.8, 1.2, len(frame))

        def loss(x):
            total = 0.
            for order in ([1, 3, 2, 0], [8, 6, 4, 7, 5]):
                v = x[order]
                total += sum(np.logaddexp.reduce(v[k:]) - v[k] for k in range(3))
            return total

        g, h = goal.goal_objective(frame)(score, None)
        eps = 1e-4
        for i, delta in enumerate(np.eye(len(frame)) * eps):
            up, down = loss(score + delta), loss(score - delta)
            self.assertAlmostEqual(g[i], (up - down) / (2 * eps), delta=1e-7)
            self.assertAlmostEqual(h[i], (up + down - 2 * loss(score)) / eps**2, delta=3e-6)
        with self.assertRaises(ValueError):
            goal.goal_objective(frame.iloc[:-1])

    def test_stable_softmax_over_horses(self):
        s = np.log([[1., 2., 7.], [3., 6., 1.]])
        z = s[None, :, :] + np.array([1000., -1000.])[:, None, None]
        expected = np.broadcast_to([[.1, .2, .7], [.3, .6, .1]], z.shape)
        np.testing.assert_allclose(goal.softmax(z), expected, atol=1e-13, rtol=0)


class FinishDraws(unittest.TestCase):
    def test_first_in_and_conditional_check(self):
        # 最後の列だけを返す代用モデルで、0 始まりの順位を頭数で割る変換を検査する。
        class LastColumn:
            def num_feature(self):
                return 42

            def feature_name(self):
                return goal.goal_columns('P1')

            def predict(self, x, **kwargs):
                return x[:, -1]

        x = np.zeros((1, 4, 41))
        ranks = np.broadcast_to(np.arange(4), (1, 32, 4))
        z = goal.predict_scores(LastColumn(), x, ranks)
        np.testing.assert_array_equal(z, ranks / 4)
        b = np.full((1, 4), .25)
        a, _, _ = goal.match_win(z, b)
        actual = np.array([[[3, 2, 1, 0]]])
        given = goal.predict_scores(LastColumn(), x, actual)[:, 0] + a
        np.testing.assert_allclose(goal.softmax(z + a[:, None]).mean(axis=1), b, atol=1e-10)
        self.assertGreater(goal.softmax(given)[0, 0], .25)
        with self.assertRaises(ValueError):
            goal.predict_scores(LastColumn(), x, ranks + 1)

    def test_direct_and_conditional_share_noise(self):
        noise = np.random.default_rng(42).gumbel(size=(2, 32, 8, 5))
        scores = np.array([[[.5, -.5, .3, 0., 1.]], [[1., .8, .7, .9, .2]]])
        rank = goal.draw_finish(scores, noise)
        self.assertEqual(rank.shape, noise.shape)
        expanded = np.repeat(scores, 32, axis=1)
        np.testing.assert_array_equal(rank, goal.draw_finish(expanded, noise))
        order = np.argsort(-(scores[:, :, None, :] + noise), axis=-1)
        expected = np.broadcast_to(np.arange(5), noise.shape)
        np.testing.assert_array_equal(np.take_along_axis(rank, order, axis=-1), expected)
        tied = goal.draw_finish(np.zeros_like(scores), np.zeros_like(noise))
        np.testing.assert_array_equal(tied, expected)

    def test_probability_before_log_and_tied_winners(self):
        # 前半と後半で順位は [0,1,2,3] と [2,1,3,0]。平均順位の同値も τ-a に含む。
        z = np.log(np.repeat([[[6., 2., 1., 1.], [1., 2., 1., 6.]]], 16, axis=1))
        noise = np.zeros((1, 32, 8, 4))
        tau, loss, brier = goal.finish_metrics(z, noise, np.array([[1, 1, 3, 4]]))
        np.testing.assert_allclose(tau, [.5])
        np.testing.assert_allclose(loss, [-(np.log(.35) + np.log(.20)) / 2])
        np.testing.assert_allclose(brier, [.125])

    def test_all_256_draws_contribute_to_brier(self):
        noise = np.zeros((1, 32, 8, 4))
        noise[0, -1, -1, 3] = 1.
        tau, loss, brier = goal.finish_metrics(np.zeros((1, 1, 4)), noise, np.array([[1, 2, 3, 4]]))
        np.testing.assert_allclose(tau, [1.])
        np.testing.assert_allclose(loss, [np.log(4.)])
        np.testing.assert_allclose(brier, [2 * (1 / 256)**2 / 4])


class MatchWin(unittest.TestCase):
    def test_zero_and_one_update(self):
        z = np.zeros((2, 32, 4))
        b = np.array([[.25, .25, .25, .25], [.1, .2, .3, .4]])
        a, count, error = goal.match_win(z, b, max_iter=1)
        np.testing.assert_array_equal(count, [0, 1])
        np.testing.assert_allclose(a, np.log(b) - np.log(.25), atol=1e-14)
        self.assertTrue(np.all(error < 1e-10))

    def test_shared_adjustment_and_independent_races(self):
        z = np.random.default_rng(43).normal(size=(2, 32, 5))
        b = np.array([[.02, .08, .4, .2, .3], [.1, .3, .1, .3, .2]])
        raw = z.copy()
        a, count, error = goal.match_win(z, b)
        np.testing.assert_array_equal(z, raw)
        self.assertEqual(a.shape, b.shape)
        self.assertTrue(np.all((count > 1) & (count <= 2000)))
        weight = np.exp(raw + a[:, None, :])
        conditional = weight / weight.sum(axis=-1, keepdims=True)
        gap = np.max(np.abs(conditional.mean(axis=1) - b), axis=1)
        self.assertTrue(np.all(gap < 1e-10))
        np.testing.assert_allclose(error, gap, atol=1e-14, rtol=0)
        self.assertGreater(np.ptp(conditional[0, :, 0]), 0.)
        # 後の競走や抽選の順番に依存せず、実際の角・着順も入力しない。
        single, _, _ = goal.match_win(raw[:1, ::-1], b[:1])
        np.testing.assert_allclose(single, a[:1], atol=1e-12, rtol=0)

    def test_stop_if_any_race_does_not_converge(self):
        z = np.zeros((2, 32, 4))
        z[1, :16, 0] = 5.
        with self.assertRaises(ValueError):
            goal.match_win(z, np.full((2, 4), .25), max_iter=1)

    def test_invalid_probabilities_and_scores(self):
        z = np.zeros((1, 32, 4))
        for bad in ([.1, .2, .3, .5], [0., .2, .3, .5], [.1, np.nan, .3, .4]):
            with self.subTest(b=bad), self.assertRaises(ValueError):
                goal.match_win(z, np.array([bad]))
        z[0, 0, 0] = np.inf
        with self.assertRaises(ValueError):
            goal.match_win(z, np.full((1, 4), .25))


if __name__ == '__main__':
    unittest.main()
