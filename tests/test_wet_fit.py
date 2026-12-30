"""当日の対象レースを使わず、合成した他馬の走りと湿乾差だけで検査。"""
from itertools import product
from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scripts.v4.wet_fit as wf  # noqa: E402


def run(day, horse, front, gain, accel, wet=False, diff=0.):
    date = f'202603{day:02d}'
    return dict(date=date, RACE_CODE=date+'09050601', horse=horse, wet=wet, diff=diff,
                soha=96., last3=36.-.5*accel, r1=np.nan, r2=np.nan,
                r3=.5-.15*front, r4=.5-.15*front-.1*gain)


class WetFitTests(unittest.TestCase):
    def setUp(self):
        self.field = pd.DataFrame(dict(UMABAN=[3, 1, 2], horse=['T', 'U', 'V']))
        self.pedigree = {h:dict(sire=None, damSire=None) for h in self.field.horse}
        self.rows = []
        # 3変数を独立に振る。いずれも正なら道悪で遅くなる合成例。
        for i, (front, gain, accel) in enumerate(list(product((-1, 1), repeat=3))*6):
            horse = str(i)
            self.pedigree[horse] = dict(sire='P' if front > 0 else 'Q', damSire=None)
            self.rows.extend([run(1, horse, front, gain, accel),
                              run(2, horse, 0, 0, 0, True, .1*front+.13*gain+.16*accel),
                              run(3, horse, 0, 0, 0)])
        self.rows.extend([run(4, 'T', 1, 1, 1), run(4, 'U', -1, -1, -1)])

    def predict(self):
        use = pd.DataFrame(self.rows)
        past = pd.DataFrame(dict(distance=1600), index=use.RACE_CODE.unique())
        return wf.estimate(self.field, use, past, pedigree=self.pedigree, cutoff='20260310')

    def test_first_wet_prediction_and_components(self):
        result = self.predict()
        t, u = result['3'], result['1']
        self.assertEqual((t['wetN'], t['dryN'], t['peerN']), (0, 1, 48))
        self.assertAlmostEqual(t['styleFront'], .65)
        self.assertAlmostEqual(t['styleGain'], .1)
        self.assertAlmostEqual(t['accelSec'], .8)
        # 48頭、重み各1/5、直交した標準化特徴、罰則40、良1走の縮小1/3。
        factor = (48/5) / (48/5 + 40) / 3
        self.assertAlmostEqual(t['stylePrior'], (.1+.13)*factor)
        self.assertAlmostEqual(t['accelPrior'], .16*factor)
        self.assertAlmostEqual(t['sensitivity'], t['stylePrior'] + t['accelPrior'])
        self.assertAlmostEqual(u['sensitivity'], -t['sensitivity'])
        self.assertEqual(result['2']['sensitivity'], 0.)
        self.assertEqual(result['2']['styleFront'], None)
        self.rows.reverse()
        self.assertEqual(self.predict(), result)

    def test_training_split_and_own_blend(self):
        before = self.predict()['3']
        for row in self.rows:
            if row['date'] == '20260301':
                row['diff'] = row['r3']
        self.rows.extend([run(5, 'T', 0, 0, 0, True, .3), run(6, 'T', 1, 1, 1),
                          run(6, 'U', -1, -1, -1)])
        t = self.predict()['3']
        self.assertEqual(t['peerN'], 48)
        self.assertAlmostEqual(t['prior'], before['prior']*1.5)
        self.assertAlmostEqual(t['direct'], .3/5)
        self.assertAlmostEqual(t['sensitivity'], .3/5 + .8*t['prior'])
        self.rows.extend([run(7, 'T', 0, 0, 0, True, 2.), run(8, 'T', 0, 0, 0, True, 2.)])
        self.assertEqual(self.predict()['3']['sensitivity'], .5)

    def test_family_without_own_runs_and_combination(self):
        self.pedigree['V']['sire'] = self.pedigree['T']['sire'] = 'P'
        result = self.predict()
        t, v = result['3'], result['2']
        self.assertEqual((v['wetN'], v['dryN'], v['sireN']), (0, 0, 24))
        self.assertGreater(v['familyPrior'], 0.)
        self.assertEqual(v['sensitivity'], v['familyPrior'])
        self.assertEqual(t['familyWeight'], .5)
        self.assertAlmostEqual(t['sensitivity'], (t['motionPrior']+v['familyPrior'])/2)
        self.pedigree['V']['sire'] = 'Q'
        self.assertLess(self.predict()['2']['sensitivity'], 0.)

    def test_latest_three_missing_corners_and_small_pool(self):
        self.rows.extend(run(day, 'T', 0, 0, 1) for day in (5, 6, 7))
        self.rows.extend(run(day, 'U', 0, 0, -1) for day in (5, 6, 7))
        for row in self.rows:
            if row['horse'] == 'T' and row['date'] > '20260304':
                row.update(r3=np.nan, r4=np.nan)
        t = self.predict()['3']
        self.assertEqual((t['styleN'], t['gainN'], t['accelN'], t['dryN']), (0, 0, 3, 4))
        self.assertEqual(t['stylePrior'], 0.)
        self.assertGreater(t['accelPrior'], 0.)
        self.rows = [r for r in self.rows if r['horse'] in ('T','U') or int(r['horse']) < 29]
        t = self.predict()['3']
        self.assertEqual((t['peerN'], t['motionPrior']), (29, 0.))

    def test_reject_bad_rank_duplicate_wrong_date_and_future(self):
        for update in (dict(r4=1.1), dict(date='20260303'), dict(last3=float('inf'))):
            old = self.rows[0]
            self.rows[0] = dict(old, **update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.predict()
            self.rows[0] = old
        for row in (self.rows[0], run(11, 'U', 0, 0, 0)):
            self.rows.append(row)
            with self.assertRaises(ValueError):
                self.predict()
            self.rows.pop()


if __name__ == '__main__':
    unittest.main()
