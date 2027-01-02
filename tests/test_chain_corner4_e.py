"""K3 の最後の 1 回。合成した点数・代用モデルだけで 5 系列の平均と抽選を検査する。"""
import sys
import unittest

import numpy as np

sys.path.insert(0, 'scripts/v4')
import chain_corner4_e as q5e  # noqa: E402
import chain_corner4_n as q5n  # noqa: E402
import chain_strength as strength  # noqa: E402


SEEDS = range(42, 47)


class MeanScores(unittest.TestCase):
    def test_raw_scores_by_race_horse_and_first_rank(self):
        # 1²〜5² の平均は 11。系列の順を逆にしても、競走・馬番・順位をまたいで混ぜない。
        race, horse, pos = np.ogrid[:2, :5, :5]
        first = {s: (race * 10 - horse * (s - 41)**2)[..., 0] for s in SEEDS}
        c4 = {s: race * 20 + horse * 2 - (s - 41)**2 * pos for s in reversed(SEEDS)}
        a, b = q5e.mean_scores(first, c4)
        np.testing.assert_array_equal(a, (race * 10 - 11 * horse)[..., 0])
        np.testing.assert_array_equal(b, race * 20 + horse * 2 - 11 * pos)

    def test_average_before_drawing_each_corner(self):
        # 4 系列で 1 番が先頭でも、残り 1 系列の大きな点差で 4 番が先頭になる。
        # 4 角でも、平均点で選ぶと最初の角の逆順になる。同値は馬番順。
        first = {s: np.array([[2., 1., 0., -1.]]) for s in SEEDS}
        first[46] = np.array([[-13., -9., 5., 19.]])
        pos = np.tile(np.arange(4), (1, 4, 1))
        c4 = {s: -pos for s in SEEDS}
        c4[42] = 9 * pos
        a, b = q5e.mean_scores(first, c4)
        draws = (np.zeros((1, 512, 4)),) * 3
        out = q5e.simulate(a, b, np.zeros((1, 4, 4, 4)), np.full((1, 4), .25), 1., 1., draws)
        np.testing.assert_array_equal(out['first'], np.tile([2, 3, 1, 0], (1, 512, 1)))
        np.testing.assert_array_equal(out['c4'], np.tile([1, 0, 2, 3], (1, 512, 1)))
        np.testing.assert_array_equal(out['steps'], [0])

    def test_missing_or_replaced_series(self):
        first = {s: np.zeros((2, 5)) for s in SEEDS}
        c4 = {s: np.zeros((2, 5, 5)) for s in SEEDS}
        for keys in (range(42, 46), range(43, 48), range(42, 48), [str(s) for s in SEEDS]):
            with self.assertRaises(ValueError):
                q5e.mean_scores(dict.fromkeys(keys, first[42]), c4)
            with self.assertRaises(ValueError):
                q5e.mean_scores(first, dict.fromkeys(keys, c4[42]))

    def test_shape_and_finite_values_for_every_series(self):
        first = {s: np.zeros((2, 5)) for s in SEEDS}
        c4 = {s: np.zeros((2, 5, 5)) for s in SEEDS}
        for bad in (np.zeros((1, 5)), np.zeros((2, 5, 1)), np.full((2, 5), np.nan)):
            with self.assertRaises(ValueError):
                q5e.mean_scores({**first, 45: bad}, c4)
        for bad in (np.zeros((2, 5, 4)), np.zeros((2, 4, 4)), np.full((2, 5, 5), np.inf)):
            with self.assertRaises(ValueError):
                q5e.mean_scores(first, {**c4, 43: bad})
        with self.assertRaises(ValueError):
            q5e.mean_scores(first, dict.fromkeys(SEEDS, np.zeros((2, 4, 4))))


class Model:
    """馬の特徴と順位の積を含む代用モデル。実際のモデルも学習も不要。"""
    def __init__(self, seed, corner):
        self.weight = (seed - 41)**2
        self.corner = corner
        self.names = strength.columns('first') + (['first_in'] if corner else [])

    def feature_name(self):
        return self.names

    def predict(self, x, *, raw_score, num_threads):
        if not raw_score or num_threads != 3:
            raise AssertionError('生の点数と指定したスレッド数を使う')
        x = np.asarray(x)
        if not self.corner:
            return x[:, 0] + self.weight * x[:, 86]
        rank = x[:, 87]
        return x[:, 1] + x[:, 0] * rank - self.weight * rank**2


