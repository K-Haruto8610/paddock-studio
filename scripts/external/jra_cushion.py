"""T5 項目2：JRA 公式のクッション値・含水率（開催ごとの一覧 PDF）を取得して 1 表にする。取得と一覧化だけ（特徴量化はしない）。

  python -I scripts/external/jra_cushion.py [--years 2019-2026]
      -> outputs/external/jra-cushion/pdf/（PDF、git 外）、data/external/jra-cushion/cushion_moisture.csv、coverage.md

出典：https://www.jra.go.jp/keiba/baba/archive/{年}.html から辿る {年}pdf/{場}{回}.pdf（『クッション値・含水率一覧』、テキスト層あり）。
各行 = 1 測定日。開催日（日次のある行）と、開催前の金曜などの測定日の両方がある。
  時刻はその日の測定時刻。開催日は朝（7:00 前後）の測定で、その日のレースの発走前に公表される値（結果ではない）。
  後日の再測定・レース中の変化はこの表に無い。
2019〜2022 ごろの PDF は週ごとの塊の様式（測定時刻・使用コースなし、クッション値は 2020 年秋ごろから）。その行の開催日次は
DB の開催日（場・日付・回が一致）から付ける（day_no_source = db）。新しい様式の日次は PDF のまま（day_no_source = pdf）。
列：year, venue_code, venue, kai, day_no（開催日次、開催日でない測定日は空）, date, weekday, turf_course（使用コース A〜D）,
    cushion_time, cushion, moist_time, turf_goal, turf_4c, dirt_goal, dirt_4c（含水率 %）, source_pdf, layout（table / block）, day_no_source
"""
import argparse
import csv
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding='utf-8')

BASE = 'https://www.jra.go.jp/keiba/baba/archive/'
PDF_DIR = ROOT / 'outputs' / 'external' / 'jra-cushion' / 'pdf'
OUT = ROOT / 'data' / 'external' / 'jra-cushion'
VENUES = {'sapporo': ('01', '札幌'), 'hakodate': ('02', '函館'), 'fukushima': ('03', '福島'), 'niigata': ('04', '新潟'),
          'tokyo': ('05', '東京'), 'nakayama': ('06', '中山'), 'chukyo': ('07', '中京'), 'kyoto': ('08', '京都'),
          'hanshin': ('09', '阪神'), 'kokura': ('10', '小倉')}
UA = {'User-Agent': 'paddock-studio-research/1.0'}
NUM = r'(\d+\.\d|－|-|―|—)'
ROW = re.compile(r'^(?:第\s*(\d+)\s*日\s+)?(\d+)月\s*(\d+)日\s+(\S)曜日\s+([A-DＡ-Ｄ]|－|-|―|—)?\s*'
                 r'(\d{1,2}:\d{2}|－|-)\s+' + NUM + r'\s+(\d{1,2}:\d{2}|－|-)\s+' + NUM + r'\s+' + NUM + r'\s+' + NUM + r'\s+' + NUM + r'\s*$')


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def pdf_list(year):
    t = get(f'{BASE}{year}.html').decode('shift_jis', 'ignore')
    return sorted(set(re.findall(rf'{year}pdf/([a-z]+)(\d+)\.pdf', t)), key=lambda x: (x[0], int(x[1])))


def val(s):
    return '' if s is None or s in ('－', '-', '―', '—') else s


WD = {'月': 0, '火': 1, '水': 2, '木': 3, '金': 4, '土': 5, '日': 6}
RANGE = re.compile(r'(\d{4})年(\d+)月(\d+)日?(?:～|~|から)(?:(\d+)月)?(\d+)日')
TOK = r'(\d+\.\d|－|-|―|—)'


