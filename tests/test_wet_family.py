"""血統の湿乾比較。DB に接続せず照合キー・本人除外・母数・締切を検査する。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scripts.v4.wet_family as wf  # noqa: E402

CUT = '20261213'
FAMILY = {'X': dict(sire='P', damSire='Q'),
          'A': dict(sire='P', damSire='R'),
          'B': dict(sire='S', damSire='Q'),
          'C': dict(sire='Q', damSire='P'),
          'D': dict(sire='P', damSire='Q')}


def row(horse, day, wet, d):
    return dict(horse=horse, date=day, RACE_CODE=day+'05010101', wet=wet, diff=d)


def sample():
    return pd.DataFrame([row('A', '20261205', False, 0.), row('A', CUT, True, 1.),
                         row('B', '20261205', False, .5), row('B', CUT, True, 0.),
                         row('C', '20261205', False, 1.), row('C', CUT, True, -1.),
                         row('D', '20261205', False, 1.),
                         row('X', '20261205', False, -1.), row('X', CUT, True, 1.),
                         row('A', '20261220', True, -1.)])


class Family(unittest.TestCase):
    def test_roles_cutoff_and_self(self):
        frame = sample()
        actual = wf.family_signals(frame, ['X', 'C'], FAMILY, CUT)
        a = actual['X']
        # A と B だけが一頭ずつ寄与する。n=1 の重みは 1/3、縮約後の係数は 1/19。
        self.assertEqual((a['sireN'], a['damSireN']), (1, 1))
        self.assertAlmostEqual(a['sirePrior'], 1 / 19)
        self.assertAlmostEqual(a['damSirePrior'], -.5 / 19)
        self.assertAlmostEqual(a['familyPrior'], .5 / 19)
        self.assertEqual(actual['C']['familyPrior'], 0)
        frame.loc[frame.horse.eq('X') | frame.date.gt(CUT), 'diff'] *= -1
        changed = wf.family_signals(frame.iloc[::-1], ['X'], FAMILY, CUT)['X']
        self.assertAlmostEqual(a['familyPrior'], changed['familyPrior'])
        self.assertEqual(wf.family_signals(frame, ['X'], FAMILY, '20261212')['X']['familyPrior'], 0.)

    def test_one_line_and_shrinkage(self):
        a = sample().loc[lambda z: z.horse.eq('A') & (z.date <= CUT)]
        b = pd.concat([a, pd.DataFrame([row('A', '20261201', False, 0.),
                                        row('A', '20261203', True, 1.)])])
        old, new = [wf.family_signals(x, ['X'], FAMILY, CUT)['X'] for x in (a, b)]
        self.assertEqual(old['sireN'], new['sireN'])
        self.assertGreater(new['familyPrior'], old['familyPrior'])
        self.assertAlmostEqual(new['familyPrior'], .5 / 6.5)
        self.assertEqual(new['familyPrior'], new['sirePrior'])
        for empty in (a.iloc[:0], a[a.wet], a[~a.wet]):
            res = wf.family_signals(empty, ['X'], FAMILY, CUT)['X']
            self.assertEqual((res['sireN'], res['damSireN'], res['familyPrior']), (0, 0, 0))

    def test_unregistered_not_grouped_by_name(self):
        family = {h: dict(sire=None, sireName='同名', damSire='0000000000') for h in FAMILY}
        r = wf.family_signals(sample(), ['X'], family, CUT)['X']
        self.assertEqual((r['sireN'], r['damSireN'], r['familyPrior']), (0, 0, 0))
        self.assertEqual(r['sireName'], '同名')

    def test_invalid_inputs(self):
        x = sample()
        for bad in (pd.concat([x, x.iloc[:1]]), x.assign(diff=float('nan')), x.assign(diff=float('inf')),
                    x.assign(date='20261020'), x.assign(wet=2)):
            with self.assertRaises(ValueError):
                wf.family_signals(bad, ['X'], FAMILY, CUT)
        with self.assertRaises(ValueError):
            wf.family_signals(x, ['X', 'X'], FAMILY, CUT)
        with self.assertRaises(KeyError):
            wf.family_signals(x, ['unknown'], FAMILY, CUT)

    def test_master(self):
        cur = Mock()
        record = ('2020000001', '1120005678', '父名 ', '0000000000', '母父名 ')
        cur.fetchall.return_value = [record]
        got = wf._read_masters(cur, [record[0]])[record[0]]
        self.assertEqual(got, dict(sire=record[1], sireName='父名', damSire=None, damSireName='母父名'))
        query, params = cur.execute.call_args.args
        self.assertTrue(query.startswith('SELECT '))
        self.assertIn('KETTO5_HANSHOKU_TOROKU_BANGO', query)
        self.assertEqual(params, ([record[0]],))
        for invalid in ([], [record, record], [(record[0], None, *record[2:])],
                        [('2020000002', *record[1:])]):
            cur.fetchall.return_value = invalid
            with self.assertRaises(ValueError):
                wf._read_masters(cur, [record[0]])


if __name__ == '__main__':
    unittest.main()
