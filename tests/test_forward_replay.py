"""K6 の予想保存。合成入力と固定版の抽選を使い、DB や保存済みモデルは開かない。"""
from contextlib import redirect_stderr
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import forward_replay as replay  # noqa: E402


class Constant:
    def __init__(self, stage):
        self.stage = stage

    def feature_name(self):
        return replay.q._COLUMNS[self.stage]

    def predict(self, inputs, *, raw_score, num_threads):
        if not raw_score or num_threads != 1 or inputs.shape[1] != len(self.feature_name()):
            raise AssertionError('predict の引数')
        return np.zeros(len(inputs))


def race(number, n, straight):
    x = pd.DataFrame(np.zeros((n, 87)), columns=replay.q.strength.columns('first'))
    x.insert(0, 'RACE_CODE', f'20261206060501{number:02}')
    x.insert(1, 'UMABAN', np.arange(2, n + 2))
    x['field'] = n
    x['past_r4_dev'] = np.nan
    x['straight'] = straight
    return x


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Replay(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='.')))
        self.inputs = self.root / 'inputs'
        self.inputs.mkdir()
        self.dest = self.root / 'output'
        self.fixed = self.root / 'fixed.json'
        self.fixed.write_text('{}', encoding='utf8')
        self.frame = pd.concat([race(3, 5, False), race(1, 5, True), race(2, 3, False)], ignore_index=True)
        self.save_input(self.frame.iloc[::-1])
        models = {k: {s: Constant(k) for s in range(42, 47)} for k in ('first', 'direct', 'c4', 'goal')}
        self.model = SimpleNamespace(models=models, k1=1., k4=.95, g1=1.32, g2=1.08)
        self.enterContext(patch.dict(replay.FIXED, {'Q5e': digest(self.fixed)}))
        self.load = self.enterContext(patch.object(replay.q, 'load_frozen', return_value=self.model))
        self.args = dict(inputs=self.inputs, out=self.dest, name='Q5e', fixed=self.fixed,
                         fixed_sha256=digest(self.fixed), threads=1)

    def save_input(self, frame):
        p = self.inputs / 'features.pkl'
        frame.to_pickle(p)
        self.info = dict(features=digest(p), tables={'v4/runs.pkl': 'a' * 64}, rows=len(frame),
                         races=frame.RACE_CODE.nunique())
        self.write_info()

    def write_info(self):
        (self.inputs / 'inputs.json').write_text(json.dumps(self.info), encoding='utf8')

    def test_absent_options_wrong_name_wrong_code(self):
        argv = ['--inputs', str(self.inputs), '--out', str(self.dest), '--fixed', str(self.fixed),
                '--name', 'Q5e', '--fixed-sha256', digest(self.fixed), '--threads', '1']
        for k in range(0, len(argv), 2):
            with self.subTest(argv[k]), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                replay.main(argv[:k] + argv[k + 2:])
        for wrong in (dict(name='Q5e-27'), dict(fixed_sha256='a' * 64)):
            with self.assertRaises(ValueError):
                replay.replay(**{**self.args, **wrong})
        with patch.object(replay, '_FROZEN_CODE', 'b' * 64), self.assertRaisesRegex(ValueError, 'コード'):
            replay.replay(**self.args)
        self.assertFalse(self.dest.exists())
        self.load.assert_not_called()

    def test_changed_inputs_incomplete_tables_and_postrace_column(self):
        self.info['tables'] = {}
        self.write_info()
        with self.assertRaisesRegex(ValueError, '表'):
            replay.replay(**self.args)
        self.save_input(self.frame)
        (self.inputs / 'features.pkl').write_bytes(b'not a pickle')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            replay.replay(**self.args)
        self.save_input(self.frame.assign(fin=1))
        with self.assertRaisesRegex(ValueError, '87 列'):
            replay.replay(**self.args)
        self.assertFalse(self.dest.exists())

    def test_full_coverage_hashes_slot_order_and_no_overwrite(self):
        manifest = replay.replay(**self.args)
        receipt = self.dest / 'predictions.json'
        self.assertEqual(json.loads(receipt.read_text(encoding='utf8')), manifest)
        self.assertEqual(manifest['races'], ['2026120606050102', '2026120606050103'])
        self.assertEqual(manifest['straight'], ['2026120606050101'])
        self.assertEqual(manifest['inputs'], digest(self.inputs / 'inputs.json'))
        self.assertEqual(manifest['features'], self.info['features'])
        self.assertEqual(manifest['tables'], self.info['tables'])
        self.assertEqual(manifest['fixed'], digest(self.fixed))
        self.assertEqual(manifest['code']['forward_q5e.py'], digest(Path(replay.q.__file__)))
        self.assertLessEqual(datetime.fromisoformat(manifest['started']), datetime.fromisoformat(manifest['finished']))
        self.assertEqual(len(manifest['files']), 22)
        for name, sha in manifest['files'].items():
            self.assertEqual(digest(self.dest / name), sha)
        with np.load(self.dest / 'common/n5.npz', allow_pickle=False) as common:
            self.assertEqual(common['codes'].tolist(), ['2026120606050101', '2026120606050103'])
            self.assertEqual(common['take'].tolist(), [False, True])
            self.assertEqual(common['nums'][1].tolist(), [2, 3, 4, 5, 6])
            self.assertEqual(common['x'].shape, (1, 5, 87))
        for seed in range(42, 47):
            rng = np.random.default_rng(seed)
            for shape in ((1, 512, 3), (2, 512, 5)):
                z = rng.standard_normal(shape)
                rng.standard_normal(shape)
                rng.gumbel(size=shape)
            with np.load(self.dest / f's{seed}/n5.npz', allow_pickle=False) as actual:
                ranks = np.argsort(np.argsort(-z, axis=-1), axis=-1)
                np.testing.assert_array_equal(actual['first'], ranks[1:])
                self.assertEqual(actual['prob'].shape, (1, 512, 5))
                self.assertEqual(actual['goal'].shape, (1, 5, 5, 5))
            rng.standard_normal((1, 512, 3))
            expected = rng.standard_normal((2, 512, 5))[1:]
            np.testing.assert_array_equal(np.load(self.dest / f's{seed}/redraw5.npy'), expected)
        original = digest(receipt)
        with self.assertRaisesRegex(ValueError, '存在'):
            replay.replay(**self.args)
        self.assertEqual(digest(receipt), original)

    def test_write_failure_cannot_publish_receipt(self):
        with patch.object(np, 'save', side_effect=OSError('full')), self.assertRaises(OSError):
            replay.replay(**self.args)
        self.assertTrue((self.dest / 's42/n3.npz').exists())
        self.assertFalse((self.dest / 'predictions.json').exists())

    def test_changed_source_during_prediction(self):
        predict = replay.q.predict

        def modify(*args, **kwargs):
            values = predict(*args, **kwargs)
            self.fixed.write_bytes(b'altered')
            return values

        with patch.object(replay.q, 'predict', side_effect=modify), self.assertRaisesRegex(ValueError, '予想中'):
            replay.replay(**self.args)
        self.assertFalse((self.dest / 'predictions.json').exists())


if __name__ == '__main__':
    unittest.main()
