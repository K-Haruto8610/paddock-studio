"""K0 の合成試験。制作環境の Python で tests/test_year_rollover_machine.py を直接実行する。"""
from datetime import datetime, timedelta
from importlib import import_module
from inspect import signature
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd
import pymysql


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
NUMBERS = range(1, 7)
# D、過去走の日付と馬場、良・道悪の各走数、前日までの最終結果日
DECEMBER = (('20261227', '1'), ('20261231', '3'))
CASES = (
    ('20270101', DECEMBER, 1, 1, '20261231'),
    ('20270105', DECEMBER + (('20270104', '1'),), 2, 1, '20270104'),
    ('20271231', (('20271230', '1'),), 1, 0, '20271230'),
    ('20280101', (('20271230', '1'), ('20271231', '3')), 1, 1, '20271231'),
)


def setUpModule():
    global build, card, pace, track
    # 接続設定は読み込まない。実際の SQL に対する応答は各ケース内で指定する。
    config = SimpleNamespace(settings=SimpleNamespace(pymysql_kwargs={}))
    unittest.enterModuleContext(patch.dict(sys.modules, {'backend.config': config}))
    unittest.enterModuleContext(patch.object(sys, 'path', [str(SCRIPTS / 'v4'), str(SCRIPTS), *sys.path]))
    unittest.enterModuleContext(patch.object(pymysql, 'connect', side_effect=AssertionError('予期しない DB 接続')))
    # data が通過順の解析に使う diagnose_margins は import 時に診断専用の設定も読む。
    # この検査ではその部分だけを空にして、モデルの保存ファイルに依存しない。
    read_text = Path.read_text

    def read(path, *args, **kwargs):
        if path == SCRIPTS.parent / 'models/pace/report.json':
            return '{"contention": {}}'
        return read_text(path, *args, **kwargs)

    with patch.object(Path, 'read_text', read):
        card = import_module('c_card')
        build = import_module('build_forecasts')
        pace = import_module('pace_model')
        track = import_module('track_load')
    for module, name in ((build, 'build_forecasts'), (card, 'v4/c_card'), (pace, 'pace_model'), (track, 'v4/track_load'),
                         (card.dd, 'v4/data'), (card.ri, 'rating_index')):
        if Path(module.__file__).resolve() != SCRIPTS / (name + '.py'):
            raise ImportError(f'検査対象と読み込み元が異なります {module.__file__}')


def race_rows(day, race_no, going, *, finished):
    """対象の出馬表と、同じ6頭・6騎手が走る芝2000mの成績。"""
    for i in NUMBERS:
        row = dict(RACE_CODE=day + '060101' + race_no, KAISAI_NEN=day[:4], KAISAI_GAPPI=day[4:],
                   KEIBAJO_CODE='06', KYOSOMEI_HONDAI='合成特別', GRADE_CODE='A', KYOSO_JOKEN_CODE_SAIJAKUNEN='999',
                   KYORI='2000', TRACK_CODE='17', COURSE_KUBUN='A', SHIBA_BABAJOTAI_CODE=going, DIRT_BABAJOTAI_CODE='0',
                   UMABAN=f'{i:02}', WAKUBAN=str(i), KETTO_TOROKU_BANGO=f'{i:010}', BAMEI=f'合成馬{i}',
                   MOSHOKU_CODE='01', SEIBETSU_CODE='1', BAREI='04', FUTAN_JURYO='560', BLINKER_SHIYO_KUBUN='0', IJO_KUBUN_CODE='0',
                   KISHU_CODE=f'{i:05}', KISHUMEI_RYAKUSHO=f'騎手{i}', HENKOMAE_KISHU_CODE='00000',
                   KISHU_MINARAI_CODE='0', CHOKYOSHI_CODE='00001', CHOKYOSHIMEI_RYAKUSHO='調教師',
                   SHUSSO_TOSU='06' if finished else '00', ZENHAN_3F='360' if finished else '000',
                   KAKUTEI_CHAKUJUN=f'{i:02}' if finished else '00', SOHA_TIME=str(1999 + i) if finished else '0000',
                   TIME_SA=f'{i - 1:04}' if finished else '0000', KOHAN_3F=str(349 + i) if finished else '000',
                   BATAIJU=str(450 + i) if finished else '')
        for k in range(1, 5):
            row[f'CORNER{k}'] = str(k) if finished else '0'
            row[f'CORNER{k}_JUNI'] = f'{i:02}' if finished else '00'
            row[f'KAKU_TSUKA_JUNI{k}'] = '1,2,3,4,5,6' if finished else ' ' * 70
        for k in range(1, 26):
            row[f'LAP_TIME{k}'] = '120' if finished and k <= 10 else '000'
        yield row


