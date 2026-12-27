"""展開と勝ち馬を選んだときの分母、全着順、同じ試行のペア。DB・学習済みモデル不要。"""
from collections import Counter
from itertools import combinations
import json
from math import comb
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, 'scripts/v4')
import regime_trials as rt


def example():
    nums = [1, 2, 4, 5, 7, 9]
    marks = [100, 300, 500, 700, 900, 1100, 1300]
    # 初角の先頭、前半時計、ゴール順。初角先頭が勝つとは限らない。
    runs = [(1, 30, [2, 7, 4, 1, 5, 9]), (1, 30, [2, 4, 7, 5, 9, 1]),
            (1, 30, [7, 5, 2, 9, 1, 4]), (2, 31, [2, 4, 5, 9, 1, 7]),
            (4, 34, [9, 7, 1, 2, 4, 5]), (7, 33, [2, 7, 9, 1, 4, 5])]
    ids = [0, 0, 0, 4, 8, 13]
    probs = {0: .3, 4: .2, 8: .15, 13: .1}
    cells = [dict(horse=n, pace=p, samples=ids.count(i), probability=probs.get(i, .25/14))
             for i, (n, p) in enumerate((n, p) for n in nums for p in ('fast', 'medium', 'slow'))]
    cells.sort(key=lambda c: -c['probability'])
    first, goal, times, leads = [], [], [], []
    for leader, early, order in runs:
        first.append([0 if n == leader else n/10 for n in nums])
        goal.append([order.index(n)/4 for n in nums])
        times.append([79 + x for x in goal[-1]])
        leads.append([7, 19, early, 43, 55, 67, 79])
    res = dict(code='2026121505010111', K=len(ids), nums=nums, marks=marks, T=times, lead=leads,
               gap={'c1': first, 'c4': goal}, lane={'c1': [[0]*6]*6, 'c4': [[0, 1, 2, 0, 0, 0]]*6},
               mark_gap={m: first if m <= 500 else goal for m in marks})
    return rt.capture(res, ids, cells, dict(cuts=[31, 33], samples=len(ids), seed=42),
                      corners={1: 'c1', 4: 'c4'}, names={str(n): f'馬{n}' for n in nums})


class TrialTests(unittest.TestCase):
    def test_capture(self):
        data = example()
        tail = data['trials'][-1]
        self.assertEqual(tail['shape'], '7-medium')
        self.assertEqual(tail['corners'][0]['order'][0], 7)
        self.assertEqual(tail['corners'][1]['lane'][2], 2)
        self.assertEqual(tail['marks'][2][0], 7)
        self.assertEqual(tail['marks'][-1], [2, 7, 9, 1, 4, 5])
        self.assertEqual(tail['times'], [79.75, 79, 80, 80.25, 79.25, 79.5])
        self.assertEqual(tail['finish'], tail['marks'][-1])

    def test_condition(self):
        s = rt.summarize(example(), shape='1-fast', winner=2)
        self.assertEqual((s['samples'], s['shapeSamples'], s['total']), (2, 3, 6))
        self.assertEqual((s['shapeProbability'], s['winnerProbability']), (.3, 2/3))
        other = next(h for h in s['horses'] if h['number'] == 7)
        self.assertEqual(other['counts'], [0, 1, 1, 0, 0, 0])
        self.assertEqual(other['probabilities'], [0, .5, .5, 0, 0, 0])
        self.assertEqual(other['top3'], dict(count=2, probability=1))
        pair = next(p for p in s['pairs'] if p['numbers'] == [4, 7])
        self.assertEqual(pair['top2'], dict(count=0, probability=0))
        self.assertEqual(pair['top3'], dict(count=2, probability=1))

    def test_all_groups_direct_counts(self):
        data = example()
        index = rt.Summaries(data)
        for shape in [None, *index.prob]:
            for winner in [None, *data['nums']]:
                s = index.summarize(shape=shape, winner=winner)
                orders = [r['finish'] for r in data['trials'] if (not shape or r['shape'] == shape)
                          and (not winner or r['finish'][0] == winner)]
                self.assertEqual(s['samples'], len(orders))
                for horse in s['horses']:
                    hist = Counter(o.index(horse['number']) for o in orders)
                    self.assertEqual(horse['counts'], [hist[r] for r in range(len(data['nums']))])
                self.assertEqual([tuple(p['numbers']) for p in s['pairs']], list(combinations(data['nums'], 2)))
                for k in (2, 3, 5):
                    total = 0
                    for pair in s['pairs']:
                        count = sum(set(pair['numbers']) <= set(o[:k]) for o in orders)
                        self.assertEqual(pair[f'top{k}'], dict(count=count, probability=count/len(orders) if orders else None))
                        total += count
                    self.assertEqual(total, len(orders) * comb(k, 2))

    def test_empty_filters_and_invalid_input(self):
        index = rt.Summaries(example())
        self.assertEqual(index.summarize(winner=2)['winnerProbability'], 4/6)
        empty = index.summarize(shape='1-fast', winner=9)
        self.assertEqual(empty['winnerProbability'], 0)
        self.assertEqual(empty['horses'][0]['probabilities'], [None]*6)
        self.assertIsNone(index.summarize(shape='1-slow', winner=2)['winnerProbability'])
        for kw in [dict(winner=3), dict(winner=True), dict(shape='1-other')]:
            with self.assertRaises(ValueError):
                index.summarize(**kw)

    def test_reject_mixed_or_missing_rows(self):
        for change in (lambda d, r: r.update(sample=2), lambda d, r: r['finish'].reverse(),
                       lambda d, r: r['marks'][0].pop(), lambda d, r: r['corners'][0]['gap'].pop(),
                       lambda d, r: r.update(shape='1-slow'), lambda d, r: r['times'].append(float('nan')),
                       lambda d, r: d['trials'].pop(), lambda d, r: d['cells'][0].update(samples=4),
                       lambda d, r: d['cells'].pop(), lambda d, r: d.update(schema='what-if')):
            data = example()
            change(data, data['trials'][0])
            with self.assertRaises(ValueError):
                rt.summarize(data)

    def test_forecast_binding(self):
        data = example()
        files = {name: name.encode() for name in rt.FILES}
        with tempfile.TemporaryDirectory() as tmp:
            rt.write(data, Path(tmp), files)
            loaded = json.loads((Path(tmp) / (data['race'] + '.json')).read_bytes())
        rt.verify_files(loaded, files)
        self.assertEqual(rt.summarize(loaded), rt.summarize(data))
        files['pace_forecasts.json'] = b'other'
        with self.assertRaises(ValueError):
            rt.verify_files(loaded, files)

    def test_complete_rows_cannot_be_spliced_or_resealed(self):
        files = {name: name.encode() for name in rt.FILES}
        for part in ('corner', 'goal', 'metadata'):
            data = example()
            original = data['sha256']
            a, b = data['trials'][:2]
            if part == 'corner':
                a['corners'][1] = b['corners'][1]
            elif part == 'goal':
                a['finish'], a['times'] = b['finish'], b['times']
                a['marks'][-1], a['splits'][-1] = b['marks'][-1], b['splits'][-1]
            else:
                data['seed'] += 1
            with self.subTest(part=part), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError, '生成時'):
                    rt.Summaries(data)
                with self.assertRaisesRegex(ValueError, '生成時'):
                    rt.write(data, Path(tmp), files)
                self.assertEqual(data['sha256'], original)
                self.assertFalse(list(Path(tmp).iterdir()))
