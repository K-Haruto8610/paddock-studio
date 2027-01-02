"""v4 工程 0 の抽出（docs/race-simulator-v4-design.md 6.0）。DB は読み取り専用。

  python -I scripts/v4/data.py [--today YYYY-MM-DD]   -> outputs/v4/runs.pkl, outputs/v4/races.pkl, outputs/v4/schema.json

scripts/v3/data.py を参照コミット b8ec400（exp/v3-s4-perrun）に固定して移植した。load / leader_marks / build は v3 のまま
（読む列を足しただけ）で、v3 の列の定義は変えていない。6.0 の表の拡張列は extend() で足す：
  騎手        jockey = KISHU_CODE（ID、発走前の乗り替わり後の騎手）、jockey_name（表示）、jockey_changed（HENKOMAE_KISHU_CODE あり）
  見習い      minarai = KISHU_MINARAI_CODE（0〜4・9）
  調教師      trainer = CHOKYOSHI_CODE（ID）、trainer_name（表示）
  馬体重      bw_prior = 同じ馬の、日付が厳密に前の走の BATAIJU の直近の有効値（999・0・空白は欠損）。取れない走は
              （年齢・性）別の中央値（公開系の締切 2025-06-01 より前の bw_prior から）で補い、bw_prior_imputed を立てる。
              その走の BATAIJU は保存しない（4.4 の禁止事項。次走以降の bw_prior を作るためだけに読む）
  角の元表記  races.corner{k}（CORNERk、その欄の物理的な角）と races.passing{k}（KAKU_TSUKA_JUNIk そのまま）、k = 1..4
  記号別の累積数  runs.c{c}_ab / _none / _comma / _dash / _eq：物理的な角 c（同じ角を 2 回通る長距離は後の通過、v3 と同じ）の
              通過順表記で、先頭から自分までに現れた記号の数（併走 '()'・記号なし・','・'-'・'='）。c{c}_order は表記の中の
              並び（0 = 先頭）、l{c} は併走群の中の位置（0 = 最内）、w{c} は併走群の頭数。
              表記の末尾に 2 つ以上の空白を挟んで載る馬は、その角を通過していない馬（工程 0 の確認：2020〜2026 年で異常区分 0 の
              馬は 1 頭もおらず、取消 485・競走除外 655・競走中止 497）なので、v4 の列では欠損にする（v3 の parse_passing は
              空白を読み飛ばして最後尾に並べる。v3 の g{c} は移植のまま残す）。通過した馬と末尾の馬を合わせた集合がその
              レースの行の馬番の集合と一致しない角は欠損にする（v3 と同じ規則）
  斤量        weight = FUTAN_JURYO / 10（kg、v3 のまま。馬体重と取り違えない）
増減（ZOGEN_*）・オッズ・人気・払戻・賞金の列は読まない。全列の型・単位・欠損・観測の時点・生成元は schema.json に書く。
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pymysql

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from build_forecasts import settings, number, clean  # noqa: E402
import pace_model as pm  # noqa: E402
from forecast_dates import card_day, year_for  # noqa: E402
import diagnose_margins as dm  # noqa: E402
import courses as cs  # noqa: E402

OUT = pm.ROOT / 'outputs' / 'v4'
NORMAL_IJO = ('', '0')
PUBLIC_FIT_END = '20250601'  # 6.2 公開系の締切
SEP_NAMES = {'()': 'ab', '': 'none', ',': 'comma', '-': 'dash', '=': 'eq'}


# ---------------------------------------------------------------- v3（b8ec400）の移植。読む列を足した以外は変えていない
def load(today_s):
    year = year_for(card_day(today_s))
    c = pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)
    laps = ','.join(f'r.LAP_TIME{i}' for i in range(1, 26))
    with c.cursor() as q:
        q.execute(f"""SELECT r.RACE_CODE,r.KAISAI_NEN,r.KAISAI_GAPPI,r.KEIBAJO_CODE,r.KYOSOMEI_HONDAI,r.GRADE_CODE,
          r.KYOSO_JOKEN_CODE_SAIJAKUNEN,r.KYORI,r.TRACK_CODE,r.SHUSSO_TOSU,r.ZENHAN_3F,r.SHIBA_BABAJOTAI_CODE,r.DIRT_BABAJOTAI_CODE,{laps},
          r.CORNER1,r.KAKU_TSUKA_JUNI1,r.CORNER2,r.KAKU_TSUKA_JUNI2,r.CORNER3,r.KAKU_TSUKA_JUNI3,r.CORNER4,r.KAKU_TSUKA_JUNI4,
          u.UMABAN,u.WAKUBAN,u.KETTO_TOROKU_BANGO,u.BAMEI,u.SEIBETSU_CODE,u.BAREI,u.FUTAN_JURYO,u.BLINKER_SHIYO_KUBUN,
          u.IJO_KUBUN_CODE,u.KAKUTEI_CHAKUJUN,u.SOHA_TIME,u.TIME_SA,u.KOHAN_3F,
          u.CORNER1_JUNI,u.CORNER2_JUNI,u.CORNER3_JUNI,u.CORNER4_JUNI,
          u.KISHU_CODE,u.KISHUMEI_RYAKUSHO,u.HENKOMAE_KISHU_CODE,u.KISHU_MINARAI_CODE,
          u.CHOKYOSHI_CODE,u.CHOKYOSHIMEI_RYAKUSHO,u.BATAIJU
          FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
          WHERE r.KAISAI_NEN BETWEEN '2020' AND %s
          AND r.KEIBAJO_CODE BETWEEN '01' AND '10' AND r.TRACK_CODE BETWEEN '10' AND '29'
          ORDER BY r.KAISAI_NEN,r.KAISAI_GAPPI,r.RACE_CODE,u.UMABAN""", (year,))
        rows = pd.DataFrame(q.fetchall())
    c.close()
    rows['date'] = rows.KAISAI_NEN + rows.KAISAI_GAPPI
    return rows[rows.date < today_s].drop_duplicates(['RACE_CODE', 'UMABAN']).reset_index(drop=True)


def leader_marks(r):
    """Cumulative leader time at the 200 m marks counted back from the post: index k = time at distance - 200 k ...
    returned in race order (from the first mark after the start to the post). The first lap is distance mod 200
    (or 200)."""
    dist = int(r.KYORI)
    n = int(np.ceil(dist / 200))
    lap = np.array([number(r[f'LAP_TIME{i}']) for i in range(1, n + 1)], float) / 10
    if len(lap) < n or np.isnan(lap).any() or (lap <= 0).any() or lap.sum() < dist / 20:
        return None
    return np.cumsum(lap)


def build(rows):
    for col in ['KYORI', 'TRACK_CODE', 'SHUSSO_TOSU', 'UMABAN', 'WAKUBAN', 'BAREI', 'FUTAN_JURYO', 'KOHAN_3F', 'KAKUTEI_CHAKUJUN']:
        rows[col] = rows[col].map(number)
    rows = rows[rows.KYORI.between(1000, 3600) & rows.SHUSSO_TOSU.between(2, 18) & rows.UMABAN.between(1, 18)].copy()
    first = rows.drop_duplicates('RACE_CODE').set_index('RACE_CODE')
    names_ok = rows.groupby('RACE_CODE').BAMEI.agg(lambda s: bool(s.map(clean).all()))
    races = pd.DataFrame({
        'date': first.date, 'venue': first.KEIBAJO_CODE.astype(int), 'track': first.TRACK_CODE.astype(int),
        'distance': first.KYORI, 'field': first.SHUSSO_TOSU, 'surface': (first.TRACK_CODE >= 23).astype(int),
        'name_ok': first.KYOSOMEI_HONDAI.map(clean) & names_ok,
        'cls': [pm.class_level(g, k) for g, k in zip(first.GRADE_CODE, first.KYOSO_JOKEN_CODE_SAIJAKUNEN)],
    })
    going = np.where(races.surface == 1, first.DIRT_BABAJOTAI_CODE.map(number), first.SHIBA_BABAJOTAI_CODE.map(number))
    races['going'] = pd.Series(going, index=races.index).where(lambda g: g.between(1, 4))
    races['kind'] = [cs.kind_of(v, t) for v, t in zip(races.venue, races.track)]
    races['lead'] = [leader_marks(r) for _, r in first.iterrows()]
    z3 = first.ZENHAN_3F.map(number)   # pace_model.load_frame と同じ規則（先頭の前半 3F、0.1 秒単位で 300〜450 だけ）
    races['early3'] = (z3 / 10).where(z3.between(300, 450))
    counts = rows.groupby('RACE_CODE').UMABAN.nunique()
    races['complete'] = counts.reindex(races.index) == races.field
    races['named'] = races.name_ok
    races = races.drop(columns='name_ok')

    runs = pd.DataFrame({
        'RACE_CODE': rows.RACE_CODE, 'date': rows.date, 'horse': rows.KETTO_TOROKU_BANGO, 'UMABAN': rows.UMABAN.astype(int),
        'waku': rows.WAKUBAN, 'age': rows.BAREI, 'sex': rows.SEIBETSU_CODE.map(number), 'weight': rows.FUTAN_JURYO / 10,
        'blinker': rows.BLINKER_SHIYO_KUBUN.map({'0': 0, '1': 1}).fillna(0),
        'normal': rows.IJO_KUBUN_CODE.fillna('0').str.strip().isin(NORMAL_IJO),
        'fin': rows.KAKUTEI_CHAKUJUN.where(rows.KAKUTEI_CHAKUJUN.between(1, 18)),
    })
    runs['soha'] = rows.SOHA_TIME.map(pm.soha_seconds)
    runs['last3'] = (rows.KOHAN_3F / 10).where(rows.KOHAN_3F.between(280, 500))
    runs['t600'] = runs.soha - runs.last3
    sa = rows.TIME_SA.map(lambda v: number(str(v).strip()) if str(v).strip() not in ('', '9999') else np.nan)
    runs['finish_gap'] = (sa.clip(lower=0) / 10).where(sa.abs() < 9000)
    field = rows.RACE_CODE.map(races.field)
    for c in (1, 2, 3, 4):
        rank = rows[f'CORNER{c}_JUNI'].map(number)
        runs[f'r{c}'] = ((rank - 1) / (field - 1).clip(lower=1)).where(rank.between(1, field))
        runs[f'g{c}'] = np.nan
    # gaps from the passing strings (pace_model.add_labels: a repeated corner keeps the latest pass)
    g = {c: np.full(len(runs), np.nan) for c in (1, 2, 3, 4)}
    pos = pd.Series(np.arange(len(runs)), index=runs.index)
    for code, idx in rows.groupby('RACE_CODE').groups.items():
        r = rows.loc[idx[0]]
        nums = rows.loc[idx, 'UMABAN'].astype(int).to_numpy()
        for k in (1, 2, 3, 4):
            corner = str(r[f'CORNER{k}'] or '0').strip()
            if corner not in ('1', '2', '3', '4'):
                continue
            try:
                parsed = pm.parse_passing(r[f'KAKU_TSUKA_JUNI{k}'])
            except ValueError:
                continue
            if not parsed or set(parsed) != set(nums):
                continue
            g[int(corner)][pos[idx].to_numpy()] = [parsed[n][0] for n in nums]
    for c in (1, 2, 3, 4):
        runs[f'g{c}'] = g[c]
    return races, runs.reset_index(drop=True), rows  # v4: rows も返す（拡張列を同じ行から作るため）


# ---------------------------------------------------------------- 6.0 の拡張列
def strip(s):
    return s.fillna('').astype(str).str.strip()


def body_weight_prior(all_rows):
    """(KETTO_TOROKU_BANGO, date) -> その日より厳密に前の走の BATAIJU の直近の有効値（kg）。999・0・空白は欠損。"""
    bw = pd.to_numeric(strip(all_rows.BATAIJU), errors='coerce')
    bw = bw.where(bw.between(1, 998))
    t = pd.DataFrame({'h': all_rows.KETTO_TOROKU_BANGO.to_numpy(), 'date': all_rows.date.to_numpy(), 'bw': bw.to_numpy()})
    day = t.groupby(['h', 'date']).bw.last()  # 1 日 1 走。last は欠損を飛ばす
    prior = day.groupby(level=0).shift(1).groupby(level=0).ffill()
    return prior, int((strip(all_rows.BATAIJU) == '999').sum())


def split_passing(text):
    """通過順表記を（通過した部分, 末尾の通過していない馬の集合）に分ける。末尾は右端の空白を除いたあと、2 つ以上の空白の後ろ。"""
    s = (text or '').rstrip()
    m = re.search(r'\s{2,}([\d\s(),\-=*]+)$', s)
    if not m:
        return s, set()
    return s[:m.start()], {int(u) for u in re.findall(r'\d+', m.group(1))}


def corner_symbols(rows, races, runs):
    """物理的な角ごとの記号別の累積数・表記の中の並び・併走群の中の位置と頭数（v3 の g{c} と同じ採否の規則）。"""
    n = len(runs)
    out = {}
    for c in (1, 2, 3, 4):
        for name in list(SEP_NAMES.values()) + ['order', 'lane', 'size']:
            out[(c, name)] = np.full(n, np.nan)
    rejected = {'unparsable': 0, 'set_mismatch': 0, 'absent_horses': 0}  # rows は runs と同じ並び（extend で確かめる）
    for code, x in rows.groupby('RACE_CODE', sort=False):
        r = x.iloc[0]
        nums = x.UMABAN.astype(int).to_numpy()
        at = x.index.to_numpy()
        for k in (1, 2, 3, 4):
            corner = str(r[f'CORNER{k}'] or '0').strip()
            if corner not in ('1', '2', '3', '4'):
                continue
            head, absent = split_passing(r[f'KAKU_TSUKA_JUNI{k}'])
            try:
                parsed = pm.parse_passing(head)
                seq = dm.separators(head)
            except ValueError:
                rejected['unparsable'] += 1
                continue
            if not parsed or set(parsed) & absent or set(parsed) | absent != set(nums) or {u for u, _ in seq} != set(parsed):
                rejected['set_mismatch'] += 1
                continue
            rejected['absent_horses'] += len(absent)
            cnt = dict.fromkeys(SEP_NAMES, 0)
            info = {}
            for order, (u, sep) in enumerate(seq):
                if sep is not None:
                    cnt[sep] += 1
                info[u] = (order, dict(cnt))
            c = int(corner)
            for i, u in zip(at, nums):
                if u in absent:
                    continue
                order, cc = info[u]
                out[(c, 'order')][i] = order
                for s, name in SEP_NAMES.items():
                    out[(c, name)][i] = cc[s]
                out[(c, 'lane')][i] = parsed[u][1]
                out[(c, 'size')][i] = parsed[u][2]
    cols = {}
    for c in (1, 2, 3, 4):
        for name in SEP_NAMES.values():
            cols[f'c{c}_{name}'] = out[(c, name)]
        cols[f'c{c}_order'] = out[(c, 'order')]
        cols[f'l{c}'] = out[(c, 'lane')]
        cols[f'w{c}'] = out[(c, 'size')]
    return pd.DataFrame(cols, index=runs.index), rejected


def extend(all_rows, rows, races, runs):
    rows = rows.reset_index(drop=True)
    assert (rows.RACE_CODE.to_numpy() == runs.RACE_CODE.to_numpy()).all() and (rows.UMABAN.astype(int).to_numpy() == runs.UMABAN.to_numpy()).all()
    info = {}
    # 騎手・見習い・調教師
    runs['jockey'] = strip(rows.KISHU_CODE)
    runs['jockey_name'] = strip(rows.KISHUMEI_RYAKUSHO).str.replace('　', '', regex=False).str.replace(' ', '', regex=False)
    before = strip(rows.HENKOMAE_KISHU_CODE)
    runs['jockey_changed'] = before.ne('') & before.ne('00000')
    runs['minarai'] = pd.to_numeric(strip(rows.KISHU_MINARAI_CODE), errors='coerce')
    runs['trainer'] = strip(rows.CHOKYOSHI_CODE)
    runs['trainer_name'] = strip(rows.CHOKYOSHIMEI_RYAKUSHO).str.replace('　', '', regex=False).str.replace(' ', '', regex=False)
    k = runs[['jockey', 'jockey_name']]
    several_names = k.groupby('jockey').jockey_name.nunique()
    several_codes = k.groupby('jockey_name').jockey.nunique()
    info['jockey_code_name'] = {
        'codes': int(k.jockey.nunique()), 'names': int(k.jockey_name.nunique()),
        'codes_with_several_names': {c: sorted(k.jockey_name[k.jockey == c].unique().tolist()) for c in several_names[several_names > 1].index},
        'names_with_several_codes': {nm: sorted(k.jockey[k.jockey_name == nm].unique().tolist()) for nm in several_codes[several_codes > 1].index},
        'blank_or_zero_codes': int((runs.jockey.isin(['', '00000'])).sum()),
    }
    info['trainer_blank_or_zero'] = int(runs.trainer.isin(['', '00000']).sum())
    # 前日以前の直近の馬体重
    prior, n999 = body_weight_prior(all_rows)
    key = pd.MultiIndex.from_arrays([runs.horse, runs.date])
    runs['bw_prior'] = pd.Series(key.map(prior), index=runs.index).astype(float)
    fit = runs[(runs.date < PUBLIC_FIT_END) & runs.bw_prior.notna()]
    med = fit.groupby(['age', 'sex']).bw_prior.median()
    overall = float(fit.bw_prior.median())
    fill = pd.Series([med.get((a, s), overall) for a, s in zip(runs.age, runs.sex)], index=runs.index)
    runs['bw_prior_imputed'] = runs.bw_prior.isna()
    runs['bw_prior'] = runs.bw_prior.fillna(fill)
    info['body_weight'] = {'rows_999': n999, 'prior_rate_by_year': (~runs.bw_prior_imputed).groupby(runs.date.str[:4]).mean().round(4).to_dict(),
                           'impute_median_by_age_sex': {f'{int(a)}-{int(s)}': float(v) for (a, s), v in med.items() if a == a and s == s},
                           'impute_overall_median': overall, 'impute_fit_end': PUBLIC_FIT_END}
    # 角の元表記と記号別の累積数
    first = rows.drop_duplicates('RACE_CODE').set_index('RACE_CODE').reindex(races.index)
    for k in (1, 2, 3, 4):
        races[f'corner{k}'] = strip(first[f'CORNER{k}'])
        races[f'passing{k}'] = first[f'KAKU_TSUKA_JUNI{k}'].fillna('').astype(str)
    sym, rejected = corner_symbols(rows, races, runs)
    info['passing_rejected'] = rejected
    runs = pd.concat([runs, sym], axis=1)
    # v3 の g{c}（GAP_LENGTHS の馬身）と記号別の累積数から作る馬身が、通過した馬で一致するか。v3 の g{c} が通過していない
    # 馬（末尾の馬）に付けた値の数も数える
    for c in (1, 2, 3, 4):
        lengths = sum(runs[f'c{c}_{SEP_NAMES[s]}'] * dm.MIDDLE[s] for s in SEP_NAMES)
        both = runs[f'g{c}'].notna() & lengths.notna()
        info[f'g{c}_matches_counts'] = bool(np.allclose(lengths[both], runs.loc[both, f'g{c}']))
        info[f'g{c}_v3_values_on_absent_horses'] = int((runs[f'g{c}'].notna() & lengths.isna()).sum())
        info[f'g{c}_counts_without_v3'] = int((runs[f'g{c}'].isna() & lengths.notna()).sum())
        info[f'r{c}_on_absent_horses'] = int((runs[f'r{c}'].notna() & runs[f'g{c}'].notna() & lengths.isna()).sum())
    return races, runs, info


# ---------------------------------------------------------------- schema
def col(dtype, unit, missing, observed, source):
    return {'dtype': dtype, 'unit': unit, 'missing': missing, 'observed': observed, 'source': source}


PRE = '発走前（出馬表で確定）'
DAYBEFORE = '前日まで（その日より厳密に前の走だけ）'
RESULT = 'その走の結果（予想するレースの特徴量には使わない）'
RACES_SCHEMA = {
    'date': col('str', 'YYYYMMDD', 'なし', PRE, 'race_shosai.KAISAI_NEN + KAISAI_GAPPI'),
    'venue': col('int', '場コード 1〜10', 'なし', PRE, 'race_shosai.KEIBAJO_CODE'),
    'track': col('int', 'JV TRACK_CODE 10〜29', 'なし', PRE, 'race_shosai.TRACK_CODE'),
    'distance': col('float', 'm', 'なし（1000〜3600 に絞る）', PRE, 'race_shosai.KYORI'),
    'field': col('float', '頭', 'なし（2〜18 に絞る）', PRE, 'race_shosai.SHUSSO_TOSU'),
    'surface': col('int', '0 芝 / 1 ダート', 'なし', PRE, 'TRACK_CODE >= 23'),
    'cls': col('int', '0 新馬・未勝利 〜 7 GⅠ', 'なし', PRE, 'pace_model.class_level(GRADE_CODE, KYOSO_JOKEN_CODE_SAIJAKUNEN)'),
    'going': col('float', '1 良 〜 4 不良', '1〜4 以外は NaN', '発走前（当日の発表）', 'SHIBA_ / DIRT_BABAJOTAI_CODE'),
    'kind': col('str', 'turf / outer / dirt / straight', 'なし', PRE, 'courses.kind_of(venue, track)'),
    'lead': col('ndarray|None', '秒（先頭の累積時刻、200m 標識ごと、レース順）', 'ラップの欠け・0・合計が短すぎる → None', RESULT, 'race_shosai.LAP_TIME1..n（leader_marks）'),
    'early3': col('float', '秒（先頭の前半 3F）', 'ZENHAN_3F が 300〜450（0.1 秒）の外は NaN', RESULT, 'race_shosai.ZENHAN_3F / 10（pace_model.load_frame と同じ規則。そのレース自身の特徴量には使わない）'),
    'complete': col('bool', '', 'なし', '—', '行の馬番の数 == field'),
    'named': col('bool', '', 'なし', '—', 'レース名と全馬名が clean（v2.0 の学習の規則）'),
    **{f'corner{k}': col('str', "物理的な角 '1'〜'4'（欄 k の角）", "空白・'0' は欄なし", RESULT, f'race_shosai.CORNER{k}') for k in (1, 2, 3, 4)},
    **{f'passing{k}': col('str', '通過順表記（元のまま）', '空文字 = なし', RESULT, f'race_shosai.KAKU_TSUKA_JUNI{k}') for k in (1, 2, 3, 4)},
}
RUNS_SCHEMA = {
    'RACE_CODE': col('str', '', 'なし', PRE, 'umagoto_race_joho.RACE_CODE（結合キー）'),
    'date': col('str', 'YYYYMMDD', 'なし', PRE, 'race_shosai'),
    'horse': col('str', '血統登録番号', 'なし', PRE, 'KETTO_TOROKU_BANGO（馬の結合キー）'),
    'UMABAN': col('int', '馬番', 'なし', PRE, 'UMABAN（レース内の結合キー）'),
    'waku': col('float', '枠番 1〜8', 'なし', PRE, 'WAKUBAN'),
    'age': col('float', '歳', 'なし', PRE, 'BAREI'),
    'sex': col('float', '1 牡 / 2 牝 / 3 騸', 'なし', PRE, 'SEIBETSU_CODE'),
    'weight': col('float', 'kg（斤量。馬体重ではない）', 'なし', PRE, 'FUTAN_JURYO / 10'),
    'blinker': col('float', '0/1', '欠損は 0', PRE, 'BLINKER_SHIYO_KUBUN'),
    'normal': col('bool', '', 'なし', RESULT, "IJO_KUBUN_CODE が '' / '0'"),
    'fin': col('float', '着順 1〜18', '範囲外は NaN', RESULT, 'KAKUTEI_CHAKUJUN'),
    'soha': col('float', '秒', '0000・9999・不正は NaN', RESULT, 'SOHA_TIME（MSSs）'),
    'last3': col('float', '秒', '28.0〜50.0 の外（999 を含む）は NaN', RESULT, 'KOHAN_3F / 10'),
    't600': col('float', '秒（発馬からその馬が残り 600m を通過するまで）', 'soha・last3 のどちらかが欠けると NaN', RESULT, 'soha - last3'),
    'finish_gap': col('float', '秒（勝ち馬から）', "TIME_SA が空・'9999'・範囲外は NaN", RESULT, 'max(TIME_SA, 0) / 10'),
    **{f'r{c}': col('float', '正規化順位 (順位-1)/(field-1)', '範囲外・欠けは NaN', RESULT, f'CORNER{c}_JUNI（物理的な角、後の通過）') for c in (1, 2, 3, 4)},
    **{f'g{c}': col('float', '馬身（pace_model.GAP_LENGTHS の帯の中央）', '表記なし・解析不能・馬の集合の不一致は NaN', RESULT, '通過順表記（pace_model.parse_passing、v3 と同じ）') for c in (1, 2, 3, 4)},
    'rating_pre': col('float', 'レーティング（rating_index）', '初出走は 0 付近（収縮）', DAYBEFORE, 'scripts/rating_index.py（日単位で更新）'),
    'jockey': col('str', '騎手コード（5 桁、ID）', 'なし（全行で 00000 以外、工程 0）', PRE, 'KISHU_CODE（乗り替わり後）'),
    'jockey_name': col('str', '表示用', 'なし', PRE, 'KISHUMEI_RYAKUSHO（空白除去）'),
    'jockey_changed': col('bool', '発走前の乗り替わり', 'なし', PRE, "HENKOMAE_KISHU_CODE が空・'00000' 以外"),
    'minarai': col('float', '見習いの区分 0〜4・9', 'なし', PRE, 'KISHU_MINARAI_CODE'),
    'trainer': col('str', '調教師コード（5 桁、ID）', 'なし', PRE, 'CHOKYOSHI_CODE'),
    'trainer_name': col('str', '表示用', 'なし', PRE, 'CHOKYOSHIMEI_RYAKUSHO（空白除去）'),
    'bw_prior': col('float', 'kg（前日以前の直近の有効な馬体重）', f'取れない走は（年齢・性）別の中央値（{PUBLIC_FIT_END} より前）で補う', DAYBEFORE, 'BATAIJU（999・0・空白は欠損。その走の値は保存しない）'),
    'bw_prior_imputed': col('bool', 'bw_prior を補ったか', 'なし', DAYBEFORE, 'bw_prior が欠けていた走'),
    **{f'c{c}_{nm}': col('float', f"個数（先頭から自分までの記号 '{s}'）" if s != '()' else '個数（先頭から自分までの併走の記号）',
                         '表記なし・解析不能・馬の集合の不一致、表記の末尾（2 つ以上の空白の後ろ）に載る通過していない馬は NaN', RESULT, f'物理的な角 {c} の通過順表記（diagnose_margins.separators、末尾を除いた部分）')
       for c in (1, 2, 3, 4) for s, nm in SEP_NAMES.items()},
    **{f'c{c}_order': col('float', '表記の中の並び（0 = 先頭）', '同上', RESULT, f'物理的な角 {c} の通過順表記') for c in (1, 2, 3, 4)},
    **{f'l{c}': col('float', '併走群の中の位置（0 = 最内）', '同上', RESULT, f'物理的な角 {c} の通過順表記（pace_model.parse_passing）') for c in (1, 2, 3, 4)},
    **{f'w{c}': col('float', '併走群の頭数', '同上', RESULT, f'物理的な角 {c} の通過順表記（pace_model.parse_passing）') for c in (1, 2, 3, 4)},
}


def write_schema(races, runs, info, today_s):
    for name, frame, schema in (('races', races, RACES_SCHEMA), ('runs', runs, RUNS_SCHEMA)):
        missing = [c for c in frame.columns if c not in schema]
        extra = [c for c in schema if c not in frame.columns]
        if missing or extra:
            raise SystemExit(f'schema mismatch in {name}: undocumented {missing}, absent {extra}')
    path = OUT / 'schema.json'
    old = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    max_src = str(runs.date.max())
    doc = {
        'races': {c: {**RACES_SCHEMA[c], 'pandas_dtype': str(races[c].dtype), 'missing_share': float(races[c].isna().mean())} for c in races.columns},
        'runs': {c: {**RUNS_SCHEMA[c], 'pandas_dtype': str(runs[c].dtype), 'missing_share': float(runs[c].isna().mean())} for c in runs.columns},
        'data_meta': {'today': today_s, 'max_source_date': max_src, 'public_fit_end': PUBLIC_FIT_END, 'ported_from': 'scripts/v3/data.py @ b8ec400',
                      'rows': {'races': int(len(races)), 'runs': int(len(runs))}, **info},
    }
    if 'transitions' in old:  # transitions.py が足した節は残す
        doc['transitions'] = old['transitions']
        doc['transitions_meta'] = old.get('transitions_meta', {})
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--today')
    args = ap.parse_args()
    today_s = (args.today or date.today().isoformat()).replace('-', '')
    OUT.mkdir(parents=True, exist_ok=True)
    all_rows = load(today_s)
    races, runs, rows = build(all_rows.copy())
    races, runs, info = extend(all_rows, rows, races, runs)
    import rating_index as ri
    rt = ri.ratings(ri.load_card_runs(today_s))
    runs = runs.merge(rt[['RACE_CODE', 'UMABAN', 'rating_pre']], on=['RACE_CODE', 'UMABAN'], how='left')
    runs = runs[list(RUNS_SCHEMA)]
    races.to_pickle(OUT / 'races.pkl')
    runs.to_pickle(OUT / 'runs.pkl')
    write_schema(races, runs, info, today_s)
    print(f'races {len(races)} (named {int(races.named.sum())}, complete {int(races.complete.sum())}, '
          f'with laps {int(races.lead.notna().sum())}); runs {len(runs)}; t600 {runs.t600.notna().mean():.4f}; '
          f'rating {runs.rating_pre.notna().mean():.4f}')
    print('jockey code/name:', json.dumps(info['jockey_code_name'], ensure_ascii=False))
    print('body weight: 999 rows', info['body_weight']['rows_999'], 'prior rate', info['body_weight']['prior_rate_by_year'])
    print('passing strings:', info['passing_rejected'])
    print('v3 g vs counts:', {c: (info[f'g{c}_matches_counts'], info[f'g{c}_v3_values_on_absent_horses'], info[f'g{c}_counts_without_v3'], info[f'r{c}_on_absent_horses']) for c in (1, 2, 3, 4)})


if __name__ == '__main__':
    main()
