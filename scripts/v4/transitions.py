"""v4 A0：遷移表（docs/race-simulator-v4-design.md 7.2。区間は 6.3、許可リストと尺度の系統は 6.2）。

  python -I scripts/v4/transitions.py [--check]     -> outputs/v4/transitions.pkl、outputs/v4/schema.json の transitions の節

入力は scripts/v4/data.py の outputs/v4/runs.pkl・races.pkl と、scripts/v4/pace_expect.py の outputs/v4/pace_expect.pkl
（全レース版のペース期待。予想のペース pace_expected は公開系の pe_public）。DB は読まない。v2.0 の forward_pace
（outputs/v4/pace_expected.pkl、名前のきれいなレースだけ）は表に使わない（相関の確認用）。

1 行 ＝ 1 頭 × 1 区間。区間は 6.3 の重ならない隣接区間：観測点（発馬、各観測角、残り 600m 地点、ゴール）をスタートからの
距離で並べ、隣り合う 2 点の間を区間とする。50m 以内の観測点は 1 点にまとめる。区分は終点で決める（S0 最初の区間、
S3 ゴールで終わる区間、S2 終点がゴール前 1,000m 以内の区間のうち最後を除くもの、S1 それ以外）。

観測点の中身（各馬について）
  角 c     位置は courses.race_course の corner_x（その角の最後の通過）。秒差 ＝ 記号別の累積数 × E2 の方法で校正した記号の秒
           （角ごと、公開系の締切より前の全 JRA 平地で最小二乗。experiment_600m_time.calibration と同じ式）。正規化順位 ＝ r{c}。
           内外 ＝ l{c}（補助）。通過していない馬（表記の末尾の馬）は観測なし
  600m     位置は 距離 − 600。秒差 ＝ t600 − そのレースの最小の t600、正規化順位 ＝ t600 の順位（同タイムは平均順位）。
           完走した馬すべてに t600 があるレースだけ（E2 の gap600 と同じ考え方）
  ゴール   秒差 ＝ finish_gap（TIME_SA）、正規化順位 ＝ (着順 − 1) / (頭数 − 1)
  発馬     位置 0。秒差 0（全馬が時刻 0 に発馬する）。正規化順位は無し
  まとめた点  600m 地点を含むときは、秒差・順位・位置は 600m 地点のもの（実測で正確）、内外は角のもの
始点の状態（6.3）
  その馬の状態は始点までの自分の観測だけ。他馬との関係は、始点で**その馬より先に通過した馬**（同じ地点の秒差が厳密に小さい馬）
  だけから作る（前の馬との差、前 0.3 秒以内の頭数）。後ろの馬との差はひとつ前の観測点の値。実測のペースは先頭の累積時刻の
  うち始点以前の標識までだけ（始点より先の標識は使わない）で、同じ（場・コース・距離）の標識ごとの中央値（公開系の締切より前）
  との差。pace_actual_z はこれを同じ標識ごとの IQR で割ったもの（判断 4：標識の位置が 3 分位の境界に混ざらないように、
  中央値と IQR は（場・コース・距離・標識の番号）ごと、その key が締切より前に 10 レース未満なら（芝ダ・距離・標識の番号）ごと）。
  予想のペースは別の列。S0 は専用の構成：実測の位置とペースの列は空で、状態は枠・頭数・予想のペース・過去走のスタイル。
  S0 の行動は最初の観測点の秒差の水準で、離散ラベル act_* は S1〜S3 だけ（S0 は欠損）
"""
import argparse
import json
import sys
import time
from datetime import date
from types import SimpleNamespace
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import pace_model as pm  # noqa: E402
import courses as cs  # noqa: E402
import elevation as el  # noqa: E402
import allowlist as al  # noqa: E402

OUT = pm.ROOT / 'outputs' / 'v4'
FIT_END = '20250601'      # 6.2 公開系の締切（記号の秒・標識ごとのコース標準・ペースの事前値）
MERGE_M = 50.0            # 6.3：この距離以内の観測点は 1 点にまとめる
LATE_M = 1000.0           # 6.3：S2 の範囲（終点がゴール前 1,000m 以内）
NEAR_S = 0.3              # 7.2：前 0.3 秒以内の頭数
LABEL_BANDS = {'act_02': 0.2, 'act_01': 0.1, 'act_03': 0.3}  # 7.2：前進／維持／後退の幅（感度 ±0.1・±0.3）
SEPS = ['()', '', ',', '-', '=']
SEP_COL = {'()': 'ab', '': 'none', ',': 'comma', '-': 'dash', '=': 'eq'}
HISTORY_ALPHA = pm.HISTORY_ALPHA  # 0.2（v2.0 の past_* と同じ）
STATE_LOOP = ['rank_start', 'gap_start', 'gap_ahead', 'n_ahead_03', 'gap_behind_prev', 'lane_start', 'dist_remaining',
              'seg_len', 'pace_actual', 'pace_actual_z', 'pace_mark']
Z_MIN_RACES = 10          # 判断 4：標識ごとの尺度の key に必要なレース数（締切より前）


