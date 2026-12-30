from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
import importlib.util
import hashlib
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forecast_report as report
import official_forecast as official


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(report.STUDIO / 'scripts/v4'))
        fixture = report.STUDIO / 'tests/test_workflow_regime_trials.py'
        spec = importlib.util.spec_from_file_location('fixture', fixture)
        cls.fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.fixture)

    def setUp(self):
        self.data = self.fixture.example()
        self.race = dict(id=self.data['race'], name='テスト</script>', venue='東京',
                         distance=1300, surface='芝',
                         horses=[dict(number=n, name=self.data['names'][str(n)]) for n in self.data['nums']])

    def test_distributions_and_empty_group(self):
        tables = report.compact_tables(self.data)
        self.assertEqual(tables['*/*']['n'], 6)
        self.assertEqual(tables['*/2']['n'], 4)
        self.assertEqual(tables['1-fast/*']['n'], 3)
        self.assertNotIn('1-fast/9', tables)
        s = tables['1-fast/2']
        self.assertEqual(s['n'], 2)
        self.assertEqual(s['ranks'][7], [0, 1, 1, 0, 0, 0])
        self.assertIn([4, 7, 0, 2, 2], s['pairs'])

    def test_script_encoding_and_matching(self):
        html = report.render(self.data, self.race, notice='検査')
        self.assertNotIn('テスト</script>', html)
        self.assertIn(r'テスト\u003c/script>', html)
        self.race['horses'][1]['name'] = '別の馬'
        with self.assertRaises(ValueError):
            report.render(self.data, self.race, notice='検査')

    def test_correspondence(self):
        code = self.data['race']
        saved = Path('outputs/race-conditions') / code / '20261215T130011'
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'paddock-studio'
            work = root / 'outputs/release' / code
            copy = root / saved
            copy.mkdir(parents=True)
            files = {'forecasts.json': json.dumps({'races':[self.race]}).encode(), 'pace_forecasts.json': b'{}'}
            for name, value in files.items():
                (copy / name).write_bytes(value)
            directory = work / 'v4/regime-trials'
            report.regime_trials.write(self.data, directory, files)
            source = copy / 'regime-trials.json'
            source.write_bytes((directory / (code+'.json')).read_bytes())
            (work / 'conditions.json').write_text(json.dumps(dict(raceId=code, conditions={
                'archive':saved.as_posix(), 'recordedAt':'2026-12-15T13:00:11+09:00'})))
            report.official_report(root, code)
            output = Path(tmp) / 'work/展開別集計' / code / (saved.name+'.html')
            self.assertTrue(output.is_file())
            (copy/'pace_forecasts.json').write_bytes(b'{"other":1}')
            with self.assertRaises(ValueError):
                report.official_report(root, code)
            source.write_bytes(b'{}')
            with self.assertRaises(ValueError):
                report.official_report(root, code)

    def test_dispatch_and_date_guard(self):
        code = self.data['race']
        with (patch.object(official.subprocess, 'run') as call,
              patch.object(official, 'official_report') as make_report,
              patch.object(official, 'datetime') as clock,
              patch.object(sys, 'argv', ['official_forecast.py', code])):
            clock.now.return_value.strftime.return_value = code[:8]
            official.main()
            call.assert_called_once_with(
                [sys.executable, '-B', '-X', 'utf8', 'scripts/publish_race.py', code], cwd=report.STUDIO, check=True)
            make_report.assert_called_once_with(report.STUDIO, code)
            for args in (['1999010105010101'], [code, '--apply'], [code, '--replace']):
                with patch.object(sys, 'argv', ['official_forecast.py', *args]), self.assertRaises(SystemExit):
                    official.main()
            call.assert_called_once()
            make_report.assert_called_once()

    def test_partial_merge_does_not_downgrade(self):
        with TemporaryDirectory() as tmp:
            tree = Path(tmp)
            v4 = tree / 'scripts/v4'
            v4.mkdir(parents=True)
            for name in ('wet_family', 'wet_fit', 'track_load', 'simulator', 'regime_card', 'regime_trials', 'c_card'):
                (v4 / f'{name}.py').touch()
            (v4.parent / 'jra_track.py').touch()
            (v4.parent / 'publish_race.py').write_text('--track-input')
            with self.assertRaises(FileNotFoundError):
                official.check_installation(tree)
            (v4 / 'c_card.py').write_text('--track-input')
            official.check_installation(tree)
            (v4 / 'wet_family.py').unlink()
            with self.assertRaises(FileNotFoundError):
                official.check_installation(tree)

    def test_aptitude_table(self):
        data = self.data
        horses = {n:dict(dryN=1, wetN=0, sensitivity=-.01) for n in data['names']}
        self.assertEqual(report.aptitude_table(data, horses), '')
        first = str(data['nums'][0])
        horses[first]['method'] = 'wet-fit/v1'
        with self.assertRaises(ValueError):
            report.aptitude_table(data, horses)
        for h in horses.values():
            h.update(method='wet-fit/v1', styleN=1, accelN=1, peerN=300, stylePrior=.012,
                     accelPrior=-.032, familyPrior=0., sireName='<丸>', sireN=0, damSireN=0,
                     damSireName=None, damSire=None, prior=-.02)
        table = report.aptitude_table(data, horses)
        self.assertIn('道悪適性の根拠', table)
        self.assertIn('+0.012', table)
        self.assertIn('&lt;丸&gt;（0頭）', table)
        self.assertNotIn('<丸>', table)
        self.assertIn('登録不明', table)
        for h in horses.values():
            h.update(peerN=15, prior=0., sensitivity=0.)
        self.assertNotIn('+0.012', report.aptitude_table(data, horses))

    def test_track_inputs_must_match_same_trials(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = self.data
            self.assertEqual(report.track_details(data, folder), '')
            stamp = '2026-12-15T13:00:00+09:00'
            inputs = dict(schema='paddock.track-input/v1', raceId=data['race'], recordedAt=stamp,
                          prior=[], race={'surface':'芝'}, rain=dict(asOf=stamp, dailyMm=[0]*7),
                          conditions=dict(weather='雨', going='稍重', recordedAt=stamp,
                              turfCushion=dict(value=9.0, measuredAt=stamp),
                              moisturePercent=dict(measuredAt=stamp, turf=dict(goal=14., corner4=15.))))
            source = folder / 'track-input.json'
            source.write_bytes(json.dumps(inputs).encode())
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            stats = dict(schema='paddock.track-estimate/v1', raceId=data['race'], recordedAt=stamp,
                         inputSHA256=digest, load=.5, offsetSec600=.15, prior=[],
                         horses={n:dict(dryN=2, wetN=1, sensitivity=-.1) for n in data['names']})
            path = folder / 'track-estimate.json'
            path.write_bytes(json.dumps(stats).encode())
            data['trackSummary'] = dict(inputSHA256=digest, estimateSHA256=hashlib.sha256(path.read_bytes()).hexdigest(),
                horses={n:dict(fatigue=.2, accelerationLossSec=.1, effectSec=.03) for n in data['names']})
            data['names'][str(data['nums'][0])] = '<img src=x>'
            panel = report.track_details(data, folder)
            self.assertIn('先行レース 0件', panel)
            self.assertIn('0.15秒', panel)
            self.assertIn('序盤の時計区分が決まった後', panel)
            data['trackSummary']['motionVersion'] = 1
            updated = report.track_details(data, folder)
            self.assertIn('発馬から各馬の希望速度', updated)
            self.assertIn('個別の補正（秒換算）', updated)
            self.assertIn('走破秒には加算しません', updated)
            self.assertNotIn('走破秒には加算しません', panel)
            for version in (99, True, 1.0):
                data['trackSummary']['motionVersion'] = version
                with self.assertRaises(ValueError):
                    report.track_details(data, folder)
            del data['trackSummary']['motionVersion']
            self.assertNotIn('<img', panel)
            for item in (source, path):
                before = item.read_bytes()
                item.write_bytes(before+b' ')
                with self.assertRaises(ValueError):
                    report.track_details(data, folder)
                item.write_bytes(before)


if __name__ == '__main__':
    unittest.main()
