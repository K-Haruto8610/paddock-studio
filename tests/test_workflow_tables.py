"""K8 の日付境界と不足判定。CI では DB や pandas を使わない。"""
from contextlib import redirect_stderr, redirect_stdout
from importlib import import_module
from io import StringIO
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, 'scripts/v4')
# build_forecasts の先は制作機の設定を読む。静的な追跡の対象にせず、年境界の試験と同じく動的に読み込む。
ct = import_module('check_tables')


class SavedTables(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.codes = {'2026122606050711', '2026122706050811', '2026122709050812'}

    def run_check(self, actual, expected):
        with patch.object(ct, 'confirmed', return_value=expected) as db, patch.object(
                ct, 'table_ids', side_effect=lambda path, name, day: actual if name == 'transitions' else expected):
            status = ct.main(['--today', '2027-01-04', '--tables', 'example'])
        db.assert_called_once_with('20270104')
        return status

    def test_all_present_and_empty_db(self):
        self.assertEqual(self.run_check(self.codes, self.codes), 0)
        self.assertIn('最終日 20261227（2 戦）、計 3 戦', self.output.getvalue())
        self.assertEqual(self.run_check(set(), set()), 1)

    def test_stale_partial_and_swapped_ids(self):
        for actual in ({'2026122606050711'}, self.codes - {'2026122706050811'},
                       self.codes - {'2026122606050711'}, self.codes - {'2026122706050811'} | {'2026122706050801'}):
            with self.subTest(codes=actual):
                self.assertEqual(self.run_check(actual, self.codes), 1)
        self.assertIn('transitions 不足', self.output.getvalue())

    def test_date_required_before_db(self):
        with patch.object(ct, 'confirmed') as db:
            for argv in ([], ['--today', '2027-02-29'], ['--today', '2027-0104']):
                with self.assertRaises(SystemExit) as exc:
                    ct.main(argv)
                self.assertEqual(exc.exception.code, 2)
            db.assert_not_called()

    def test_only_prior_confirmed_races(self):
        mysql = MagicMock()
        cursor = mysql.connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [(code,) for code in self.codes]
        fake = {'pymysql': mysql, 'build_forecasts': SimpleNamespace(settings=SimpleNamespace(pymysql_kwargs={}))}
        with patch.dict(sys.modules, fake):
            self.assertEqual(ct.confirmed('20270101'), self.codes)
        sql, args = cursor.execute.call_args.args
        self.assertEqual(args, ('2026', '20270101'))
        self.assertIn('CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) < %s', sql)
        self.assertIn("KAKUTEI_CHAKUJUN BETWEEN '01' AND '18'", sql)

    def test_context_exclusive_year_and_cache(self):
        fake = {name: MagicMock() for name in ('pymysql', 'build_forecasts', 'pace_model', 'rating_index', 'numpy', 'pandas')}
        fake['build_forecasts'].settings.pymysql_kwargs = {}
        execute = fake['pymysql'].connect.return_value.cursor.return_value.__enter__.return_value.execute
        class AtQuery(Exception):
            pass
        execute.side_effect = AtQuery
        with patch.dict(sys.modules, fake), patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
            ci = import_module('context_index')
            with self.assertRaises(TypeError):
                ci.load_runs()
            with self.assertRaises(ValueError):
                ci.load_runs('20270229')
            with patch.object(Path, 'exists', return_value=True):
                fake['pandas'].read_pickle.return_value.attrs = {'before': '20261228'}
                with self.assertRaises(ValueError):
                    ci.load_runs('20270105')
            execute.assert_not_called()
            for exclusive, year in [('20270101', '2026'), ('20270105', '2027'), ('20280101', '2027')]:
                with self.assertRaises(AtQuery):
                    ci.load_runs(exclusive, refresh=True)
                sql, params = execute.call_args.args
                self.assertIn("KAISAI_NEN BETWEEN '2020' AND %s", sql)
                self.assertEqual(params, (year,))