# ------------------------------------------------------------------------------------------------ 尺度（公開系）
def e2_widths(runs, races, fit_end):
    """角ごとの記号の秒（E2：通過順表記の先頭からの累積記号数に、600m 地点の時刻差を切片なしで最小二乗）。対象は締切より前の
    行数が出走頭数と一致するレースで、全馬が t600 を持ち、全馬がその角を通過したもの。"""
    ok_race = races.complete & (races.date < fit_end)
    r = runs[runs.RACE_CODE.map(ok_race).fillna(False).astype(bool)]
    size = r.groupby('RACE_CODE').UMABAN.transform('size')
    all_t = r.groupby('RACE_CODE').t600.transform('count') == size
    out = {}
    for c in (1, 2, 3, 4):
        x = r[all_t & (r.groupby('RACE_CODE')[f'c{c}_order'].transform('count') == size)]
        t0 = x[x[f'c{c}_order'] == 0].set_index('RACE_CODE').t600
        time_ = x.t600 - x.RACE_CODE.map(t0)
        A = x[[f'c{c}_{SEP_COL[s]}' for s in SEPS]].to_numpy(float)
        w, *_ = np.linalg.lstsq(A, time_.to_numpy(), rcond=None)
        out[c] = {'seconds': dict(zip(SEPS, map(float, w))), 'rows': int(len(x)), 'races': int(x.RACE_CODE.nunique())}
    return out


def mark_norms(races, fit_end):
    """（場・コース・距離）ごとの、先頭の累積時刻の標識ごとの中央値（締切より前）。無ければ（芝ダ・距離）。
    あわせて判断 4 の尺度（標識ごとの中央値と IQR とレース数）を exact / loose の 2 つの辞書で持つ。
    戻り値は（exact、loose、z_exact、z_loose）。z_* の値は（中央値の配列、IQR の配列、レース数）。"""
    tr = races[(races.date < fit_end) & races.lead.notna()]
    exact, loose, z_exact, z_loose = {}, {}, {}, {}
    for key, g in tr.groupby(['venue', 'track', 'distance']):
        m = np.vstack(g.lead.to_numpy())
        exact[key] = np.nanmedian(m, axis=0)
        z_exact[key] = (exact[key], np.subtract(*np.nanpercentile(m, [75, 25], axis=0)), len(g))
    for key, g in tr.groupby(['surface', 'distance']):
        m = np.vstack(g.lead.to_numpy())
        loose[key] = np.nanmedian(m, axis=0)
        z_loose[key] = (loose[key], np.subtract(*np.nanpercentile(m, [75, 25], axis=0)), len(g))
    return exact, loose, z_exact, z_loose


# ------------------------------------------------------------------------------------------------ 予想のペース（v2.0）
def v20_pace(today_s, fit_end):
    """【遷移表では使わない。outputs/v4/pace_expected.pkl（相関の確認用）を作り直すときのためだけに残す。表の予想のペースは
    pace_expect.py の pe_public（判断 1）】
    v2.0 のペースモデルの事前の値（pace_model のレビュー済みの手順そのまま。v2.0 の生成経路は変えない）：
    締切より前のレースは forward_pace（開催日の 8 区画、各区画を前の区画だけで学習したモデルで予想。最初の区画は値なし）、
    締切以降のレースは締切より前の完全なレースで学習したペースモデルの予想。v2.0 の学習フレームは名前のきれいなレースだけ
    なので、それ以外のレースは値なし（NaN）。単位は秒（前半 3F − コース標準、負が速い）。"""
    path = OUT / 'pace_expected.pkl'
    if path.exists():
        cached = pd.read_pickle(path)
        if cached.attrs.get('today') == today_s and cached.attrs.get('fit_end') == fit_end:
            return cached
    d, _ = pm.load_frame(today_s)
    d = pm.add_history_features(pm.add_labels(d))
    fwd = pm.forward_pace(d, fit_end)
    train = d[(d.date < fit_end) & d.complete]
    races = pm.race_level(train, 'RACE_CODE', 1).dropna(subset=['pace'])
    model = pm.pace_lgbm().fit(races[pm.PACE_FEATURES], races['pace'])
    te = pm.race_level(d[d.date >= fit_end], 'RACE_CODE', 1)
    after = pd.Series(model.predict(te[pm.PACE_FEATURES]), index=te.index)
    out = pd.concat([fwd['pred'], after]).rename('pace_expected')
    out.attrs.update({'today': today_s, 'fit_end': fit_end, 'chunk_starts': fwd['chunkStarts'], 'pace_oof': pm.PACE_OOF,
                      'races_before': int(len(fwd['pred'])), 'races_after': int(len(after))})
    out.to_pickle(path)
    return out