class Prediction(unittest.TestCase):
    def setUp(self):
        self.first = {s: Model(s, False) for s in SEEDS}
        self.c4 = {s: Model(s, True) for s in SEEDS}
        self.x = np.arange(2 * 5 * 87, dtype=float).reshape(2, 5, 87) / 100
        self.x[0, 1, strength.columns('first').index('past_first_rank')] = np.nan

    def test_each_possible_first_rank_divided_by_field(self):
        a, b = q5e.predict_corners(self.first, self.c4, self.x, threads=3)
        np.testing.assert_allclose(a, self.x[:, :, 0] + 11 * self.x[:, :, 86])
        rank = np.arange(5) / 5
        expected = self.x[:, :, 1, None] + self.x[:, :, 0, None] * rank - 11 * rank**2
        np.testing.assert_allclose(b, expected, atol=1e-14, rtol=0)

    def test_model_keys_columns_features_and_threads(self):
        for threads in (0, 21, 2.5, True):
            with self.assertRaises(ValueError):
                q5e.predict_corners(self.first, self.c4, self.x, threads=threads)
        for x in (self.x[:, :, :-1], self.x[:0], np.full_like(self.x, np.inf)):
            with self.assertRaises(ValueError):
                q5e.predict_corners(self.first, self.c4, x, threads=3)
        with self.assertRaises(ValueError):
            q5e.predict_corners(self.first, {s: self.c4[s] for s in range(42, 46)}, self.x, threads=3)
        self.c4[43].names[:2] = self.c4[43].names[1::-1]
        with self.assertRaises(ValueError):
            q5e.predict_corners(self.first, self.c4, self.x, threads=3)


def rank(z):
    """連続乱数を使った試行で、自馬より点数の高い馬を直接数える。"""
    return (z[..., None, :] > z[..., :, None]).sum(axis=-1)


class Simulation(unittest.TestCase):
    def test_shared_corners_with_separate_noise_and_goal_scores(self):
        n = 5
        race, horse, i, j = np.ogrid[:2, :n, :n, :n]
        first = (race - horse / n)[..., 0, 0]
        table4 = (race + horse / n - 2 * i / n)[..., 0]
        target = np.array([[.35, .25, .2, .1, .1], [.15, .3, .2, .15, .2]])
        for seed in SEEDS:
            noise = q5n.noise(np.random.default_rng(seed), 2, n)
            z1, z4, g = noise
            a = rank(1.15 * first[:, None, :] + z1)
            b = rank(.9 * (np.arange(2)[:, None, None] + np.arange(n) / n - 2 * a / n) + z4)
            # ゴールだけは系列の 1 本。両角が同じでも係数を反転すれば条件付き勝率が変わる。
            for scale in ((seed - 41) / 5, -(seed - 41) / 5):
                goal = race - horse / n + scale * (i - 2 * j) / n
                out = q5e.simulate(first, table4, goal, target, 1.15, .9, noise)
                np.testing.assert_array_equal(out['first'], a)
                np.testing.assert_array_equal(out['c4'], b)
                raw = np.arange(2)[:, None, None] - np.arange(n) / n + scale * (a - 2 * b) / n
                z = raw + out['adjustment'][:, None, :]
                p = np.exp(z)
                p /= p.sum(axis=2, keepdims=True)
                np.testing.assert_allclose(out['prob'], p, atol=1e-15, rtol=0)
                np.testing.assert_array_equal(out['finish'], rank(z + g))
                diff = abs(p.mean(axis=1) - target).max(axis=1)
                np.testing.assert_allclose(out['err'], diff, atol=1e-15, rtol=0)
                self.assertTrue((diff < 1e-10).all() and (out['steps'] <= 2000).all())

    def test_reject_stacked_goal_or_wrong_noise(self):
        first = np.zeros((1, 4))
        c4 = np.zeros((1, 4, 4))
        goal = np.zeros((1, 4, 4, 4))
        c = np.full((1, 4), .25)
        noise = q5n.noise(np.random.default_rng(42), 1, 4)
        with self.assertRaises(ValueError):
            q5e.simulate(first, c4, np.stack([goal] * 5), c, 1., 1., noise)
        for i in range(3):
            bad = list(noise)
            bad[i] = bad[i][:, :32]
            with self.assertRaises(ValueError):
                q5e.simulate(first, c4, goal, c, 1., 1., tuple(bad))


if __name__ == '__main__':
    unittest.main()
