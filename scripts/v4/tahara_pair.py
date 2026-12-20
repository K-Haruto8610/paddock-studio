"""#15. Compare the AI regime prior with a second, pre-draw 25% conditional mixture."""
import copy
import hashlib
import json
import math
import re
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
WEIGHT = 0.25
PACES = ('fast', 'medium', 'slow')


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf8')


def digest(obj):
    return hashlib.sha256(encoded(obj)).hexdigest()


def verify_digest(pair):
    if digest({k: v for k, v in pair.items() if k != 'sha256'}) != pair['sha256']:
        raise ValueError('保存時点から比較記録が変わっています')


def condition(prob, numbers, leader):
    """Keep every cell, and every within-horse pace ratio. Never condition the displayed top 3 alone."""
    if (len(set(numbers)) != len(numbers) or len(prob) != len(numbers) or leader not in numbers
            or type(leader) is not int or any(len(row) != 3 for row in prob)):
        raise ValueError('先頭馬と全出走馬×時計3区分が必要です')
    if (any(not math.isfinite(v) or v <= 0 for row in prob for v in row)
            or abs(math.fsum(v for row in prob for v in row) - 1) > 1e-12):
        raise ValueError('展開の確率が不正です')
    mass = math.fsum(prob[numbers.index(leader)])
    return [[(1-WEIGHT)*p + (WEIGHT*p/mass if n == leader else 0.) for p in row]
            for n, row in zip(numbers, prob, strict=True)]


def validate_source(source, code, names, now):
    if (source['race'] != code or source['field'] != names or not names or not source['version']
            or not source['channel'] or not re.fullmatch(r'https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}', source['source'])):
        raise ValueError('動画の出典・レース・馬番別の馬名を照合できません')
    post = datetime.fromisoformat(source['postTime'])
    published = date.fromisoformat(source['publishedDate'])
    if (post.utcoffset() != timedelta(hours=9) or post.strftime('%Y%m%d') != code[:8] or now >= post
            or published.weekday() != 4 or published >= post.date() or published > now.astimezone(JST).date()):
        raise ValueError('金曜版の公開日、発走時刻、事前固定の時刻を確認してください')
    if set(source['corners']) != {'3', '4'}:
        raise ValueError('3角・4角の盤面が必要です')
    for board in source['corners'].values():
        groups = board['groups']
        ids = [n for g in groups for n in g]
        if (type(board['inspectFrom']) is not int or board['inspectFrom'] < 0
                or any(not g for g in groups) or len(ids) != len(names) or any(type(n) is not int for n in ids)
                or set(map(str, ids)) != set(names)):
            raise ValueError('馬番の重複・欠測または盤面の時点が不正です')
    head = source['corners']['3']['groups'][0]
    return head[0] if len(head) == 1 else None


def divergence(groups, ranks):
    total = offset = 0
    for g in groups:
        mid = offset + (len(g)+1)/2
        total += sum(abs(ranks[str(n)]-mid) for n in g)
        offset += len(g)
    return total / len(ranks)


def version(forecast, cells, source):
    top = forecast['top']
    names = source['field']
    if (len(cells) != 3*len(names) or {(x['horse'], x['pace']) for x in cells} !=
            {(int(n), p) for n in names for p in PACES} or sum(x['samples'] for x in cells) != forecast['samples']
            or any(x['samples'] < 0 or not 0 < x['probability'] <= 1 for x in cells)
            or abs(math.fsum(x['probability'] for x in cells)-1) > 1e-12
            or cells != sorted(cells, key=lambda x: (-x['probability'], x['horse'], PACES.index(x['pace'])))):
        raise ValueError('展開の全組・確率・順序・標本数が合いません')
    for cell, item in zip(cells[:3], top, strict=True):
        if any(cell[k] != item[k] for k in cell) or set(item['race']['horses']) != set(names):
            raise ValueError('上位展開と全組の情報が合いません')
    horses = top[0]['race']['horses']
    rank = {c: {n: next(x['rank'] for x in h['positions'] if x['corner'] == int(c))
                for n, h in horses.items()} for c in ('3', '4')}
    if any(sorted(v.values()) != list(range(1, len(names)+1)) for v in rank.values()):
        raise ValueError('代表走の順位が不正です')
    return {'cells': cells, 'top': top, 'rank': rank, 'other': forecast['other'],
            'boardMAE': {c: divergence(source['corners'][c]['groups'], r) for c, r in rank.items()}}


