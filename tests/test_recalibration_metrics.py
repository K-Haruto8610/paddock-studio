"""研究用の採点を架空の4頭、人工的な日別の差だけで照合する。"""
import json
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from scipy.stats import kendalltau

sys.path.insert(0, 'scripts/v4')
import recalibration_metrics as rm

K = 128
CODE = '2025060101010101'
WIDTHS = {c: dict(zip(rm.sm.om.SEPS, [0., .1, .2, .5, 1.])) for c in (3, 4)}


def fixture():
    race = pd.Series(dict(date=CODE[:8], field=4, distance=1200, lead=np.arange(12., 73., 12.), early3=36.), name=CODE)
    nums = np.array([1, 4, 8, 11])
    horses = list('ABCD')
    rows = pd.DataFrame(dict(RACE_CODE=CODE, date=race.date, UMABAN=nums, horse=horses,
                             last3=[35., 36., 37., 38.], normal=True, c1_order=np.nan, c2_order=np.nan))
    for c in (3, 4):
        rows[f'c{c}_order'] = np.arange(4)
        for key in rm.sm.om.SEP_COL.values():
            rows[f'c{c}_{key}'] = 0.
    rows['c3_ab'] = [0, 1, 1, 1]
    rows['c3_none'] = [0, 0, 1, 2]
    rows['c4_none'] = [0, 1, 2, 3]
    lead = np.tile(race.lead, (K, 1))
    lead[:32, 2] -= 1
    lead[-32:, 2] += 1
    lane = np.tile([0, 2, 1, 2], (K, 1))
    res = dict(code=CODE, K=K, D=1200, marks=np.arange(200, 1201, 200), nums=nums, horses=horses,
               points=[('start', 0), ('c3', 400), ('c4', 800), ('goal', 1200)],
               gap={'c3': np.tile([0, 0, .2, .3], (K, 1)), 'c4': np.tile([.3, .2, .1, 0], (K, 1))},
               lane={'c3': lane, 'c4': lane}, lead=lead, lead600=lead[:, 2], P=lead[:, 2] - 36.25,
               last3=np.repeat([35., 37.], 64 * 4).reshape(K, 4))
    ids = np.repeat([0, 1, 2], [32, 64, 32])
    p = (np.bincount(ids, minlength=12).reshape(4, 3) + 1 / 12) / (K + 1)
    record = dict(res=res, prob=p, ids=ids, cuts=(35.5, 36.), scale=dict(bands=(-.25, .25)), std600=36.25)
    return record, race, rows.iloc[::-1]


