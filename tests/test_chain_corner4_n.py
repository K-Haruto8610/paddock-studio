"""K3 の 2 回目。保存モデルや実競走を使わない倍率選択・抽選・集計の検査。"""
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import chain_corner4_n as q5n  # noqa: E402


class Selection(unittest.TestCase):
    def test_smoothed_position_loss(self):
        counts = np.array([[0, 1, 63], [64, 511, 512]])
        expected = -np.log(np.array([[1, 2, 64], [65, 512, 513]]) / 515)
        np.testing.assert_allclose(q5n.position_loss(counts), expected, rtol=0, atol=1e-15)
        for bad in (-1, .5, 513, np.nan, np.inf):
            with self.subTest(count=bad), self.assertRaises(ValueError):
                q5n.position_loss(np.array([0, bad]))

    def test_equal_horse_weights_and_excluded_period(self):
        self.assertEqual(q5n.GRID, tuple(i / 100 for i in range(80, 131, 5)))
        folds = np.array([3, 1, 2, 1, 1, 1])
        losses = np.full((6, 5, 11), 6.)
        # 1 期だけ 4 頭。全馬での合計は 15, 13.5, 13、各期を等重みにすると順位が逆転する。
        a, b, c = .85, 1.05, 1.25
        candidates = [q5n.GRID.index(k) for k in (a, b, c)]
        by_period = np.array([[3, 2, 1], [1, 5, 4], [2, .5, 5]])
        losses[:, :, candidates] = by_period[folds - 1, None, :]
        for exclude, want in enumerate([c, a, b, c]):
            self.assertEqual(q5n.choose(losses, folds, exclude), want)
            if exclude:
                altered = losses.copy()
                altered[folds == exclude, :, 4] = .01
                self.assertEqual(q5n.choose(altered, folds, exclude), want)

    def test_five_series_mean_and_exact_tie(self):
        losses = np.full((3, 5, 11), 5.)
        losses[:, :, 2] = [1, 1, 1, 1, 6]
        losses[:, :, 6] = 2.
        folds = np.arange(1, 4)
        self.assertEqual(q5n.choose(losses, folds, 0), .9)
        losses[:, :, 6] -= 1e-12
        self.assertEqual(q5n.choose(losses, folds, 0), 1.1)

    def test_stop_at_either_endpoint_and_incomplete_inputs(self):
        losses = np.full((3, 5, 11), 4.)
        losses[:, :, 4] = 2.
        folds = np.arange(1, 4)
        for edge in (0, -1):
            changed = losses.copy()
            changed[1:, :, edge] = 1.9
            self.assertEqual(q5n.choose(changed, folds, 0), 1.)
            with self.assertRaises(ValueError):
                q5n.choose(changed, folds, 1)
        for bad in (losses[:, :-1], losses[:, :, :-1], np.full_like(losses, np.nan)):
            with self.assertRaises(ValueError):
                q5n.choose(bad, folds, 0)


def rank(values):
    """連続乱数を足した試行で、自馬より点数が高い馬を数える。"""
    return (values[..., None, :] > values[..., :, None]).sum(axis=-1)