def parse_blocks(text, year, vname, kai):
    """2019〜2022 ごろの様式：週ごとの塊（日付の範囲、曜日の見出し、行 = 項目、列 = 曜日）。測定時刻・使用コースは無い。
    列の日付は、範囲の中でその曜日に当たる日。開催日次は後で DB の開催日から付ける。"""
    from datetime import date, timedelta
    rows, skipped = [], []
    code, ja = VENUES[vname]
    lines = [l.strip().replace('　', ' ') for l in text.splitlines()]
    i = 0
    while i < len(lines):
        m = RANGE.search(lines[i])
        if not m:
            i += 1
            continue
        y, m1, d1, m2, d2 = int(m[1]), int(m[2]), int(m[3]), int(m[4] or m[2]), int(m[5])
        start = date(y, m1, d1)
        end = date(y + (1 if m2 < m1 else 0), m2, d2)
        j = i + 1
        while j < len(lines) and '曜日' not in lines[j]:
            j += 1
        if j >= len(lines):
            break
        wds = re.findall(r'(\S)曜日', lines[j])
        dates = []
        for w in wds:
            c = [start + timedelta(k) for k in range((end - start).days + 1) if (start + timedelta(k)).weekday() == WD[w]]
            dates.append(c[0] if c else None)
        vals = {}
        k = j + 1
        section = None
        while k < len(lines) and not RANGE.search(lines[k]) and not re.match(r'^第\S*日', lines[k]):
            l = lines[k]
            if l.startswith('芝コース含水率'):
                section = 'turf'
            elif l.startswith('ダートコース含水率'):
                section = 'dirt'
            nums = re.findall(TOK, l)
            if len(nums) >= len(wds) and nums:
                nums = nums[-len(wds):]
                if 'クッション値' in l:
                    vals.setdefault('cushion', nums)
                elif 'ゴール前' in l and section:
                    vals.setdefault(f'{section}_goal', nums)
                elif ('コーナー' in l) and section:
                    vals.setdefault(f'{section}_4c', nums)
            k += 1
        for n, (w, dt) in enumerate(zip(wds, dates)):
            if dt is None:
                skipped.append(f'{lines[i]} {w}曜日：範囲に無い')
                continue
            rows.append(dict(year=year, venue_code=code, venue=ja, kai=int(kai), day_no='', date=dt.strftime('%Y%m%d'), weekday=w,
                             turf_course='', cushion_time='', cushion=val(vals.get('cushion', [''] * len(wds))[n]),
                             moist_time='', turf_goal=val(vals.get('turf_goal', [''] * len(wds))[n]),
                             turf_4c=val(vals.get('turf_4c', [''] * len(wds))[n]), dirt_goal=val(vals.get('dirt_goal', [''] * len(wds))[n]),
                             dirt_4c=val(vals.get('dirt_4c', [''] * len(wds))[n]), source_pdf=f'{BASE}{year}pdf/{vname}{kai}.pdf',
                             layout='block'))
        i = k
    return rows, skipped


def parse(path, year, vname, kai):
    import pdfplumber
    rows, skipped = [], []
    with pdfplumber.open(path) as p:
        text = '\n'.join(pg.extract_text() or '' for pg in p.pages)
    if not text.strip():
        return [], [f'テキスト層が無い（画像だけの PDF）']
    if '使用コース' not in text:
        return parse_blocks(text, year, vname, kai)
    for line in text.splitlines():
        line = line.strip().replace('　', ' ')
        if not re.search(r'\d+月\s*\d+日', line):
            continue
        m = ROW.match(line)
        if not m:
            skipped.append(line)
            continue
        day, mo, dd, wd, course, ct, cv, mt, tg, t4, dg, d4 = m.groups()
        code, ja = VENUES[vname]
        rows.append(dict(year=year, venue_code=code, venue=ja, kai=int(kai), day_no=int(day) if day else '',
                         date=f'{year}{int(mo):02d}{int(dd):02d}', weekday=wd,
                         turf_course=val(course).translate(str.maketrans('ＡＢＣＤ', 'ABCD')) if course else '',
                         cushion_time=val(ct), cushion=val(cv), moist_time=val(mt), turf_goal=val(tg), turf_4c=val(t4),
                         dirt_goal=val(dg), dirt_4c=val(d4), source_pdf=f'{BASE}{year}pdf/{vname}{kai}.pdf', layout='table'))
    return rows, skipped


