"""v4 工程 0（docs/race-simulator-v4-design.md 6.0、Astra レビュー F-10）：DB の列の実物確認。読み取り専用。

  python -I scripts/v4/check_columns.py            -> outputs/v4/columns.json と画面の要約

1. SHOW COLUMNS FROM umagoto_race_joho / race_shosai（全列の名前と型）
2. 名前の型（BATAI 馬体重、ZOGEN 増減、CHOKYO 調教師、KISHU 騎手、KOHAN 上がり 3F・4F、KYAKUSHITSU 脚質判定）に当たる列について、2020 年以降の JRA 平地
   （v3 と同じ絞り込み）での年度別の有効率（空白・0 以外）、値の範囲、多い値の上位（異常コードの見当用）
3. 馬体重の候補列ごとに、各走について「前日以前の直近の有効値」が取れる割合（年度別）
4. 計測値の列（馬体重・上がり、MEASURED）は、全桁 9 の値（999 など）を異常コードとして年度別の割合を出し、それを除いた
   有効率と、馬体重は異常コードを除いた「前日以前の直近の有効値」の割合も出す（_excl_anomaly）
SELECT と SHOW だけを使い、DB には書き込まない。認証は既存の設定（build_forecasts.settings）をメモリー内で使う。
"""
import json
import sys
from pathlib import Path

import pandas as pd
import pymysql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_forecasts import settings  # noqa: E402

OUT = ROOT / 'outputs' / 'v4'
PATTERNS = ('BATAI', 'ZOGEN', 'CHOKYO', 'KISHU', 'KOHAN', 'KYAKUSHITSU')
MEASURED = ('BATAI', 'KOHAN')  # 計測値の列：全桁 9 は異常コード
WHERE = """r.KAISAI_NEN BETWEEN '2020' AND '2026' AND r.KEIBAJO_CODE BETWEEN '01' AND '10'
           AND r.TRACK_CODE BETWEEN '10' AND '29'"""


def columns(q, table):
    q.execute(f'SHOW COLUMNS FROM {table}')
    return [{'name': r['Field'], 'type': r['Type']} for r in q.fetchall()]


def valid(s):
    t = s.astype(str).str.strip()
    return t.ne('') & t.ne('None') & ~t.str.fullmatch(r'0+')


def anomaly(s):
    return s.astype(str).str.strip().str.fullmatch(r'9+')


def prior_rate(d, ok, n):
    """同じ馬の、日付が厳密に前の走に有効値が 1 つでもあるか（年度別の割合）。"""
    v = d[n].where(ok)
    prev = v.groupby([d.KETTO_TOROKU_BANGO, d.date]).transform('first')
    day_last = prev.groupby([d.KETTO_TOROKU_BANGO, d.date]).first()
    carried = day_last.groupby(level=0).shift(1)
    carried = carried.groupby(level=0).ffill()
    has_prev = pd.Series(carried.notna().to_numpy(), index=day_last.index)
    has = pd.MultiIndex.from_arrays([d.KETTO_TOROKU_BANGO, d.date]).map(has_prev)
    return pd.Series(has, index=d.index).groupby(d.KAISAI_NEN).mean().round(4).to_dict()


def main():
    c = pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)
    out = {}
    with c.cursor() as q:
        cols = {t: columns(q, t) for t in ('umagoto_race_joho', 'race_shosai')}
        out['columns'] = cols
        cand = [x['name'] for x in cols['umagoto_race_joho'] if any(p in x['name'].upper() for p in PATTERNS)]
        out['candidates'] = cand
        if cand:
            sel = ','.join(f'u.`{n}`' for n in cand)
            q.execute(f"""SELECT r.RACE_CODE,r.KAISAI_NEN,r.KAISAI_GAPPI,u.UMABAN,u.KETTO_TOROKU_BANGO,{sel}
                FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE) WHERE {WHERE}""")
            d = pd.DataFrame(q.fetchall())
        else:
            d = pd.DataFrame()
    c.close()
    stats = {}
    if len(d):
        d['date'] = d.KAISAI_NEN + d.KAISAI_GAPPI
        d = d.drop_duplicates(['RACE_CODE', 'UMABAN']).sort_values(['KETTO_TOROKU_BANGO', 'date'])
        for n in cand:
            ok = valid(d[n])
            num = pd.to_numeric(d[n].astype(str).str.strip(), errors='coerce')
            st = {
                'valid_by_year': ok.groupby(d.KAISAI_NEN).mean().round(4).to_dict(),
                'rows_by_year': d.groupby('KAISAI_NEN').size().to_dict(),
                'numeric_share': float(num.notna().mean()),
                'top_values': d[n].astype(str).str.strip().value_counts().head(15).to_dict(),
            }
            if num.notna().any():
                st['range_valid'] = [float(num[ok].min()), float(num[ok].max())] if ok.any() else None
            if 'BATAI' in n.upper():
                # 前日以前の直近の有効値：同じ馬の、日付が厳密に前の走の有効値が 1 つでもあるか
                st['prior_value_rate_by_year'] = prior_rate(d, ok, n)
            if any(p in n.upper() for p in MEASURED):
                bad = anomaly(d[n])
                ok2 = ok & ~bad
                st['anomaly_by_year'] = bad.groupby(d.KAISAI_NEN).mean().round(4).to_dict()
                st['anomaly_values'] = d[n][bad].astype(str).str.strip().value_counts().to_dict()
                st['valid_excl_anomaly_by_year'] = ok2.groupby(d.KAISAI_NEN).mean().round(4).to_dict()
                if ok2.any():
                    st['range_valid_excl_anomaly'] = [float(num[ok2].min()), float(num[ok2].max())]
                if 'BATAI' in n.upper():
                    st['prior_value_rate_excl_anomaly_by_year'] = prior_rate(d, ok2, n)
            stats[n] = st
    if len(d) and {'KISHU_CODE', 'KISHUMEI_RYAKUSHO'} <= set(d.columns):
        k = d[['KISHU_CODE', 'KISHUMEI_RYAKUSHO']].astype(str).apply(lambda c: c.str.strip())
        out['jockey_code_names'] = {
            'codes_with_several_names': int((k.groupby('KISHU_CODE').KISHUMEI_RYAKUSHO.nunique() > 1).sum()),
            'names_with_several_codes': int((k.groupby('KISHUMEI_RYAKUSHO').KISHU_CODE.nunique() > 1).sum()),
            'codes': int(k.KISHU_CODE.nunique()), 'names': int(k.KISHUMEI_RYAKUSHO.nunique())}
        print('騎手コードと名前:', out['jockey_code_names'])
    out['stats'] = stats
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'columns.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('候補列:', cand)
    for n, st in stats.items():
        print(n, '有効率', st['valid_by_year'], '前日以前の直近値', st.get('prior_value_rate_by_year', '-'))
        if 'anomaly_by_year' in st:
            print('  異常コード', st['anomaly_values'], '割合', st['anomaly_by_year'])
            print('  異常コードを除く有効率', st['valid_excl_anomaly_by_year'], '範囲', st.get('range_valid_excl_anomaly'))
            if 'prior_value_rate_excl_anomaly_by_year' in st:
                print('  異常コードを除く前日以前の直近値', st['prior_value_rate_excl_anomaly_by_year'])
    print('->', OUT / 'columns.json')


if __name__ == '__main__':
    main()