# ------------------------------------------------------------------------------------------------ 1 レースの区間
def points_of(x, race, rc, widths):
    """そのレースの観測点 [{kind, pos, gap, rank, lane}]（スタートからの距離の順、まとめた後）。x はそのレースの runs。"""
    D, field = float(race.distance), float(race.field)
    n = len(x)
    pts = [{'kind': 'start', 'pos': 0.0, 'gap': np.zeros(n), 'rank': np.full(n, np.nan), 'lane': np.full(n, np.nan)}]
    dropped = 0
    for c in (1, 2, 3, 4):
        order = x[f'c{c}_order'].to_numpy(float)
        if np.isnan(order).all():
            continue
        if c not in rc.corner_x:
            dropped += 1
            continue
        w = widths[c]['seconds']
        gap = sum(x[f'c{c}_{SEP_COL[s]}'].to_numpy(float) * w[s] for s in SEPS)
        rank = np.where(np.isnan(order), np.nan, x[f'r{c}'].to_numpy(float))
        pts.append({'kind': f'c{c}', 'pos': rc.corner_x[c], 'gap': gap, 'rank': rank, 'lane': x[f'l{c}'].to_numpy(float)})
    t600, fin = x.t600.to_numpy(float), x.fin.to_numpy(float)
    finished = ~np.isnan(fin) & ~np.isnan(x.finish_gap.to_numpy(float))
    if finished.sum() >= 2 and not np.isnan(t600[finished]).any():
        ok = ~np.isnan(t600)
        gap = np.where(ok, t600 - np.nanmin(t600), np.nan)
        rk = pd.Series(t600).rank(method='average').to_numpy()
        pts.append({'kind': 'f600', 'pos': D - 600.0, 'gap': gap, 'rank': np.where(ok, (rk - 1) / max(field - 1, 1), np.nan),
                    'lane': np.full(n, np.nan)})
    gap = np.where(finished, x.finish_gap.to_numpy(float), np.nan)
    pts.append({'kind': 'goal', 'pos': D, 'gap': gap, 'rank': np.where(finished, (fin - 1) / max(field - 1, 1), np.nan),
                'lane': np.full(n, np.nan)})
    pts = [pts[0]] + sorted(pts[1:], key=lambda p: p['pos'])
    merged = [pts[0]]
    for p in pts[1:]:
        q = merged[-1]
        if q['kind'] != 'start' and p['pos'] - q['pos'] <= MERGE_M:
            a, b = (p, q) if p['kind'] == 'f600' else (q, p)     # a：秒差・順位・位置を取る方（600m 地点があればそれ）
            lane = q['lane'] if q['kind'].startswith('c') else p['lane']
            pos = a['pos'] if a['kind'] == 'f600' else (p['pos'] + q['pos']) / 2
            merged[-1] = {'kind': f"{q['kind']}+{p['kind']}", 'pos': pos, 'gap': a['gap'], 'rank': a['rank'], 'lane': lane}
        else:
            merged.append(p)
    return merged, dropped


def relations(gap):
    """同じ地点の秒差から：前の馬との差・前 0.3 秒以内の頭数（先に通過した馬＝秒差が厳密に小さい馬だけ）・後ろの馬との差。"""
    g = gap[:, None]
    other = gap[None, :]
    with np.errstate(invalid='ignore'):
        ahead = other < g
        behind = other > g
    ahead_max = np.where(ahead, other, -np.inf).max(1)
    gap_ahead = np.where(np.isfinite(ahead_max), gap - ahead_max, np.nan)
    with np.errstate(invalid='ignore'):
        n_near = (ahead & (other >= g - NEAR_S)).sum(1).astype(float)
    behind_min = np.where(behind, other, np.inf).min(1)
    gap_behind = np.where(np.isfinite(behind_min), behind_min - gap, np.nan)
    obs = ~np.isnan(gap)
    return np.where(obs, gap_ahead, np.nan), np.where(obs, n_near, np.nan), np.where(obs, gap_behind, np.nan)


def leader_pace(race, pos, norms):
    """始点以前の最後の 200m 標識での先頭の累積時刻 − 標識ごとのコース標準（秒）と、その標識の位置、標準化した値 pace_actual_z、
    z の尺度の出所（0 = （場・コース・距離・標識）、1 = （芝ダ・距離・標識）、2 = 1 だが締切より前が 10 レース未満、NaN = 尺度なし）。
    無ければ NaN。z ＝（累積時刻 − 中央値）/ IQR。IQR が 0 か欠けるときは NaN。"""
    lead = race.lead
    if lead is None or (isinstance(lead, float) and np.isnan(lead)):
        return np.nan, np.nan, np.nan, np.nan
    D = float(race.distance)
    first = D - 200 * (len(lead) - 1)
    marks = first + 200 * np.arange(len(lead))
    j = int(np.searchsorted(marks, pos + 1e-6)) - 1
    if j < 0:
        return np.nan, np.nan, np.nan, np.nan
    exact, loose, z_exact, z_loose = norms
    std = exact.get((race.venue, race.track, race.distance))
    if std is None:
        std = loose.get((race.surface, race.distance))
    z, src = np.nan, np.nan
    zs = z_exact.get((race.venue, race.track, race.distance))
    if zs is not None and zs[2] >= Z_MIN_RACES:
        src = 0.0
    else:
        zs = z_loose.get((race.surface, race.distance))
        src = np.nan if zs is None else (1.0 if zs[2] >= Z_MIN_RACES else 2.0)
    if zs is not None and len(zs[0]) == len(lead) and np.isfinite(zs[1][j]) and zs[1][j] > 0:
        z = float((lead[j] - zs[0][j]) / zs[1][j])
    if std is None or len(std) != len(lead):
        return np.nan, float(marks[j]), z, src
    return float(lead[j] - std[j]), float(marks[j]), z, src


