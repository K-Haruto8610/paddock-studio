"""JRA取得の範囲・時点・単位をネットワークなしで確認する。"""
from datetime import datetime
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, 'scripts')
import race_day as rd
import jra_track as jt

AT = datetime.fromisoformat('2026-12-27T14:30:11+09:00')
POST = AT.replace(hour=15, minute=40, second=0)
RACE = dict(date='20261227', venueCode='06', venue='中山', kai=5, nichi=8, raceNumber=6, surface='芝')
COND = dict(recordedAt=AT.isoformat(), postTime=POST.isoformat(), weather='小雨',
            sources={'races': {'retrievedAt': AT.isoformat()}})
DOC = dict(race=RACE, conditions=COND, raceId='2026122706050806')
WEEK = ('<h2>第5回中山競馬第8日<span>（2026年12月27日（日曜））</span></h2>'
        '<h2>週間情報</h2><table><div class="opt">12月27日（日曜）8時現在</div><thead><th></th>'
        + ''.join(f'<th>{18+i}日<span>（{w}曜）</span></th>' for i, w in enumerate('金土日月火水木金土日'))
        + '</thead><tr class="rain"><th>雨量（ミリメートル）</th>'
        + ''.join(f'<td>{v}</td>' for v in [0, 1, 0, 3, 0, 0, 21.5, 9, 0, 0]) + '</tr></table>')


def row(n, surface, status):
    link = f'<a href="/JRADB/accessS.html?CNAME=pw01sde010620260508{n:02}20261227/33">{status}</a>'
    return (f'<tr><th><img alt="{n}レース"></th><td class="time on"><strong>11時00分</strong></td>'
            f'<td><span class="course">{surface}</span><span class="dist">1,900<span>m</span></span></td>'
            f'<td class="result">{link}</td></tr>')


RACES = ('<table id="race_list"><tbody>' + row(1, 'ダート', '結果') + row(2, '障害', '結果')
         + row(3, '芝', '結果') + row(4, '芝', '未確定') + row(5, '芝', '速報')
         + row(6, '芝', '結果') + row(7, '芝', '結果') + '</tbody></table>')
HEADER = """<div id="race_result" class="mt20"><div>2026年12月27日（日曜） 5回中山8日</div>
発走時刻：<strong>11時00分</strong>
<div class="cell baba"><span>天候</span>晴<span>芝</span>稍重</div>
<img alt="3レース"><div class="cell category">3歳以上</div><div class="cell class">1勝クラス</div>
<span>コース：</span>1,900<span class="unit">メートル</span><span class="detail">（芝・右 外）</span>"""
FINISH = ('<table><thead><tr><th>推定上り</th></tr></thead><tbody>'
          + ''.join(f'<tr><td class="place">{r}</td><td class="num">{n}</td><td class="time">1:55.0</td>'
                    f'<td class="f_time">{l}</td></tr>' for n, (r, l) in enumerate(
                        [(1, 36.0), (1, 35.0), ('中止', ''), ('取消', ''), ('除外', '')], 1))
          + '</tbody></table><th>ハロンタイム</th><td>7.0' + ' - 12.0' * 9 + '</td><h2>払戻金</h2>')
PAGE = HEADER + FINISH


class InputTest(unittest.TestCase):
    def test_only_completed_prior_same_meeting_and_surface(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (directory / 'races.html').write_bytes(RACES.encode())
        (directory / 'cushion.html').write_bytes('<div id="rcA" title="中山">'.encode('cp932'))

        def reply(url, *, label, data, max_age):
            self.assertEqual(max_age, 0)
            if label == 'weekly':
                self.assertTrue(url.endswith('baba/index.html'))
                return WEEK.encode()
            self.assertEqual(label, 'prior03')
            self.assertTrue(url.endswith('/JRADB/accessS.html?CNAME=pw01sde0106202605080320261227/33'))
            return PAGE.encode()

        with patch.object(rd, 'now', return_value=AT), patch.object(rd.jra_client, 'fetch_bytes', side_effect=reply) as fetch:
            inputs = rd.track_input(DOC, directory)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(inputs['rain'], dict(asOf='2026-12-27T08:00:00+09:00', dailyMm=[3, 0, 0, 21.5, 9, 0, 0]))
        self.assertEqual(inputs['conditions']['weather'], '小雨')
        self.assertEqual([s['reason'] for s in inputs['skipped']], ['ダート', '障害', '未確定', '速報'])
        self.assertEqual(len(inputs['prior']), 1)
        r = inputs['prior'][0]
        self.assertEqual((r['raceId'], r['going'], r['className']), ('2026122706050803', '稍重', '1勝クラス'))
        self.assertEqual((r['winSec'], r['first3'], r['last3'], r['field']), (115.0, 37.0, 35.5, 2))
        self.assertTrue(r['first3Interpolated'] and r['final'])
        for source in inputs['sources'].values():
            self.assertEqual(hashlib.sha256((directory / source['file']).read_bytes()).hexdigest(), source['sha256'])

    def test_changed_wrong_races(self):
        for old, new in [('11時', '15時'), ('080320261227', '080620261227'), ('080320261227', '080320261226'),
                         ('3レース', '2レース'), ('3レース', '8レース'), ('結果', '不明')]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                jt.earlier(RACES.replace(old, new), RACE, AT, POST)

    def test_no_fabricated_missing_results(self):
        candidate = jt.earlier(RACES, RACE, AT, POST)[0][0]
        confirmed = dict(candidate, status='確定')
        self.assertIsNone(jt.result(HEADER + '<h2>払戻金</h2>', RACE, confirmed, AT))
        with self.assertRaises(ValueError):
            jt.result(HEADER, RACE, confirmed, AT)
        for old, new in [('中山', '京都'), ('3レース', '6レース'), ('1,900', '2,000'), ('11時', '10時'),
                         ('芝', 'ダート'), ('36.0', ''), ('1:55.0', '1:55.1'), ('ハロンタイム', '未発表'),
                         ('12.0', '11.8'), ('払戻金', '未確定')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                jt.result(PAGE.replace(old, new, 1), RACE, candidate, AT)
        even = PAGE.replace('1,900', '2,000').replace('7.0', '12.0').replace('1:55.0', '2:00.0')
        r = jt.result(even, RACE, dict(candidate, distance=2000), AT)
        self.assertEqual(r['first3'], 36.0)
        self.assertFalse(r['first3Interpolated'])

    def test_weekly_date_venue_and_missing(self):
        for old, new in [('中山', '京都'), ('2026年', '2025年'), ('8時現在', '17時現在'), ('21.5', '-'),
                         ('21.5', 'NaN'), ('21日', '22日'), ('27日（日曜）8時', '26日（土曜）8時')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                jt.rainfall(WEEK.replace(old, new), RACE, AT)
