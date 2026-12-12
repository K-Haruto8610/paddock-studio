"""Attach race-day owner registrations to a forecast snapshot without retraining."""
import json
import os
import sys
from pathlib import Path


def attach_silks(races, connection):
    if not races:
        return 0
    with connection.cursor() as cursor:
        cursor.execute("""SELECT RACE_CODE, UMABAN, BAMEI, BANUSHI_CODE, FUKUSHOKU_HYOJI,
                                 BANUSHIMEI_HOJINKAKU_NASHI
                          FROM umagoto_race_joho WHERE RACE_CODE IN %s""",
                       ([r['id'] for r in races],))
        entries = {(r['RACE_CODE'], int(r['UMABAN']), r['BAMEI'].strip()): r
                   for r in cursor if str(r['UMABAN']).isdigit()}
    matched = 0
    for race in races:
        for h in race['horses']:
            entry = entries.get((race['id'], h['number'], h['name']))
            if not entry:
                continue
            code = (entry['BANUSHI_CODE'] or '').strip()
            if not code or code == '000000':
                name = ''.join((entry['BANUSHIMEI_HOJINKAKU_NASHI'] or '').split())
                code = {'金子真人': '587006', '吉田哲哉': '吉田哲哉', '吉田正志': '吉田正志',
                        '吉田善哉': '吉田善哉'}.get(name, '')
            if code and code != '000000':
                h['ownerCode'] = code
                h['silkLabel'] = (entry['FUKUSHOKU_HYOJI'] or '').strip().replace('，', '、')
                matched += 1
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
        count = attach_silks(data['races'], db)
    print('Matched registrations:', count)
    if count:
        path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