class YearBoundary(unittest.TestCase):
    def test_required_dates(self):
        # 能力表や DB に触れる前に、日付なしの呼び出しが成立しないことを確かめる。
        for fn in (card.dd.load, card.ri.load_runs, card.ri.load_card_runs, card.age_groups, card.ability_rows,
                   pace.load_frame, pace.load_history):
            with self.subTest(function=fn.__name__):
                args = (None, None, None) if fn is card.ability_rows else ()
                with self.assertRaises(TypeError):
                    signature(fn).bind(*args)

    def forecast(self, day, code, past):
        """build_forecasts の --race 経路。履歴、推論直前の全列、馬柱を調べる。"""
        snap = dict(raceId=code, source='test', fetchedAt=day, status='declared', conditions={'going': '良'},
                    race=dict(date=day, name='合成特別', venue='中山', venueCode='06', distance=2000, surface='芝', trackCode=17),
                    horses=[dict(horseId=f'{i:010}', name=f'合成馬{i}', number=i, gate=i, weight=56, age=4,
                                 jockey=f'騎手{i}', blinker=False, status='entered') for i in NUMBERS])
        today = datetime.strptime(day, '%Y%m%d').date().isoformat()
        argv = ['build_forecasts.py', '--race', code, '--today', today, '--out', 'synthetic.json']
        with (patch.object(sys, 'argv', argv), patch.object(build.g1_master, 'load', return_value={}),
              patch.object(build, 'load_upcoming_entries', return_value=[snap]) as entries,
              patch.object(build, 'attach_silks'), patch.object(build, 'history_of', wraps=build.history_of) as record,
              patch.object(Path, 'read_text', return_value='synthetic'), patch.object(Path, 'write_text') as output,
              patch.object(build, 'Booster') as booster):
            model = booster.return_value
            model.feature_name.return_value = [
                'distance', 'surface', 'venue', 'gate', 'weight', 'age', 'field', 'blinker',
                'past_c1', 'past_c2', 'past_c3', 'past_c4', 'past_last3', 'starts', 'front_pressure']
            model.predict.return_value = [0.25] * len(NUMBERS)
            build.main()
        entries.assert_called_once()
        self.assertEqual(entries.call_args.args[1], day)
        record.assert_called_once()
        output.assert_called_once()
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result['model']['historyRows'], len(past) * len(NUMBERS))
        self.assertEqual(result['model']['races'], len(past))
        race, = result['races']
        self.assertEqual((race['id'], race['date']), (code, day))
        self.assertEqual([h['number'] for h in race['horses']], list(NUMBERS))
        for h in race['horses']:
            self.assertEqual([r['date'] for r in h['history']], [d for d, _ in reversed(past)])
        self.assertEqual(model.predict.call_count, 5)
        x = model.predict.call_args.args[0]
        self.assertEqual(x.starts.tolist(), [len(past)] * len(NUMBERS))
        for i in NUMBERS:
            self.assertAlmostEqual(x.past_c4.iloc[i - 1], (i - 1) / 5)
        for call in model.predict.call_args_list:
            pd.testing.assert_frame_equal(call.args[0], x, check_exact=True)
        return record.call_args.args[0], x, snap

    def pace_features(self, day, code, snap):
        """P2 の --race 経路。保存モデルを使う直前で止め、同じ関数で出馬表の特徴量を作る。"""
        today = datetime.strptime(day, '%Y%m%d').date().isoformat()
        argv = ['pace_model.py', '--race', code, '--today', today, '--out', 'synthetic-pace.json']
        with (patch.object(sys, 'argv', argv), patch.object(pace, 'stored_forecast') as stored,
              patch.object(pace.ri, 'ratings', wraps=pace.ri.ratings) as ratings):
            pace.main()
        stored.assert_called_once()
        ratings.assert_called_once()
        args, cutoff, frame, state = stored.call_args.args
        self.assertEqual((args.race, cutoff), (code, day))
        x = pace.upcoming_rows(snap, frame, state)
        self.assertEqual(list(zip(x.race, x.UMABAN)), [(code, i) for i in NUMBERS])
        return frame, ratings.call_args.args[0], x

    def observe(self, day, past, dry, wet, through, *, finished):
        tomorrow = (datetime.strptime(day, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
        code = day + '06010111'
        rows = [r for date, going in past for r in race_rows(date, '11', going, finished=True)]
        rows.extend(race_rows(day, '10', '3', finished=True))
        for row in race_rows(day, '11', '1', finished=finished):
            if finished:
                row['BATAIJU'] = '521'
            rows.append(row)
        rows.extend(race_rows(tomorrow, '11', '3', finished=True))

        # DB の年範囲と列選択だけを模倣し、日付・対象 ID の選別は本番処理に任せる。
        def execute(sql, args):
            self.assertRegex(sql, r"KAISAI_NEN\s+BETWEEN\s+'2020'\s+AND\s+%s")
            self.assertEqual(args, (day[:4],))
            selected = [r for r in rows if '2020' <= r['KAISAI_NEN'] <= args[0]]
            if 'KYOSO_SHUBETSU_CODE' in sql:
                result = [dict(RACE_CODE=r['RACE_CODE'], s='14') for r in selected if r['UMABAN'] == '01']
            else:
                self.assertIn('JOIN umagoto_race_joho', sql)
                cols = [s.strip().split('.')[-1] for s in sql.split('FROM')[0].removeprefix('SELECT').split(',')]
                result = [{c: r[c] for c in cols} for r in selected]
            cursor.fetchall.return_value = result

        with patch.object(pymysql, 'connect') as connect:
            cursor = connect.return_value.cursor.return_value.__enter__.return_value
            cursor.execute.side_effect = execute
            prior, features, snap = self.forecast(day, code, past)
            races, runs, cards = card.run_tables(tomorrow, [code], [code], {code: '良'})
            ages = card.age_groups(day)
            # レーティングの SQL は出馬表用 (D+1) と事前予想用 (D) の両方から通す。
            frame, previous, p2 = self.pace_features(day, code, snap)
            # experiment_jockey_class_margin.py と同じ位置引数と結合を検査する。
            history = pace.load_history(day)
            joined = pace.add_jockey_class_margin(frame, history)
            self.assertEqual(cursor.execute.call_count, 7)

        ids = [date + '06010111' for date, _ in past]
        self.assertEqual(cards, [code])
        self.assertEqual(list(races.index), [*ids, code])
        self.assertEqual(races.attrs['resultsThrough'], through)
        self.assertEqual((ages.loc[code, 'ageg'], ages.loc[code, 'RACE_BANGO']), (2, 11))
        expected = [(race, i) for race in ids for i in NUMBERS]
        for table in (prior, frame, history, joined, previous, runs[runs.RACE_CODE != code]):
            self.assertEqual(list(zip(table.RACE_CODE, table.UMABAN)), expected)
            self.assertEqual(table.date.max(), through)
        self.assertTrue(history.groupby('KETTO_TOROKU_BANGO').size().eq(dry + wet).all())
        field = runs.loc[runs.RACE_CODE == code].copy()
        self.assertEqual(field.UMABAN.tolist(), list(NUMBERS))
        self.assertTrue(field.date.eq(day).all())
        self.assertTrue(field[['fin', 'soha', 'last3', 'r1', 'r4', 'g1', 'g4']].isna().all().all())
        self.assertIsNone(races.loc[code, 'lead'])
        self.assertTrue(pd.isna(races.loc[code, 'early3']))
        self.assertTrue(field.rating_pre.notna().all())
        self.assertGreater(field.rating_pre.iloc[0], field.rating_pre.iloc[-1])
        self.assertEqual(p2.starts.tolist(), [len(past)] * len(NUMBERS))
        self.assertEqual(field.rating_pre.tolist(), p2.rating_pre.tolist())
        self.assertEqual(field.bw_prior.tolist(), [450 + i for i in NUMBERS])
        field.attrs['race'] = races.loc[code]
        field.attrs['inputs'] = {'resultsThrough': races.attrs['resultsThrough']}
        pedigree = {h: dict(sire='1000000001', damSire='2000000001') for h in field.horse}
        fits, _ = track.history_inputs(code, field, races, runs, [], pedigree=pedigree)
        self.assertEqual(set(fits), {str(i) for i in NUMBERS})
        for i in NUMBERS:
            fit = fits[str(i)]
            self.assertEqual((fit['dryN'], fit['wetN']), (dry, wet))
            self.assertEqual(fit['sireN'], 5 if wet else 0)
            rides, first, finish = pace.jockey_stats(history, f'騎手{i}', day)
            self.assertEqual(rides, dry + wet)
            self.assertAlmostEqual(first, (i - 1) / 5)
            self.assertAlmostEqual(finish, (i - 1) / 5)
        return (runs, races.loc[[code]], ages, frame, history, joined, prior, features, previous, p2), fits

    def test_year_boundary(self):
        for case in CASES:
            with self.subTest(day=case[0]):
                empty, before = self.observe(*case, finished=False)
                populated, after = self.observe(*case, finished=True)
                for a, b in zip(empty, populated, strict=True):
                    pd.testing.assert_frame_equal(a, b, check_exact=True)
                self.assertEqual(before, after)
                runs, races, _, frame, history, *_ = empty
                print(case[0], '対象', len(races), '戦', len(runs) - len(frame), '頭',
                      '過去', frame.RACE_CODE.nunique(), '戦', len(frame), '行',
                      '良/重', (before['1']['dryN'], before['1']['wetN']),
                      '騎手別騎乗数', history.groupby('jockey').size().tolist(),
                      '締切', races.attrs['resultsThrough'])


if __name__ == '__main__':
    unittest.main()
