"""DB なしの発走後採点試験。全予想・実測は架空の3頭立て。"""
import copy
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest


sys.path.insert(0, 'scripts/v4')
import pair_metrics as scoring
from tahara_pair import freeze


def version(order):
    cells = [{'horse': n, 'pace': b, 'probability': p, 'samples': round(1000 * p)}
             for n, fast in zip(order, (.32, .20, .12), strict=True)
             for b, p in [('fast', fast), ('medium', .08), ('slow', .04)]]
    cells.sort(key=lambda row: (-row['probability'], row['horse']))
    rank = {c: {str(n): i for i, n in enumerate(order, 1)} for c in ('3', '4')}
    top = []
    for cell in cells[:3]:
        seq = [cell['horse']] + [n for n in order if n != cell['horse']]
        shown = {str(n): {'positions': [{'corner': c, 'rank': i} for c in (3, 4)]} for i, n in enumerate(seq, 1)}
        top.append({**cell, 'race': {'corners': [3, 4], 'horses': shown}})
    return {'cells': cells, 'rank': rank, 'top': top}


class ScorePair(unittest.TestCase):
    def setUp(self):
        field = {'1': 'イ', '2': 'ロ', '4': 'ハ'}
        code = '2026010105010101'
        self.pair = {
            'schema': 'paddock.tahara-pair/v1', 'sha256': 'a' * 64, 'race': code,
            'createdAt': '2026-01-01T10:20:00+09:00', 'postTime': '2026-01-01T15:40:00+09:00',
            'inputs': {'going': '未発表', 'weather': '未発表', 'samples': 1000, 'seed': 42, 'resultsThrough': '20251231'},
            'field': field, 'firstCorner': 3, 'cuts': [35.2, 35.9],
            'versions': {'ai': version([1, 2, 4]), 'tahara25': version([2, 1, 4])},
        }
        self.race = {
            'RACE_CODE': code, 'DATA_KUBUN': '7', 'HASSO_JIKOKU': '1540', 'KYORI': '1600', 'SHUSSO_TOSU': '03',
            'CORNER1': '3', 'CORNER2': '4', 'CORNER3': '0', 'CORNER4': '0',
            'LAP_TIME1': '124', 'LAP_TIME2': '109', 'LAP_TIME3': '118', 'ZENHAN_3F': '351',
        }
        self.rows = [
            {'RACE_CODE': code, 'DATA_KUBUN': '7', 'UMABAN': n.zfill(2), 'BAMEI': name, 'IJO_KUBUN_CODE': '0',
             'CORNER3_JUNI': c, 'CORNER4_JUNI': d}
            for (n, name), c, d in zip(field.items(), ('02', '01', '02'), ('03', '01', '02'), strict=True)
        ]

    def score(self):
        return scoring.score(self.pair, self.race, self.rows)

    def test_blank_unused_corner_slots(self):
        expected = self.score()
        self.race.update(CORNER3=' ', CORNER4='')
        self.assertEqual(self.score(), expected)
        for key in ('CORNER1', 'CORNER2'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                scoring.observations(self.pair, {**self.race, key: ' '}, self.rows)

    def test_paired_score(self):
        self.rows[2]['IJO_KUBUN_CODE'] = '4'  # 両角の記録があれば競走中止でも含める
        self.rows.reverse()
        report = self.score()
        self.assertEqual(report['maeWinner'], 'tahara25')
        self.assertEqual(report['pairSha256'], self.pair['sha256'])
        self.assertEqual(report['inputs'], self.pair['inputs'])
        a, t = (report['versions'][k] for k in ('ai', 'tahara25'))
        self.assertEqual(a['mae'], 7 / 6)
        self.assertEqual(t['mae'], 3 / 6)
        self.assertEqual(a['corners']['3']['rankError'], {'1': -1, '2': 1, '4': 1})
        self.assertTrue(t['corners']['4']['leaderHit'])
        self.assertFalse(a['topHit'])
        self.assertTrue(t['topHit'])
        self.assertAlmostEqual(a['logLoss'], -math.log(.20))
        self.assertAlmostEqual(t['logLoss'], -math.log(.32))
        self.assertAlmostEqual(t['brier'], .68**2 + .20**2 + .12**2 + 3 * (.08**2 + .04**2))
        self.pair['versions']['tahara25'] = copy.deepcopy(self.pair['versions']['ai'])
        self.assertEqual(self.score()['maeWinner'], 'tie')
        self.pair['versions']['ai'] = version([2, 1, 4])
        self.assertEqual(self.score()['maeWinner'], 'ai')

    def test_joint_label_and_pace_boundaries(self):
        self.rows[0]['CORNER3_JUNI'] = '01'
        result = self.score()['versions']['ai']
        self.assertAlmostEqual(result['logLoss'], -(math.log(.32) + math.log(.20)) / 2)
        self.assertAlmostEqual(result['brier'], .18**2 + .30**2 + .12**2 + 3 * (.08**2 + .04**2))
        self.race['KYORI'] = '1700'
        for tenth, pace in [(352, 'medium'), (359, 'medium'), (360, 'slow')]:
            self.race.update(LAP_TIME3=str(tenth - 233), ZENHAN_3F=str(tenth))
            actual = self.score()['actual']
            self.assertEqual(actual['pace'], pace)
            self.assertEqual(actual['earlyMeters'], 500)

    def test_first_corner_and_3c_may_differ(self):
        self.race.update(CORNER1='2', CORNER2='3', CORNER3='4')
        self.pair['firstCorner'] = 2
        for i, r in enumerate(self.rows, 1):
            r['CORNER2_JUNI'] = str(i)
        for v in self.pair['versions'].values():
            r = v['top'][0]['race']
            r['corners'].insert(0, 2)
            for n, h in r['horses'].items():
                h['positions'].insert(0, {'corner': 2, 'rank': v['rank']['3'][n]})
        result = self.score()
        self.assertTrue(result['versions']['ai']['topHit'])
        self.assertFalse(result['versions']['ai']['corners']['3']['leaderHit'])
        self.assertEqual(result['maeWinner'], 'tahara25')

    def test_missing_or_inconsistent_result(self):
        for target, key, bad in [
            (self.race, 'DATA_KUBUN', '2'), (self.race, 'RACE_CODE', 'different'), (self.race, 'CORNER1', '1'),
            (self.race, 'SHUSSO_TOSU', '02'), (self.race, 'LAP_TIME1', '000'), (self.race, 'ZENHAN_3F', '352'),
            (self.rows[0], 'DATA_KUBUN', '2'), (self.rows[0], 'CORNER4_JUNI', '00'), (self.rows[0], 'BAMEI', '別馬'),
            (self.rows[0], 'IJO_KUBUN_CODE', '1'), (self.rows[0], 'UMABAN', '02'),
            (self.pair, 'createdAt', self.pair['postTime']), (self.pair, 'createdAt', '2026-01-01T10:00:00'),
            (self.race, 'HASSO_JIKOKU', '1000'),
        ]:
            with self.subTest(key=key, value=bad):
                old, target[key] = target[key], bad
                with self.assertRaises(ValueError):
                    self.score()
                target[key] = old
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.score()

    def test_inconsistent_forecast(self):
        v = self.pair['versions']['ai']
        for row, key, value in [
            (v['cells'][0], 'samples', 0), (v['cells'][0], 'probability', math.nan),
            (v['cells'][1], 'horse', 1), (v['top'][0], 'pace', 'medium'),
            (v['rank'], '3', {'1': 1, '2': 3, '4': 2}),
            (v['rank'], '4', {'1': 1, '2': 2, '4': 2}),
        ]:
            with self.subTest(key=key, value=value):
                old, row[key] = row[key], value
                with self.assertRaises(ValueError):
                    self.score()
                row[key] = old
        v['cells'].pop()
        with self.assertRaises(ValueError):
            self.score()

    @staticmethod
    def archive_files():
        return {name: b'{}' for name in (
            'entries.json', 'ai/forecasts.json', 'ai/pace_forecasts.json',
            'tahara25/forecasts.json', 'tahara25/pace_forecasts.json')}

    def test_latest_checks_all_five_files_without_falling_back(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / self.pair['race']
            self.pair.pop('sha256')
            files = self.archive_files()
            freeze(Path(root), dict(self.pair, createdAt='2026-01-01T09:45:00+09:00'), files)
            newest = freeze(Path(root), copy.deepcopy(self.pair), files)
            saved = scoring.load_pair(newest)
            for name, original in files.items():
                with self.subTest(name=name):
                    path = newest.parent / name
                    path.write_bytes(b'{"changed": true}')
                    with self.assertRaises(ValueError):
                        scoring.latest_pair(folder)
                    path.unlink()
                    with self.assertRaises(ValueError):
                        scoring.latest_pair(folder)
                    self.assertEqual(scoring.load_pair(newest), saved)
                    path.write_bytes(original)
            self.assertEqual(scoring.latest_pair(folder), saved)
            freeze(Path(root), dict(self.pair, createdAt='2026-01-01T11:00:00+09:00'), {})
            with self.assertRaises(ValueError):
                scoring.latest_pair(folder)

    def test_latest_is_independent_of_file_time_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / self.pair['race']
            self.pair.pop('sha256')
            newer = freeze(Path(root), copy.deepcopy(self.pair), self.archive_files())
            older = freeze(Path(root), dict(self.pair, createdAt='2026-01-01T09:45:00+09:00'), self.archive_files())
            self.assertEqual(scoring.latest_pair(folder), scoring.load_pair(newer))
            self.assertNotEqual(scoring.load_pair(newer)['sha256'], scoring.load_pair(older)['sha256'])
            broken = scoring.load_pair(newer)
            broken['inputs']['going'] = '良'
            newer.write_text(json.dumps(broken), encoding='utf-8')
            with self.assertRaises(ValueError):
                scoring.latest_pair(folder)
            newer.unlink()
            with self.assertRaises(ValueError):
                scoring.latest_pair(folder)

    def test_duplicate_keys_rejected(self):
        with self.assertRaises(ValueError):
            json.loads('{"3":{"1":3,"1":1}}', object_pairs_hook=scoring.unique_keys)