def check_field(active, rows, displayed):
    by_number = {int(r.UMABAN): str(r.horse) for r in rows}
    expected = {r['number']: r['horseId'] for r in active}
    if (len(expected) != len(active) or len(set(expected.values())) != len(expected)
            or len(by_number) != len(rows) or expected != by_number):
        raise ValueError(f'馬番と血統登録番号が不一致です。出馬表 {expected}、計算入力 {by_number}')
    riders = {r['number']: r['jockey'] for r in active}
    shown = {h['number']: h['jockey'] for h in displayed}
    if len(shown) != len(displayed) or shown.keys() != expected.keys():
        raise ValueError('表示用の出走馬が出馬表と不一致です')
    for row in rows:
        n = int(row.UMABAN)
        names = (riders[n], row.jockey_name, shown[n])
        if (any(not isinstance(name, str) or not name.strip() for name in names)
                or len({''.join(name.split()) for name in names}) != 1):
            raise ValueError(f'{n}番の騎手が不一致です。出馬表 {riders[n]}、計算入力 {row.jockey_name}、表示 {shown[n]}')


def freeze(root, pair, files):
    """Preserve the two playback inputs together. The release directory can be rebuilt independently."""
    pair['files'] = {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}
    pair['sha256'] = digest(pair)
    verify_digest(pair)
    stamp = datetime.fromisoformat(pair['createdAt']).strftime('%Y%m%dT%H%M%S%f')
    dest = root / pair['race'] / (stamp + '-' + pair['sha256'][:12])
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(dir=dest.parent, prefix='.building-'))
    try:
        for name, body in files.items():
            path = temp / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        (temp / 'pair.json').write_bytes(encoded(pair))
        temp.rename(dest)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return dest / 'pair.json'


def record(sim, code, field, model_path, *, generate, source_path, card_path, out_dir, archive):
    source = json.loads(source_path.read_bytes())
    card = json.loads(card_path.read_bytes())
    ai_bytes = (out_dir / 'pace_forecasts.json').read_bytes()
    fc_bytes = (out_dir / 'forecasts.json').read_bytes()
    pace = json.loads(ai_bytes)
    [entry] = json.loads(fc_bytes)['races']
    race = pace['races'][code]
    names = {str(x['number']): x['name'] for x in entry['horses']}
    active = [x for x in card['horses'] if x['status'] == 'entered']
    check_field(active, list(field.itertuples(index=False)), entry['horses'])
    if (card['raceId'] != code or entry['id'] != code or set(pace['races']) != {code}
            or len(names) != len(active) or len(names) != len(entry['horses'])
            or names != {str(x['number']): x['name'] for x in active}
            or set(names) != set(race['horses']) or race['v4']['inputs'] != field.attrs['inputs']):
        raise ValueError('出馬表・AI予想・入力の不一致')
    cond = card.get('conditions') or {}
    if ((cond.get('going') or '未発表') != field.attrs['inputs']['going']
            or not re.fullmatch(r'\d{8}', field.attrs['inputs']['resultsThrough'])
            or field.attrs['inputs']['resultsThrough'] >= code[:8]):
        raise ValueError('馬場または履歴締切の不一致')
    head = validate_source(source, code, names, datetime.now(JST))
    if race['corners'] != [3, 4] or head is None:
        print(code, '比較外：初角が3角でないか、予想先頭が一意ではありません。AIのみを保存。')
        return None
    base = race['regimes']
    if (base['samples'], base['seed']) != (1000, 42) or code not in pace['model']['p2Late']['appliedTo']:
        raise ValueError('比較にはv4＋P2、1,000本、seed 42が必要です')
    versions, files = {}, {}
    for key, leader in [('ai', None), ('tahara25', head)]:
        regime, cells = generate(sim, code, field, model_path, K=base['samples'], seed=base['seed'], leader=leader)
        if key == 'ai' and encoded(regime) != encoded(base):
            raise ValueError('AI単独の再現に失敗')
        if any(regime[k] != base[k] for k in ('cuts', 'cutsFrom', 'samples', 'seed', 'model')):
            raise ValueError('2版の基準・モデルが異なります')
        versions[key] = version(regime, cells, source)
        adjusted = copy.deepcopy(pace)
        adjusted['races'][code]['regimes'] = regime
        files[key + '/pace_forecasts.json'] = ai_bytes if key == 'ai' else encoded(adjusted)
        files[key + '/forecasts.json'] = fc_bytes
    now = datetime.now(JST)
    validate_source(source, code, names, now)
    pair = dict(schema='paddock.tahara-pair/v1', race=code, postTime=source['postTime'], createdAt=now.isoformat(),
                field=names, firstCorner=3, cuts=base['cuts'], cutsFrom=base['cutsFrom'], source=source, leader=head,
                weight=WEIGHT, versions=versions, inputs=dict(field.attrs['inputs'], weather=cond.get('weather') or '未発表',
                seed=base['seed'], samples=base['samples'], cardSHA256=digest(card), model=base['model'],
                trainingEnd=pace['model']['trainingEnd'], version=pace['model']['version'], generatedAt=pace['generatedAt']))
    if 'archive' in cond:
        pair['inputs'].update({k: cond[k] for k in ('turfCushion', 'moisturePercent', 'recordedAt', 'archive')})
    files['entries.json'] = encoded(card)
    path = freeze(archive, pair, files)
    print('発走前比較を保存', path, flush=True)
    return path
