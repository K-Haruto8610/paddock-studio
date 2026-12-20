"""Source, probability and archive tests. No network, simulator, DB or production output."""
import copy
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, 'scripts/v4')
import tahara_pair as tp

CODE = '2026122009050611'


class TaharaTest(unittest.TestCase):
    def setUp(self):
        self.src = json.loads((ROOT/'data/tahara'/f'{CODE}.json').read_bytes())
        self.before = datetime.fromisoformat(self.src['postTime']) - timedelta(minutes=1)
        self.names = self.src['field'].copy()
        self.p = [[.01, .04, .05], [.17, .23, .20], [.10, .09, .11]]

    def test_conditional(self):
        original = copy.deepcopy(self.p)
        out = tp.condition(self.p, [12, 5, 8], 12)
        self.assertEqual(original, self.p)
        self.assertAlmostEqual(math.fsum(map(sum, out)), 1)
        self.assertAlmostEqual(sum(out[0]), .325)
        self.assertAlmostEqual(out[0][0], .0325)
        self.assertAlmostEqual(out[2][2], .0825)
        for row, adjusted in zip(self.p, out):
            for a, b in zip(row, adjusted):
                self.assertAlmostEqual(a/sum(row), b/sum(adjusted))

    def test_bad_probabilities(self):
        for ids, head in [([5, 6, 8], 7), ([1, 5, 5], 5), ([1, 2], 1), ([1, 2, 3], True)]:
            with self.assertRaises(ValueError):
                tp.condition(self.p, ids, head)
        for x in (0, math.nan, math.inf, -.01, 1.0):
            with self.assertRaises(ValueError):
                tp.condition([[x, .04, .05], *self.p[1:]], [1, 2, 3], 1)

    def test_asahi(self):
        card = json.loads((ROOT/'data/entries'/f'{CODE}.json').read_bytes())
        names = {str(x['number']):x['name'] for x in card['horses'] if x['status']=='entered'}
        self.assertEqual(tp.validate_source(self.src, CODE, names, self.before), 6)
        self.src['corners']['3']['groups'][:2] = [[6, 9]]
        self.assertIsNone(tp.validate_source(self.src, CODE, names, self.before))

    def test_no_late_or_mismatched_boards(self):
        for stamp in (self.before+timedelta(minutes=1), self.before-timedelta(days=4)):
            with self.assertRaises(ValueError):
                tp.validate_source(self.src, CODE, self.names, stamp)
        for key, value in [('race', '2026121309050411'), ('field', {**self.names, '1':'X'}),
                           ('publishedDate','2026-12-20'), ('version',''), ('source', 'bad')]:
            with self.assertRaises(ValueError):
                tp.validate_source({**self.src, key:value}, CODE, self.names, self.before)
        self.src['corners']['4']['groups'][-1][0] = 6
        with self.assertRaises(ValueError):
            tp.validate_source(self.src, CODE, self.names, self.before)

    def test_freeze(self):
        files = {'ai/forecasts.json': b'{}', 'tahara25/forecasts.json': b'{}'}
        pair = {'race':CODE, 'createdAt':self.before.isoformat(), 'weight':tp.WEIGHT}
        with tempfile.TemporaryDirectory() as tmp:
            dest = tp.freeze(Path(tmp), pair.copy(), files)
            saved = json.loads(dest.read_bytes())
            tp.verify_digest(saved)
            for path, body in files.items():
                self.assertEqual((dest.parent/path).read_bytes(),body)
            with self.assertRaises(OSError):
                tp.freeze(Path(tmp), pair.copy(), files)
            with self.assertRaises(ValueError):
                tp.verify_digest({**saved, 'weight':.5})

    def test_rank_distance(self):
        self.assertEqual(tp.divergence([[2],[4,1],[3]],{'1':3,'2':1,'3':4,'4':2}),.25)

    def test_field_numbers(self):
        active = [{'number': 3, 'horseId': 'a', 'jockey': '甲'}, {'number': 5, 'horseId': 'b', 'jockey': '乙'}]
        rows = [SimpleNamespace(UMABAN=5, horse='b', jockey_name='乙'), SimpleNamespace(UMABAN=3, horse='a', jockey_name='甲')]
        tp.check_field(active, rows, active)
        rows[0].horse, rows[1].horse = rows[1].horse, rows[0].horse
        with self.assertRaises(ValueError):
            tp.check_field(active, rows, active)

    def test_changed_jockey(self):
        active = [{'number': 6, 'horseId': 'a', 'jockey': '斎藤新'}]
        rows = [SimpleNamespace(UMABAN=6, horse='a', jockey_name='川田将雅')]
        for value in ('斎藤新', None, ' '):
            active[0]['jockey'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '6番の騎手'):
                tp.check_field(active, rows, active)
        active[0]['jockey'] = '川田　将雅'
        tp.check_field(active, rows, [{'number': 6, 'jockey': '川田将雅'}])
        with self.assertRaisesRegex(ValueError, '6番の騎手'):
            tp.check_field(active, rows, [{'number': 6, 'jockey': '斎藤新'}])


if __name__ == '__main__':
    unittest.main()
