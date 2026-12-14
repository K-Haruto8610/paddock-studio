"""Attach race-day owner registrations to a forecast snapshot without retraining."""
import json
import os
import sys
from pathlib import Path


REGISTRY = Path(__file__).resolve().parents[1] / 'app/silkRegistrations.json'


def attach_silks(races, connection, *, refresh_registry=False):
    if not races:
        return 0
    with connection.cursor() as cursor:
        cursor.execute("""SELECT RACE_CODE, UMABAN, BAMEI, BANUSHI_CODE, FUKUSHOKU_HYOJI,
                                 BANUSHIMEI_HOJINKAKU_NASHI
                          FROM umagoto_race_joho WHERE RACE_CODE IN %s""",
                       ([r['id'] for r in races],))
        entries = {(r['RACE_CODE'], int(r['UMABAN']), r['BAMEI'].strip()): r
                   for r in cursor if str(r['UMABAN']).isdigit()}
    registry = json.loads(REGISTRY.read_text(encoding='utf-8')) if REGISTRY.exists() else {}
    names = {}
    for code, record in registry.items():
        names.setdefault(record['owner'], set()).add(code)
    latest = {}
    matched = 0
    for race in races:
        for h in race['horses']:
            entry = entries.get((race['id'], h['number'], h['name']))
            if not entry:
                raise ValueError(f"DB の出馬表と一致しません：{race['id']} {h['number']} {h['name']}")
            code = (entry['BANUSHI_CODE'] or '').strip()
            name = ' '.join((entry['BANUSHIMEI_HOJINKAKU_NASHI'] or '').split())
            label = (entry['FUKUSHOKU_HYOJI'] or '').strip().replace('，', '、')
            if not code or code == '000000':
                candidates = names.get(name, set())
                code = {'金子真人': '587006', '吉田哲哉': '吉田哲哉', '吉田正志': '吉田正志',
                        '吉田善哉': '吉田善哉'}.get(name.replace(' ', ''), '')
                if not code and len(candidates) == 1:
                    code = next(iter(candidates))
            elif name and label and race['id'] > latest.get(code, ''):
                registry[code] = dict(owner=name, label=label)
                latest[code] = race['id']
            h.pop('ownerCode', None)
            h.pop('silkLabel', None)
            if code:
                h['ownerCode'] = code
            if label:
                h['silkLabel'] = label
            if code or label:
                matched += 1
    if refresh_registry and latest:
        REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, sort_keys=True, indent=2) + '\n',
                            encoding='utf-8')
    return matched


if __name__ == '__main__':
    import pymysql
    sys.path.insert(0, os.environ.get('KEIBA_SOURCE', 'C:/Users/jouza/Downloads/keiba-yosou/mykeiba'))
    from backend.config import settings

    path = Path(__file__).resolve().parents[1] / 'public/data/forecasts.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    with pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor) as db:
        with db.cursor() as q:
            q.execute('START TRANSACTION READ ONLY')
        count = attach_silks(data['races'], db, refresh_registry=True)
    print('Matched registrations:', count)
    if count:
        path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