def race_sections(x, race, pts, rc, norms):
    """そのレースの区間の行（dict of arrays）。x はそのレースの runs、pts は points_of の結果。"""
    D = float(race.distance)
    n_seg = len(pts) - 1
    rel = [relations(p['gap']) for p in pts]
    out = []
    for i in range(n_seg):
        s, e = pts[i], pts[i + 1]
        ok = ~np.isnan(s['gap']) & ~np.isnan(e['gap'])
        if i > 0:
            ok &= ~np.isnan(s['rank'])
        if not ok.any():
            continue
        cat = 'S0' if i == 0 else 'S3' if e['kind'].endswith('goal') else 'S2' if D - e['pos'] <= LATE_M else 'S1'
        k = int(ok.sum())
        row = {'idx': np.flatnonzero(ok), 'seg_no': np.full(k, i), 'seg_cat': np.full(k, cat, object),
               'seg_from': np.full(k, s['kind'], object), 'seg_to': np.full(k, e['kind'], object),
               'dist_remaining': np.full(k, D - s['pos']), 'seg_len': np.full(k, e['pos'] - s['pos'])}
        if i == 0:   # S0：実測の位置とペースは無い
            row.update({'rank_start': np.full(k, np.nan), 'gap_start': np.zeros(k), 'gap_ahead': np.full(k, np.nan),
                        'n_ahead_03': np.full(k, np.nan), 'gap_behind_prev': np.full(k, np.nan), 'lane_start': np.full(k, np.nan),
                        'pace_actual': np.full(k, np.nan), 'pace_actual_z': np.full(k, np.nan), 'pace_mark': np.full(k, np.nan),
                        'z_src': np.full(k, np.nan)})
        else:
            ga, nn, _ = rel[i]
            gb = rel[i - 1][2] if i - 1 > 0 else np.full(len(x), np.nan)   # ひとつ前の観測点（発馬なら無し）
            pa, pmk, pz, zsrc = leader_pace(race, s['pos'], norms)
            row.update({'rank_start': s['rank'][ok], 'gap_start': s['gap'][ok], 'gap_ahead': ga[ok], 'n_ahead_03': nn[ok],
                        'gap_behind_prev': gb[ok], 'lane_start': s['lane'][ok], 'pace_actual': np.full(k, pa), 'pace_actual_z': np.full(k, pz),
                        'pace_mark': np.full(k, pmk), 'z_src': np.full(k, zsrc)})
        row['d_gap'] = e['gap'][ok] - row['gap_start']
        row['d_rank'] = e['rank'][ok] - row['rank_start']
        x0, x1 = s['pos'], e['pos']
        steps = rc.turn[int(x0 // rc.step):int(np.ceil(x1 / rc.step))]
        row['seg_max_curv'] = np.full(k, float(np.abs(steps).max() / rc.step) if len(steps) else 0.0)
        g, avail = el.mean_gradient(race.venue, race.track, D, x0, x1)
        row['seg_grad'] = np.full(k, float(g))
        row['seg_grad_avail'] = np.full(k, avail)
        row['first_rank_end'] = e['rank'][ok] if i == 0 else np.full(k, np.nan)   # 過去走のスタイル用（表には入れない）
        row['first_gap_end'] = e['gap'][ok] if i == 0 else np.full(k, np.nan)
        out.append(row)
    return out


def race_ns(races, code):
    return SimpleNamespace(**races.loc[code].to_dict())


def build_rows(runs, races, widths, norms, races_subset=None):
    runs = runs.sort_values(['RACE_CODE', 'UMABAN']).reset_index(drop=True)
    starts = runs.groupby('RACE_CODE', sort=False).indices
    rc_cache, parts, dropped, merged_kinds = {}, [], 0, {}
    codes = races.index if races_subset is None else races_subset
    for code in codes:
        if code not in starts:
            continue
        race = race_ns(races, code)
        idx = starts[code]
        x = runs.iloc[idx]
        key = (race.venue, race.track, float(race.distance))
        if key not in rc_cache:
            rc_cache[key] = cs.race_course(*key)
        rc = rc_cache[key]
        pts, d = points_of(x, race, rc, widths)
        dropped += d
        for p in pts:
            if '+' in p['kind']:
                merged_kinds[p['kind']] = merged_kinds.get(p['kind'], 0) + 1
        for row in race_sections(x, race, pts, rc, norms):
            row['run'] = idx[row.pop('idx')]
            parts.append(row)
    cols = {c: np.concatenate([p[c] for p in parts]) for c in parts[0]}
    t = pd.DataFrame(cols)
    t['RACE_CODE'] = runs.RACE_CODE.to_numpy()[t.run]
    t['UMABAN'] = runs.UMABAN.to_numpy()[t.run]
    return t, runs, {'corners_without_position': dropped, 'merged_points': merged_kinds}


# ------------------------------------------------------------------------------------------------ 過去走（前日まで）
def history(runs, first):
    """過去走の列（各馬の、日付が厳密に前の走だけ。1 日 1 走なので走の並びで shift する）：
    past_{r,g,l}{c}・past_last3（v2.0 の past_* と同じ定義：指数加重 α=0.2、欠けは飛ばす）。g は通過していない馬の値を除く。
    過去走のスタイル（S0 の状態）：最初の観測点の正規化順位の指数加重平均、先頭だった割合、数えた走の数。
    first は（run → 最初の観測点の順位・秒差）。"""
    h = runs[['RACE_CODE', 'UMABAN', 'horse', 'date']].copy()
    for c in (1, 2, 3, 4):
        h[f'r{c}'] = runs[f'r{c}']
        h[f'g{c}'] = runs[f'g{c}'].where(runs[f'c{c}_order'].notna())
        h[f'l{c}'] = runs[f'l{c}']
    h['last3'] = runs.last3
    h['first_rank'] = first.first_rank_end.reindex(h.index)
    h['first_lead'] = (first.first_gap_end.reindex(h.index) <= 1e-9).astype(float).where(h.first_rank.notna())
    h = h.sort_values(['horse', 'date', 'RACE_CODE'])
    labels = [f'{k}{c}' for k in 'rgl' for c in (1, 2, 3, 4)] + ['last3', 'first_rank']
    prev = h.groupby('horse', sort=False)[labels + ['first_lead']].shift()
    ew = prev[labels].groupby(h.horse, sort=False).ewm(alpha=HISTORY_ALPHA, ignore_na=True).mean().reset_index(level=0, drop=True)
    out = pd.DataFrame(index=h.index)
    for lab in labels[:-1]:
        out[f'past_{lab}'] = ew[lab]
    out['past_first_rank'] = ew['first_rank']
    lead = prev.first_lead
    num = lead.fillna(0).groupby(h.horse, sort=False).cumsum()
    den = lead.notna().astype(float).groupby(h.horse, sort=False).cumsum()
    out['past_lead_rate'] = (num / den).where(den > 0)
    out['past_first_n'] = den
    return out.sort_index()


def effort_proxy(t, runs):
    """始点の秒差 − 同じ馬の過去走（日付が厳密に前）の同じ区分の始点の秒差の平均。S0 は無し。"""
    q = t[t.seg_cat != 'S0']
    per = q.groupby(['run', 'seg_cat'], sort=False).gap_start.mean().rename('m').reset_index()
    per['horse'] = runs.horse.to_numpy()[per.run]
    per['date'] = runs.date.to_numpy()[per.run]
    per['RACE_CODE'] = runs.RACE_CODE.to_numpy()[per.run]
    per = per.sort_values(['horse', 'seg_cat', 'date', 'RACE_CODE'])
    g = per.groupby(['horse', 'seg_cat'], sort=False).m
    csum = g.cumsum() - per.m
    cnt = g.cumcount()
    per['past_mean'] = (csum / cnt).where(cnt > 0)
    m = per.set_index(['run', 'seg_cat']).past_mean
    key = pd.MultiIndex.from_arrays([t.run, t.seg_cat])
    past = pd.Series(m.reindex(key).to_numpy(), index=t.index)
    return (t.gap_start - past).where(t.seg_cat != 'S0')


# ------------------------------------------------------------------------------------------------ 組み立て
RUN_COLS = {'horse': 'horse', 'jockey': 'jockey', 'trainer': 'trainer', 'date': 'date', 'waku': 'waku', 'minarai': 'minarai',
            'weight': 'weight', 'age': 'age', 'sex': 'sex', 'blinker': 'blinker',   # 判断 3（発走前に分かる）
            'rating_pre': 'rating_pre', 'bw_prior': 'bw_prior', 'bw_prior_imputed': 'bw_prior_imputed'}
RACE_COLS = ['distance', 'surface', 'venue', 'track', 'kind', 'going', 'cls', 'field']
INTERNAL = ['run', 'first_rank_end', 'first_gap_end', 'z_src']  # 組み立て用（表には入れない）


def assemble(t, runs, races, hist, pace, fig=None):
    for k, v in RUN_COLS.items():
        t[k] = runs[v].to_numpy()[t.run]
    rc = races[RACE_COLS].reindex(t.RACE_CODE)
    for k in RACE_COLS:
        t[k] = rc[k].to_numpy()
    t['pace_expected'] = t.RACE_CODE.map(pace).astype(float)
    for c in hist.columns:
        t[c] = hist[c].to_numpy()[t.run]
    if fig is not None:   # B1 の figure_pre（変種 p、公開系）。RACE_CODE + UMABAN だけで結合する（馬 ID で最新値を結合しない、6.2）
        key = pd.MultiIndex.from_arrays([t.RACE_CODE, t.UMABAN.astype(int)])
        f = fig.set_index(['RACE_CODE', 'UMABAN'])
        assert f.index.is_unique, 'figure.pkl の RACE_CODE+UMABAN が重複'
        t['figure_pre'] = f['figure_pre_p_public'].reindex(key).to_numpy()
        t['figure_sd'] = f['figure_sd_p_public'].reindex(key).to_numpy()
    t['effort_proxy'] = effort_proxy(t, runs)
    t['ride_id'] = t.RACE_CODE + '-' + t.UMABAN.astype(int).map('{:02d}'.format)
    for name, band in LABEL_BANDS.items():
        lab = pd.Series(np.select([t.d_gap < -band, t.d_gap > band], [1, -1], 0), index=t.index).astype('Int8')
        t[name] = lab.mask(t.seg_cat == 'S0')   # 判断 2：S0 に離散ラベルは作らない（欠損）
    t = t.drop(columns=INTERNAL)
    order = [c for fam in al.FAMILIES.values() for c in fam if c in t.columns]
    t = t[order + [c for c in t.columns if c not in order]].copy()   # 許可リストにない列は残したまま検査で止める
    for c in t.columns:
        if t[c].dtype == np.float64:
            t[c] = t[c].astype(np.float32)
    return t


# ------------------------------------------------------------------------------------------------ 検査
def check_start_states(runs, races, widths, norms, n_races=300, seed=0):
    """始点の状態の打ち切り不変性：区間 i の行の状態の列が、始点より後の観測点（終点以降）と始点より後の先頭の標識を
    乱数で書き換えても 1 ビットも変わらないこと。"""
    rng = np.random.default_rng(seed)
    runs = runs.sort_values(['RACE_CODE', 'UMABAN']).reset_index(drop=True)
    starts = runs.groupby('RACE_CODE', sort=False).indices
    codes = rng.choice(np.array([c for c in races.index if c in starts]), n_races, replace=False)
    checked, bad = 0, []
    for code in codes:
        race = race_ns(races, code)
        x = runs.iloc[starts[code]]
        rc = cs.race_course(race.venue, race.track, float(race.distance))
        pts, _ = points_of(x, race, rc, widths)
        base = race_sections(x, race, pts, rc, norms)
        for i in range(1, len(pts) - 1):
            pert = [dict(p) for p in pts]
            for j in range(i + 1, len(pts)):
                pert[j] = {**pts[j], 'gap': pts[j]['gap'] + rng.normal(0, 2, len(x)), 'rank': rng.random(len(x)), 'lane': rng.integers(0, 3, len(x)).astype(float)}
            r2 = SimpleNamespace(**vars(race))
            if race.lead is not None and not (isinstance(race.lead, float)):
                D = float(race.distance)
                marks = D - 200 * (len(race.lead) - 1) + 200 * np.arange(len(race.lead))
                lead = race.lead.copy()
                later = marks > pts[i]['pos'] + 1e-6
                lead[later] = lead[later] + rng.normal(0, 3, later.sum())
                r2.lead = lead
            other = race_sections(x, r2, pert, rc, norms)
            a = [r for r in base if r['seg_no'][0] == i]
            b = [r for r in other if r['seg_no'][0] == i]
            if not a:
                continue
            checked += 1
            for col in STATE_LOOP:
                if not np.array_equal(a[0][col], b[0][col], equal_nan=True):
                    bad.append((code, i, col))
    return {'races': int(n_races), 'sections_checked': checked, 'violations': bad[:20], 'n_violations': len(bad)}


def check_history(runs, first, cut='20230101', seed=1):
    """過去走の列の打ち切り不変性：締切日以降の走の観測（順位・秒差・内外・上がり・最初の観測点）を乱数で書き換えても、
    締切日以前（当日を含む）の走の過去走の列が 1 ビットも変わらないこと。"""
    rng = np.random.default_rng(seed)
    base = history(runs, first)
    r2, f2 = runs.copy(), first.copy()
    late = (r2.date >= cut).to_numpy()
    for c in (1, 2, 3, 4):
        for k in ('r', 'g', 'l'):
            r2.loc[late, f'{k}{c}'] = rng.random(late.sum())
    r2.loc[late, 'last3'] = rng.random(late.sum()) * 10 + 30
    lf = late[f2.index]
    f2.loc[lf, 'first_rank_end'] = rng.random(lf.sum())
    f2.loc[lf, 'first_gap_end'] = rng.random(lf.sum())
    pert = history(r2, f2)
    keep = (runs.date <= cut).to_numpy()
    diff = [c for c in base.columns if not np.array_equal(base.loc[keep, c].to_numpy(), pert.loc[keep, c].to_numpy(), equal_nan=True)]
    changed_after = [c for c in base.columns if not np.array_equal(base.loc[~keep, c].to_numpy(), pert.loc[~keep, c].to_numpy(), equal_nan=True)]
    return {'cut': cut, 'rows_kept': int(keep.sum()), 'columns_changed_before_cut': diff, 'columns_changed_after_cut': changed_after}


# ------------------------------------------------------------------------------------------------ schema
def tcol(unit, observed, source, missing='なし'):
    return {'unit': unit, 'observed': observed, 'source': source, 'missing': missing}


S = '始点（6.3 の規則）'
TSCHEMA = {
    'RACE_CODE': tcol('', '—', 'runs'), 'UMABAN': tcol('馬番', '—', 'runs'), 'horse': tcol('血統登録番号', '—', 'runs.horse'),
    'jockey': tcol('騎手コード（ID）', '発走前', 'runs.jockey（KISHU_CODE、乗り替わり後）'),
    'trainer': tcol('調教師コード（ID）', '発走前', 'runs.trainer（CHOKYOSHI_CODE）'),
    'date': tcol('YYYYMMDD', '—', 'runs.date'), 'seg_no': tcol('区間の番号（0 = S0）', '—', '観測点の並び'),
    'seg_cat': tcol('S0 / S1 / S2 / S3', '—', '6.3 の区分（終点で決める）'),
    'seg_from': tcol('始点の観測点（start / c1..c4 / f600 / goal、まとめた点は a+b）', '—', '観測点'),
    'seg_to': tcol('終点の観測点', '—', '観測点'), 'ride_id': tcol('RACE_CODE-馬番（騎乗、置換の単位）', '—', 'RACE_CODE + UMABAN'),
    'rank_start': tcol('正規化順位 (順位-1)/(頭数-1)', S, '角：r{c}、600m：t600 の順位、ゴール：着順', 'S0 は NaN'),
    'gap_start': tcol('秒（先頭から）', S, '角：記号別の累積数 × 記号の秒（E2 の方法、公開系）、600m：t600 − 最小、ゴール：finish_gap', 'S0 は 0（発馬）'),
    'gap_ahead': tcol('秒', S, '始点で秒差が厳密に小さい馬のうち最も近い馬との差', '先頭・S0 は NaN'),
    'n_ahead_03': tcol('頭', S, '始点で秒差が厳密に小さく、差が 0.3 秒以内の馬の数', 'S0 は NaN'),
    'gap_behind_prev': tcol('秒', 'ひとつ前の観測点', 'ひとつ前の観測点で秒差が厳密に大きい馬のうち最も近い馬との差', '最後尾・ひとつ前が発馬・S0 は NaN'),
    'lane_start': tcol('併走群の中の位置（0 = 最内、補助）', S, 'l{c}', '角以外・S0 は NaN'),
    'dist_remaining': tcol('m', S, '距離 − 始点の位置'), 'seg_len': tcol('m', S, '終点の位置 − 始点の位置'),
    'pace_actual': tcol('秒（正 = 遅い）', '始点以前の最後の 200m 標識', '先頭の累積時刻 − （場・コース・距離）の標識ごとの中央値（公開系）', 'S0・ラップ欠け・始点以前に標識なしは NaN'),
    'pace_actual_z': tcol('標識ごとの IQR を 1 とした値（正 = 遅い）', '始点以前の最後の 200m 標識', '（先頭の累積時刻 − 中央値）/ IQR。中央値・IQR は（場・コース・距離・標識の番号）ごと（公開系、締切より前）。その key が 10 レース未満なら（芝ダ・距離・標識の番号）ごと', 'S0・ラップ欠け・始点以前に標識なし・IQR が 0 か欠けは NaN'),
    'pace_mark': tcol('m（スタートから）', '同上', 'pace_actual を測った標識の位置', '同上'),
    'pace_expected': tcol('秒（前半 3F − コース標準、負 = 速い）', '発走前（前の走だけで作った予想）', 'pace_expect.py の pe_public（全レース版のペース期待、6.2 の公開系）', '最初の区画（2020 年前半のレース）は NaN。S0 のセル判定ではこの行を除く'),
    'effort_proxy': tcol('秒', S + '＋前日まで', 'gap_start − 同じ馬の過去走の同じ区分の gap_start の平均', 'S0・同じ区分の過去走なしは NaN'),
    'past_first_rank': tcol('正規化順位', '前日まで', '過去走の最初の観測点の順位の指数加重平均（α=0.2）', '過去走なしは NaN'),
    'past_lead_rate': tcol('割合', '前日まで', '過去走で最初の観測点の秒差が 0（先頭）だった割合', '過去走なしは NaN'),
    'past_first_n': tcol('走', '前日まで', '最初の観測点の観測がある過去走の数'),
    'distance': tcol('m', '発走前', 'races'), 'surface': tcol('0 芝 / 1 ダート', '発走前', 'races'), 'venue': tcol('場コード', '発走前', 'races'),
    'track': tcol('TRACK_CODE', '発走前', 'races'), 'kind': tcol('turf / outer / dirt / straight', '発走前', 'courses.kind_of'),
    'going': tcol('1〜4', '発走前（当日の発表）', 'races', '1〜4 以外は NaN'), 'cls': tcol('0〜7', '発走前', 'pace_model.class_level'),
    'field': tcol('頭', '発走前', 'SHUSSO_TOSU'), 'waku': tcol('枠番', '発走前', 'WAKUBAN'), 'minarai': tcol('見習いの区分 0〜4・9', '発走前', 'KISHU_MINARAI_CODE'),
    'weight': tcol('kg（斤量）', '発走前', 'runs.weight（FUTAN_JURYO / 10）'), 'age': tcol('歳', '発走前', 'runs.age（BAREI）'),
    'sex': tcol('1 牡 / 2 牝 / 3 騸', '発走前', 'runs.sex（SEIBETSU_CODE）'),
    'blinker': tcol('0/1（そのレースでの着用）', '発走前', 'runs.blinker（BLINKER_SHIYO_KUBUN、欠損は 0）'),
    'seg_max_curv': tcol('1/m（内柵の曲率の絶対値の最大）', 'コース', 'courses.race_course の 10m ごとの turn / 10'),
    'seg_grad': tcol('m/m（(終点の高さ − 始点の高さ) / 区間の長さ）', 'コース', 'elevation（app/courseData.ts の profiles）', '可用でない組み合わせは NaN'),
    'seg_grad_avail': tcol('0/1', 'コース', '6.1 の可用表（profiles がある 場 × コース）'),
    'rating_pre': tcol('レーティング', '前日まで', 'runs.rating_pre（rating_index）'),
    'figure_pre': tcol('m/s 相当の指数（B1）', '前日まで（その走の観測前の予測分布の平均）', 'figure_index.py 変種 p（ペースのみ補正、F-24 により A は p）、公開系 figure_pre_p_public、RACE_CODE+UMABAN で結合', '初出走などで欠損'),
    'figure_sd': tcol('同上', '前日まで（観測前の予測分布の標準偏差）', 'figure_index.py 変種 p、公開系 figure_sd_p_public、RACE_CODE+UMABAN で結合', '同上'),
    **{f'past_{k}{c}': tcol(u, '前日まで', f'同じ馬の過去走の {k}{c} の指数加重平均（α=0.2、v2.0 の past_* と同じ）', '過去走なしは NaN')
       for k, u in (('r', '正規化順位'), ('g', '馬身（GAP_LENGTHS）'), ('l', '併走群の中の位置')) for c in (1, 2, 3, 4)},
    'past_last3': tcol('秒', '前日まで', '同じ馬の過去走の上がり 3F の指数加重平均（α=0.2）', '過去走なしは NaN'),
    'bw_prior': tcol('kg', '前日まで', 'runs.bw_prior（前日以前の直近の有効な BATAIJU、補完つき）'),
    'bw_prior_imputed': tcol('0/1', '前日まで', 'runs.bw_prior_imputed'),
    'd_rank': tcol('正規化順位の差（終点 − 始点）', '終点（その走の結果）', 'rank の差', 'S0 は NaN（発馬に順位は無い）'),
    'd_gap': tcol('秒差の差（終点 − 始点、負 = 先頭に近づいた）', '終点（その走の結果）', 'gap の差（S0 は終点の秒差そのもの）'),
    **{k: tcol(f'+1 前進（d_gap < −{b}）／ 0 維持 ／ −1 後退（d_gap > {b}）', '終点（その走の結果）', 'd_gap', 'S0 は欠損（pd.NA、Int8）。S0 に離散ラベルは作らない') for k, b in LABEL_BANDS.items()},
}


def write_schema(t, meta):
    path = OUT / 'schema.json'
    doc = json.loads(path.read_text(encoding='utf-8'))
    fam = al.allowed()
    missing = [c for c in t.columns if c not in TSCHEMA]
    if missing:
        raise SystemExit(f'undocumented transition columns: {missing}')
    doc['transitions'] = {c: {**TSCHEMA[c], 'family': fam[c], 'pandas_dtype': str(t[c].dtype), 'missing_share': float(t[c].isna().mean())}
                          for c in t.columns}
    doc['transitions_meta'] = meta
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--today')
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args()
    today_s = (args.today or date.today().isoformat()).replace('-', '')
    t0 = time.time()
    al.self_test()
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    widths = e2_widths(runs, races, FIT_END)
    norms = mark_norms(races, FIT_END)
    print('記号の秒（角ごと）:', {c: {s or 'none': round(v, 4) for s, v in w['seconds'].items()} for c, w in widths.items()}, flush=True)
    t_pace = time.time()
    pe = pd.read_pickle(OUT / 'pace_expect.pkl')   # pace_expect.py（全レース版のペース期待）。無ければ先にそれを実行する
    assert pe.attrs['fit_end']['public'] == FIT_END and pe.attrs['max_source_date'] == str(runs.date.max()), 'pace_expect.pkl が古い。pace_expect.py を実行し直す'
    pace = pe.pe_public
    t_pace = time.time() - t_pace
    t1 = time.time()
    t, runs_sorted, info = build_rows(runs, races, widths, norms)
    first = t[t.seg_cat == 'S0'].set_index('run')[['first_rank_end', 'first_gap_end']]
    hist = history(runs_sorted, first)
    fig = pd.read_pickle(OUT / 'figure.pkl')
    assert str(fig.attrs['max_source_date']) == str(runs.date.max()) and fig.attrs['fit_end']['public'] == FIT_END, 'figure.pkl が古い。figure_index.py を実行し直す'
    table = assemble(t, runs_sorted, races, hist, pace, fig[['RACE_CODE', 'UMABAN', 'figure_pre_p_public', 'figure_sd_p_public']])
    t_build = time.time() - t1
    fam = al.check(table.columns)
    s0 = table.seg_cat == 'S0'
    s0_year = table[s0].pace_expected.notna().groupby(table[s0].date.str[:4]).agg(['size', 'sum'])
    s13 = t[t.seg_cat != 'S0']
    z_missing = table.pace_actual_z.isna()
    max_src = str(runs.date.max())
    by_cat = table.groupby('seg_cat', observed=True).size().to_dict()
    meta = {'fit_end': FIT_END, 'max_source_date': max_src, 'today': today_s, 'rows': int(len(table)), 'rows_by_cat': by_cat,
            'races': int(table.RACE_CODE.nunique()), 'rides': int(table.ride_id.nunique()), 'horses': int(table.horse.nunique()),
            'jockeys': int(table.jockey.nunique()), 'trainers': int(table.trainer.nunique()),
            'rows_by_year_cat': table.groupby([table.date.str[:4], 'seg_cat']).size().unstack().fillna(0).astype(int).to_dict(),
            'widths': widths,
            'pace_expected': {'source': 'outputs/v4/pace_expect.pkl pe_public', **{k: v for k, v in pe.attrs.items() if k != 'features'},
                              'rows_share': float(table.pace_expected.notna().mean()),
                              's0_rows_without_pace_expected': int((s0 & table.pace_expected.isna()).sum()),
                              's0_share_without_pace_expected': float(table[s0].pace_expected.isna().mean()),
                              's0_coverage_by_year': {y: {'rows': int(r['size']), 'with_pace_expected': int(r['sum']), 'share': round(float(r['sum'] / r['size']), 4)}
                                                      for y, r in s0_year.iterrows()}},
            'pace_actual_z': {'nan_rows': int(z_missing.sum()), 'nan_rows_s1_s3': int(z_missing[table.seg_cat != 'S0'].sum()),
                              'nan_rows_s1_s3_with_pace_actual': int((z_missing & table.pace_actual.notna()).sum()),
                              'nan_rows_s1_s3_without_pace_actual': int((z_missing & table.pace_actual.isna() & (table.seg_cat != 'S0')).sum()),
                              'scale_source_rows_s1_s3': {k: int(v) for k, v in s13.z_src.map({0.0: 'course_mark', 1.0: 'surface_distance_mark', 2.0: 'surface_distance_mark_under_10_races'}).fillna('none').value_counts().items()},
                              'min_races_per_key': Z_MIN_RACES},
            'segments_per_race': table.groupby('RACE_CODE').seg_no.max().add(1).value_counts().sort_index().to_dict(),
            'seg_from_to': {' '.join(k): int(v) for k, v in table.groupby(['seg_cat', 'seg_from', 'seg_to']).size().sort_values(ascending=False).head(30).items()},
            'allowlist': fam, **info, 'seconds': {'pace_expected': round(t_pace, 1), 'build': round(t_build, 1), 'total': round(time.time() - t0, 1)}}
    if args.check:
        meta['check_start_states'] = check_start_states(runs, races, widths, norms)
        meta['check_history'] = check_history(runs_sorted, first)
        meta['check_allowlist_self_test'] = True
    table.attrs['meta'] = {'fit_end': FIT_END, 'max_source_date': max_src, 'today': today_s}
    table.to_pickle(OUT / 'transitions.pkl')
    write_schema(table, meta)
    print(json.dumps({k: meta[k] for k in ('rows', 'rows_by_cat', 'races', 'rides', 'horses', 'jockeys', 'trainers', 'segments_per_race',
                                           'corners_without_position', 'merged_points', 'seconds')}, ensure_ascii=False, default=str))
    print('許可リスト:', json.dumps(fam, ensure_ascii=False))
    if args.check:
        print('始点の状態の打ち切り不変性:', meta['check_start_states'])
        print('過去走の列の打ち切り不変性:', meta['check_history'])


if __name__ == '__main__':
    main()
