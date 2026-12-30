"""発走前の馬場資料。JRAの同開催の週間表と、出馬表から辿れる先行確定結果だけを読む。"""
from datetime import datetime, timedelta
from statistics import median
import re

import jra_card as card

SCHEMA = 'paddock.track-input/v1'


def one(pattern, page, label):
    values = re.findall(pattern, page, re.S)
    if len(values) != 1:
        raise ValueError(f'JRA {label}が{len(values)}件あります')
    return values[0]


def weekly_path(cushion, venue):
    # index の順は開催場で変わる。馬場測定ページで特定した場IDを見出しとも照合する。
    key = one(r'<div id="rc([ABC])" title="' + re.escape(venue) + '"', cushion, '開催場')
    return {'A': 'index.html', 'B': 'index2.html', 'C': 'index3.html'}[key]


def rainfall(page, race, at):
    """当日欄は週間表の発表時刻まで。取得時刻までの雨量とはみなさない。"""
    day = f'{at.month}月{at.day}日（{"月火水木金土日"[at.weekday()]}曜）'
    title = f'第{race["kai"]}回{race["venue"]}競馬第{race["nichi"]}日'
    header = one(r'<h2>(第[^<]*競馬第\d+日.*?)</h2>', page, '馬場開催日')
    if (race['date'] != at.strftime('%Y%m%d') or
            card.strip_tags(header).replace(' ', '') != title + f'（{at.year}年{day}）'):
        raise ValueError(f'週間情報の開催が不一致: {card.strip_tags(header)} / {title} {day}')
    table = one(r'週間情報\s*</h2>.*?<table\b[^>]*>(.*?)</table>', page, '週間情報')
    stamp = card.strip_tags(one(r'<div class="opt">(.*?)</div>', table, '当日雨量の時点'))
    clock = re.fullmatch(re.escape(day) + r'(\d{1,2})時(?:(\d{1,2})分)?現在', stamp)
    if not clock:
        raise ValueError(f'当日の雨量時刻を確認できません: {stamp}')
    reported = at.replace(hour=int(clock[1]), minute=int(clock[2] or 0), second=0, microsecond=0)
    if reported > at:
        raise ValueError('当日雨量の発表が未来です')
    columns = one(r'<thead>(.*?)</thead>', table, '日付列')
    dates = [card.strip_tags(x).replace(' ', '') for x in re.findall(r'<th\b[^>]*>(.*?)</th>', columns, re.S)][1:]
    row = one(r'<tr class="rain">(.*?)</tr>', table, '雨量')
    cells = [card.strip_tags(x) for x in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S)]
    if len(dates) != len(cells) or 'ミリメートル' not in row:
        raise ValueError('週間情報の単位または日数が不一致です')
    values = []
    for n in range(6, -1, -1):
        d = at - timedelta(days=n)
        label = f'{d.day}日（{"月火水木金土日"[d.weekday()]}曜）'
        if dates.count(label) != 1:
            raise ValueError(f'週間情報の日付を特定できません: {label}')
        raw = cells[dates.index(label)]
        if not re.fullmatch(r'\d{1,4}(?:\.\d+)?', raw):
            raise ValueError(f'{label}の雨量が不正です: {raw}')
        values.append(float(raw))
    return dict(asOf=reported.isoformat(), dailyMm=values)


def earlier(page, race, listing_at, post):
    """取得前に境界を検査。対象レースや別レースの結果URLを組み立てない。"""
    table = one(r'<table\b[^>]*\bid="race_list"[^>]*>(.*?)</table>', page, 'レース一覧')
    body = one(r'<tbody>(.*?)</tbody>', table, 'レース一覧の行')
    scheduled = {}
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', body, re.S):
        number = int(one(r'alt="(\d+)レース"', row, '一覧のレース番号'))
        if number in scheduled:
            raise ValueError(f'一覧に{number}Rが重複しています')
        scheduled[number] = row
    if not set(range(1, race['raceNumber'] + 1)).issubset(scheduled):
        raise ValueError('対象または先行レースが一覧にありません')
    candidates, skipped = [], []
    date = race['date']
    venue = race['venueCode']
    for n in range(1, race['raceNumber']):
        row = scheduled[n]
        source = one(r'<td class="result">(.*?)</td>', row, '結果欄')
        status = card.strip_tags(source)
        code = card.race_id(date, venue, race['kai'], race['nichi'], n)
        if status in ('未確定', '取消', '取り止め', '中止', '速報'):
            skipped.append(dict(raceId=code, reason=status))
            continue
        if status not in ('結果', '確定'):
            raise ValueError(f'{n}Rの結果欄を確認できません: {status}')
        course = card.strip_tags(one(r'<span class="course">(.*?)</span>', row, 'コース'))
        if '障' in course or '障害' in card.strip_tags(row):
            skipped.append(dict(raceId=code, reason='障害'))
            continue
        if course not in ('芝', 'ダート'):
            raise ValueError(f'{n}Rの馬場が不明です: {course}')
        if course != race['surface']:
            skipped.append(dict(raceId=code, reason=course))
            continue
        # レース番号表示だけを信じず、開催回・日次・日付を含むリンクを照合。
        meeting = f'{venue}{date[:4]}{race["kai"]:02d}{race["nichi"]:02d}{n:02d}{date}'
        key = one(r'href="/JRADB/accessS\.html\?CNAME=(pw01sde\d{2}' + meeting + r'/[0-9A-Fa-f]+)"',
                  source, f'{n}Rの成績リンク')
        distance = one(r'<span class="dist">([\d,]+)<span', row, '距離')
        text = card.strip_tags(one(r'<td class="time(?: on)?">(.*?)</td>', row, '発走欄'))
        h, m = one(r'^(\d+)時(\d+)分$', text, '発走時刻')
        when = post.replace(hour=int(h), minute=int(m))
        if not when < listing_at < post:
            raise ValueError(f'先行結果の時系列が不正です: {n}R {when}, 取得 {listing_at}, 発走 {post}')
        candidates.append(dict(raceId=code, postTime=when.isoformat(), distance=int(distance.replace(',', '')),
                               url=card.BASE + 'accessS.html?CNAME=' + key, status=status))
    return candidates, skipped


