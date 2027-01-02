"""K11 の合成試験。保存モデル・実競走・採点データには接続しない。"""
import sys
import unittest

import numpy as np

sys.path.insert(0, 'scripts/v4')
import chain_goal as goal  # noqa: E402
import chain_strength_q4 as q4  # noqa: E402


class Q4Target(unittest.TestCase):
    def test_mean_before_softmax(self):
        # 1 系列目だけの重みは 32:1:1。対数の平均なら 2:1:1 になる。
        raw = np.zeros((5, 2, 3))
        raw[0, 0, 0] = np.log(32)
        raw[:, 1, :] = np.log([1., 2., 7.])
        raw += np.arange(5)[:, None, None] * 1000
        b = q4.baseline(raw)
        np.testing.assert_allclose(b, [[.5, .25, .25], [.1, .2, .7]], atol=1e-12, rtol=0)
        self.assertAlmostEqual(goal.softmax(raw).mean(axis=0)[0, 0], (32 / 34 + 4 / 3) / 5)
        self.assertNotAlmostEqual(b[0, 0], goal.softmax(raw).mean(axis=0)[0, 0])

    def test_piecewise_normalization_and_unit_slopes(self):
        b = np.array([[.05, .1, .15, .7], [.025, .075, .1, .8]])
        weights = np.array([[.5**1.6, 1., 1.5**.8, 7**.8],
                            [.25**1.6, .75**1.6, 1., 8**.8]])
        c = q4.target(b, 1.6, .8)
        np.testing.assert_allclose(c, weights / weights.sum(axis=1, keepdims=True), rtol=1e-14)
        np.testing.assert_allclose(q4.target(b, 1., 1.), b, rtol=1e-14)
        np.testing.assert_allclose(c.sum(axis=1), 1., atol=1e-15)

    def test_full_grid_including_dead_heat(self):
        expected = tuple((a / 100, b / 100) for a in range(100, 161) for b in range(80, 141))
        self.assertEqual(q4.GRID, expected)
        b = np.array([[.05, .1, .15, .7], [.7, .15, .1, .05]])
        loss = q4.grid_losses(b, [[1, 3, 1, 4], [1, 2, 3, 4]])
        a, d = np.asarray(expected).T
        weights = np.array([.5**a, np.ones_like(a), 1.5**d, 7**d])
        ll = -np.log(weights / weights.sum(axis=0))
        np.testing.assert_allclose(loss, [(ll[0] + ll[2]) / 2, ll[3]], atol=2e-15, rtol=1e-14)

    def test_invalid_scores_targets_and_outcomes(self):
        for x in [np.zeros((4, 2, 3)), np.zeros((5, 0, 3)), np.zeros((5, 3, 1)),
                  np.ones((5, 2)), np.full((5, 2, 3), np.inf), np.full((5, 1, 2), np.nan)]:
            with self.assertRaises(ValueError):
                q4.baseline(x)
        for a, b in [(True, 1.), (1., False), (.99, .9), (1., .79), (1.61, 1.),
                     (1.1, 1.41), (1.135, 1.), (1.2, np.nan)]:
            with self.assertRaises(ValueError):
                q4.target([[.6, .4]], a, b)
        for p in [[0., 1.], [-.1, 1.1], [.2, .9], [np.nan, .9]]:
            with self.assertRaises(ValueError):
                q4.target([p], 1.2, 1.1)
        for fin in [[[2, 2]], [[1, 1.5]], [[1, 3]], [[1, np.nan]], [[1]]]:
            with self.assertRaises(ValueError):
                q4.grid_losses([[.6, .4]], fin)


