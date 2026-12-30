"""当日のJRA出馬表・馬場測定値・週間雨量・先行レースの確定結果を取得する。"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

import jra_card as entries
import g1_master
import jra_client
import jra_track
from jra_measurements import parse_measurements

JST = timezone(timedelta(hours=9))
BABA = 'https://www.jra.go.jp/keiba/baba/'
CARD = entries.BASE + 'accessD.html'


def now():
    return datetime.now(JST)


def unique(values, label):
    values = set(values)
    if len(values) != 1:
        raise ValueError(f'JRAの{label}を1件に特定できません: {sorted(values)}')
    return values.pop()


def card_url(race, get):
    # JRAが当日に案内する開催・レースのリンクから取得する。末尾の識別子は作らない。
    date = race['date']
    meeting = f"{race['venueCode']}{date[:4]}{race['kai']:02d}{race['nichi']:02d}"
    listing = get('meetings', CARD, {'cname': 'pw01dli00/F3'})
    day = unique((key for key, _ in entries.parse_links(listing, 'accessD.html')
                  if re.fullmatch(rf'pw01drl\d{{2}}{meeting}{date}/[0-9A-Fa-f]+', key)), '開催')
    races = get('races', CARD, {'cname': day})
    pattern = rf'/JRADB/accessD\.html\?CNAME=(pw01dde\d{{2}}{meeting}{race["raceNumber"]:02d}{date}/[0-9A-Fa-f]+)"'
    return CARD + '?CNAME=' + unique(re.findall(pattern, races), 'レース')


def read_card(page, snap, at):
    race = snap['race']
    # ナビゲーションや各馬の過去走にある別レースの日時・馬場を読まない。
    _, sep, body = page.partition('<div id="syutsuba">')
    if not sep or '<thead' not in body:
        raise ValueError('JRA出馬表の見出しがありません')
    head = body.split('<thead', 1)[0]
    parsed = entries.parse_race_header(body)
    for key in ('date', 'venue', 'kai', 'nichi', 'surface', 'distance', 'trackCode'):
        if parsed.get(key) != race[key]:
            raise ValueError(f"JRAと保存出馬表の{key}が不一致: {parsed.get(key)} / {race[key]}")
    number = int(unique(re.findall(r'alt="(\d+)レース"', head), 'レース番号'))
    master = g1_master.load()
    name = g1_master.find_by_name(master, parsed['name'])
    if (number != race['raceNumber'] or not parsed['grade1'] or not name or name['id'] != snap['masterId']
            or g1_master.find_by_name(master, race['name']) != name):
        raise ValueError(f"JRA {number}R {parsed['name']} / 保存出馬表 {race['raceNumber']}R {race['name']}")
    hour, minute = unique(re.findall(r'発走時刻：\s*<strong>(\d+)時(\d+)分</strong>', head), '発走時刻')
    post = at.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
    if at.strftime('%Y%m%d') != race['date'] or at >= post:
        raise ValueError(f'当日の発走前に取得してください（発走 {post.isoformat()}）')
    block = unique(re.findall(r'<div class="cell baba">(.*?)</div>', head, re.S), '天候と馬場')
    surface = race['surface']
    match = re.fullmatch(r'天候\s*(\S+?)\s*' + re.escape(surface) + r'\s*(\S+)', entries.strip_tags(block))
    if not match or match[1] not in entries.WEATHER or match[2] not in entries.GOING:
        raise ValueError(f'JRAの天候・{surface}馬場が未発表か不明です: {entries.strip_tags(block)}')
    return match[1], match[2], post


def encode(data):
    return json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False).encode('utf-8')


def decode(label, raw):
    if label in ('cushion', 'moist'):
        return raw.decode('cp932')  # JRA baba2025.js が両断片に指定する Shift_JIS
    return jra_client._decode(raw)


def reader(directory):
    sources = {}

    def get(label, url, data=None):
        raw = jra_client.fetch_bytes(url, data=data, label=label, max_age=0)
        if not raw:
            raise ValueError(f'JRAの取得結果が空です: {url}')
        path = directory / (label + '.html')
        path.write_bytes(raw)
        sources[label] = dict(url=url, file=path.name, retrievedAt=now().isoformat(),
                              sha256=hashlib.sha256(raw).hexdigest())
        if data:
            sources[label]['post'] = data
        return decode(label, raw)

    return get, sources


def replay_reader(directory, sources, start, end):
    """保存した取得回からのみ読む。必要な出典を1件ずつ照合し、未使用の項目も呼び元で調べる。"""
    remaining = dict(sources)

    def get(label, url, data=None):
        meta = remaining.pop(label, None)
        path = directory / (label + '.html')
        if (not meta or (meta['url'], meta.get('post'), meta['file']) != (url, data, path.name)
                or not start <= datetime.fromisoformat(meta['retrievedAt']) <= end):
            raise ValueError(f'JRA取得元・取得時刻が異なります: {label}')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != meta['sha256']:
            raise ValueError(f'JRA取得原本の版が不一致です: {label}')
        return decode(label, raw)

    return get, remaining


def read_conditions(snap, board_post, get, sources, clock):
    race = snap['race']
    url = card_url(race, get)
    page = get('card', url)
    weather, going, post = read_card(page, snap, clock())
    if board_post is not None and board_post != post:
        raise ValueError(f'発走時刻が不一致: JRA {post} / 事前記録 {board_post}')
    cushion = get('cushion', BABA + '_data_cushion.html')
    moist = get('moist', BABA + '_data_moist.html')
    at = clock()
    if at >= post:
        raise ValueError('取得中に発走時刻を過ぎました')
    values = parse_measurements(cushion, moist, race['venue'], at)
    return dict(source='JRA', recordedAt=at.isoformat(), weather=weather, going=going,
                postTime=post.isoformat(), sources=sources, **values)


def collect(snap, directory, board_post):
    """同じ取得回の原本と出典をまとめる。途中の失敗で保存出馬表を更新しない。"""
    get, sources = reader(directory)
    return read_conditions(snap, board_post, get, sources, now)


def observation(doc, directory, get, sources):
    """同じ読み取り関数で、取得時と保存時に週間表・先行結果を照合する。"""
    race, cond = doc['race'], doc['conditions']
    post = datetime.fromisoformat(cond['postTime'])
    listing_at = datetime.fromisoformat(cond['sources']['races']['retrievedAt'])
    page = jra_client._decode((directory / 'races.html').read_bytes())
    candidates, skipped = jra_track.earlier(page, race, listing_at, post)
    cushion = (directory / 'cushion.html').read_bytes().decode('cp932')
    weekly = get('weekly', BABA + jra_track.weekly_path(cushion, race['venue']))
    rain = jra_track.rainfall(weekly, race, datetime.fromisoformat(sources['weekly']['retrievedAt']))
    prior = []
    for candidate in candidates:
        label = 'prior' + candidate['raceId'][-2:]
        raw = get(label, candidate['url'])
        row = jra_track.result(raw, race, candidate, datetime.fromisoformat(sources[label]['retrievedAt']))
        if row is None:
            skipped.append(dict(raceId=candidate['raceId'], reason='確定直後・詳細未掲載'))
        else:
            prior.append(row)
    return dict(rain=rain, prior=prior, skipped=skipped)


def track_input(doc, directory):
    """当日の出馬表一覧の取得時点に既に確定していた結果だけを当日記録に追加する。"""
    fetch, sources = reader(directory)
    cond = doc['conditions']
    post = datetime.fromisoformat(cond['postTime'])

    def get(label, url):
        if now() >= post:
            raise ValueError('先行レース取得中に対象の発走時刻を過ぎました')
        return fetch(label, url)

    values = observation(doc, directory, get, sources)
    at = now()
    if not datetime.fromisoformat(cond['recordedAt']) <= at < post:
        raise ValueError('馬場資料取得が当日条件の取得後・発走前ではありません')
    return dict(**doc, schema=jra_track.SCHEMA, recordedAt=at.isoformat(), sources=sources, **values)


def verify_track(directory, record, trials):
    """試行→推定→観測→当日原本をつなぐ。再取得せず、別の取得回との混在を拒否。"""
    raw = (directory / 'track-input.json').read_bytes()
    estimate_raw = (directory / 'track-estimate.json').read_bytes()
    estimate = json.loads(estimate_raw)
    summary = trials.get('trackSummary', {})
    digest = hashlib.sha256(raw).hexdigest()
    if (estimate['inputSHA256'] != digest or summary.get('inputSHA256') != digest
            or summary.get('estimateSHA256') != hashlib.sha256(estimate_raw).hexdigest()):
        raise ValueError('試行・馬場推定入力と推定版が不一致です')
    track = json.loads(raw)
    cond = record['conditions']
    saved = json.loads((directory / 'entries.json').read_bytes())
    if (any(record[k] != saved[k] or record[k] != track[k] for k in ('raceId', 'race', 'conditions'))
            or estimate['raceId'] != record['raceId'] or estimate['recordedAt'] != track['recordedAt']):
        raise ValueError('取得回・開催ID・出馬表が馬場資料と不一致です')
    at = datetime.fromisoformat(track['recordedAt'])
    split = datetime.fromisoformat(cond['recordedAt'])
    if not split <= at < datetime.fromisoformat(cond['postTime']):
        raise ValueError('馬場資料の時系列が不正です')
    midnight = split.replace(hour=0, minute=0, second=0, microsecond=0)
    replay, unused = replay_reader(directory, cond['sources'], midnight, split)
    original = read_conditions(saved, None, replay, cond['sources'], lambda: split)
    if unused or dict(original, archive=cond['archive']) != cond:
        raise ValueError('馬場推定の開催情報・測定値と取得原本が不一致です')
    replay, unused = replay_reader(directory, track['sources'], split, at)
    values = observation(record, directory, replay, track['sources'])
    if unused or any(track[k] != v for k, v in values.items()):
        raise ValueError('馬場推定入力と雨量・先行結果の原本が不一致です')


def prepare(root, code, snap, board_post):
    race = snap['race']
    expected = entries.race_id(race['date'], race['venueCode'], race['kai'], race['nichi'], race['raceNumber'])
    if (snap['raceId'] != code or code != expected or entries.VENUES[race['venueCode']] != race['venue']
            or race['date'] != now().strftime('%Y%m%d') or snap['status'] != 'declared'):
        raise ValueError(f'当日の確定出馬表を確認してください: {code} / {expected}')
    parent = root / 'outputs' / 'race-conditions' / code
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / 'snapshot'
        stage.mkdir()
        conditions = collect(snap, stage, board_post)
        stamp = datetime.fromisoformat(conditions['recordedAt']).strftime('%Y%m%dT%H%M%S%f')
        dest = parent / stamp
        conditions['archive'] = dest.relative_to(root).as_posix()
        doc = dict(raceId=code, race=race, conditions=conditions)
        track = track_input(doc, stage)
        (stage / 'track-input.json').write_bytes(encode(track))
        (stage / 'conditions.json').write_bytes(encode(doc))
        (stage / 'entries.json').write_bytes(encode(dict(snap, conditions=conditions)))
        stage.rename(dest)
    card = root / 'data' / 'entries' / (code + '.json')
    if json.loads(card.read_bytes()) != snap:
        raise ValueError('取得中に出馬表が変わりました。再照合してください')
    with tempfile.TemporaryDirectory(dir=card.parent) as tmp:
        replacement = Path(tmp) / card.name
        shutil.copyfile(dest / 'entries.json', replacement)
        replacement.replace(card)
    print('JRA当日条件を保存', dest / 'conditions.json', flush=True)
    print('JRA馬場推定入力を保存', dest / 'track-input.json', '週間雨量', track['rain'],
          '先行レース', len(track['prior']), '件', flush=True)
    print(conditions['weather'], race['surface'], conditions['going'],
          '芝クッション値', conditions['turfCushion'], '含水率(%)', conditions['moisturePercent'], flush=True)
    return dest


def check_input(card, directory):
    if card.read_bytes() != (directory / 'entries.json').read_bytes():
        raise ValueError('取得時と生成時の出馬表が異なります。再照合してください')


def staged_pair(code, directory, files, post):
    """正式採点の探索先には、同じ出馬表・発走時刻・AI予想を使った一対だけを移す。"""
    from v4.tahara_pair import verify_digest
    stage = directory / 'pending' / code
    if (stage / 'ai-only').is_file():
        if len(list(stage.iterdir())) != 1:
            raise ValueError('比較対象外の通知と仮保存された比較記録が混在しています')
        return None
    paths = list(stage.glob('*/pair.json'))
    if len(paths) != 1:
        raise ValueError(f'仮保存された比較記録が {len(paths)} 件です。1件必要です')
    path = paths[0]
    pair = json.loads(path.read_bytes())
    verify_digest(pair)
    folder = path.parent
    if (pair['race'] != code or datetime.fromisoformat(pair['postTime']) != post
            or datetime.fromisoformat(pair['createdAt']) >= post
            or json.loads((folder / 'entries.json').read_bytes()) != json.loads((directory / 'entries.json').read_bytes())
            or any((folder / 'ai' / name).read_bytes() != data for name, data in files.items())):
        raise ValueError('仮保存した比較と取得時の出馬表・発走時刻・AI予想が一致しません')
    return folder


def save_forecast(code, directory, work, card, release, archive):
    """田原氏の盤面がない場合も、どの予想に使ったかを再生成後まで残す。"""
    from v4.regime_trials import validate, verify_files
    record = json.loads((directory / 'conditions.json').read_bytes())
    cond = record['conditions']
    post = datetime.fromisoformat(cond['postTime'])
    if now() >= post:
        raise ValueError('生成中に発走時刻を過ぎました。正式予想として保存できません')
    files = {name: (work / 'v4' / name).read_bytes() for name in ('forecasts.json', 'pace_forecasts.json')}
    inputs = json.loads(files['pace_forecasts.json'])['races'][code]['v4']['inputs']
    if inputs['going'] != cond['going'] or [r['id'] for r in json.loads(files['forecasts.json'])['races']] != [code]:
        raise ValueError('予想と取得したレース・馬場状態が一致しません')
    pair = staged_pair(code, directory, files, post) if archive else None
    trials = (work / 'v4' / 'regime-trials' / (code + '.json')).read_bytes()
    data = json.loads(trials)
    verify_files(data, files)
    validate(data)
    verify_track(directory, record, data)
    names = {str(h['number']): h['name'] for h in json.loads(card.read_bytes())['horses'] if h['status'] == 'entered'}
    if data['race'] != code or data['names'] != names:
        raise ValueError('展開試行と当日の出馬表で開催ID・出走馬が異なります')
    (directory / 'regime-trials.json').write_bytes(trials)
    for name, body in files.items():
        (directory / name).write_bytes(body)
    shutil.copyfile(directory / 'conditions.json', work / 'conditions.json')
    release.parent.mkdir(parents=True, exist_ok=True)
    previous = directory / 'previous-release'
    check_input(card, directory)
    if release.exists():
        release.rename(previous)
    try:
        work.rename(release)
        if pair:
            archive.mkdir(parents=True, exist_ok=True)
        check_input(card, directory)
        if now() >= post:
            raise ValueError('保存中に発走時刻を過ぎました。正式予想として保存できません')
        if pair:
            pair.rename(archive / pair.name)
    except BaseException:
        if not work.exists():
            release.rename(work)
        if previous.exists():
            previous.rename(release)
        raise
    if previous.exists():
        shutil.rmtree(previous, ignore_errors=True)
    if pair:
        print('発走前比較を保存', archive / pair.name / 'pair.json', flush=True)
