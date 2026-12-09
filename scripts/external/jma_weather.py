"""T5 項目3：気象庁の過去の気象データ（時別値）から、各競馬場の最寄り観測点の風速・風向・気温・降水量をレース単位で取る。
取得と一覧化だけ（特徴量化はしない）。

  python -I scripts/external/jma_weather.py [--from 20200101] [--to 20261231]
      -> outputs/external/jma/html/（取得した HTML、git 外のキャッシュ）
         data/external/jma-weather/hourly.csv（開催日 × 観測点の 1〜24 時）、races.csv（レースごと）、stations.json、coverage.md

観測点：競馬場から最も近い、降水量・風・気温の 3 つを観測する地点（気象庁の地点一覧の座標で 2026-12-09 に選定）。
その日の時別値が取れない（観測開始前・欠測）ときは、次に近い地点に落とす（stations.json の順）。
時別値の意味（気象庁）：気温・風は正時の値（風速は正時前 10 分間の平均）、降水量は前 1 時間の合計。
races.csv：発走時刻を含む 1 時間の終わりの正時（15:40 発走 → 16 時の行。降水量は 15〜16 時の合計）と、その前の正時（15 時）の両方を載せる。
出典：気象庁ホームページ「過去の気象データ検索」（https://www.data.jma.go.jp/stats/etrn/）。
"""
import argparse
import csv
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding='utf-8')

CACHE = ROOT / 'outputs' / 'external' / 'jma' / 'html'
OUT = ROOT / 'data' / 'external' / 'jma-weather'
UA = {'User-Agent': 'paddock-studio-research/1.0'}
URL = 'https://www.data.jma.go.jp/stats/etrn/view/hourly_{k}1.php?prec_no={p}&block_no={b}&year={y}&month={m}&day={d}&view='
# 競馬場 → 候補の観測点（近い順。(種別 s=気象台等 / a=アメダス, prec_no, block_no, 名前, 競馬場からの距離 km)）
STATIONS = {
    '01': [('s', 14, '47412', '札幌', 2.0), ('a', 14, '0031', '山口', 11.4), ('a', 14, '1085', '石狩', 13.5)],
    '02': [('a', 23, '1462', '高松', 3.6), ('s', 23, '47430', '函館', 4.3), ('a', 23, '0148', '北斗', 15.6)],
    '03': [('s', 36, '47595', '福島', 1.3), ('a', 36, '0281', '梁川', 13.8), ('a', 36, '1293', '茂庭', 13.8)],
    '04': [('a', 54, '1469', '松浜', 5.7), ('s', 54, '47604', '新潟', 15.3), ('a', 54, '0521', '新津', 19.4)],
    '05': [('a', 44, '1133', '府中', 2.3), ('a', 44, '1002', '練馬', 12.7), ('a', 44, '0366', '八王子', 15.2)],
    '06': [('a', 45, '1236', '船橋', 7.7), ('s', 45, '47682', '千葉', 18.9), ('a', 45, '0376', '我孫子', 20.5)],
    '07': [('a', 51, '1638', '大府', 10.1), ('a', 51, '0465', '東海', 11.0), ('s', 51, '47636', '名古屋', 11.7)],
    '08': [('a', 61, '0598', '京田辺', 9.1), ('a', 62, '1065', '枚方', 11.8), ('s', 61, '47759', '京都', 11.9)],
    '09': [('a', 62, '0602', '豊中', 6.8), ('s', 63, '47770', '神戸', 16.6), ('s', 62, '47772', '大阪', 17.7)],
    '10': [('a', 82, '1527', '曽根', 6.8), ('a', 82, '0780', '八幡', 12.0), ('a', 82, '1590', '空港北町', 14.9)],
}
VENUE_JA = {'01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京', '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉'}
# 時別値の表の列（0 始まり）：アメダス a1 と気象台等 s1
COLS = {'a': dict(precip=1, temp=2, humidity=5, wind=6, wind_dir=7), 's': dict(precip=3, temp=4, humidity=7, wind=8, wind_dir=9)}


def fetch(k, p, b, ymd):
    f = CACHE / f'{b}_{ymd}.html'
    if f.exists():
        return f.read_bytes().decode('utf-8', 'ignore')
    url = URL.format(k=k, p=p, b=b, y=int(ymd[:4]), m=int(ymd[4:6]), d=int(ymd[6:]))
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                body = r.read()
            break
        except Exception:
            time.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError(url)
    f.write_bytes(body)
    time.sleep(1.0)
    return body.decode('utf-8', 'ignore')


def clean(v):
    v = v.replace(')', '').replace(']', '').replace('#', '').replace('*', '').strip()
    if v in ('--',):        # 降水量 '--' = 降水なし（0）
        return '0.0'
    if v in ('', '///', '×', '#'):
        return ''
    return v