class TestMeasurement(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(rm.sm.om, '_W', WIDTHS))

    def test_lap_distribution_and_clock(self):
        rec, race, rows = fixture()
        score = rm.measure(rec, race, rows)
        laps = np.diff(rec['res']['lead'], axis=1, prepend=0.)
        reference = np.abs(laps - 12).mean() - np.abs(laps[:, None] - laps[None, :]).mean() / 2
        self.assertAlmostEqual(score['metrics']['crps'], reference)
        self.assertGreater(reference, 0.)
        self.assertEqual(score['metrics']['lap_mae'], 0.)
        self.assertEqual(score['metrics']['lead600_mae'], 0.)
        self.assertEqual((score['predicted'], score['actual']), ('H', 'H'))
        self.assertEqual(rm._pace(.25, (-.25, .25)), 'S')
        self.assertEqual(rm._pace(.249999, (-.25, .25)), 'M')

    def test_order_length_and_raw_ranges(self):
        rec, race, rows = fixture()
        score = rm.measure(rec, race, rows)
        m = score['metrics']
        self.assertEqual((m['tau_first'], m['tau4']), (1., -1.))
        self.assertEqual((m['coverage_first'], m['coverage4'], m['coverage_last3']), (1., 0., .75))
        self.assertEqual(score['lanes']['first'][:3], [128, 128, 256])
        self.assertEqual(sum(score['lanes']['fourth']), 512)
        self.assertAlmostEqual(m['length_mae_first'], .9)
        self.assertAlmostEqual(m['length_mae4'], 0.)
        gap = np.random.default_rng(17).integers(0, 8, size=(K, 4)) / 10
        gap -= gap.min(axis=1, keepdims=True)
        rec['res']['gap']['c4'] = gap
        m = rm.measure(rec, race, rows)['metrics']
        tau = [kendalltau(np.argsort(np.argsort(g, kind='stable')), np.arange(4)).statistic for g in gap]
        self.assertAlmostEqual(m['tau4'], np.mean(tau))
        l80 = [np.sort(rm.sm.om.seconds_to_lengths(g, 4, rule='nearest'))[3] for g in gap]
        self.assertAlmostEqual(m['length_mae4'], abs(np.median(l80) - 1.8))

    def test_regime_leader_definition_and_weights(self):
        rec, race, rows = fixture()
        # 1番と4番は馬身差ゼロ。併走記号を数える登録関数が返すのは表記上の先頭1番。
        self.assertEqual(rm.c_eval.lead_sets(rows, CODE), (3, {1}))
        self.assertEqual(rm.c_eval.actual_lengths(rows, CODE, 3).loc[4], 0.)
        m = rm.measure(rec, race, rows)
        self.assertAlmostEqual(m['metrics']['logloss'], -np.log(rec['prob'][0, 1]))
        np.testing.assert_allclose(np.sum(m['calibration'], axis=0), [12, 1, 1])
        with patch.object(rm.c_eval, 'lead_sets', return_value=(3, {1, 4})):
            loss = rm.measure(rec, race, rows)['metrics']['logloss']
            self.assertAlmostEqual(loss, -np.mean(np.log(rec['prob'][:2, 1])))

    def test_inconsistent_inputs_stop(self):
        for name in ('ids', 'K', 'date', 'prob', 'horses', 'time', 'nan', 'lane'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                rec, race, rows = fixture()
                if name == 'ids':
                    rec['ids'][0] = 3
                elif name == 'K':
                    rec['res']['K'] -= 1
                elif name == 'date':
                    race.date = '20250602'
                elif name == 'prob':
                    rec['prob'][1] *= 2
                elif name == 'horses':
                    rec['res']['horses'].reverse()
                elif name == 'time':
                    race.early3 += .1
                elif name == 'nan':
                    rec['res']['last3'][0, 2] = np.nan
                elif name == 'lane':
                    rec['res']['lane']['c3'][3, 0] = -1
                rm.measure(rec, race, rows)

    def test_daily_weights_and_maximum(self):
        # 開催ごとに1戦・2戦・3戦。日を等重みに平均する誤りや候補別の独立な符号を検出。
        dates = [1, 2, 2, 3, 3, 3]
        delta = np.array([[-2, 1], [-1, 2], [1, 1], [-3, 0], [0, -1], [1, 0]], dtype=float)
        ci, p = rm._inference(delta, dates)
        days = np.random.default_rng(31415).integers(1, 4, (2000, 3))
        draws = [np.concatenate([delta[dates == d] for d in row]).mean(0) for row in days]
        np.testing.assert_allclose(ci, np.quantile(draws, [.025, .975], axis=0).T)
        signs = np.random.default_rng(27182).choice([-1, 1], size=(9999, 3))
        null = (-delta * signs[:, np.array(dates) - 1, None]).mean(axis=1).max(axis=1)
        np.testing.assert_allclose(p, (1 + (null[:, None] >= -delta.mean(0)).sum(0)) / 10000)

    def test_paired_summary_and_candidate_order(self):
        row = rm.measure(*fixture())

        def sample(month, names):
            return {name: {code: dict(row, code=code) for code in
                          (f'2025{month:02d}{i % 10 + 1:02d}{i:08d}' for i in range(128))} for name in names}

        scores = sample(6, ['base', *reversed(rm.CANDIDATES)])
        result = rm.aggregate(scores)
        self.assertEqual((result['window'], result['days'], result['horses']), ('sel', 10, 512))
        self.assertEqual(result['selected'], 'urge05')
        self.assertEqual(result['variants']['d215']['p'], 1.)
        self.assertEqual(result['variants']['d215']['crps_ci95'], [0., 0.])
        self.assertIsNone(result['variants']['base']['calibration'][1]['observed'])
        self.assertEqual(sum(s['count'] for s in result['variants']['base']['calibration']), 128 * 12)
        json.dumps(result, allow_nan=False)
        code = next(iter(scores['base']))
        scores['m205'][code]['pairing'] = 'wrong'
        with self.assertRaises(ValueError):
            rm.aggregate(scores)
        with self.assertRaises(ValueError):
            rm.aggregate(sample(9, ['base', *rm.CANDIDATES]))
        with self.assertRaises(ValueError):
            rm.aggregate(sample(6, ['base', 'd215']))
        scores = sample(9, ['base', 'd215'])
        for r in scores['d215'].values():
            r['metrics'] = dict(r['metrics'], crps=r['metrics']['crps'] + .01)
        report = rm.aggregate(scores)
        self.assertEqual((report['window'], report['selected']), ('rep', 'd215'))
        self.assertAlmostEqual(report['variants']['d215']['delta']['crps'], .01)
        scores['d215'].pop(next(iter(scores['d215'])))
        with self.assertRaises(ValueError):
            rm.aggregate(scores)


if __name__ == '__main__':
    unittest.main()
