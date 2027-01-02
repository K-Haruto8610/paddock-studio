"""K6 固定版の合成試験。LightGBM、実データ、学習済みファイルは使わない。"""
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import chain_strength as strength  # noqa: E402
import forward_q5e as q  # noqa: E402


SEEDS = range(42, 47)
X = strength.columns('first')
COLS = dict(first=X, direct=X, c4=X + ['first_in'], goal=X + ['first_in', 'c4_in'])


class Booster:
    def __init__(self, *, model_str):
        self.stage, seed = model_str.splitlines()
        self.series = int(seed[7:-1]) - 41

    def feature_name(self):
        return COLS[self.stage]

    def num_trees(self):
        return 200

    def predict(self, x, *, raw_score, num_threads):
        if not raw_score or num_threads != 1 or x.shape[1] != len(self.feature_name()):
            raise AssertionError('生点数、指定した並列数、正しい列数が必要')
        z = x[:, 0]
        if self.stage == 'direct':
            return self.series * z
        if self.stage == 'first':
            return self.series ** 2 * z / 10
        if self.stage == 'c4':
            return z - self.series * x[:, -1]
        return z + self.series * (x[:, -2] - 2 * x[:, -1]) / 5


class Frozen(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(sys.modules, lightgbm=SimpleNamespace(Booster=Booster, __version__='4.6.0')))
        self.files = {}
        self.enterContext(patch.object(Path, 'read_bytes', autospec=True, side_effect=self.files.__getitem__))
        self.path = Path('corner4/q5e/fixed.json')
        self.record = dict(selected='Q5e', seeds=list(SEEDS), k1=1., k4=.95, g1=1.32, g2=1.08,
                           pivot=.1, draws=[512, 1], min_draws=64, max_iter=2000, tolerance=1e-10,
                           order=['normal_first', 'normal_c4', 'gumbel_goal'],
                           rng='default_rng(seed) per period', grouping='field asc, RACE_CODE asc, UMABAN asc',
                           columns=COLS, training_start='20210701', training_end='20241231',
                           training_races=9887, training_rows=137664, q4_root='../ability',
                           q5_root='q5cv/models', q4_models={}, q5_models={})
        models = {}
        for stage in COLS:
            for s in SEEDS:
                data = f'{stage}\n[seed: {s}]\n'.encode()
                h = sha256(data).hexdigest()
                key = f'{stage}_s{s}.txt'
                models[key] = h
                self.files[Path('q5e27/models') / key] = data
                prior = stage in ('first', 'direct')
                prefix = 'q4' if prior else 'q5'
                old = ('cv/models/' if prior else '') + f'{stage}_f3_s{s}.txt'
                self.record[prefix + '_models'][old] = h
                self.files[Path('corner4') / self.record[prefix + '_root'] / old] = data
        self.new = {k: v for k, v in self.record.items() if not k.startswith(('q4_', 'q5_'))}
        self.new.update(selected='Q5e-27', training_end='20261227', training_races=15000,
                        training_rows=210000, models=models, trees=dict.fromkeys(models, 200))
        self.new_path = Path('q5e27/fixed.json')

    def fixed(self, path, record):
        data = json.dumps(record).encode()
        self.files[path] = data
        return sha256(data).hexdigest()

    def load(self):
        return q.load_frozen('Q5e-27', self.new_path, self.fixed(self.new_path, self.new))

    def test_versions_are_explicit_and_checked(self):
        h = self.fixed(self.path, self.record)
        with self.assertRaises(TypeError):
            q.load_frozen(fixed_path=self.path, fixed_sha256=h)
        for name in ('Q5e-27', 'Q5', None):
            with self.assertRaises(ValueError):
                q.load_frozen(name, self.path, h)
        with self.assertRaises(ValueError):
            q.load_frozen('Q5e', self.path, '0' * 64)
        old = q.load_frozen('Q5e', self.path, h)
        new = self.load()
        for model in (old, new):
            self.assertEqual(set(model.models), set(COLS))
            for k in COLS:
                self.assertEqual(set(model.models[k]), set(SEEDS))
                for s in SEEDS:
                    self.assertEqual((model.models[k][s].stage, model.models[k][s].series), (k, s - 41))

    def test_tampering_missing_models_wrong_settings(self):
        key = 'c4_s46.txt'
        for update in (dict(k4=.90), dict(g2=1.), dict(seeds=list(SEEDS)[:-1]),
                       dict(columns={**COLS, 'first': X[::-1]}), dict(training_end='20270104'),
                       dict(trees={**self.new['trees'], key: 199}), dict(models={}, trees={})):
            with self.subTest(fields=tuple(update)), self.assertRaises(ValueError):
                h = self.fixed(self.new_path, {**self.new, **update})
                q.load_frozen('Q5e-27', self.new_path, h)
        self.files[Path('q5e27/models') / key] += b'!'
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.load()

    def test_wrong_seed_column_or_tree_count_even_when_hash_matches(self):
        for stage, seed in [('goal', 42), ('c4', 45)]:
            data = f'{stage}\n[seed: {seed}]\n'.encode()
            self.files[Path('q5e27/models/c4_s42.txt')] = data
            self.new['models']['c4_s42.txt'] = sha256(data).hexdigest()
            with self.assertRaisesRegex(ValueError, '木・列順・系列'):
                self.load()
        with patch.object(Booster, 'num_trees', return_value=199), self.assertRaises(ValueError):
            self.load()

    def test_invalid_or_postrace_inputs(self):
        model = self.load()
        f = race(1, 5)
        for x in (f.iloc[:0], f.iloc[:-1], f.assign(fin=1), f.assign(first=0), f.assign(c4_order=3),
                  f.assign(odds=2), f.drop(columns=X[-1]), f.iloc[:, ::-1], f.assign(UMABAN=2),
                  f.assign(RACE_CODE=''), f.assign(age=np.nan), f.assign(past_first_rank=np.inf),
                  f.assign(straight=True), f.assign(straight=[True, False, False, False, False])):
            with self.assertRaises(ValueError):
                q.predict(model, x, threads=1)
        for t in (0, 21, True, 1.5):
            with self.assertRaises(ValueError):
                q.predict(model, f, threads=t)

    def test_period_order_draws_and_target(self):
        # 4 頭の直線だけの群と 5 頭の群内の直線も、乱数は消費する。馬番は飛び番。
        frame = pd.concat([race(3, 5), race(2, 4), race(1, 5), race(4, 5), race(5, 2)])
        frame['straight'] = frame.RACE_CODE.str[-2:].isin(['02', '03'])
        result = q.predict(self.load(), frame.iloc[::-1], threads=1)
        self.assertEqual(set(result), set(SEEDS))
        for s, groups in result.items():
            self.assertEqual(list(groups), [2, 5])
            rng = np.random.default_rng(s)
            masks = {2: [True], 4: [False], 5: [True, False, True]}
            for n, mask in masks.items():
                shape = (len(mask), 512, n)
                z1, z4, g = rng.standard_normal(shape)[mask], rng.standard_normal(shape)[mask], rng.gumbel(size=shape)[mask]
                if not any(mask):
                    continue
                row = groups[n]
                self.assertEqual(row['codes'].tolist(), [code(5)] if n == 2 else [code(1), code(4)])
                np.testing.assert_array_equal(row['nums'], np.tile(np.arange(2, n + 2), (sum(mask), 1)))
                x = np.arange(n) / 4
                a = ranks(11 * x / 10 + z1)
                b = ranks(.95 * (x - 3 * a / n) + z4)
                np.testing.assert_array_equal(row['first'], a)
                np.testing.assert_array_equal(row['c4'], b)
                raw = x + (s - 41) * (a - 2 * b) / n / 5
                adjusted = raw + row['adjustment'][:, None, :]
                np.testing.assert_array_equal(row['finish'], ranks(adjusted + g))
                np.testing.assert_allclose(row['prob'], softmax(adjusted), rtol=0, atol=1e-15)
                offset = np.log(softmax(3 * x) / .1)
                c = softmax(np.where(offset < 0, 1.32, 1.08) * offset)
                np.testing.assert_allclose(row['c'], np.tile(c, (sum(mask), 1)), rtol=0, atol=1e-15)
                np.testing.assert_allclose(row['p'], row['c'], rtol=0, atol=1e-10)
                np.testing.assert_array_equal(row['top3'].sum(axis=1), np.full(sum(mask), min(3, n)))
                self.assertTrue((row['steps'] <= 2000).all() and (row['err'] < 1e-10).all())
            for n, mask in masks.items():
                redraw = rng.standard_normal((len(mask), 512, n))[mask]
                if any(mask):
                    np.testing.assert_array_equal(groups[n]['redraw'], redraw)

    def test_chunking_does_not_reset_rng(self):
        x = pd.concat([race(i, 3) for i in range(1, 42)])
        groups = q.predict(self.load(), x, threads=1)
        z = np.random.default_rng(42).standard_normal((41, 512, 3))
        np.testing.assert_array_equal(groups[42][3]['first'], ranks(z + 11 * np.arange(3) / 40))


def code(i):
    return f'20261206060501{i:02d}'


def race(i, n):
    x = pd.DataFrame(np.zeros((n, len(X))), columns=X)
    x.insert(0, 'UMABAN', np.arange(2, n + 2))
    x.insert(0, 'RACE_CODE', code(i))
    x['field'] = n
    x[X[0]] = np.arange(n) / 4
    x['past_first_rank'] = np.nan
    return x


def ranks(x):
    return (x[..., None, :] > x[..., :, None]).sum(axis=-1)


def softmax(x):
    e = np.exp(x)
    return e / e.sum(axis=-1, keepdims=True)


if __name__ == '__main__':
    unittest.main()