def parse(text, k):
    i = text.find('tablefix1')
    if i < 0:
        return []
    out = []
    for r in re.findall(r'<tr[^>]*>(.*?)</tr>', text[i:], flags=re.S):
        cells = [html.unescape(re.sub(r'<[^>]+>', '', c)).strip() for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', r, flags=re.S)]
        if not cells or not cells[0].isdigit():
            continue
        c = COLS[k]
        if len(cells) <= max(c.values()):
            continue
        out.append(dict(hour=int(cells[0]), **{n: clean(cells[j]) for n, j in c.items()}))
        if int(cells[0]) == 24:
            break
    return out


def usable(rows):
    return len(rows) == 24 and sum(r['temp'] != '' for r in rows) >= 20 and sum(r['wind'] != '' for r in rows) >= 20


def race_rows(d0, d1):
    import pymysql
    from build_forecasts import settings
    c = pymysql.connect(**settings.pymysql_kwargs)
    with c.cursor() as q:
        q.execute("""SELECT RACE_CODE, KEIBAJO_CODE, CONCAT(KAISAI_NEN,KAISAI_GAPPI), HASSO_JIKOKU FROM race_shosai
                     WHERE CONCAT(KAISAI_NEN,KAISAI_GAPPI) BETWEEN %s AND %s AND KEIBAJO_CODE BETWEEN '01' AND '10'
                     ORDER BY 3, 2, 1""", (d0, d1))
        rows = q.fetchall()
    c.close()
    return [r for r in {r[0]: r for r in rows}.values()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='d0', default='20200101')
    ap.add_argument('--to', dest='d1', default='20261231')
    a = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    races = race_rows(a.d0, a.d1)
    days = sorted({(v, d) for _, v, d, _ in races})
    print(f'レース {len(races):,}、開催日 × 場 {len(days):,}', flush=True)
    hourly, used, fallback, missing = {}, {}, 0, []
    t0 = time.time()
    for n, (v, d) in enumerate(days):
        got = None
        for rank, (k, p, b, name, km) in enumerate(STATIONS[v]):
            rows = parse(fetch(k, p, b, d), k)
            if usable(rows):
                got = (rank, k, b, name, km, rows)
                break
        if got is None:
            missing.append((v, d))
            continue
        fallback += got[0] > 0
        used[(v, d)] = got[:5]
        hourly[(v, d)] = got[5]
        if (n + 1) % 100 == 0:
            print(f'  {n + 1}/{len(days)}  {time.time() - t0:.0f}s', flush=True)
    with open(OUT / 'hourly.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['venue_code', 'venue', 'date', 'station_block', 'station', 'station_km', 'hour', 'precip_mm', 'temp_c', 'humidity_pct',
                    'wind_ms', 'wind_dir'])
        for (v, d), rows in sorted(hourly.items(), key=lambda x: (x[0][1], x[0][0])):
            _, k, b, name, km = used[(v, d)]
            for r in rows:
                w.writerow([v, VENUE_JA[v], d, b, name, km, r['hour'], r['precip'], r['temp'], r['humidity'], r['wind'], r['wind_dir']])
    with open(OUT / 'races.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['RACE_CODE', 'venue_code', 'date', 'post_time', 'station_block', 'station', 'obs_hour', 'precip_mm', 'temp_c', 'wind_ms',
                    'wind_dir', 'prev_hour', 'prev_precip_mm', 'prev_temp_c', 'prev_wind_ms', 'prev_wind_dir'])
        for code, v, d, t in sorted(races, key=lambda r: r[0]):
            rows = hourly.get((v, d))
            if rows is None or not str(t).strip().isdigit() or int(t) == 0:
                continue
            hh, mm = int(t[:2]), int(t[2:])
            h = hh + (1 if mm > 0 else 0)
            cur = next((r for r in rows if r['hour'] == h), None)
            prev = next((r for r in rows if r['hour'] == h - 1), None)
            if cur is None:
                continue
            _, k, b, name, km = used[(v, d)]
            w.writerow([code, v, d, f'{hh:02d}:{mm:02d}', b, name, h, cur['precip'], cur['temp'], cur['wind'], cur['wind_dir'],
                        h - 1, prev['precip'] if prev else '', prev['temp'] if prev else '', prev['wind'] if prev else '',
                        prev['wind_dir'] if prev else ''])
    (OUT / 'stations.json').write_text(json.dumps({VENUE_JA[v]: [dict(kind=k, prec_no=p, block_no=b, name=n, km=km) for k, p, b, n, km in s]
                                                   for v, s in STATIONS.items()}, ensure_ascii=False, indent=1), encoding='utf-8')
    by = {}
    for (v, d), u in used.items():
        by.setdefault((VENUE_JA[v], u[3]), 0)
        by[(VENUE_JA[v], u[3])] += 1
    L = ['# 気象（気象庁 時別値）の取得状況（T5 項目3）', '',
         f'生成：`python -I scripts/external/jma_weather.py --from {a.d0} --to {a.d1}`（{time.strftime("%Y-%m-%d %H:%M")}）。',
         f'開催日 × 場 {len(days):,} のうち取得 {len(used):,}、取れなかった {len(missing)}、次点の観測点に落とした {fallback}。', '',
         '| 競馬場 | 観測点 | 日数 |', '|---|---|---|'] + [f'| {v} | {s} | {n} |' for (v, s), n in sorted(by.items())]
    if missing:
        L += ['', '取れなかった日（先頭 40）：', ''] + [f'- {VENUE_JA[v]} {d}' for v, d in missing[:40]]
    (OUT / 'coverage.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    print('\n'.join(L))


if __name__ == '__main__':
    main()
