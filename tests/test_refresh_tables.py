"""K6 の日付制限、固定資産と完成印。DB と制作機のファイルを使わない。"""
from contextlib import redirect_stderr
from importlib import import_module
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, 'scripts/v4')
# test_workflow_tables と同じく、DB 読み込みは呼ばない。
rt = import_module('refresh_tables')


class TestRefresh(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.saved = self.root / 'saved' / 'v4'
        self.saved.mkdir(parents=True)
        fixture = self.saved / 'scale'
        fixture.write_bytes(b'fixed')
        self.enterContext(patch.object(rt, 'FROZEN', self.saved))
        self.enterContext(patch.object(rt, 'SOURCES', {'scale': rt.digest(fixture)}))
        self.dest = self.root / 'new'
        self.marker = self.dest / 'complete.json'

    def test_cli_and_through(self):
        with redirect_stderr(StringIO()), patch.object(rt, 'refresh') as call:
            for argv in ([], ['--out', 'x'], ['--through', '2026-12-27']):
                with self.assertRaises(SystemExit):
                    rt.main(argv)
            call.assert_not_called()
        self.assertEqual(rt.exclusive('2026-12-31'), '20270101')
        self.assertEqual(rt.exclusive('20280228'), '20280229')
        self.assertEqual(rt.exclusive('2025-05-31'), rt.CUT)
        for invalid in ('2025-05-30', '20260229', '2026-1227', ''):
            with self.assertRaises(ValueError):
                rt.exclusive(invalid)

    def test_database_day_bound(self):
        text = ('SELECT r.RACE_CODE FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE) '
                'WHERE r.KAISAI_NEN <= %s ORDER BY r.RACE_CODE')
        q, params = rt.dated_select(text, ('2026',), '20270101')
        self.assertEqual(params, ('2026', '20270101'))
        self.assertIn('AND CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) < %s ORDER BY r.RACE_CODE', q)
        for query, args in ((text, ('2027',)), ('SHOW TABLES', ()), (text.split('ORDER BY')[0], ('2026',))):
            with self.assertRaises(ValueError):
                rt.dated_select(query, args, '20270101')

    def test_binding_restored_even_on_failure(self):
        obj = SimpleNamespace(out='original')
        with self.assertRaises(RuntimeError):
            with rt.binding(obj, out='other'):
                self.assertEqual(obj.out, 'other')
                raise RuntimeError('synthetic')
        self.assertEqual(obj.out, 'original')

    def test_production_overwrite_and_source_drift(self):
        with patch.object(rt, 'build') as build:
            with self.assertRaises(ValueError):
                rt.refresh('20261227', self.saved.parent / 'new')
            with self.assertRaises(FileExistsError):
                rt.refresh('20261227', self.root)
            (self.saved / 'scale').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                rt.refresh('20261227', self.dest)
            build.assert_not_called()
            self.assertFalse(self.dest.exists())

    def make_files(self, folder, before):
        self.assertEqual(before, '20261228')
        self.assertFalse(self.marker.exists())
        for name in rt.FILES:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode('ascii'))
        return dict(base=dict(last='20261227'))

    def test_aborted_run_cannot_be_reused(self):
        with patch.object(rt, 'build', side_effect=RuntimeError('途中失敗')), patch.object(rt.check_tables, 'check') as check:
            with self.assertRaises(RuntimeError):
                rt.refresh('20261227', self.dest)
            check.assert_not_called()
            self.assertFalse(self.marker.exists())
            with self.assertRaises(FileExistsError):
                rt.refresh('20261227', self.dest)

    def test_check_failed_or_file_missing(self):
        with patch.object(rt, 'build', side_effect=self.make_files), patch.object(rt.check_tables, 'check', return_value=1):
            with self.assertRaises(ValueError):
                rt.refresh('20261227', self.dest)
            self.assertFalse(self.marker.exists())
        with patch.object(rt, 'build', return_value={}), patch.object(rt.check_tables, 'check', return_value=0):
            with self.assertRaises(FileNotFoundError):
                rt.refresh('20261227', self.root / 'missing')
            self.assertFalse((self.root / 'missing/complete.json').exists())

    def test_changed_during_build(self):
        def change(folder, before):
            result = self.make_files(folder, before)
            (self.saved / 'scale').write_bytes(b'changed')
            return result
        with patch.object(rt, 'build', side_effect=change), patch.object(rt.check_tables, 'check', return_value=0):
            with self.assertRaises(ValueError):
                rt.refresh('20261227', self.dest)
            self.assertFalse(self.marker.exists())

    def test_complete_after_check(self):
        def check(day, folder):
            self.assertFalse(self.marker.exists())
            self.assertEqual((day, folder), ('20261228', self.dest / 'v4'))
            return 0
        with patch.object(rt, 'build', side_effect=self.make_files), patch.object(rt.check_tables, 'check', side_effect=check):
            record = rt.refresh('2026-12-27', self.dest)
        self.assertEqual(json.loads(self.marker.read_bytes()), record)
        self.assertEqual(record['files'], {name: rt.digest(self.dest / name) for name in rt.FILES})
        self.assertEqual(record['sources'], rt.SOURCES)
        self.assertFalse(self.marker.with_suffix('.tmp').exists())


if __name__ == '__main__':
    unittest.main()
