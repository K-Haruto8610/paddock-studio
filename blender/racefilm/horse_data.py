"""Entry checks shared by the material exporter and Blender, with no database dependency."""
import hashlib
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]


def coat_palette():
    code = (ROOT / 'app/plushHorse.ts').read_text(encoding='utf8')
    table = code.split('const coat:', 1)[1].split('};', 1)[0]
    colours = dict(re.findall(r"""['"](\d{2})['"]\s*:\s*['"]#([0-9a-fA-F]{6})['"]""", table))
    if not colours:
        raise ValueError('Missing Web coat palette')
    return colours


def numbers(horses):
    ids = [h['number'] for h in horses]
    if (not ids or any(type(n) is not int or not 1 <= n <= 18 for n in ids)
            or ids != sorted(set(ids))):
        raise ValueError(('Invalid starting numbers', ids))
    return ids


def match_plan(race, plan):
    """Never borrow a horse or jacket from another race or a different field."""
    for key in ('id', 'name', 'distance', 'venueCode', 'trackCode'):
        if race[key] != plan[key]:
            raise ValueError(('Race mismatch', key, race[key], plan[key]))
    if numbers(race['horses']) != numbers(plan['horses']):
        raise ValueError('The saved forecast and plan have different starters')
    for expected, staged in zip(race['horses'], plan['horses'], strict=True):
        for key in ('name', 'gate', 'coatCode', 'blinker', 'ownerCode', 'silkLabel'):
            if expected[key] != staged[key]:
                raise ValueError(('Runner mismatch', expected['number'], key, expected[key], staged[key]))


def bind_entries(race, rows):
    """Check race-day data against the stored model. Return rendering copies only."""
    starters = [r for r in rows if r['DATA_KUBUN'] != '0'
                and str(r['IJO_KUBUN_CODE']).strip() not in ('1', '2')]
    expected = numbers(race['horses'])
    actual = [int(r['UMABAN']) for r in starters]
    if actual != expected:
        raise ValueError(('DB starters differ', race['id'], actual, expected))
    actors, records = [], []
    colours = coat_palette()
    for h, row in zip(race['horses'], starters, strict=True):
        n, code = h['number'], row['master_coat']
        # A foreign runner without a prior JRA start can have a blank forecast
        # coat. Only the matching race-day and master registrations can fill it.
        checks = dict(number=int(row['UMABAN']) == n, gate=int(row['WAKUBAN']) == h['gate'],
                      name=row['BAMEI'].strip() == h['name'], id=row['RACE_CODE'] == race['id'],
                      distance=int(row['KYORI']) == race['distance'], venue=row['KEIBAJO_CODE'] == race['venueCode'],
                      track=int(row['TRACK_CODE']) == race['trackCode'],
                      owner=row['BANUSHI_CODE'].strip() == h['ownerCode'],
                      silks=row['FUKUSHOKU_HYOJI'].strip().replace('，', '、') == h['silkLabel'],
                      coat=code in colours and code == row['MOSHOKU_CODE'] and h['coatCode'] in ('', code),
                      hood=type(h['blinker']) is bool and row['BLINKER_SHIYO_KUBUN'] == str(int(h['blinker'])))
        if not all(checks.values()):
            raise ValueError((n, checks, row))
        actors.append(dict(h, coatCode=code))
        records.append(dict(n=n, name=h['name'], db_coat=code, web_coat=h['coatCode'],
                            silks=h['silkLabel'], owner=h['ownerCode'], checks=checks))
    return actors, records


def check_artwork(work, horse, record):
    if (record['owner'] != horse['ownerCode'] or record['web_coat'] != horse['coatCode']
            or not record['checks'] or not all(record['checks'].values())):
        raise ValueError(('Changed horse registration', horse['number']))
    for key in ('cloth', 'print'):
        path = work / f"{key}{horse['number']}.png"
        if hashlib.sha256(path.read_bytes()).hexdigest() != record[key + '_sha256']:
            raise ValueError(('Changed horse artwork', str(path)))
