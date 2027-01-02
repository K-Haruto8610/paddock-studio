"""K6 登録 3・4 節。出馬表と、各開催日の前日までの履歴から 87 列を作る。"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import chain_first as first  # noqa: E402
import chain_strength as strength  # noqa: E402
from refresh_tables import (CUT, FILES, KEY, SOURCES, check_tables, digest, exclusive,
                            require)  # noqa: E402

COLUMNS = strength.columns('first')
RACE = ['field', 'surface', 'cls', 'distance', 'track', 'venue', 'going']
HIST = ['past_r4', 'past_last3', 'past_first_rank', 'past_lead_rate', 'past_first_n']
PRE = KEY + ['horse', 'date', 'jockey', 'minarai', 'jockey_changed', 'blinker', 'age',
             'weight', 'rating_pre', 'waku', 'fig_pre_ctx', 'figure_sd', 'pace_expected'] + RACE + HIST
STARTS = KEY + ['horse', 'date', 'field', 'distance', 'surface', 'cls', 'jockey', 'blinker',
                'c1_order', 'c2_order', 'c3_order', 't600']

# 中止・失格の区別は取得しない。取消・除外以外は出走として扱う。
CARD_SQL = """
SELECT r.RACE_CODE,u.UMABAN,u.KETTO_TOROKU_BANGO AS horse,
       CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) AS date,
       CASE WHEN TRIM(u.IJO_KUBUN_CODE) IN ('1','2','3') THEN 0
            WHEN TRIM(COALESCE(u.IJO_KUBUN_CODE,'')) IN ('','0','4','5','6','7') THEN 1 END AS starter,
       u.BLINKER_SHIYO_KUBUN AS blinker, u.KISHU_CODE AS jockey, u.KISHU_MINARAI_CODE AS minarai,
       u.HENKOMAE_KISHU_CODE AS old_jockey, r.GRADE_CODE AS grade, r.KYOSO_JOKEN_CODE_SAIJAKUNEN AS cond,
       r.KYORI AS distance, r.TRACK_CODE AS track, u.WAKUBAN AS waku, r.SHUSSO_TOSU AS field,
       u.BAREI AS age, u.FUTAN_JURYO AS weight, r.KEIBAJO_CODE AS venue,
       r.SHIBA_BABAJOTAI_CODE AS turf, r.DIRT_BABAJOTAI_CODE AS dirt, u.CHOKYOSHI_CODE AS trainer,
       u.SEIBETSU_CODE AS sex, r.KYOSO_SHUBETSU_CODE AS kind, r.RACE_BANGO
FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
WHERE r.KAISAI_NEN BETWEEN %s AND %s AND CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) BETWEEN %s AND %s
  AND r.KEIBAJO_CODE BETWEEN '01' AND '10' AND r.TRACK_CODE BETWEEN '10' AND '29'
  AND u.UMABAN BETWEEN 1 AND 18