def db_race_days(y0, y1):
    import pymysql
    from build_forecasts import settings
    c = pymysql.connect(**settings.pymysql_kwargs)
    with c.cursor() as q:
        q.execute("""SELECT DISTINCT KEIBAJO_CODE, CONCAT(KAISAI_NEN,KAISAI_GAPPI), KAISAI_KAI, KAISAI_NICHIME FROM race_shosai
                     WHERE KAISAI_NEN BETWEEN %s AND %s AND KEIBAJO_CODE BETWEEN '01' AND '10' AND DATA_KUBUN='7'""", (str(y0), str(y1)))
        out = {(a, b): (int(k), int(n)) for a, b, k, n in q.fetchall()}
    c.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--years', default='2019-2026')
    a = ap.parse_args()
    y0, y1 = map(int, a.years.split('-'))
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    rows, skipped, files = [], [], 0
    for y in range(y0, y1 + 1):
        for vname, kai in pdf_list(y):
            p = PDF_DIR / f'{y}_{vname}{kai}.pdf'
            if not p.exists():
                p.write_bytes(get(f'{BASE}{y}pdf/{vname}{kai}.pdf'))
                time.sleep(1.0)
            r, s = parse(p, y, vname, kai)
            files += 1
            rows += r
            skipped += [(p.name, x) for x in s]
        print(f'{y}: {len(rows)} 行（累計）', flush=True)
    rows.sort(key=lambda r: (r['date'], r['venue_code']))
    days = db_race_days(max(y0, 2020), y1)
    for r in rows:
        r['day_no_source'] = 'pdf' if r['day_no'] != '' else ''
        if r['layout'] == 'block' and (r['venue_code'], r['date']) in days:
            k, n = days[(r['venue_code'], r['date'])]
            if k == r['kai']:
                r['day_no'], r['day_no_source'] = n, 'db'
    cols = list(rows[0])
    with open(OUT / 'cushion_moisture.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    # DB の開催日との突き合わせ（DATA_KUBUN 7 = 成績確定のレース）
    have = {(r['venue_code'], r['date']) for r in rows if r['day_no'] != ''}
    have_any = {(r['venue_code'], r['date']) for r in rows}
    missing = sorted(k for k in days if k not in have_any)
    mism = [r for r in rows if r['day_no_source'] == 'pdf' and (r['venue_code'], r['date']) in days
            and days[(r['venue_code'], r['date'])] != (r['kai'], r['day_no'])]
    extra = sorted((r['venue_code'], r['date']) for r in rows if r['day_no_source'] == 'pdf' and (r['venue_code'], r['date']) not in days
                   and int(r['date'][:4]) >= 2020)
    by_year = {}
    for r in rows:
        by_year.setdefault(r['year'], [0, 0, 0])
        by_year[r['year']][0] += 1
        by_year[r['year']][1] += r['day_no'] != ''
        by_year[r['year']][2] += r['cushion'] != ''
    L = ['# クッション値・含水率の取得状況（T5 項目2）', '',
         f'生成：`python -I scripts/external/jra_cushion.py --years {a.years}`（{time.strftime("%Y-%m-%d %H:%M")}）。PDF {files} 本、{len(rows)} 行。', '',
         '| 年 | 測定日の行 | うち開催日 | クッション値あり |', '|---|---|---|---|']
    L += [f'| {y} | {v[0]} | {v[1]} | {v[2]} |' for y, v in sorted(by_year.items())]
    L += ['', f'DB の開催日（2020 年以降、成績確定）{len(days)} 日のうち、この表に行が無い日：{len(missing)}',
          f'開催日次・回が DB と食い違う行：{len(mism)}', f'この表で開催日（日次あり）なのに DB に無い日（2020 年以降）：{len(extra)}',
          f'読めずに飛ばした日付行：{len(skipped)}', '']
    if missing:
        L += ['DB にあって表に無い日（先頭 40）：', ''] + [f'- {v} {d}' for v, d in missing[:40]] + ['']
    if mism:
        L += ['食い違い（先頭 20）：', ''] + [f'- {r["venue"]} {r["date"]} 表 {r["kai"]}回{r["day_no"]}日 / DB {days[(r["venue_code"], r["date"])]}' for r in mism[:20]] + ['']
    if skipped:
        L += ['飛ばした行（先頭 20）：', ''] + [f'- {f}: `{x}`' for f, x in skipped[:20]] + ['']
    (OUT / 'coverage.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    print('\n'.join(L))


if __name__ == '__main__':
    main()