def cell(row, name):
    return card.strip_tags(one(r'<td class="' + name + r'">(.*?)</td>', row, name))


def result(page, race, candidate, at):
    """着順表・レースラップを読み取る。確定直後に詳細成績が未掲載なら別記する。"""
    code = candidate['raceId']
    _, marker, body = page.partition('<div id="race_result"')
    if not marker:
        raise ValueError(f'{code} の成績見出しがありません')
    head = body.split('<thead>', 1)[0]
    parsed = card.parse_race_header(body)
    for k in ('date', 'venue', 'kai', 'nichi', 'surface', 'distance'):
        expected = candidate[k] if k == 'distance' else race[k]
        if parsed.get(k) != expected:
            raise ValueError(f'{code} の{k}が不一致: {parsed.get(k)} / {expected}')
    when = datetime.fromisoformat(candidate['postTime'])
    h, m = one(r'発走時刻：\s*<strong>(\d+)時(\d+)分</strong>', head, '先行発走時刻')
    if (int(one(r'alt="(\d+)レース"', head, '先行レース番号')) != int(code[-2:])
            or (int(h), int(m)) != (when.hour, when.minute) or when >= at):
        raise ValueError(f'{code} の番号・発走時刻が一覧と不一致: {h}時{m}分 / {when}')
    baba = card.strip_tags(one(r'<div class="cell baba">(.*?)</div>', head, '先行馬場'))
    weather, going = one(r'^天候\s*(\S+?)\s*' + race['surface'] + r'\s*(\S+)$', baba, '先行天候・馬場')
    if weather not in card.WEATHER or going not in card.GOING:
        raise ValueError(f'{code} の先行馬場が不明です: {baba}')
    category, class_name = [card.strip_tags(one(r'<div class="cell ' + k + r'">(.*?)</div>', head, k))
                            for k in ('category', 'class')]
    if not category or not class_name:
        raise ValueError(f'{code} の条件が未発表です')
    if '<h2>払戻金</h2>' not in body:
        raise ValueError(f'{code} の成績確定を確認できません')
    if candidate['status'] == '確定' and 'ハロンタイム' not in body and '推定上り' not in body:
        return None
    table = body.split('</table>', 1)[0]
    finishers, winners, nums = [], set(), set()
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', table, re.S):
        if '<td' not in row:
            continue
        position = cell(row, 'place')
        if position in ('取消', '除外', '中止', '失格'):
            continue
        number = int(cell(row, 'num'))
        if number in nums or not re.fullmatch(r'[1-9]\d*', position):
            raise ValueError(f'{code} の着順または馬番が不正です: {position}, {number}')
        nums.add(number)
        if position == '1':
            mm, ss = one(r'^(\d+):([0-5]\d\.\d)$', cell(row, 'time'), '勝ち時計')
            winners.add(int(mm) * 60 + float(ss))
        finishers.append(float(one(r'^(\d{2}\.\d)$', cell(row, 'f_time'), '推定上り')))
    if len(winners) != 1 or not finishers or min(finishers) <= 0:
        raise ValueError(f'{code} の勝ち時計・上がりを確認できません')
    win = winners.pop()
    text = one(r'ハロンタイム\s*</th>\s*<td>(.*?)</td>', body, 'レースラップ')
    laps = [float(one(r'^(\d{1,2}\.\d)$', x.strip(), '区間時計')) for x in text.split('-')]
    distance = parsed['distance']
    if (distance % 100 or len(laps) != (distance + 199) // 200 or min(laps) <= 0
            or round(sum(laps), 1) != round(win, 1)):
        raise ValueError(f'{code} のラップが距離・勝ち時計と不一致: {laps} / {distance}m {win}')
    half = distance % 200 == 100
    first = sum(laps[:3]) + (laps[3] / 2 if half else 0)
    return dict(raceId=code, postTime=when.isoformat(), recordedAt=at.isoformat(),
                surface=parsed['surface'], going=going, weather=weather, distance=distance,
                className=class_name, category=category, winSec=round(win, 1),
                last3=round(median(finishers), 2), first3=round(first, 2), first3Interpolated=half,
                field=len(finishers), final=True)
