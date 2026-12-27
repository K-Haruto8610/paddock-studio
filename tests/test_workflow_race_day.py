"""Offline coverage of the regular forecast command, including AI-only meetings."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, 'scripts')
import publish_race as pub
import race_day as day
sys.path.insert(0, 'scripts/v4')
from pair_metrics import latest_pair
from tahara_pair import freeze
import regime_trials as rt

CODE = '2026122009050611'
AT = datetime.fromisoformat('2026-12-20T13:00:00+09:00')
CARD = """<div id="syutsuba"><div class="cell date">2026年12月20日（日曜） 5回阪神6日</div>
発走時刻：<strong>15時40分</strong>
<div class="cell baba"><span>天候</span><span>雨</span><span>芝</span><span>稍重</span></div>
<img alt="11レース"><span class="race_name">朝日杯フューチュリティステークス<span class="grade_icon"><img src="icon_grade_g1.png">
<span>コース：</span>1,600<span class="unit">メートル</span><span class="detail">（芝・右 外）</span>
<thead><div class="cell baba">天候 晴 芝 良</div>"""
PART = '<div id="rcB" title="阪神"><div class="unit"><div class="time">12月20日（日曜）{}時30分</div>{}</div></div>'
SURFACE = '<div class="{}"><span class="mg">{}</span><span class="m4c">{}</span></div>'
WEEK = ('<h2>第5回阪神競馬第6日<span>（2026年12月20日（日曜））</span></h2>'
        '<h2>週間情報</h2><table><div class="opt">12月20日（日曜）8時現在</div><thead><th></th>'
        + ''.join(f'<th>{14+i}日（{w}曜）</th>' for i, w in enumerate('月火水木金土日'))
        + '</thead><tr class="rain"><th>雨量（ミリメートル）</th>' + '<td>0.0</td>'*7 + '</tr></table>')
LIST = ('<table id="race_list"><tbody>'
        + ''.join(f'<tr><th><img alt="{n}レース"></th><td class="result">未確定</td></tr>' for n in range(1, 13))
        + '</tbody></table>')


def card(code):
    return json.loads((ROOT / 'data/entries' / (code + '.json')).read_bytes())


class RaceDayTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / 'outputs/release' / CODE
        self.archive = self.root / 'outputs/tahara-pairs' / CODE
        self.path = self.root / 'data/entries' / (CODE + '.json')
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(day.encode(dict(card(CODE), conditions={'going': '良', 'weather': '晴'})))
        self.docs = {
            'meetings': """<a onclick="doAction('/JRADB/accessD.html','pw01drl00092026050620261220/B5')">阪神</a>""",
            'races': '<a href="/JRADB/accessD.html?CNAME=pw01dde0109202605061120261220/A0">' + LIST,
            'weekly': WEEK,
            'card': CARD,
            'cushion': PART.format(7, '<div class="cushion">9.0</div>'),
            'moist': PART.format(5, SURFACE.format('turf', 12.7, 13.7) + SURFACE.format('dirt', 7.4, 6.8))}
        self.enterContext(patch.object(pub, 'ROOT', self.root))
        self.clock = self.enterContext(patch.object(day, 'now', return_value=AT))
        self.fetch = self.enterContext(patch.object(day.jra_client, 'fetch_bytes', side_effect=self.response))
        self.run = self.enterContext(patch.object(pub, 'run', side_effect=self.command))

    def response(self, url, *, label, data, max_age):
        self.assertEqual(max_age, 0)
        if label == 'card':
            self.assertTrue(url.endswith('pw01dde0109202605061120261220/A0'))
        if label == 'weekly':
            self.assertTrue(url.endswith('/keiba/baba/index2.html'))
        return self.docs[label].encode('cp932' if label in ('moist', 'cushion') else 'utf-8')

    def command(self, python, *args):
        if 'scripts/v4/c_card.py' in args:
            out = Path(args[args.index('--out') + 1])
            out.mkdir()
            going = args[args.index('--going') + 1]
            snap = json.loads(self.path.read_bytes())
            track = Path(args[args.index('--track-input') + 1])
            inputs = json.loads(track.read_bytes())
            self.assertEqual(inputs['conditions'], snap['conditions'])
            self.assertEqual(inputs['prior'], [])
            self.assertEqual(len(inputs['skipped']), 10)
            digest = hashlib.sha256(track.read_bytes()).hexdigest()
            estimate = day.encode(dict(inputSHA256=digest, raceId=CODE, recordedAt=inputs['recordedAt']))
            track.with_name('track-estimate.json').write_bytes(estimate)
            self.assertEqual(snap['conditions']['going'], going)
            self.assertEqual(going, '稍重')
            data = {CODE: {'v4': {'inputs': {'going': going}}}}
            (out / 'pace_forecasts.json').write_bytes(day.encode({'races': data}))
            (out / 'forecasts.json').write_bytes(day.encode({'races': [{'id': CODE}]}))
            if '--tahara-pair' in args:
                stage = Path(args[args.index('--tahara-stage') + 1])
                self.assertNotEqual(stage, self.archive.parent)
                pair = dict(schema='paddock.tahara-pair/v1', race=CODE, createdAt=day.now().isoformat(),
                            postTime=snap['conditions']['postTime'],
                            inputs=dict(samples=1000, seed=42, resultsThrough='20261213'))
                files = {f'{key}/{p.name}': p.read_bytes() for p in out.iterdir() for key in ('ai', 'tahara25')}
                files['entries.json'] = self.path.read_bytes()
                self.pending = freeze(stage, pair, files)
            names = {str(h['number']): h['name'] for h in snap['horses'] if h['status'] == 'entered'}
            nums = list(map(int, names))
            gap = [i/4 for i in range(len(nums))]
            cells = [dict(horse=n, pace=p, probability=1/(3*len(nums)), samples=int(n == nums[0] and p == 'medium'))
                     for n in nums for p in rt.PACES]
            res = dict(code=CODE, K=1, nums=nums, marks=[200, 400, 600, 800], T=[[48 + x for x in gap]],
                       lead=[[12, 24, 36, 48]], gap={'c3': [gap]}, lane={'c3': [[0]*len(nums)]},
                       mark_gap={m: [gap] for m in [200, 400, 600, 800]})
            trial = rt.capture(res, [1], cells, dict(samples=1, seed=42, cuts=[35, 37]), corners={3: 'c3'}, names=names)
            trial['trackSummary'] = dict(inputSHA256=digest, estimateSHA256=hashlib.sha256(estimate).hexdigest(),
                                         horses={str(n): dict(fatigue=0., accelerationLossSec=0., effectSec=0.)
                                                 for n in nums})
            trial['sha256'] = rt._digest(trial)
            rt.write(trial, out / 'regime-trials', {name: (out / name).read_bytes() for name in rt.FILES})

    def board(self):
        board = self.root / 'data/tahara' / self.path.name
        board.parent.mkdir()
        board.write_bytes(day.encode({'postTime': '2026-12-20T15:40:00+09:00'}))

    def test_ai_then_board_retain_both_snapshots(self):
        pub.build(CODE, self.work)
        self.assertNotIn('--tahara-pair', self.run.call_args.args)
        first = json.loads((self.work / 'conditions.json').read_bytes())['conditions']
        self.assertEqual(first['weather'], '雨')
        self.assertEqual(first['going'], '稍重')
        self.assertEqual(first['turfCushion']['value'], 9.0)
        self.assertEqual(first['moisturePercent']['turf']['goal'], 12.7)
        self.assertEqual(first['moisturePercent']['dirt']['corner4'], 6.8)
        path = self.root / first['archive']
        for meta in first['sources'].values():
            self.assertEqual(hashlib.sha256((path / meta['file']).read_bytes()).hexdigest(), meta['sha256'])
        for file in ('forecasts.json', 'pace_forecasts.json'):
            self.assertEqual((self.work / 'v4' / file).read_bytes(), (path / file).read_bytes())
        self.assertEqual((self.work / 'v4/regime-trials' / self.path.name).read_bytes(), (path / 'regime-trials.json').read_bytes())
        self.board()
        self.clock.return_value += timedelta(minutes=1)
        self.docs['card'] = CARD.replace('雨', '小雨')
        pub.build(CODE, self.work)
        self.assertIn('--tahara-pair', self.run.call_args.args)
        self.assertEqual(latest_pair(self.archive)['createdAt'], self.clock.return_value.isoformat())
        self.assertFalse(self.pending.exists())
        current = json.loads(self.path.read_bytes())['conditions']
        self.assertNotEqual(first['archive'], current['archive'])
        self.assertEqual((self.work / 'v4/regime-trials' / self.path.name).read_bytes(),
                         (self.root / current['archive'] / 'regime-trials.json').read_bytes())
        self.assertEqual(current['weather'], '小雨')
        self.assertEqual(first, json.loads((path / 'entries.json').read_bytes())['conditions'])
        self.assertEqual(self.fetch.call_count, 12)

    def test_track_file_changed_after_calculation(self):
        def changed(*cmd):
            self.command(*cmd)
            if '--track-input' in cmd:
                Path(cmd[cmd.index('--track-input') + 1]).write_bytes(b'{}')
        self.run.side_effect = changed
        with self.assertRaisesRegex(ValueError, '馬場推定入力'):
            pub.build(CODE, self.work)
        self.assertFalse(self.work.exists())

    def test_track_originals_and_estimate_are_bound(self):
        pub.build(CODE, self.work)
        record = json.loads((self.work / 'conditions.json').read_bytes())
        directory = self.root / record['conditions']['archive']
        data = json.loads((directory / 'regime-trials.json').read_bytes())
        for name in ('races.html', 'weekly.html', 'moist.html', 'track-estimate.json'):
            path = directory / name
            before = path.read_bytes()
            path.write_bytes(before + b' ')
            with self.subTest(name=name), self.assertRaises(ValueError):
                day.verify_track(directory, record, data)
            path.write_bytes(before)
        with self.assertRaises(ValueError):
            day.verify_track(directory, record, dict(data, trackSummary={}))

    def test_mismatched_trial_source_cannot_replace_release(self):
        self.work.mkdir(parents=True)
        kept = self.work / 'previous'
        kept.write_bytes(b'old')

        def changed(*cmd):
            self.command(*cmd)
            if 'scripts/v4/c_card.py' in cmd:
                path = Path(cmd[cmd.index('--out') + 1]) / 'forecasts.json'
                path.write_bytes(path.read_bytes() + b' ')

        self.run.side_effect = changed
        with self.assertRaisesRegex(ValueError, '展開試行の保存元'):
            pub.build(CODE, self.work)
        self.assertEqual(kept.read_bytes(), b'old')

    def test_refuse_wrong_or_unannounced_card_and_closed_race(self):
        for a, b in [('阪神', '京都'), ('2026年', '2025年'), ('11レース', '10レース'),
                     ('雨', ''), ('稍重', '未発表'), ('芝', 'ダート'), ('15時40分', '13時00分'),
                     ('1,600', '1,800'), ('朝日杯', '京都')]:
            with self.subTest(key=a), self.assertRaises(ValueError):
                day.read_card(CARD.replace(a, b), card(CODE), AT)

    def test_dirt_going(self):
        dirt = CARD.replace('5回阪神6日', '4回中京2日').replace('20日', '6日').replace('芝', 'ダート')
        dirt = dirt.replace('右 外', '左').replace('1,600', '1,800').replace('朝日杯フューチュリティステークス', 'チャンピオンズカップ')
        self.assertEqual(day.read_card(dirt, card('2026120607040211'), AT.replace(day=6))[:2], ('雨', '稍重'))

    def test_failed_fetch_keeps_card_and_release(self):
        self.work.mkdir(parents=True)
        kept = self.work / 'previous'
        kept.write_bytes(b'old')
        before = self.path.read_bytes()
        for k in self.docs:
            with self.subTest(label=k), patch.dict(self.docs, {k: '未発表'}), self.assertRaises(ValueError):
                pub.build(CODE, self.work)
        self.fetch.side_effect = OSError('offline')
        with self.assertRaises(OSError):
            pub.build(CODE, self.work)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(kept.read_bytes(), b'old')
        self.run.assert_not_called()

    def test_late_finish_or_changed_card_cannot_replace_the_release(self):
        self.work.mkdir(parents=True)
        kept = self.work / 'previous'
        kept.write_bytes(b'old')

        def late(*cmd):
            self.command(*cmd)
            if 'scripts/v4/c_card.py' in cmd:
                self.clock.return_value = AT.replace(hour=15, minute=40)

        def changed(*cmd):
            self.command(*cmd)
            if 'scripts/v4/c_card.py' in cmd:
                self.path.write_bytes(b'{}')

        for run in (late, changed):
            self.run.side_effect = run
            with self.assertRaises(ValueError):
                pub.build(CODE, self.work)
            self.assertEqual(kept.read_bytes(), b'old')
            self.assertFalse((self.work / 'v4').exists())
            self.clock.return_value = AT + timedelta(minutes=5)

    def test_other_date_no_network(self):
        self.run.side_effect = None
        for shift in (-1, 1):
            self.clock.return_value = AT + timedelta(days=shift)
            pub.build(CODE, self.work)
        self.fetch.assert_not_called()

    def test_explicit_exclusion_only_allows_ai_without_pair(self):
        self.board()

        def no_pair(*cmd):
            if 'scripts/v4/c_card.py' not in cmd:
                return
            self.command(*cmd[:cmd.index('--tahara-pair')])
            if excluded:
                folder = Path(cmd[cmd.index('--tahara-stage') + 1]) / CODE
                folder.mkdir(parents=True)
                (folder / 'ai-only').touch()

        self.run.side_effect = no_pair
        excluded = False
        with self.assertRaisesRegex(ValueError, '比較記録が 0 件'):
            pub.build(CODE, self.work)
        self.assertFalse(self.work.exists())
        self.clock.return_value += timedelta(minutes=1)
        excluded = True
        pub.build(CODE, self.work)
        self.assertTrue((self.work / 'v4/forecasts.json').is_file())
        self.assertFalse(self.archive.exists())

    def test_failed_pair_is_never_scored(self):
        self.board()
        pub.build(CODE, self.work)
        previous = latest_pair(self.archive)
        old = (self.work / 'conditions.json').read_bytes()
        for reason in ('late', 'card', 'pair', 'rename'):
            self.clock.return_value += timedelta(minutes=1)
            start = self.clock.return_value

            def interrupt(*cmd):
                self.command(*cmd)
                if 'scripts/v4/c_card.py' not in cmd:
                    return
                if reason == 'late':
                    self.clock.return_value = AT.replace(hour=15, minute=40)
                elif reason == 'card':
                    snap = json.loads(self.path.read_bytes())
                    snap['conditions']['weather'] = '晴'
                    self.path.write_bytes(day.encode(snap))
                elif reason == 'pair':
                    (self.pending.parent / 'entries.json').write_bytes(b'{}')

            rename = Path.rename

            def move(path, dest):
                if reason == 'rename' and dest.parent == self.archive:
                    raise OSError('cannot archive pair')
                return rename(path, dest)

            self.run.side_effect = interrupt
            with self.subTest(reason=reason), patch.object(Path, 'rename', move), self.assertRaises(
                    OSError if reason == 'rename' else ValueError):
                pub.build(CODE, self.work)
            self.clock.return_value = start
            self.assertTrue(self.pending.is_file())
            self.assertEqual(latest_pair(self.archive), previous)
            self.assertEqual((self.work / 'conditions.json').read_bytes(), old)
