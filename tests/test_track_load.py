"""制作環境の numpy・pandas を使う。外部サイト・DB・実績データには触れない。"""
import copy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scripts.v4.courses as cs  # noqa: E402
import scripts.v4.track_load as tl  # noqa: E402

CODE = '2026122009050611'
AT = '2026-12-20T14:00:00+09:00'
POST = '2026-12-20T15:40:00+09:00'


def measurements():
    race = dict(date=CODE[:8], venueCode='09', trackCode=18, nichi=6, kai=5, raceNumber=11, distance=1600, surface='芝')
    cond = dict(source='JRA', weather='曇', going='稍重', recordedAt=AT, postTime=POST,
                turfCushion=dict(measuredAt=AT, value=9.5),
                moisturePercent=dict(measuredAt=AT, turf=dict(goal=14, corner4=14), dirt=dict(goal=7, corner4=8)))
    prior = dict(raceId=CODE[:-2]+'03', postTime='2026-12-20T11:00:00+09:00', recordedAt=AT,
                 surface='芝', going='稍重', category='2歳', className='未勝利', distance=1600,
                 winSec=97., last3=37., first3=36., field=3, final=True)
    return dict(schema='paddock.track-input/v1', raceId=CODE, recordedAt=AT, race=race, conditions=cond,
                prior=[prior], rain=dict(asOf=AT, dailyMm=[0]*7))


def synthetic():
    f = pd.DataFrame(dict(UMABAN=[1, 2, 3], horse=['A', 'B', 'D']))
    races, runs = {}, []
    for n, going in enumerate([1, 2, 1, 2, 2]):
        day = ['20261001', '20261008', '20261015', '20261022', CODE[:8]][n]
        code = day + CODE[8:]
        races[code] = dict(date=day, surface=0, venue=9, track=18, field=3, distance=1600, cls=0, going=going,
                           lead=np.arange(12, 97, 12))
        for i, h in enumerate('ABC'):
            diff = ((going == 2) * [1., -1., 0.][i])
            runs.append(dict(RACE_CODE=code, date=day, horse=h, age=2, soha=96.+diff, last3=36.+diff,
                             normal=True, fin=(i+1 if going == 1 else [3, 1, 2][i]),
                             r1=np.nan, r2=np.nan, r3=i/2, r4=i/2))
    races = pd.DataFrame(races).T.infer_objects()
    f.attrs.update(race=races.loc[CODE], inputs=dict(going='稍重', resultsThrough='20261022'))
    return f, races, pd.DataFrame(runs)


class GroundTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.obs = measurements()
        self.f, self.races, self.runs = synthetic()
        self.pedigree = {h:dict(sire=None, damSire=None) for h in 'ABCD'}
        self.path = Path(self.tmp.name)/'track-input.json'
        self.snapshot = self.path.with_name('conditions.json')
        self.snapshot.write_text(json.dumps({k:self.obs[k] for k in ['raceId','race','conditions']}), encoding='utf-8')

    def get(self, obs):
        self.path.write_text(json.dumps(obs), encoding='utf-8')
        return tl.read(self.path, CODE, self.f.attrs['race'], '稍重')

    def test_snapshot(self):
        self.get(self.obs)
        tl.prepare(self.path, CODE, self.f, self.races, self.runs, pedigree=self.pedigree)
        estimate = self.path.with_name('track-estimate.json')
        tr = self.f.attrs['track']
        self.assertEqual(tr['inputSHA256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(tr['estimateSHA256'], hashlib.sha256(estimate.read_bytes()).hexdigest())
        self.assertEqual(tr['horses']['3']['sensitivity'], 0)
        self.assertEqual(tr['horses']['1']['method'], 'wet-fit/v1')
        self.assertAlmostEqual(tr['horses']['1']['direct'], (.55 + .45 * 600 / 1600) / 3)
        self.assertLess(tr['horses']['2']['sensitivity'], 0)
        self.assertGreater(tr['horses']['1']['sensitivity'], 0)
        self.assertEqual(tr['prior'][0]['referenceN'], 4)
        with self.assertRaises(FileExistsError):
            tl.prepare(self.path, CODE, self.f, self.races, self.runs, pedigree=self.pedigree)

    def test_reject_late_mixed_current_duplicate_missing(self):
        for patch in (dict(raceId=CODE), dict(raceId=CODE[:-2]+'12'), dict(raceId='2026122006050603'),
                      dict(recordedAt=POST), dict(recordedAt=AT[:-6]+'+00:00'), dict(final=False),
                      dict(last3=float('nan')), dict(surface='ダート'), dict(className='不明')):
            obs = copy.deepcopy(self.obs)
            obs['prior'][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.get(obs)
        for update in (dict(prior=self.obs['prior']*2), dict(recordedAt=POST), dict(raceId=CODE[:-1]+'2'),
                       dict(rain=dict(asOf=AT, dailyMm=[0]*6)),dict(rain=dict(asOf=POST, dailyMm=[0]*7))):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.get(dict(self.obs, **update))
        self.obs['conditions']['turfCushion']['value'] = 8.1
        with self.assertRaises(ValueError):
            self.get(self.obs)

    def history(self, prior):
        return tl.history_inputs(CODE, self.f, self.races, self.runs, prior, pedigree=self.pedigree)

    def test_cutoff_before_target_day(self):
        self.f.attrs['inputs']['resultsThrough'] = '20261015'
        horses, refs = self.history(self.obs['prior'])
        self.assertEqual(horses['1']['wetN'], 1)
        self.assertEqual(refs[0]['referenceN'], 3)
        self.runs.loc[self.runs.date > '20261015', ['r3','soha']] = [2., 10.]
        self.assertEqual(self.history(self.obs['prior']), (horses, refs))
        self.f.attrs['inputs']['resultsThrough'] = CODE[:8]
        with self.assertRaises(ValueError):
            self.history([])

    def test_no_prior_and_leakage(self):
        horses, refs = self.history([])
        self.assertFalse(refs)
        self.assertEqual(horses['1']['wetN'], 2)
        self.assertEqual(horses['1']['dryN'], 2)
        self.runs.loc[self.runs.date >= CODE[:8], ['last3','soha']] = [30., 89.]
        self.assertEqual(self.history([]), (horses, refs))
        self.assertEqual(self.history([dict(self.obs['prior'][0], distance=2500)])[1][0]['weight'], 0)
        self.runs = self.runs[self.runs.date == CODE[:8]]
        first, refs = self.history(self.obs['prior'])
        self.assertEqual(first['1']['sensitivity'], 0)
        self.assertEqual(refs[0]['referenceN'], 0)

    def test_environment(self):
        def check(obs):
            return tl.environment(obs, [])['load']
        base = check(self.obs)
        for change in ('雨', '含水率', 'クッション値', '前日降雨'):
            obs = copy.deepcopy(self.obs)
            cond = obs['conditions']
            if change == '雨':
                cond['weather'] = change
            elif change == '含水率':
                cond['moisturePercent']['turf']['corner4'] += 2
            elif change == 'クッション値':
                cond['turfCushion']['value'] -= 1
            else:
                obs['rain']['dailyMm'][-2] = 10
            self.assertGreater(check(obs), base)
        self.obs['race']['surface'] = 'ダート'
        dirt = check(self.obs)
        self.obs['conditions']['turfCushion']['value'] -= 1
        self.assertEqual(dirt, check(self.obs))

    def test_prior_signal_and_shrinkage(self):
        horses, refs = self.history(self.obs['prior'])
        ref = refs[0]
        self.assertTrue(0 < ref['weight'] < 1)
        self.assertEqual(ref['expectedLast3'], 36.)
        e = tl.environment(self.obs, refs)
        self.assertTrue(0 < e['offsetSec600'] < ref['residualSec600'])
        self.assertGreater(e['load'], tl.environment(self.obs, [])['load'])
        other = self.history([dict(self.obs['prior'][0], first3=33., category='3歳以上')])[1][0]
        self.assertLess(other['weight'], ref['weight'])
        self.assertEqual(tl._group(dict(category='３歳以上',className='１勝クラス')), (1,4))
        self.assertEqual(tl._first600(pd.Series(dict(distance=1700, lead=np.array([7,19,31,43,55,67,79,91,103])))), 37.)

    def test_carry_and_acceleration(self):
        hs = {str(i+1):dict(sensitivity=x) for i,x in enumerate([.2, .2, -.2])}
        tr = dict(raceId=CODE, horses=hs, load=.6, moistureContrast=.1, offsetSec600=.2,
                  inputSHA256='a'*64, estimateSHA256='b'*64)
        state = tl.LoadState(CODE, [1,2,3], tr, np.arange(12,97,12)[None,:], np.arange(200,1601,200),600,np.zeros(1))
        self.assertTrue((state.lead[0,:3] == [12.,24.,36.]).all())
        prev = np.ones((1,3))
        move = state.advance(prev, prev-.1, np.array([[0.,3.,0.]]), .01,600,800)
        self.assertGreater(move[0,1],move[0,0])
        self.assertGreater(move[0,0],move[0,2])
        self.assertGreater(state.loss[0,1],state.loss[0,0])
        self.assertAlmostEqual(move.min() - .9, state.shift[0])
        # 次区間で同じ進路・同じ追い上げを要求しても既に使った余力の差が残る。
        move = state.advance(prev, prev-.1, np.zeros_like(prev),0.,800,1000)
        self.assertGreater(move[0,1],move[0,0])
        self.assertTrue((state.loss > 0).all())
        self.assertTrue((state.debt <= 1).all())
        self.assertEqual(state.summary()['inputSHA256'], 'a'*64)


class MotionTests(unittest.TestCase):
    @staticmethod
    def state(trials, first):
        tr = dict(raceId=CODE, horses={str(i): dict(sensitivity=0.) for i in (1, 2, 3)},
                  load=.4, moistureContrast=.5, offsetSec600=0.)
        marks = np.arange(200, 2001, 200)
        lead = np.tile(.06 * marks, (trials, 1))
        return tl.LoadState(CODE, [1, 2, 3], tr, lead, marks, first, np.zeros(trials))

    def test_relative_demand_and_lead_shift(self):
        # 単独先頭、先頭交代（補正で元の先頭が再逆転）、同着、全馬が差を維持。
        proposal = np.array([[0., .3, 1.], [.01, 0., .75], [0., 0., .8], [0., .5, 1.]])
        demand = np.array([[0., .6, 0.], [0., 1., .75], [0., 1., .6], [0., 0., 0.]])
        previous = np.tile([0., .5, 1.], (4, 1))
        loss = .19 * demand * (.4 + .32) / 3
        effect = .16 * .32 / 3 + loss
        expected = proposal + effect
        for offset in (0., np.array([[.4], [-.5], [1.2], [-.1]])):
            state = self.state(4, 1600)
            move = state.advance(previous, proposal + offset, None, 0., 1600, 1800)
            np.testing.assert_allclose(move - offset, expected, atol=1e-12, rtol=0)
            np.testing.assert_allclose(state.shift, expected.min(axis=1), atol=1e-12, rtol=0)
            np.testing.assert_allclose(state.effect, effect, atol=1e-12, rtol=0)
            np.testing.assert_allclose(state.loss, loss, atol=1e-12, rtol=0)
            np.testing.assert_allclose(state.debt, .36 + .02 * demand, atol=1e-12, rtol=0)

    def test_bend_weights_partial_cells_after_saturation(self):
        # セル別の強さは0、1（上限）、0.5（逆向き）、0。符号を相殺しない。
        course = cs.RaceCourse(40., 10., np.array([0., .1, -1/30, 0.]), {}, (), False)
        curve = tl.LoadCurve(course)
        for start, end, expected in ((7, 25, 12.5/18), (18, 24, 4/6), (12.5, 17.5, 1.),
                                     (20, 30, .5), (0, 40, .375), (30, 40, 0.)):
            self.assertAlmostEqual(150 * curve.mean(start, end), expected, delta=1e-12)
        for start, end in ((-1, 2), (2, 2), (7, 1), (20, 41)):
            with self.assertRaises(ValueError):
                curve.mean(start, end)
        for turns in ([0., 0.], [0., 0., np.nan, 0.]):
            with self.assertRaises(ValueError):
                tl.LoadCurve(cs.RaceCourse(40., 10., np.array(turns), {}, (), False))

    def test_course_final_straight(self):
        for venue, track, distance in ((9, 18, 1600), (6, 17, 2500)):
            curve = tl.LoadCurve(cs.race_course(venue, track, distance))
            self.assertGreater(curve.mean(distance - 600, distance), 0.)
            self.assertEqual(curve.mean(distance - 200, distance), 0.)
        straight = tl.LoadCurve(cs.race_course(4, 10, 1000))
        self.assertEqual(straight.mean(0, 1000), 0.)

    def test_straight_keeps_debt_without_new_lane_or_moisture_penalty(self):
        state = self.state(1, 1400)
        lane = np.array([[0., 2., 4.]])
        gap = np.zeros_like(lane)
        turn = state.advance(gap, gap, lane, .01, 1400, 1600)
        gap = turn - turn.min()
        before = state.debt.copy()
        self.assertGreater(before[0, 2], before[0, 0])
        straight = state.advance(gap, gap, lane, 0., 1600, 1800)
        np.testing.assert_allclose(state.debt - before, .04, atol=1e-12, rtol=0)
        np.testing.assert_allclose(straight - gap, .16 * before / 3, atol=1e-12, rtol=0)


if __name__ == '__main__':
    unittest.main()