ORDER BY r.RACE_CODE,u.UMABAN"""


def manifest(root, end):
    record = json.loads((root / 'complete.json').read_bytes())
    require(record['before'] == exclusive(record['through']) and record['through'] >= end,
            '前日までの完成表が必要')
    require(set(record['files']) == set(FILES) and record['sources'] == SOURCES, '更新表の構成または固定資産')
    for name, expected in record['files'].items():
        require(digest(root / name) == expected, f'更新表の SHA-256 不一致 {name}')
    return record


def connect():
    import pymysql
    from build_forecasts import settings
    cfg = dict(settings.pymysql_kwargs)
    require(cfg.get('host', 'localhost') in ('localhost', '127.0.0.1', '::1'), 'DB はローカルのみ')
    return pymysql.connect(**cfg, connect_timeout=5, read_timeout=120, autocommit=True)


def read_card(cursor, start, end):
    import pace_model as pm
    cursor.execute(CARD_SQL, (start[:4], end[:4], start, end))
    q = pd.DataFrame(cursor.fetchall(), columns=[t[0] for t in cursor.description])
    require(len(q) and q.date.between(start, end).all() and q.RACE_CODE.str[:8].eq(q.date).all(),
            '対象期間または出馬表が不正')
    for col in ('UMABAN', 'track', 'venue', 'minarai', 'blinker', 'RACE_BANGO'):
        q[col] = pd.to_numeric(q[col]).astype(int)
    for col in ('field', 'distance', 'waku', 'age', 'weight', 'sex'):
        q[col] = pd.to_numeric(q[col]).astype(float)
    q['weight'] /= 10
    q['surface'] = q.track.ge(23).astype(int)
    q['going'] = pd.to_numeric(q.turf.where(q.surface.eq(0), q.dirt)).astype(float)
    q['cls'] = [pm.class_level(g, k) for g, k in zip(q.grade, q.cond)]
    q['ageg'] = np.where(q.kind.eq('11'), 0, np.where(q.kind.eq('12'), 1, 2))
    q['jockey_changed'] = ~q.old_jockey.fillna('').str.strip().isin(['', '00000'])
    for col in ('jockey', 'trainer'):
        q[col] = q[col].str.strip()
    return select_card(q)


def select_card(q):
    # 頭数は除外後。番号 00 は SQL で除く。S0 とペースの履歴では元の走表の行を保持。
    require(q.starter.isin([0, 1]).all() and not q.duplicated(KEY).any(), '異常区分または出馬表キー')
    q = q.loc[~q.track.isin([10, 29]) & q.field.ne(0)].copy()
    require(len(q) and q.field.between(2, 18).all() and q.UMABAN.between(1, 18).all()
            and q.groupby('RACE_CODE').starter.transform('sum').eq(q.field).all()
            and q.going.between(1, 4).all() and q.cls.between(0, 7).all()
            and not q.duplicated(['horse', 'date']).any(), '出走頭数、馬場、級または馬の重複')
    return q.sort_values(KEY).reset_index(drop=True)


def pedigree(cursor, ids):
    rows = []
    for j in range(0, len(ids), 3000):
        cursor.execute("""SELECT KETTO_TOROKU_BANGO, KETTO1_HANSHOKU_TOROKU_BANGO,
                          KETTO5_HANSHOKU_TOROKU_BANGO FROM kyosoba_master2
                          WHERE KETTO_TOROKU_BANGO IN %s""", (ids[j:j+3000],))
        rows.extend(cursor.fetchall())
    x = pd.DataFrame(rows, columns=['horse', 'sire', 'bms']).sort_values('horse')
    require(x.horse.tolist() == ids and not x.isna().any().any() and
            all(x[c].str.fullmatch(r'[0-9]{10}').all() for c in x), '血統 ID または欠落')
    return x


def load_history(root, before):
    """最終対象日以降のデータは切り離す。中間日は各馬・各日別の計算時にさらに制限する。"""
    def read(name):
        x = pd.read_pickle(root / (name + '.pkl'))
        require(x.date.notna().all(), f'日付不明 {name}')
        return x.loc[x.date < before].copy()

    raw = read('f0-context/runs')
    u, r = read('v4/runs'), read('v4/races')
    f = read('v4/figure_b2')
    require(f.attrs['fit_end']['public'] == CUT and f[KEY+['date', 'horse']].equals(u[KEY+['date', 'horse']]),
            '公開 B2 の締切またはキー')
    u[['Fadj_p_public', 'rho_p_public']] = f[['Fadj_p_public', 'rho_p_public']]
    u = u.merge(raw[KEY+['IJO_KUBUN_CODE']], on=KEY, how='left', validate='1:1')
    require(u.IJO_KUBUN_CODE.notna().all() and u.date.eq(u.RACE_CODE.map(r.date)).all() and
            u.date.eq(u.RACE_CODE.str[:8]).all() and not u.duplicated(['horse', 'date']).any(), '過去走キー')
    u['starter'] = first.start_mask(u.IJO_KUBUN_CODE)
    require(u.groupby('RACE_CODE').starter.sum().eq(r.field.sort_index()).all(), '履歴の頭数')
    return u, r, raw


def s0(prior, races, card, widths):
    """K10 と同じく最初の観測点を丸め前の履歴から復元。今回の観測点は作らない。"""
    import courses
    import transitions as tr
    codes = prior.loc[prior.horse.isin(card.horse), 'RACE_CODE'].unique()
    past = prior.loc[prior.RACE_CODE.isin(codes)].reset_index(drop=True)
    points = np.full((len(past), 2), np.nan)
    cache = {}
    for code, idx in past.groupby('RACE_CODE', sort=False).indices.items():
        race = tr.race_ns(races, code)
        key = (race.venue, race.track, float(race.distance))
        if key not in cache:
            cache[key] = courses.race_course(*key)
        seq, _ = tr.points_of(past.iloc[idx], race, cache[key], widths)
        p = seq[1]
        ok = ~np.isnan(p['gap'])
        points[idx[ok], 0] = p['rank'][ok]
        points[idx[ok], 1] = p['gap'][ok]
    first_point = pd.DataFrame(points, columns=['first_rank_end', 'first_gap_end'])
    # tr.history は走表にある取消馬も含めて同馬の前の走にずらす。
    blank = card[KEY+['horse', 'date']]
    both = pd.concat([past, blank], ignore_index=True)
    both = both.loc[both.horse.isin(card.horse)]
    values = tr.history(both, first_point).loc[len(past):, HIST]
    return values.astype(np.float32).reset_index(drop=True)


def assemble(card, u, r, fam):
    """K2・K4 は日別の直前までを結合。取消の欠番は K10 と同じく一時連番で処理する。"""
    history = u.join(r[RACE], on='RACE_CODE', validate='m:1')
    starts = history.loc[history.starter, STARTS]
    normal = history.loc[history.normal & history.fin.notna()].merge(fam, on='horse', how='left', validate='m:1')
    q = card.merge(fam, on='horse', how='left', validate='m:1').sort_values(KEY).reset_index(drop=True)
    # DB と pickle の文字列の格納方式が異なる場合にも asof 結合の型をそろえる。
    for key in ('horse', 'jockey'):
        q[key] = q[key].astype(starts[key].dtype)
    nums = q.UMABAN.copy()
    q['UMABAN'] = q.groupby('RACE_CODE').cumcount()+1
    x = first.build_features(q[PRE], starts)
    z = strength.build_features(q[strength._CARD], normal[strength._COMMON + strength._RESULT])
    x['UMABAN'] = nums
    x['gate'] = nums / x.field
    result = pd.concat([x, z], axis=1)[KEY + COLUMNS]
    require(len(COLUMNS) == 87 and not np.isinf(result[COLUMNS].to_numpy(float)).any()
            and not result.duplicated(KEY).any(), '87 列の構成・キー・値')
    return result


def stored(root, card, u, r):
    """K10 と同じ保存済みの発走前列のみ。現在の走の結果を渡さない。"""
    def target(name, cols):
        frame = pd.read_pickle(root / 'v4' / (name + '.pkl'))
        return frame.loc[frame.RACE_CODE.isin(codes), KEY + ['date'] + cols].copy()

    q = card.loc[card.starter.eq(1)].reset_index(drop=True)
    codes = q.RACE_CODE.unique()
    saved = target('runs', ['horse', 'bw_prior', 'rating_pre'])
    ability = target('c/ability', ['fig_pre_ctx', 'figure_sd'])
    pace = pd.read_pickle(root / 'v4/pace_expect.pkl').pe_public.astype(np.float32)
    meta = json.loads((root / 'v4/schema.json').read_bytes())['transitions_meta']
    require(meta['fit_end'] == meta['pace_expected']['fit_end']['public'] == CUT, '公開系の締切')
    t = pd.read_pickle(root / 'v4/transitions.pkl')
    seg = t.loc[t.RACE_CODE.isin(codes) & t.seg_no.eq(0),
                KEY + ['date', 'horse', 'seg_cat', 'pace_expected'] + HIST].copy()
    require(seg.seg_cat.eq('S0').all() and not seg.duplicated(KEY).any(), 'S0 キーまたは区間')
    q = q.merge(saved, on=KEY+['date', 'horse'], how='left', validate='1:1')
    q = q.merge(ability, on=KEY+['date'], how='left', validate='1:1')
    q = q.merge(seg, on=KEY+['date', 'horse'], how='left', validate='1:1')
    # 中止などで S0 行自体がなければ、該当馬だけ前日以前の走から復元する。
    widths = {int(k): v for k, v in meta['widths'].items()}
    for day, group in q[q.seg_cat.isna()].groupby('date'):
        rebuilt = s0(u.loc[u.date < day], r.loc[r.date < day], group, widths)
        q.loc[group.index, HIST] = rebuilt.to_numpy()
        q.loc[group.index, 'pace_expected'] = group.RACE_CODE.map(pace)
    require(q.pace_expected.eq(q.RACE_CODE.map(pace)).all() and
            q[['rating_pre', 'bw_prior', 'fig_pre_ctx', 'figure_sd', 'past_first_n']].notna().all().all()
            and all(q[k].isna().eq(q.past_first_n.eq(0)).all() for k in HIST[2:4]), '発走前列に異常')
    return q


def generate(root, start, end):
    require(CUT <= start <= end, '対象は公開系締切以降、開始日は終了日以前')
    with connect() as db, db.cursor() as cursor:
        card = read_card(cursor, start, end)
        races = pd.read_pickle(root / 'v4/races.pkl')
        target = races.loc[races.date.between(start, end) & ~races.track.isin([10, 29])]
        require(set(target.index) == set(card.RACE_CODE), '更新表と出馬表の対象が不一致')
        for col in RACE + ['date']:
            require(card[col].eq(card.RACE_CODE.map(target[col])).all(), f'出馬表の競走情報 {col}')
        u, r, _ = load_history(root, card.date.max())
        q = stored(root, card, u, r)
        fam = pedigree(cursor, sorted(set(u.loc[u.normal & u.fin.notna(), 'horse']) | set(q.horse)))
    dates = {day: dict(rows=len(group), races=group.RACE_CODE.nunique(),
                       history_last=r.loc[r.date < day, 'date'].max(), restored=int(group.seg_cat.isna().sum()))
             for day, group in q.groupby('date')}
    return assemble(q, u, r, fam), dates


def save(out, x, record):
    out.mkdir(parents=True, exist_ok=False)
    data = out / 'features.pkl'
    x.to_pickle(data)
    record.update(features=digest(data), races=x.RACE_CODE.nunique(), rows=len(x), columns=COLUMNS,
                  code=digest(Path(__file__)), created=datetime.now().astimezone().isoformat())
    tmp = out / 'inputs.tmp'
    tmp.write_text(json.dumps(record, indent=2, allow_nan=False) + '\n', encoding='utf8')
    tmp.rename(out / 'inputs.json')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tables', type=Path, required=True)
    parser.add_argument('--start', type=check_tables.target_day, required=True)
    parser.add_argument('--end', type=check_tables.target_day, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    started = time.monotonic()
    require(not args.out.exists(), '出力先は新規に指定')
    record = manifest(args.tables, args.end)
    x, dates = generate(args.tables, args.start, args.end)
    save(args.out, x, dict(start=args.start, end=args.end, dates=dates, tables=record['files'],
                           complete=digest(args.tables / 'complete.json'), elapsed=round(time.monotonic()-started, 3)))
    print(args.out, x.RACE_CODE.nunique(), len(x), round(time.monotonic()-started, 3))


if __name__ == '__main__':
    main()
