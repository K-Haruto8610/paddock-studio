"""K0 の CI 検査。外部ライブラリや DB なしで、公式の引数・実際の SQL と日付境界を通す。"""
from datetime import date
from importlib import import_module
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, 'scripts')
import forecast_dates as dates
import publish_race


# D、D+1、採用する日（同日別レースと翌日も別途混ぜる）
CASES = (
    ('20270101', '20270102', ('20261227', '20261231')),
    ('20270105', '20270106', ('20261227', '20261231', '20270104')),
    ('20271231', '20280101', ('20271230',)),
    ('20280101', '20280102', ('20271230', '20271231')),
)


class ForecastDates(unittest.TestCase):
    def test_official_commands(self):
        for day, exclusive, _ in CASES:
            with self.subTest(day=day), TemporaryDirectory() as folder:
                code = day + '06010111'
                card = Path(folder) / 'entries.json'
                card.write_text(json.dumps({'raceId': code, 'race': {'date': day}}), encoding='utf-8')
                with patch.object(publish_race, 'has_headroom', return_value=False), patch.object(publish_race, 'run') as run:
                    publish_race.generate(code, Path(folder) / 'run', [], card, None)
                _, forecast, pace, v4 = [call.args for call in run.call_args_list]
                for cmd in (forecast, pace):
                    self.assertEqual(cmd[cmd.index('--race') + 1], code)
                    self.assertEqual(cmd[cmd.index('--today') + 1], date.fromisoformat(day).isoformat())
                self.assertEqual(v4[v4.index('--today') + 1], exclusive)
                self.assertIn('--blank-results', v4)
                self.assertEqual(v4[v4.index('--v20-pace') + 1], pace[-1])
                self.assertEqual(v4[v4.index('--forecasts') + 1], forecast[-1])

    def test_selection(self):
        for day, exclusive, past in CASES:
            with self.subTest(day=day):
                code = day + '06010111'
                self.assertEqual(dates.card_day(exclusive), day)
                dates.check_card(code, day, exclusive)
                runners = range(1, 7)
                history = {(d + '06010111', n) for d in past for n in runners}
                target = {(code, n) for n in runners}
                mixed = history | target | {(d + '06010110', n) for d in (day, exclusive) for n in runners}
                self.assertEqual({r for r in mixed if dates.history_mask(r[0][:8], day)}, history)
                self.assertEqual({r for r in mixed if dates.card_mask(r[0][:8], r[0] == code, day)}, history | target)
                with self.assertRaises(ValueError):
                    dates.check_card(code, day, day)
                with self.assertRaises(ValueError):
                    dates.check_card(code, past[-1], exclusive)

    def test_missing_invalid_and_mismatched_dates(self):
        for fn in (dates.year_for, dates.card_day, dates.race_day, dates.check_card):
            with self.assertRaises(TypeError):
                fn()
        for bad in (None, '', '2026', '2027-1-01', '20270229', '20270102', '2027-W01-1'):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                dates.race_day('2027010106010111', bad)
        self.assertEqual(dates.card_day('20280301'), '20280229')


class AtQuery(Exception):
    """実際に DB へ送る直前で打ち切る。"""


class QueryYears(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scripts = Path(__file__).resolve().parents[1] / 'scripts'
        # モデルの読込み・推論は制作機側の担当。ここでは各関数の最初の SELECT まで実行する。
        fake = {name: MagicMock() for name in (
            'numpy', 'pandas', 'lightgbm', 'pymysql', 'diagnose_margins', 'courses',
            'c_common', 'figure_b2', 'figure_index', 'pace_expect', 'simulator', 'transitions')}
        fake['backend.config'] = SimpleNamespace(settings=SimpleNamespace(pymysql_kwargs={}))
        cls.enterClassContext(patch.dict(sys.modules, fake))
        cls.enterClassContext(patch.object(sys, 'path', [str(scripts / 'v4'), str(scripts), *sys.path]))
        with patch.object(sys, 'stdout'):
            cls.card = import_module('c_card')
            cls.pace = import_module('pace_model')
            cls.build = import_module('build_forecasts')
        cls.execute = fake['pymysql'].connect.return_value.cursor.return_value.__enter__.return_value.execute
        cls.execute.side_effect = AtQuery

    def test_six_queries(self):
        for day, exclusive, _ in CASES:
            code = day + '06010111'
            for fn, args in (
                    (self.build.main, ()), (self.pace.main, ()), (self.pace.load_history, (day,)),
                    (self.card.ri.load_runs, (day,)), (self.card.ri.load_card_runs, (exclusive,)),
                    (self.card.dd.load, (exclusive,)), (self.card.age_groups, (day,))):
                with self.subTest(day=day, function=fn.__module__ + '.' + fn.__name__):
                    self.execute.reset_mock()
                    with patch.object(sys, 'argv', ['test', '--race', code, '--today', day]), self.assertRaises(AtQuery):
                        fn(*args)
                    self.execute.assert_called_once()
                    sql, params = self.execute.call_args.args
                    self.assertIn("KAISAI_NEN BETWEEN '2020' AND %s", sql)
                    self.assertEqual(params, (day[:4],))

    def test_reject_before_db(self):
        self.execute.reset_mock()
        for main in (self.build.main, self.pace.main):
            for options in ([], ['--today', '2027-01-02']):
                with patch.object(sys, 'argv', ['test', '--race', '2027010106010111', *options]), self.assertRaises(ValueError):
                    main()
        for fn in (self.pace.load_frame, self.pace.load_history, self.card.ri.load_runs,
                   self.card.ri.load_card_runs, self.card.dd.load, self.card.age_groups):
            with self.assertRaises(TypeError):
                fn()
        with self.assertRaises(ValueError):
            self.card.run_tables('20270101', ['2027010106010111'], [], {'2027010106010111': '良'})
        self.execute.assert_not_called()