class Q4Selection(unittest.TestCase):
    def test_equal_race_weights_and_exclusion(self):
        folds = np.array([3, 1, 2, 1, 1, 1])
        losses = np.full((6, len(q4.GRID)), 20.)
        a, b, c = (1.01, .81), (1.22, 1.15), (1.59, 1.39)
        # 全体の損失和は 15, 13.5, 13。各期の平均を等重みにすると a を選んでしまう。
        losses[:, [q4.GRID.index(k) for k in (a, b, c)]] = np.array(
            [[3, 2, 1], [1, 5, 4], [2, .5, 5]])[folds - 1]
        expected = {'1': a, '2': b, '3': c, 'all': c}
        self.assertEqual(q4.select_g(losses, folds), expected)
        for i in (1, 2, 3):
            changed = losses.copy()
            changed[folds == i, q4.GRID.index((1.4, 1.3))] = .001
            self.assertEqual(q4.select_g(changed, folds)[str(i)], expected[str(i)])

    def test_lexicographic_tie_and_near_tie(self):
        losses = np.full((3, len(q4.GRID)), 3.)
        pairs = [(1.15, 1.09), (1.15, 1.13), (1.16, .81)]
        losses[:, [q4.GRID.index(p) for p in pairs]] = 1.
        self.assertEqual(set(q4.select_g(losses, [1, 2, 3]).values()), {pairs[0]})
        losses[:, q4.GRID.index(pairs[-1])] -= 1e-12
        self.assertEqual(set(q4.select_g(losses, [1, 2, 3]).values()), {pairs[-1]})

    def test_stop_at_any_boundary_even_in_one_fold(self):
        for pair in [(1., 1.), (1.6, 1.), (1.2, .8), (1.2, 1.4)]:
            losses = np.full((3, len(q4.GRID)), 9.)
            losses[:, q4.GRID.index((1.3, 1.1))] = 2.
            losses[1:, q4.GRID.index(pair)] = 1.
            with self.assertRaisesRegex(ValueError, '1 で候補の端'):
                q4.select_g(losses, [1, 2, 3])

    def test_reject_missing_fold_grid_or_value(self):
        z = np.ones((3, len(q4.GRID)))
        z[:, q4.GRID.index((1.2, 1.))] = .5
        for data, labels in [(z, [1, 1, 3]), (z[:, :-1], [1, 2, 3]), (z, [1, 2])]:
            with self.assertRaises(ValueError):
                q4.select_g(data, labels)
        for x in [np.nan, -1., np.inf]:
            z[2, 100] = x
            with self.assertRaises(ValueError):
                q4.select_g(z, [1, 2, 3])


class Q4Evaluation(unittest.TestCase):
    def test_five_different_draws_match_one_common_target(self):
        rng = np.random.default_rng(68)
        c = q4.target(q4.baseline(rng.normal(size=(5, 2, 4))), 1.47, .98)
        raw = rng.normal(size=(5, 2, 32, 4))
        for z in raw:
            adjusted, a, steps, error = q4.adjust(z, c)
            np.testing.assert_allclose(adjusted, z + a[:, None, :], rtol=0, atol=0)
            p = np.exp(adjusted)
            p /= p.sum(axis=-1, keepdims=True)
            diff = abs(p.mean(axis=1) - c).max(axis=1)
            np.testing.assert_allclose(error, diff, rtol=0, atol=1e-15)
            self.assertTrue((diff < 1e-10).all() and (steps <= 2000).all())
        with self.assertRaises(ValueError):
            q4.adjust(raw[0, :, :-1], c)
        with self.assertRaises(ValueError):
            q4.adjust(raw[0], c * .99)
        with self.assertRaises(ValueError):
            q4.adjust(np.full_like(raw[0], np.nan), c)

    def test_lower_edges_and_actual_wins(self):
        prob = [.199999, .2, .299999, .3, .4, .5, 1.]
        actual = [1, 1, 2, 1, 2, 2, 1]
        rows = q4.ranges(prob, actual)
        np.testing.assert_allclose(rows, [[2, .2499995, .5], [1, .3, 1.],
                                          [1, .4, 0.], [2, .75, .5]])
        for p in [prob[:5], prob[:-1] + [1.1], prob[:-1] + [np.nan]]:
            with self.assertRaises(ValueError):
                q4.ranges(p, actual[:len(p)])


if __name__ == '__main__':
    unittest.main()
