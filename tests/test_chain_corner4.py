"""K3 の合成試験。実競走・保存モデルを読まずに 4 角からゴールまでを検査する。"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import chain_corner4 as q5  # noqa: E402
import chain_strength as strength  # noqa: E402


X = strength.columns('first')


def training_rows():
    # 頭数・クラスの異なる 2 戦。角の入力済みの列は使わず実測から計算する。
    return pd.DataFrame(0., index=range(11), columns=X).assign(
        RACE_CODE=['A'] * 5 + ['B'] * 6, UMABAN=[1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 6],
        field=[5] * 5 + [6] * 6, cls=[2] * 5 + [5] * 6, first_in=-1., c4_in=-1.,
        first=[1, 2, 3, 0, 4, 3, 1, 0, 2, 5, 4], c4_order=[4, 1, 3, 0, 2, 5, 1, 3, 2, 0, 4],
        fin=[3, 1, 1, 4, 5, 6, 5, 1, 3, 3, 2])


class Training(unittest.TestCase):
    def test_columns_and_actual_ranks(self):
        self.assertEqual(len(X), 87)
        data = training_rows()
        for stage, label, extra in [('c4', 'c4_order', ['first_in']),
                                    ('goal', 'fin', ['first_in', 'c4_in'])]:
            self.assertEqual(q5.columns(stage), X + extra)
            x, y, _ = q5.training_data(data, stage)
            self.assertEqual(list(x), X + extra)
            pd.testing.assert_frame_equal(x[X], data[X])
            np.testing.assert_array_equal(x.first_in, data['first'] / data.field)
            if stage == 'goal':
                np.testing.assert_array_equal(x.c4_in, data.c4_order / data.field)
            np.testing.assert_array_equal(y, data[label])
        with self.assertRaises(ValueError):
            q5.columns('first')

    def test_full_and_top_three_likelihoods(self):
        # 残った各馬の選択確率から 1 頭ずつ勾配と対角ヘシアンを積み上げる。
        # 同着は馬番順。OP 以上の B 戦も等重み。
        scores = np.linspace(-.7, 1.4, 11)
        for stage, orders in [('c4', [[3, 1, 4, 2, 0], [9, 6, 8, 7, 10, 5]]),
                              ('goal', [[1, 2, 0, 3, 4], [7, 10, 8, 9, 6, 5]])]:
            _, _, objective = q5.training_data(training_rows(), stage)
            grad, hess = np.zeros((2, len(scores)))
            for order in orders:
                for k in range(len(order) if stage == 'c4' else 3):
                    left = order[k:]
                    weight = np.exp(scores[left])
                    p = weight / weight.sum()
                    grad[left] += p
                    grad[left[0]] -= 1
                    hess[left] += p * (1 - p)
            np.testing.assert_allclose(objective(scores, None), (grad, hess), atol=1e-14, rtol=0)

    def test_stop_before_training_on_invalid_corners(self):
        for stage in ('c4', 'goal'):
            for col in ('first', 'c4_order'):
                for bad in (np.nan, -1, 5, .5, 0):
                    rows = training_rows().astype({col: float})
                    rows.loc[0, col] = bad  # 0 は別の馬と重複
                    with self.subTest(stage=stage, col=col, bad=bad), self.assertRaises(ValueError):
                        q5.training_data(rows, stage)
            with self.assertRaises(ValueError):
                q5.training_data(training_rows().iloc[::-1], stage)
        with self.assertRaises(ValueError):
            q5.training_data(training_rows().assign(fin=2), 'goal')

    def test_t0_and_labels_without_fitting_trees(self):
        data = training_rows()
        for stage, label in [('c4', 'c4_order'), ('goal', 'fin')]:
            def train(params, train_set, num_boost_round):
                x, y = train_set
                self.assertEqual(list(x), q5.columns(stage))
                np.testing.assert_array_equal(y, data[label])
                self.assertEqual(num_boost_round, 200)
                self.assertTrue(callable(params['objective']))
                expected = dict(seed=46, learning_rate=.05, num_leaves=31, min_data_in_leaf=200,
                                feature_fraction=.8, bagging_fraction=.8, bagging_freq=1,
                                num_threads=10, deterministic=True, force_col_wise=True)
                self.assertEqual({k: params[k] for k in expected}, expected)
                return SimpleNamespace(feature_name=lambda: list(x), num_trees=lambda: num_boost_round,
                                       num_feature=lambda: len(x.columns))

            fake = SimpleNamespace(__version__='4.6.0', Dataset=lambda data, label: (data, label), train=train)
            with patch.dict(sys.modules, lightgbm=fake):
                q5.fit(data, stage, 46)
                with self.assertRaises(ValueError):
                    q5.fit(data, stage, 47)


class Model:
    """4 角とゴールで順位列の係数を変え、入れ替えや試行のずれを検出する。"""
    def __init__(self, stage):
        self.names = q5.columns(stage)

    def num_feature(self):
        return len(self.names)

    def feature_name(self):
        return self.names

    def predict(self, x, *, raw_score, num_threads):
        if not raw_score or num_threads != 10:
            raise AssertionError('予測設定')
        if len(self.names) == 88:
            return x[:, 0] - 2 * x[:, 87]
        return x[:, 1] - .5 * x[:, 87] + 1.5 * x[:, 88]


def rank(z):
    # 同点のない試行で自馬より点数が高い馬の数を直接数える。
    return (z[..., None, :] > z[..., :, None]).sum(axis=-1)


class Draws(unittest.TestCase):
    def test_whole_chain_and_random_stream(self):
        rng = np.random.default_rng(43)
        check = np.random.default_rng(43)
        for n in (5, 8):
            x = np.zeros((2, n, 87))
            x[:, :, 0] = np.arange(n) / 5
            x[:, :, 1] = np.arange(2 * n).reshape(2, n) / 8
            first_scores = np.linspace(-1, 1, 2 * n).reshape(2, n)
            first = rank(first_scores[:, None, :] + check.gumbel(size=(2, 32, n)))
            c4 = rank(x[:, None, :, 0] - 2 * first / n + check.gumbel(size=(2, 32, n)))
            raw = x[:, None, :, 1] - .5 * first / n + 1.5 * c4 / n
            # 既知の馬別調整で c を作る。スコア差と抽選結果は調整の加法定数によらない。
            adjusted = raw + np.linspace(.6, -.6, n)
            weight = np.exp(adjusted)
            prob = weight / weight.sum(axis=-1, keepdims=True)
            finish = rank(adjusted[:, :, None, :] + check.gumbel(size=(2, 32, 8, n)))
            c = prob.mean(axis=1)
            out = q5.simulate(Model('c4'), Model('goal'), x, first_scores, c, rng)
            for key, want in [('first', first), ('c4', c4), ('finish', finish)]:
                np.testing.assert_array_equal(out[key], want)
            np.testing.assert_allclose(out['prob'], prob, atol=1e-9, rtol=0)
            residual = abs(out['prob'].mean(axis=1) - c).max(axis=1)
            np.testing.assert_allclose(out['err'], residual, atol=1e-15, rtol=0)
            self.assertTrue((residual < 1e-10).all())
            self.assertTrue(((out['steps'] > 0) & (out['steps'] <= 2000)).all())
            recovered = raw + out['adjustment'][:, None, :] - adjusted
            np.testing.assert_allclose(np.ptp(recovered, axis=-1), 0, atol=1e-8)
        self.assertEqual(rng.random(), check.random())

    def test_one_observed_pair_and_bad_rank_or_model(self):
        x = np.zeros((1, 5, 87))
        first = np.array([[[4, 0, 1, 3, 2]]])
        c4 = np.array([[[1, 3, 4, 0, 2]]])
        z = q5.predict_scores(Model('goal'), x, first, c4)
        np.testing.assert_allclose(z, -.5 * first / 5 + 1.5 * c4 / 5, atol=1e-15)
        altered = Model('goal')
        altered.names[-2:] = ['c4_in', 'first_in']
        for model, f, c in [(altered, first, c4), (Model('goal'), first + 1, c4),
                            (Model('goal'), first, c4 * 0), (Model('c4'), first, c4),
                            (Model('goal'), first, None), (Model('goal'), first, np.tile(c4, (1, 32, 1)))]:
            with self.assertRaises(ValueError):
                q5.predict_scores(model, x, f, c)

    def test_c4_ties_and_invalid_scores(self):
        noise = SimpleNamespace(gumbel=lambda size: np.zeros(size))
        scores = np.zeros((2, 32, 5))
        scores[:, :, 3] = 1.
        np.testing.assert_array_equal(q5.draw_c4(scores, noise), np.tile([1, 2, 3, 0, 4], (2, 32, 1)))
        for bad in (scores[:, :31], scores[:, 0], np.full_like(scores, np.nan)):
            with self.assertRaises(ValueError):
                q5.draw_c4(bad, noise)


class Calibration(unittest.TestCase):
    def test_probability_deciles_keep_zero_draws_and_ties(self):
        # 2 戦の馬番順で前は全頭同値、中は降順、後ろは昇順。0〜3 本も対象。
        rows = pd.DataFrame(dict(RACE_CODE=['A'] * 6 + ['B'] * 6, UMABAN=list(range(1, 7)) * 2,
                                 band=[0, 1, 2, 0, 1, 2, 1, 2, 0, 2, 0, 1],
                                 n0=2, n1=30 - 2 * np.arange(12), n2=2 * np.arange(12)))
        table = q5.probability_deciles(rows.iloc[::-1])
        self.assertEqual(len(table), 30)
        for band in range(3):
            ordered = rows.iloc[::-1] if band == 1 else rows
            part = table[table.band == band]
            self.assertEqual(part.bin.tolist(), list(range(1, 11)))
            self.assertEqual(part.n.tolist(), [2, 2] + [1] * 8)
            for row, start in zip(part.itertuples(), [0, 2, *range(4, 12)], strict=True):
                chunk = ordered.iloc[start:start + row.n]
                self.assertEqual(row.forecast, chunk[f'n{band}'].mean() / 32)
                self.assertEqual(row.observed, chunk.band.eq(band).mean())
        for bad in (rows.assign(n0=1), rows.assign(band=3), pd.concat([rows, rows]),
                    rows.assign(n0=1.5, n1=rows.n1 + .5)):
            with self.assertRaises(ValueError):
                q5.probability_deciles(bad)

    def test_maximum_after_averaging_the_five_series(self):
        # 各系列の最大は 3 ポイントだが、段ごとに平均すると 0.6 ポイント。
        obs = np.full((5, 10), .5)
        pred = obs.copy()
        pred[:, 0] += [.03, .03, .03, -.03, -.03]
        pred[:, 1] -= [.03, .03, .03, -.03, -.03]
        self.assertAlmostEqual(q5.peak_gap(pred, obs), .6)
        pred[:, 9] -= .026
        self.assertAlmostEqual(q5.peak_gap(pred, obs), 2.6)
        for bad in (pred[:4], pred[:, :-1], np.full_like(pred, np.nan), pred + 1):
            with self.assertRaises(ValueError):
                q5.peak_gap(bad, obs)


if __name__ == '__main__':
    unittest.main()
