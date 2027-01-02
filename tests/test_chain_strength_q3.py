"""K4 2 回目の登録 §1〜3。実競走や学習物を使わずに Q3 を検算する。"""
import sys
import unittest

import numpy as np

sys.path.insert(0, 'scripts/v4')
import chain_goal as goal  # noqa: E402
import chain_strength_q3 as q3  # noqa: E402


class Q3Selection(unittest.TestCase):
    def test_all_grid_values_and_dead_heat(self):
        self.assertEqual(q3.GRID, tuple(i / 100 for i in range(100, 141)))
        b = np.array([[.50, .25, .125, .125], [.1, .4, .2, .3]])
        fin = np.array([[1, 3, 1, 4], [4, 1, 3, 2]])
        loss = q3.grid_losses(b, fin)
        self.assertEqual(loss.shape, (2, 41))
        for j, g in enumerate(q3.GRID):
            # 各競走内の確率比は 4:2:1:1 と 1:4:2:3。勝ち同着は損失を平均する。
            weights = np.array([[4**g, 2**g, 1., 1.], [1., 4**g, 2**g, 3**g]])
            c = weights / weights.sum(axis=1, keepdims=True)
            np.testing.assert_allclose(q3.sharpen(b, g), c, rtol=1e-13)
            expected = [-(np.log(c[0, 0]) + np.log(c[0, 2])) / 2, -np.log(c[1, 1])]
            np.testing.assert_allclose(loss[:, j], expected, rtol=1e-13)

    def test_holdout_exclusion_and_equal_race_weights(self):
        # 第 1 期だけ 4 戦。他の各期は 1 戦なので、期間等重みなら全体の答えが変わる。
        folds = np.array([3, 1, 2, 1, 1, 1])
        losses = np.full((6, 5, 41), 20.)
        # 各期の 1 戦当たり損失。列は g = 1.00, 1.22, 1.40 の順。
        per_fold = np.array([[3, 2, 1], [1, 5, 4], [2, .5, 5]])
        losses[:, :, [0, 22, 40]] = per_fold[folds - 1, None, :]
        # 合計は順に 15, 13.5, 13。第 1 期を抜くと 3, 5.5, 9。
        expected = {'1': 1., '2': 1.22, '3': 1.4, 'all': 1.4}
        self.assertEqual(q3.select_g(losses, folds), expected)
        for fold in (1, 2, 3):
            changed = losses.copy()
            changed[folds == fold] = 100.
            changed[folds == fold, :, 17] = .01
            self.assertEqual(q3.select_g(changed, folds)[str(fold)], expected[str(fold)])

    def test_five_seed_average_exact_tie_and_near_tie(self):
        folds = np.arange(1, 4)
        loss = np.full((3, 5, 41), 9.)
        # 4 系列の最良を多数決で選ぶと 1.01。5 系列平均では 1.12 と 1.31 が同点。
        loss[:, :, 1] = [1., 1., 1., 1., 16.]
        loss[:, :, [12, 31]] = 3.
        self.assertEqual(set(q3.select_g(loss, folds).values()), {1.12})
        loss[:, :, 31] -= 1e-10
        self.assertEqual(set(q3.select_g(loss, folds).values()), {1.31})

    def test_incomplete_or_nonfinite_grid(self):
        loss = np.ones((3, 5, 41))
        folds = np.arange(1, 4)
        for bad, f in [(loss[:, :4], folds), (loss[:, :, :-1], folds),
                       (loss, folds[:2]), (loss, np.array([1, 1, 3])),
                       (loss, np.array([0, 1, 2]))]:
            with self.assertRaises(ValueError):
                q3.select_g(bad, f)
        for val in (np.nan, np.inf):
            loss[0, 4, -1] = val
            with self.assertRaises(ValueError):
                q3.select_g(loss, folds)


class Q3Adjustment(unittest.TestCase):
    def setUp(self):
        self.b = np.array([[.5, .25, .125, .125], [.25, .25, .25, .25]])
        self.z = np.zeros((2, 32, 4))
        self.z[0, :24] = [1.1, 0., -.3, -.2]
        self.z[0, 24:] = [-.8, .2, .1, .9]

    def test_unit_power_reproduces_q2(self):
        a, steps, error = goal.match_win(self.z, self.b)
        c, adjusted, actual_a, actual_steps, actual_error = q3.adjust(self.z, self.b, 1.)
        for actual, expected in [(c, self.b), (adjusted, self.z + a[:, None, :]),
                                 (actual_a, a), (actual_steps, steps), (actual_error, error)]:
            np.testing.assert_array_equal(actual, expected)

    def test_match_to_sharpened_target_for_every_race(self):
        raw = self.z.copy()
        c, adjusted, a, steps, error = q3.adjust(self.z, self.b, 1.4)
        np.testing.assert_array_equal(self.z, raw)
        np.testing.assert_allclose(adjusted, raw + a[:, None, :], rtol=0., atol=1e-14)
        self.assertGreater(c[0, 0], .5)
        self.assertEqual(steps[1], 0)
        self.assertTrue(0 < steps[0] <= 2000)
        p = np.exp(adjusted)
        p /= p.sum(axis=2, keepdims=True)
        self.assertGreater(p[0, 0, 0], p[0, 31, 0])
        observed = np.max(np.abs(p.mean(axis=1) - c), axis=1)
        np.testing.assert_allclose(observed, error, rtol=0., atol=1e-14)
        self.assertTrue((observed < 1e-10).all())

    def test_bad_probability_power_finish_and_draws(self):
        for g in (.99, 1.005, 1.41, np.nan, np.inf):
            with self.assertRaises(ValueError):
                q3.sharpen(self.b, g)
        for row in ([0., 1.], [-.2, 1.2], [.2, .7], [np.nan, .2], [.4, np.inf]):
            with self.assertRaises(ValueError):
                q3.sharpen(np.array([row]), 1.1)
        for fin in ([2, 2, 3, 4], [1, np.nan, 3, 4], [1, 2, 3, 5], [1, 2.5, 3, 4]):
            with self.assertRaises(ValueError):
                q3.grid_losses(self.b[:1], np.array([fin]))
        with self.assertRaises(ValueError):
            q3.adjust(self.z[:, :-1], self.b, 1.2)
        self.z[1, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            q3.adjust(self.z, self.b, 1.2)


if __name__ == '__main__':
    unittest.main()