class Draws(unittest.TestCase):
    def test_stream_and_both_conditional_tables(self):
        rng = np.random.default_rng(44)
        check = np.random.default_rng(44)
        for n in (5, 8):
            shape = (2, 512, n)
            z1, z4, g = q5n.noise(rng, 2, n)
            np.testing.assert_array_equal(z1, check.standard_normal(shape))
            np.testing.assert_array_equal(z4, check.standard_normal(shape))
            np.testing.assert_array_equal(g, check.gumbel(size=shape))
            first_scores = np.linspace(-.8, .9, 2 * n).reshape(2, n)
            expected_first = rank(1.2 * first_scores[:, None, :] + z1)
            first = q5n.draw(first_scores, 1.2, z1)
            np.testing.assert_array_equal(first, expected_first)

            # 表の軸は競走・馬番・最初の角・4 角。順位を入れ替えると別の値になる。
            race, horse, i, j = np.ogrid[:2, :n, :n, :n]
            table4 = (race + horse / 10 - 2 * i / n)[..., 0]
            s4 = q5n.scores_at(table4, first)
            want4 = np.arange(2)[:, None, None] + np.arange(n) / 10 - 2 * expected_first / n
            np.testing.assert_allclose(s4, want4)
            expected_c4 = rank(.95 * want4 + z4)
            c4 = q5n.draw(s4, .95, z4)
            np.testing.assert_array_equal(c4, expected_c4)
            table = race / 5 - horse / 10 - i / (2 * n) - j / n
            raw = q5n.scores_at(table, first, c4)
            want = (np.arange(2)[:, None, None] / 5 - np.arange(n) / 10
                    - expected_first / (2 * n) - expected_c4 / n)
            np.testing.assert_allclose(raw, want)
            given = q5n.scores_at(table, first[:, :1], c4[:, :1])
            np.testing.assert_array_equal(given, raw[:, :1])

            # 既知の共通調整から c を作り、512 本の勝率平均と着順を確認する。
            adjusted = want + np.linspace(.5, -.5, n)
            w = np.exp(adjusted)
            c = (w / w.sum(axis=-1, keepdims=True)).mean(axis=1)
            scores, a, steps, err = q5n.adjust(raw, c)
            np.testing.assert_array_equal(scores, raw + a[:, None, :])
            weight = np.exp(scores)
            p = (weight / weight.sum(axis=-1, keepdims=True)).mean(axis=1)
            residual = abs(p - c).max(axis=1)
            np.testing.assert_allclose(err, residual, rtol=0, atol=1e-15)
            self.assertTrue((residual < 1e-10).all() and ((steps > 0) & (steps <= 2000)).all())
            np.testing.assert_array_equal(q5n.finish(scores, g), rank(adjusted + g))
        self.assertEqual(rng.random(), check.random())

    def test_ties_use_horse_number_for_both_draws(self):
        z = np.zeros((1, 512, 4))
        s = np.array([[1., 1., 2., 1.]])
        expected = np.tile([1, 2, 0, 3], (1, 512, 1))
        np.testing.assert_array_equal(q5n.draw(s, 1., z), expected)
        np.testing.assert_array_equal(q5n.finish(s[:, None, :] + z, z), expected)

    def test_invalid_rank_grid_and_old_draw_count_stop(self):
        x = np.zeros((1, 512, 4))
        first = np.tile(np.arange(4), (1, 512, 1))
        table = np.zeros((1, 4, 4, 4))
        for a, b in [(first * 0, first), (first, first + 1), (first, first[:, :1])]:
            with self.assertRaises(ValueError):
                q5n.scores_at(table, a, b)
        with self.assertRaises(ValueError):
            q5n.draw(x, 1.01, x)
        with self.assertRaises(ValueError):
            q5n.draw(x[:, :32], 1., x[:, :32])
        with self.assertRaises(ValueError):
            q5n.finish(x, x[:, :32])
        with self.assertRaises(ValueError):
            q5n.adjust(x[:, :32], np.full((1, 4), .25))
        with self.assertRaises(ValueError):
            q5n.adjust(x, np.full((1, 4), .2))


class Calibration(unittest.TestCase):
    def test_win_includes_64_but_not_63_and_orders_ties(self):
        rows = []
        for race, winner in enumerate([1, 6, 12]):
            for horse in range(1, 13):
                band = (horse - 1) // 4
                draws = 63 if race == 2 and horse % 4 == 0 else 64
                counts = [224] * 3
                counts[band] = draws
                counts[(band + 1) % 3] += 64 - draws
                rows.append((str(race), horse, band, *counts, draws / 4, 1 if horse == winner else 2))
        d = pd.DataFrame(rows[::-1], columns=['RACE_CODE', 'UMABAN', 'band', 'n0', 'n1', 'n2', 'total', 'fin'])
        result = q5n.deciles(d, 'win')
        self.assertEqual(len(result), 30)
        for band in range(3):
            group = result[result.band == band]
            self.assertEqual(group.n.tolist(), [2] + [1] * 9)
            self.assertTrue(group.forecast.eq(.25).all())
            want = np.zeros(10)
            if band == 0:
                want[0] = .5
            if band == 1:
                want[4] = 1.
            np.testing.assert_array_equal(group.observed, want)

    def test_probability_uses_all_horses_unsmoothed(self):
        # 前が 0 本の馬も集計に含む。中は馬番の降順、後ろは昇順。
        idx = np.arange(12)
        rows = pd.DataFrame(dict(RACE_CODE='R', UMABAN=idx + 1, band=idx // 4,
                                 n0=0, n1=512 - idx * 2, n2=idx * 2, total=0., fin=idx + 1))
        result = q5n.deciles(rows.iloc[::-1], 'prob')
        self.assertEqual(len(result), 30)
        for band in range(3):
            ordered = rows.iloc[::-1] if band == 1 else rows
            group = result[result.band == band]
            self.assertEqual(group.bin.tolist(), list(range(1, 11)))
            self.assertEqual(group.n.tolist(), [2, 2] + [1] * 8)
            for row, start in zip(group.itertuples(), [0, 2, *range(4, 12)], strict=True):
                part = ordered.iloc[start:start + row.n]
                self.assertEqual(row.forecast, part[f'n{band}'].mean() / 512)
                self.assertEqual(row.observed, part.band.eq(band).mean())
        for bad in (rows.assign(n0=1), pd.concat([rows, rows]), rows.assign(band=3)):
            with self.assertRaises(ValueError):
                q5n.deciles(bad, 'prob')


if __name__ == '__main__':
    unittest.main()
