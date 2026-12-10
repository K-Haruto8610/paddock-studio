"""v4 フェーズ C の確認：シミュレーションとしての破綻の有無（完了の条件）、選定期間での分布の較正の材料、v2.0 との比較（記録）。

  python -I scripts/v4/c_eval.py sanity  --name sim_sel_s42            -> outputs/v4/c/sanity_<name>.json
  python -I scripts/v4/c_eval.py compare --window rep [--tag ...]      -> outputs/v4/c/compare_<window><tag>.json（両シード）

compare は v3 の scripts/v3/evaluate.py（exp/v3-s4-perrun b8ec400）の table と同じ物差し・同じ対応付き（レースと馬番で対にする
RaceTable、2,000 回のレース単位ブートストラップ）で、v2.0 の基準は v3 が保存した outputs/v3/v20_<window>_seed<seed>.pkl（v2.0 の
公開手順、sel は 2025-06-01 前・rep は 2025-09-01 前の学習。rep は v1.6 の 273 レース）。v4 の点は公開と同じ medoid の 1 本。
角の馬身は両者とも記号の馬身（v4 は B5：秒 → 記号（最も近い幅）→ 馬身）、実測は通過順表記の記号の馬身（outputs/v3/runs.pkl の g<c>）。
D-1 の先頭馬：v4 はサンプルの「最初の観測点で先頭」の割合、v2.0 は最初の角の予想順位の温度つきソフトマックス（温度は選定期間の
v2.0 で 1 つ合わせる、F-25）。両者とも下限 1e-3 で正規化し直す。先頭馬の集合は最初の角で順位 1 の馬（併走の先頭は全員）。
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402
import eval_standard as es  # noqa: E402
import obs_model as om  # noqa: E402

OUT3 = cc.ROOT / 'outputs' / 'v3'
SEPS = om.SEPS
FLOOR = 1e-3


def actual_runs():
    a = pd.read_pickle(OUT3 / 'runs.pkl')
    return a.set_index(['RACE_CODE', 'UMABAN'])


def v4_runs():
    r = pd.read_pickle(cc.OUT4 / 'runs.pkl')
    return r


def actual_lengths(r4, code, c):
    """実測の角の馬身（B5 と同じ記号 → 馬身、JRA の帯の中央）。通過していない馬は NaN。"""
    x = r4[r4.RACE_CODE == code]
    cnt = x[[f'c{c}_{om.SEP_COL[s]}' for s in SEPS]].to_numpy(float)
    return pd.Series(om.symbols_to_lengths(cnt), index=x.UMABAN.astype(int).to_numpy())


# ------------------------------------------------------------------------------------------------ 完了の条件：破綻の確認
def sanity(name):
    v = pd.read_pickle(cc.OUT / f'{name}.pkl')
    dist = pd.read_pickle(cc.OUT / f'{name}_dist.pkl')
    out = sanity_from(v, dist, v4_runs(), pd.read_pickle(cc.OUT4 / 'races.pkl'))
    out['name'] = name
    p = cc.OUT / f'sanity_{name}.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    return out


def sanity_from(v, dist, r4, races, quick=False):
    """走りとしての確認は 1 本の走り（medoid）の値で行う（T・last3 は点予想の中央値なので、走りの形の確認には使わない）。"""
    r4i = r4.set_index(['RACE_CODE', 'UMABAN'])
    if 'T_medoid' in v:
        v = v.assign(T=v.T_medoid, last3=v.last3_medoid)
    out = {'races': int(v.RACE_CODE.nunique()), 'horses': int(len(v))}
    # 1. 値の範囲（NaN・負の秒差・ありえない上がりと 200m の速さ）
    out['nan_rows'] = int(v[['T', 'last3'] + [c for c in v if c.startswith('ct')]].isna().all(axis=1).sum())
    out['negative_gap'] = int((v[[c for c in v if c.startswith('ct')]] < -1e-9).sum().sum())
    q = lambda s: {k: float(x) for k, x in zip(('min', 'p01', 'p50', 'p99', 'max'), np.nanquantile(s, [0, .01, .5, .99, 1]))}  # noqa: E731
    act = r4i.reindex(pd.MultiIndex.from_arrays([v.RACE_CODE, v.UMABAN]))
    ok = act.normal.fillna(False).to_numpy(bool)
    out['last3'] = {'sim': q(v.last3), 'actual_normal': q(act.last3[ok])}
    out['finish_speed_mps'] = {'sim': q(races.distance.reindex(v.RACE_CODE).to_numpy() / v['T'].to_numpy()),
                               'actual_normal': q((races.distance.reindex(v.RACE_CODE).to_numpy() / act.soha.to_numpy())[ok])}
    # 2. 隊列の長さ（R1・B-3 の定義）：80% 位置（順位 ⌈0.8n⌉）の馬の先頭からの馬身、角ごとのレースの中央値。sim は medoid と全サンプルの中央値
    rows = []
    for code, g in v.groupby('RACE_CODE'):
        n = len(g)
        k80 = int(np.ceil(0.8 * n)) - 1
        for c in (1, 2, 3, 4):
            if f'gl{c}' not in g or g[f'gl{c}'].isna().all():
                continue
            al = actual_lengths(r4, code, c)
            al = al[al.index.isin(g.UMABAN)].dropna()
            if len(al) < n * 0.8:
                continue
            rows.append({'race': code, 'corner': c, 'sim_medoid': float(np.sort(g[f'gl{c}'])[k80]), 'sim_samples': float(dist[code]['gl80'].get(c, np.nan)),
                         'actual': float(np.sort(al.to_numpy())[min(k80, len(al) - 1)]), 'sim_last': float(g[f'gl{c}'].max()),
                         'actual_last': float(al.max())})
    f = pd.DataFrame(rows)
    out['formation80'] = {int(c): {'races': int(len(g)), 'actual_median': float(g.actual.median()), 'medoid_median': float(g.sim_medoid.median()),
                                   'samples_median': float(g.sim_samples.median()), 'ratio_medoid': float(g.sim_medoid.median() / g.actual.median()),
                                   'ratio_samples': float(g.sim_samples.median() / g.actual.median()),
                                   'actual_p90': float(g.actual.quantile(.9)), 'medoid_p90': float(g.sim_medoid.quantile(.9)),
                                   'last_actual_median': float(g.actual_last.median()), 'last_medoid_median': float(g.sim_last.median())}
                          for c, g in f.groupby('corner')}
    # 3. ゴールの広がり：勝ち馬から最後の馬・80% 位置の馬までの秒
    fs = []
    for code, g in v.groupby('RACE_CODE'):
        a = act.loc[pd.MultiIndex.from_arrays([g.RACE_CODE, g.UMABAN])]
        okg = a.normal.fillna(False).to_numpy(bool) & a.finish_gap.notna().to_numpy()
        if okg.sum() < 5:
            continue
        T = g['T'].to_numpy()[okg]
        fg = a.finish_gap.to_numpy()[okg]
        k80 = int(np.ceil(0.8 * len(T))) - 1
        fs.append({'sim80': float(np.sort(T - T.min())[k80]), 'act80': float(np.sort(fg)[k80]), 'simlast': float(T.max() - T.min()), 'actlast': float(fg.max())})
    fs = pd.DataFrame(fs)
    out['finish_spread_s'] = {k: float(fs[k].median()) for k in fs}
    # 4. ペース（D-3 の記録）：P（600m 地点の先頭の時計 − 標準）の分布と実測との相関
    import simulator as sm
    pm_ = sm.PaceModel.__new__(sm.PaceModel)
    import transitions as tr
    pm_.norms = tr.mark_norms(races, '20250601')
    pa, ps_ = [], []
    for code in dist:
        r = races.loc[code]
        std = pm_._std(r)
        if std is None or not isinstance(r.lead, np.ndarray) or len(std) != len(r.lead):
            continue
        D = float(r.distance)
        pa.append(sm.time_at(np.asarray(r.lead, float), D, 600.0) - sm.time_at(std, D, 600.0))
        ps_.append(float(np.median(dist[code]['P'])))
    pa, ps_ = np.array(pa), np.array(ps_)
    out['pace'] = {'races': int(len(pa)), 'actual_sd': float(np.nanstd(pa)), 'sim_median_sd': float(np.std(ps_)),
                   'corr': float(np.corrcoef(pa, ps_)[0, 1]), 'mae': float(np.nanmean(np.abs(pa - ps_)))}
    # 5. 範囲の被覆（D-4）：角の順位の 25〜75% 点、上がりの 25〜75% 点
    cov = {}
    for code, dd in dist.items():
        nums = dd['nums']
        a = act.reindex(pd.MultiIndex.from_arrays([[code] * len(nums), nums]))
        for c, rq in dd['summary']['rankQ'].items():
            o = r4i.reindex(pd.MultiIndex.from_arrays([[code] * len(nums), nums]))[f'c{c}_order'].to_numpy() + 1
            m = ~np.isnan(o)
            hit = (o >= np.round(rq[0]) - 1e-9) & (o <= np.round(rq[2]) + 1e-9)
            cov.setdefault(f'r{c}', []).extend(hit[m].tolist())
        l3 = a.last3.to_numpy()
        lq = dd['summary']['last3Q']
        m = a.normal.fillna(False).to_numpy(bool) & ~np.isnan(l3)
        cov.setdefault('last3', []).extend(((l3 >= lq[0]) & (l3 <= lq[2]))[m].tolist())
    out['coverage_raw_q25_q75'] = {k: float(np.mean(x)) for k, x in cov.items()}
    # 6. M2（D-6）：前 3 分の 1 と後ろ 3 分の 1 の上がりの差のペースへの傾き（v3 check_m2 の定義、位置は最後の角）
    out['m2'] = m2(v, dist, act, races)
    return out


def front_back(pos, l3):
    ok = ~(np.isnan(pos) | np.isnan(l3))
    pos, l3 = pos[ok], l3[ok]
    if len(pos) < 6:
        return np.nan
    share = np.argsort(np.argsort(pos)) / (len(pos) - 1)
    rel = l3 - np.median(l3)
    f, b = rel[share <= 1 / 3], rel[share >= 2 / 3]
    return float(f.mean() - b.mean()) if len(f) and len(b) else np.nan


def m2(v, dist, act, races):
    import simulator as sm
    import transitions as tr
    pm_ = sm.PaceModel.__new__(sm.PaceModel)
    pm_.norms = tr.mark_norms(races, '20250601')
    rows = []
    for code, g in v.groupby('RACE_CODE'):
        r = races.loc[code]
        std = pm_._std(r)
        if std is None or not isinstance(r.lead, np.ndarray) or len(std) != len(r.lead) or r.kind == 'straight':
            continue
        D = float(r.distance)
        a = act.loc[pd.MultiIndex.from_arrays([g.RACE_CODE, g.UMABAN])]
        ok = (a.normal.fillna(False) & a.last3.notna()).to_numpy()
        msk = lambda x: np.where(ok, x, np.nan)  # noqa: E731
        cl = [c for c in (4, 3) if f'ct{c}' in g and g[f'ct{c}'].notna().all()]
        if not cl:
            continue
        apos = a.r4.fillna(a.r3).to_numpy()
        rows.append({'pace_actual': sm.time_at(np.asarray(r.lead, float), D, 600.0) - sm.time_at(std, D, 600.0),
                     'fb_actual': front_back(msk(apos), msk(a.last3.to_numpy())),
                     'pace_sim': float(g.lead600.iloc[0]) - sm.time_at(std, D, 600.0),
                     'fb_sim': front_back(msk(g[f'ct{cl[0]}'].to_numpy()), msk(g.last3.to_numpy()))})
    t = pd.DataFrame(rows)
    out = {}
    for k in ('actual', 'sim'):
        ok = t[[f'pace_{k}', f'fb_{k}']].notna().all(axis=1)
        out[k] = {'slope': float(np.polyfit(t[f'pace_{k}'][ok], t[f'fb_{k}'][ok], 1)[0]), 'races': int(ok.sum())}
    return out


def m2_actual(races, r4, start, end):
    """実測の M2（前 3 分の 1 と後ろ 3 分の 1 の上がりの差のペースへの傾き、v3 check_m2 の定義）を [start, end) のレースで。
    位置は最後の角（4 角、無ければ 3 角）、ペースは 600m 地点の先頭の時計 − 標識ごとのコース標準（公開系）。"""
    import simulator as sm
    import transitions as tr
    pm_ = sm.PaceModel.__new__(sm.PaceModel)
    pm_.norms = tr.mark_norms(races, '20250601')
    rr = races[(races.date >= start) & (races.date < end) & races.complete & (races.kind != 'straight') & races.lead.notna()]
    g4 = r4[r4.RACE_CODE.isin(rr.index)].groupby('RACE_CODE')
    P, F = [], []
    for code, a in g4:
        r = rr.loc[code]
        std = pm_._std(r)
        if std is None or len(std) != len(r.lead):
            continue
        D = float(r.distance)
        ok = (a.normal & a.last3.notna()).to_numpy()
        pos = a.r4.fillna(a.r3).to_numpy()
        fb = front_back(np.where(ok, pos, np.nan), np.where(ok, a.last3.to_numpy(), np.nan))
        if np.isnan(fb):
            continue
        P.append(sm.time_at(np.asarray(r.lead, float), D, 600.0) - sm.time_at(std, D, 600.0))
        F.append(fb)
    P, F = np.array(P), np.array(F)
    ok = ~np.isnan(P)
    return {'slope': float(np.polyfit(P[ok], F[ok], 1)[0]), 'races': int(ok.sum()), 'start': start, 'end': end}


# ------------------------------------------------------------------------------------------------ Issue #10 段階1：隊列長の原因の切り分け
LEN_VEC = np.array([om.LENGTHS[s] for s in SEPS])
RATIO_BAR = 1.15          # Issue #10：L_sim/L_obs・L_det/L_obs の境
MARG_BAND = (0.95, 1.05)  # Issue #10：L_marg/L_obs が実測の ±5% 内


def l80_lengths(gap, corner, k80):
    """秒差の行列 (K, n) → 各行の 80% 位置（順位 k80、0 始まり）の馬の先頭からの馬身（記号の馬身、B5、rule='nearest'）。
    run_codes の gl80 と同じ変換（om.seconds_to_lengths）を行ごとに回さずに計算する（順に並べた隣との差 → 記号 → 馬身の累積）。"""
    g = np.sort(np.atleast_2d(np.asarray(gap, float)), axis=1)
    if k80 == 0:
        return np.zeros(g.shape[0])
    idx = om.step_to_symbol_index(np.diff(g, axis=1)[:, :k80], corner, rule='nearest')
    return LEN_VEC[idx].sum(1)


def diagnose(window, seed, K=1000, K_det=64, limit=None):
    """L_det・L_sim・L_marg・L_obs をレースごと・時点ごと（S0〜S2 の終わる角、S3 の終わり＝ゴール）に出す。
    L は sanity_from と同じ物差し：80% 位置（順位 ⌈0.8n⌉）の馬の先頭からの馬身。ゴールは秒差 × 5.7 馬身。
      L_sim  = K 本のサンプル（公開と同じ較正、乱数は run_codes と同じ [seed, j]）の各サンプルの L の中央値
      L_marg = 馬ごとにサンプル間の中央値の秒差を取り、それを並べた 1 本の隊列の L
      L_det  = 遷移の雑音の倍率 0・rho_scale 0 の K_det 本の L の中央値（γ の幅とペースの残差は残る、Issue の定義）
      L_det1 = 既存の決定的モード simulate(K=1, sample=False)（γ の幅・ペースの残差も 0、参考）
      L_obs  = 実測（通過順表記の記号の馬身、outputs/v4/runs.pkl。sanity_from と同じく 8 割以上の馬が通過したレースだけ）"""
    import time
    import simulator as sm
    t0 = time.time()
    sim = sm.Sim(window, seed)
    det = sm.Sim(window, seed, t=sim.t, races=sim.races, pol=sim.pol, noise={c: 0.0 for c in cc.CLASSES}, rho_scale=0.0)
    r4 = v4_runs()
    act = actual_runs()
    codes = sm.window_codes(sim, window)
    if limit:
        codes = codes[:limit]
    print(f'{window} s{seed}: {len(codes)} races, K={K}, K_det={K_det}, loaded in {time.time() - t0:.0f}s', flush=True)
    rows = []
    for j, code in enumerate(codes):
        res = sim.simulate(code, K=K, rng=np.random.default_rng([seed, j]))
        if res is None:
            continue
        rd = det.simulate(code, K=K_det, rng=np.random.default_rng([seed, j]))
        r1 = sim.simulate(code, K=1, sample=False)
        n = len(res['nums'])
        k80 = int(np.ceil(0.8 * n)) - 1
        D = res['D']
        pts = res['points']
        stage = {}
        for i in range(1, len(pts)):
            kind, pos = pts[i]
            stage[kind] = 'S0' if i == 1 else ('S3' if kind.endswith('goal') else ('S2' if D - pos <= sm.tr.LATE_M else 'S1'))
        base = {'race': code, 'n': n, 'K': K, 'P_med': float(np.median(res['P'])), 'pe': float(res['pe']),
                'surface': int(res['race'].surface), 'distance': D}
        for c, kind in sm.corner_of(res).items():
            al = actual_lengths(r4, code, c)
            al = al[al.index.isin(res['nums'])].dropna()
            if len(al) < n * 0.8:
                continue
            ls = l80_lengths(res['gap'][kind], c, k80)
            rows.append({**base, 'point': f'c{c}', 'corner': c, 'stage': stage[kind], 'first_point': kind == pts[1][0],
                         'L_obs': float(np.sort(al.to_numpy())[min(k80, len(al) - 1)]),
                         'L_sim': float(np.median(ls)),
                         'L_marg': float(l80_lengths(np.median(res['gap'][kind], 0), c, k80)[0]),
                         'L_det': float(np.median(l80_lengths(rd['gap'][kind], c, k80))),
                         'L_det1': float(l80_lengths(r1['gap'][kind], c, k80)[0])})
        # S3 の終わり（ゴール）：秒差 × 5.7 馬身。実測は正常に完走した馬の着差（秒）
        a = act.reindex(pd.MultiIndex.from_arrays([[code] * n, res['nums']]))
        ok = (a.normal.fillna(False) & a.finish_gap.notna()).to_numpy(bool)
        if ok.sum() >= n * 0.8:
            fin = lambda T: np.sort(T - T.min(1, keepdims=True), axis=1)[:, k80] * om.LENGTHS_PER_SECOND  # noqa: E731
            fg = np.sort(a.finish_gap.to_numpy(float)[ok])
            rows.append({**base, 'point': 'goal', 'corner': 0, 'stage': 'S3', 'first_point': False,
                         'L_obs': float(fg[min(k80, len(fg) - 1)] * om.LENGTHS_PER_SECOND),
                         'L_sim': float(np.median(fin(res['T']))),
                         'L_marg': float(fin(np.median(res['T'] - res['T'].min(1, keepdims=True), 0)[None, :])[0]),
                         'L_det': float(np.median(fin(rd['T']))), 'L_det1': float(fin(r1['T'])[0])})
        if j % 100 == 0:
            print(f'{j} {len(codes)} {time.time() - t0:.0f}s', flush=True)
    df = pd.DataFrame(rows)
    tag = '' if not limit else f'_n{limit}'
    df.to_csv(cc.OUT / f'diagnose_{window}_s{seed}{tag}_rows.csv', index=False)
    out = {'window': window, 'seed': seed, 'K': K, 'K_det': K_det, 'races': int(df.race.nunique()), 'calib': sim.calib.get('noise'),
           'rho_scale': sim.rho_scale, 'm2_k': sim.m2_k, 'p2': bool(sim.pace.late), 'summary': diagnose_summary(df),
           'seconds': round(time.time() - t0, 1)}
    out['branch'] = diagnose_branch(out['summary'])
    p = cc.OUT / f'diagnose_{window}_s{seed}{tag}.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    print(json.dumps({k: out[k] for k in ('races', 'branch')}, ensure_ascii=False, default=float), flush=True)
    return out


def _ratios(g):
    o = float(g.L_obs.median())
    d = {'races': int(len(g)), 'L_obs': o}
    for k in ('L_det', 'L_det1', 'L_sim', 'L_marg'):
        d[k] = float(g[k].median())
        d[f'{k}/obs'] = d[k] / o if o > 0 else float('nan')
    return d


def diagnose_summary(df):
    """窓の中央値どうしの比（sanity_from の ratio_samples と同じ作り方）。判定は 1・2 角＝S0 の終わる地点（'S0_c12'）。"""
    s = {'S0_c12': _ratios(df[df.first_point & df.corner.isin([1, 2])])}
    for (pt, st), g in df.groupby(['point', 'stage']):
        s[f'{pt}_{st}'] = _ratios(g)
    for pt, g in df.groupby('point'):
        s[pt] = _ratios(g)
    # ペースの帯（そのサンプルの走らせたペース P の中央値の 4 分位、速い = 小さい）での 1・2 角の S0 の終わり
    f = df[df.first_point & df.corner.isin([1, 2])]
    if len(f) >= 8:
        q = f.P_med.quantile([.25, .75])
        s['S0_c12_fast25'] = _ratios(f[f.P_med <= q.iloc[0]])
        s['S0_c12_slow25'] = _ratios(f[f.P_med >= q.iloc[1]])
    return s


def diagnose_branch(s):
    r = s['S0_c12']
    sim_hi, det_hi = r['L_sim/obs'] >= RATIO_BAR, r['L_det/obs'] >= RATIO_BAR
    marg_in = MARG_BAND[0] <= r['L_marg/obs'] <= MARG_BAND[1]
    if not sim_hi and not det_hi:
        b = 'small'            # 膨張は小さい：変更なしで記録・終了（オーナー決定 2026-12-09）
    elif sim_hi and det_hi:
        b = 'both'             # 較正ずれと独立サンプリングの重なり：止めて報告（P10 と同じ論点）
    elif det_hi:
        b = 'calibration'      # 較正ずれが主因：凝集項に進まず、遷移期待値・雑音較正の修正を起案して止める
    elif marg_in:
        b = 'independence'     # 独立サンプリングの膨張が主因：報告して止め、了承の後に段階2
    else:
        b = 'none_of_above'    # どれにも当たらない：止めて報告
    return {'branch': b, 'L_sim/obs': r['L_sim/obs'], 'L_det/obs': r['L_det/obs'], 'L_marg/obs': r['L_marg/obs'], 'races': r['races']}


def diagnose_table():
    """4 本（窓 × シード）の診断を markdown の表にする（docs/race-simulator-v4-cohesion.md に貼る）。"""
    lines = []
    keys = ['S0_c12', 'S0_c12_fast25', 'S0_c12_slow25', 'c1', 'c2', 'c3', 'c4', 'goal']
    for window in ('sel', 'rep'):
        for seed in cc.SEEDS:
            p = cc.OUT / f'diagnose_{window}_s{seed}.json'
            if not p.exists():
                continue
            d = json.loads(p.read_text(encoding='utf-8'))
            lines.append(f'\n**{window} seed {seed}**（{d["races"]} レース、K={d["K"]}、K_det={d["K_det"]}、分岐 `{d["branch"]["branch"]}`）\n')
            lines.append('| 地点 | レース | L_obs | L_det | L_det1 | L_sim | L_marg | L_det/obs | L_det1/obs | L_sim/obs | L_marg/obs |')
            lines.append('|---|---|---|---|---|---|---|---|---|---|---|')
            extra = sorted(k for k in d['summary'] if k not in keys and '_' in k and not k.startswith('S0'))
            for k in keys + extra:
                if k not in d['summary']:
                    continue
                r = d['summary'][k]
                lines.append(f'| {k} | {r["races"]} | {r["L_obs"]:.2f} | {r["L_det"]:.2f} | {r["L_det1"]:.2f} | {r["L_sim"]:.2f} | {r["L_marg"]:.2f} | '
                             f'{r["L_det/obs"]:.3f} | {r["L_det1/obs"]:.3f} | {r["L_sim/obs"]:.3f} | {r["L_marg/obs"]:.3f} |')
    return '\n'.join(lines)


# ------------------------------------------------------------------------------------------------ v2.0 との比較（記録）
def lead_sets(r4, code):
    x = r4[r4.RACE_CODE == code]
    for c in (1, 2, 3, 4):
        o = x[f'c{c}_order']
        if o.notna().sum() >= len(x) * 0.8:
            gap = x[[f'c{c}_{om.SEP_COL[s]}' for s in SEPS]].to_numpy(float).sum(1)
            return c, set(x.UMABAN[(gap == 0) & o.notna()].astype(int))
    return None, set()


def renorm(p):
    p = np.maximum(np.asarray(p, float), FLOOR)
    return p / p.sum()


def v20_probs(b, c, T):
    r = b[f'rank{c}'].to_numpy(float)
    z = np.exp(-(r - r.min()) / T)
    return renorm(z / z.sum())


def fit_temperature(window, seed, r4):
    b = pd.read_pickle(OUT3 / f'v20_sel_seed{seed}.pkl')
    data = []
    for code, g in b.groupby('RACE_CODE'):
        c, L = lead_sets(r4, code)
        if c is None or c not in g.corners.iloc[0] or not L:
            continue
        data.append((g, c, np.isin(g.UMABAN.to_numpy(), list(L))))

    def nll(logT):
        return -np.mean([np.log(v20_probs(g, c, np.exp(logT))[m].sum()) for g, c, m in data])
    res = minimize_scalar(nll, bounds=(-4, 4), method='bounded')
    return float(np.exp(res.x)), len(data)


def compare(window, tag=''):
    act = actual_runs()
    r4 = v4_runs()
    out = {}
    for seed in cc.SEEDS:
        name = f'sim_{window}_s{seed}{tag}'
        if not (cc.OUT / f'{name}.pkl').exists():
            continue
        base = pd.read_pickle(OUT3 / f'v20_{window}_seed{seed}.pkl')
        v4 = pd.read_pickle(cc.OUT / f'{name}.pkl')
        dist = pd.read_pickle(cc.OUT / f'{name}_dist.pkl')
        T, ntemp = fit_temperature(window, seed, r4)
        common = sorted(set(base.RACE_CODE) & set(v4.RACE_CODE))
        tab = es.RaceTable()
        for code in common:
            b = base[base.RACE_CODE == code].set_index('UMABAN')
            v = v4[v4.RACE_CODE == code].set_index('UMABAN')
            nums = [n for n in b.index if n in v.index and (code, n) in act.index]
            if len(nums) < 3:
                continue
            a = act.loc[[(code, n) for n in nums]].reset_index(level=0, drop=True)
            normal = a.normal.to_numpy() & a.fin.notna().to_numpy()
            keys = list(nums)
            l3 = a.last3.to_numpy()
            ok3 = normal & ~np.isnan(l3)
            for s, p in (('v20', b.loc[nums, 'last3'].to_numpy()), ('v4', v.loc[nums, 'last3'].to_numpy())):
                tab.add('last3', s, code, np.where(ok3, np.abs(p - l3), np.nan), keys)
            fin = {'v20': b.loc[nums, 'finSeconds'].to_numpy(), 'v4': v.loc[nums, 'T'].to_numpy() - np.nanmin(v.loc[nums, 'T'].to_numpy())}
            gap, place = a.finish_gap.to_numpy(), a.fin.to_numpy()
            for s, p in fin.items():
                tab.add('finGap', s, code, np.where(normal & ~np.isnan(gap), np.abs(p - gap), np.nan), keys)
                if normal.sum() >= 3:
                    tab.add_value('finTau', s, code, es.kendall(p[normal], place[normal]))
                    tab.add_value('winner', s, code, float(place[normal][np.argmin(p[normal])] == 1))
            corners = b.corners.iloc[0]
            for c in corners:
                y = a[f'r{c}'].to_numpy()
                if np.isnan(y).any() or f'ct{c}' not in v or v.loc[nums, f'ct{c}'].isna().any():
                    continue
                tab.add_value(f'r{c}.tau', 'v20', code, es.kendall(b.loc[nums, f'rank{c}'].to_numpy(), y))
                tab.add_value(f'r{c}.tau', 'v4', code, es.kendall(v.loc[nums, f'ct{c}'].to_numpy(), y))
                n = len(nums)
                ya = (np.argsort(np.argsort(y, kind='stable'), kind='stable')) / max(n - 1, 1)
                for s, p in (('v20', b.loc[nums, f'rank{c}'].to_numpy()), ('v4', v.loc[nums, f'ct{c}'].to_numpy())):
                    pr = np.argsort(np.argsort(p, kind='stable'), kind='stable') / max(n - 1, 1)
                    tab.add(f'r{c}.integer', s, code, np.abs(pr - ya), keys)
                g = a[f'g{c}'].to_numpy()
                if not np.isnan(g).any():
                    tab.add(f'g{c}', 'v20', code, np.abs(b.loc[nums, f'gap{c}'].to_numpy() - g), keys)
                    tab.add(f'g{c}', 'v4', code, np.abs(v.loc[nums, f'gl{c}'].to_numpy() - g), keys)
            # D-1：最初の角の先頭馬
            c1, L = lead_sets(r4, code)
            if c1 is not None and L and c1 in corners and code in dist:
                m = np.isin(np.array(nums), list(L))
                dn = list(dist[code]['nums'])
                p4 = renorm([dist[code]['summary']['firstLeadProb'][dn.index(nn)] for nn in nums])
                p2 = v20_probs(b.loc[nums].reset_index(), c1, T)
                for s, p in (('v4', p4), ('v20', p2)):
                    tab.add_value('lead.logloss', s, code, -np.log(p[m].sum()))
                    tab.add_value('lead.hit', s, code, float(m[np.argmax(p)]))
        res = {'races': len(common), 'temperature_v20': T, 'temperature_races_sel': ntemp}
        for mtr in ['last3', 'finTau', 'finGap', 'winner', 'lead.hit', 'lead.logloss'] + [f'r{c}.{k}' for c in (1, 2, 3, 4) for k in ('tau', 'integer')] + [f'g{c}' for c in (1, 2, 3, 4)]:
            if (mtr, 'v4') not in tab.rows:
                continue
            res[mtr] = {'v20': tab.mean(mtr, 'v20'), 'v4': tab.mean(mtr, 'v4'), 'diff': tab.diff(mtr, 'v4', 'v20')}
        out[f'seed{seed}'] = res
        line = [f'{window} seed {seed} races {len(common)}']
        for mtr in ('lead.hit', 'lead.logloss', 'r1.tau', 'g1', 'g2', 'g3', 'g4', 'r4.tau', 'last3', 'finTau', 'finGap'):
            if mtr in res:
                d = res[mtr]['diff']
                line.append(f'{mtr} {res[mtr]["v20"]:.3f}->{res[mtr]["v4"]:.3f} ({d["diff"]:+.3f} [{d["lo"]:+.3f},{d["hi"]:+.3f}])')
        print('\n  '.join(line), flush=True)
    p = cc.OUT / f'compare_{window}{tag}.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['sanity', 'compare', 'diagnose', 'diagnose-table'])
    ap.add_argument('--name')
    ap.add_argument('--window', default='rep')
    ap.add_argument('--tag', default='')
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--K', type=int, default=1000)
    ap.add_argument('--K-det', type=int, default=64)
    ap.add_argument('--limit', type=int, help='先頭の N レースだけ（動作確認用、出力名に _n<N>）')
    a = ap.parse_args()
    if a.cmd == 'sanity':
        print(json.dumps(sanity(a.name), ensure_ascii=False, indent=1, default=float))
    elif a.cmd == 'diagnose':
        diagnose(a.window, a.seed, a.K, a.K_det, a.limit)
    elif a.cmd == 'diagnose-table':
        sys.stdout.reconfigure(encoding='utf-8')
        print(diagnose_table())
    else:
        compare(a.window, a.tag)


if __name__ == '__main__':
    main()
