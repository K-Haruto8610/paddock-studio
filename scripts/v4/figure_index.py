"""v4 B1：絶対時計の能力指数 figure_pre（docs/race-simulator-v4-design.md 6.2・8.1・8.2（制限版）。登録 outputs/v4/b1_prereg.json）。

  python -I scripts/v4/figure_index.py --build     -> outputs/v4/figure.pkl（走ごとに 1 行）
  python -I scripts/v4/figure_index.py --checks    -> outputs/v4/b1_checks.json（--build の後）
  python -I scripts/v4/figure_index.py --time      -> fit_at 1 回の所要時間

制限版（b_h なし・x_t θ なし）：  a_t = a_{t-1} + delta(age, rest) + eta (var q)，  F_adj,t = a_t + eps (var r)，  a_0 ~ N(mu0, P0)
  delta(age, rest) = d0 + d_age[age group 2/3/4/5+] * rest_days / 30 + d_long * 1[rest_days >= 112]
  rest_days = 直前に「観測のあった」走（有効な自分の時計がある走）からの日数。観測のない走（中止など）は状態を動かさず、
  その走の figure_pre は最後の観測からの間隔の delta を当てた予測になる。

系統（6.2）：public = 2025-06-01 より前のデータで全尺度、P1 = 2020-01-01〜2023-12-31 だけ、P2 = 2024-01-01〜2025-05-31 だけ。
どの系統でもフィルターは各馬の全履歴（2020 年以降）を通す。違うのは尺度（パー、クラス別パー、ペース標準、ペース補正の係数、
q・r・delta・mu0・P0）だけ。P1/P2 の尤度は期間内の観測だけ。

figure_pre は「その走の観測前の予測平均」。同日・以降の走は入らない（1 頭は 1 日 1 走。日付の厳密な前だけ）。
nofeat_* の列（前走後の濾過値・今回の更新後・平滑化）は特徴量に使わない。

  fit_at(cut, base_start=None, ...)  各尺度を [base_start, cut) のレースだけで作り、全走の figure_pre / figure_sd を返す（下に説明）。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import pace_model as pm  # noqa: E402
import context_index as ci  # noqa: E402
import rating_index as ri  # noqa: E402

OUT = pm.ROOT / 'outputs' / 'v4'
PUBLIC_CUT = '20250601'
SYSTEMS = {'public': (None, PUBLIC_CUT), 'P1': ('20200101', '20240101'), 'P2': ('20240101', '20250601')}  # [lo, cut)
SELECTION = ('20250601', '20250831')
LONG_REST = 112
PARAM_NAMES = ['d0', 'd_age2', 'd_age3', 'd_age4', 'd_age5p', 'd_long', 'log_q', 'log_r', 'mu0', 'log_P0']
CLOCK_SHRINK = ci.CLOCK_SHRINK
TORCH_DT = torch.float64


# ------------------------------------------------------------------------------------------------ データ
def load_ageg():
    """レースごとの年齢群（context_index.KEYS の ageg）とレース番号。context_index.cached_runs のキャッシュ（DB は読まない）から。"""
    c = ci.cached_runs()[['RACE_CODE', 'ageg', 'RACE_BANGO']].drop_duplicates('RACE_CODE').set_index('RACE_CODE')
    return c


class Data:
    """走（馬・日付の順）とレース表。runs.pkl・races.pkl から。self.orig は元の行の位置（出力を元の順に戻す）。"""

    def __init__(self, runs, races, ageg):
        cols = ['RACE_CODE', 'UMABAN', 'horse', 'date', 'age', 'normal', 'fin', 'soha', 'r1', 'r2', 'r3', 'r4', 'rating_pre']
        r = runs[cols].copy()
        r['orig'] = np.arange(len(r))
        r = r.sort_values(['horse', 'date', 'RACE_CODE', 'UMABAN']).reset_index(drop=True)
        assert not r.duplicated(['horse', 'date']).any(), '同じ馬が 1 日に 2 走'
        self.runs = r
        self.orig = r.orig.to_numpy()
        t = races[['date', 'venue', 'track', 'surface', 'distance', 'cls', 'going', 'early3', 'field']].copy()
        missing = t.index.difference(ageg.index)
        if len(missing):       # 黙って「古馬」にしない（2026-12-14：11/15 で止まったキャッシュのまま、以後の 2 歳戦が古馬の基準で計算されていた）
            raise ValueError(f'年齢群の無いレースが {len(missing)}（{missing.min()}〜{missing.max()}）。context_index.load_runs(today_s, refresh=True) でキャッシュを作り直す')
        t['ageg'] = ageg.ageg.reindex(t.index).astype(int)
        t['race_no'] = ageg.RACE_BANGO.reindex(t.index)
        ok = r.normal & (r.fin == 1)
        win = r[ok].groupby('RACE_CODE').soha.min()
        t['t_win'] = win.reindex(t.index)
        t['cls'] = t.cls.fillna(-1)
        self.t = t
        self.rpos = t.index.get_indexer(r.RACE_CODE)
        assert (self.rpos >= 0).all()
        self.hid = pd.factorize(r.horse)[0]
        self.H = int(self.hid.max()) + 1
        self.date = r.date.to_numpy()
        self.dayn = (pd.to_datetime(r.date, format='%Y%m%d') - pd.Timestamp('2000-01-01')).dt.days.to_numpy(np.int64)
        self.ag = (np.clip(r.age.to_numpy(float), 2, 5) - 2).astype(int)
        self.soha = r.soha.to_numpy(float)
        self.normal = r.normal.to_numpy(bool)
        self.distance = t.distance.to_numpy(float)[self.rpos]
        first = r[['r1', 'r2', 'r3', 'r4']].bfill(axis=1).iloc[:, 0].to_numpy(float)
        self.first = first
        self.bucket = np.where(np.isnan(first), -1, np.where(first <= 1 / 3, 0, np.where(first <= 2 / 3, 1, 2))).astype(int)
        self.lead = np.where(np.isnan(first), np.nan, (first == 0).astype(float))
        # 各馬の走の位置（0 から）と長さ、長さの降順の馬の並び（ステップごとにその先頭 n_k 頭が生きている）
        self.k = r.groupby('horse', sort=False).cumcount().to_numpy()
        self.len = np.bincount(self.hid, minlength=self.H)
        self.start = np.concatenate([[0], np.cumsum(self.len)[:-1]])
        self.hs = np.argsort(-self.len, kind='stable')
        self.max_source_date = str(r.date.max())

    def perturbed(self, d, seed, runs, races, ageg):
        """日付が d 以降の走・レースの結果（時計・着順・通過順位・前半 3F・異常区分）を乱数に置き換えた別の Data。"""
        rng = np.random.default_rng(seed)
        r2, k2 = runs.copy(), races.copy()
        late = (r2.date >= d).to_numpy()
        n = int(late.sum())
        r2.loc[late, 'soha'] = rng.uniform(55, 220, n)
        r2.loc[late, 'fin'] = rng.integers(1, 15, n).astype(float)
        r2.loc[late, 'normal'] = rng.random(n) < 0.9
        for c in (1, 2, 3, 4):
            r2.loc[late, f'r{c}'] = np.where(rng.random(n) < 0.2, np.nan, rng.random(n))
        kl = (k2.date >= d).to_numpy()
        k2.loc[kl, 'early3'] = rng.uniform(30, 42, int(kl.sum()))
        return Data(r2, k2, ageg)


# ------------------------------------------------------------------------------------------------ 尺度
def _fallback_table(base, keys_list, col, min_count):
    """context_index.par_times と同じ手順（細かいキーが粗いキーを上書き）の表の集合。"""
    tabs = []
    for keys in keys_list:
        g = base.groupby(keys)[col].agg(['median', 'count'])
        tabs.append((keys, g[g['count'] >= min_count]['median']))
    return tabs


def _apply_tables(t, tabs):
    v = pd.Series(np.nan, index=t.index)
    for keys, g in tabs[::-1]:
        m = pd.Series(t[keys].merge(g.rename('par'), left_on=keys, right_index=True, how='left').par.to_numpy(), index=t.index)
        v = m.where(m.notna(), v)
    return v


class Scales:
    """系統の尺度（凍結できる表）。lo <= 日付 < cut のレースだけから作る。lo=None は先頭から。"""

    def __init__(self, t, lo, cut):
        self.lo, self.cut = lo, cut
        m = (t.date < cut) if lo is None else ((t.date >= lo) & (t.date < cut))
        base = t[m]
        self.base_codes = base.index.to_numpy()
        self.n_base_races = int(len(base))
        # 1. 能力指数用のパー：(場, コース, 距離) の勝ち時計の中央値（4 レース以上）、なければ (芝ダ, 距離)。クラスで割らない
        g = base.groupby(['venue', 'track', 'distance']).t_win.agg(['median', 'count'])
        self.fig_exact = g[g['count'] >= 4]['median']
        self.fig_loose = base.groupby(['surface', 'distance']).t_win.median()
        # 2. 日の時計用のクラス別パー（context_index.par_times と同じキーと規則、土台のレースだけ）
        self.cls_tabs = _fallback_table(base, ci.KEYS, 't_win', 4)
        # ペースのコース標準（pace_model.course_norm と同じ：(場, コース, 距離) の中央値があればそれ、なければ (芝ダ, 距離)）
        self.norm_exact = base.groupby(['venue', 'track', 'distance']).early3.median().to_dict()
        self.norm_loose = base.groupby(['surface', 'distance']).early3.median().to_dict()
        self.coef = {}

    def par_fig(self, t):
        ex = pd.Series(t[['venue', 'track', 'distance']].merge(self.fig_exact.rename('p'), left_on=['venue', 'track', 'distance'],
                                                               right_index=True, how='left').p.to_numpy(), index=t.index)
        lo = pd.Series(t[['surface', 'distance']].merge(self.fig_loose.rename('p'), left_on=['surface', 'distance'], right_index=True,
                                                        how='left').p.to_numpy(), index=t.index)
        return ex.where(ex.notna(), lo)

    def par_cls(self, t):
        return _apply_tables(t, self.cls_tabs)

    def clock_full(self, t, par):
        dev = 100 * (t.t_win - par) / par
        v0 = dev.fillna(0)
        valid = dev.notna().astype(float)
        key = [t.date, t.venue, t.surface]
        s_all = v0.groupby(key).transform('sum')
        n_all = valid.groupby(key).transform('sum')
        n_oth = n_all - valid
        return ((s_all - v0) / n_oth.where(n_oth > 0)) * (n_oth / (n_oth + CLOCK_SHRINK))

    def norm(self, t):
        return pd.Series([self.norm_exact.get((v, k, d), self.norm_loose.get((s, d), np.nan))
                          for v, k, d, s in zip(t.venue, t.track, t.distance, t.surface)], index=t.index, dtype=float)

    def quantities(self, D):
        """全走の F（観測できない走は NaN）、クラス別パー・日の時計の欠損フラグ、ペースと位置の区分。"""
        t = D.t
        pf, pc = self.par_fig(t), self.par_cls(t)
        cf = self.clock_full(t, pc)
        norm = self.norm(t)
        rp = D.rpos
        par_fig, par_cls, clock = pf.to_numpy()[rp], pc.to_numpy()[rp], cf.to_numpy()[rp]
        miss = np.isnan(clock) | np.isnan(par_cls)
        corr = np.where(miss, 0.0, clock / 100 * par_cls)
        t_adj = D.soha - corr
        ok = D.normal & ~np.isnan(D.soha) & ~np.isnan(par_fig) & (t_adj > 0)
        with np.errstate(invalid='ignore', divide='ignore'):
            F = np.where(ok, D.distance / t_adj - D.distance / par_fig, np.nan)
        pace = (t.early3.to_numpy() - norm.to_numpy())[rp]
        return {'F': F, 'clock_missing': miss, 'pace': pace, 'par_fig_missing': np.isnan(par_fig)}

    def fit_pace(self, D, q, mode, lo_base=True):
        """同じ馬の中の比較（馬の固定効果）の OLS：F を pace × 位置の区分（mode='pos3'、3 つの傾き）または pace（mode='pace'、1 つの傾き）に回帰。
        走は lo <= 日付 < cut のものだけ。傾きを返す。"""
        F, pace, b = q['F'], q['pace'], D.bucket
        m = ~np.isnan(F) & ~np.isnan(pace) & (D.date < self.cut)
        if self.lo is not None:
            m &= D.date >= self.lo
        if mode == 'pos3':
            m &= b >= 0
            X = np.column_stack([np.where(b == j, pace, 0.0) for j in range(3)])
        else:
            X = pace[:, None]
        h = D.hid[m]
        Xm, ym = X[m], F[m]
        cnt = np.bincount(h, minlength=D.H).astype(float)
        keep = cnt[h] > 0
        den = cnt[h]
        Xc = Xm - np.column_stack([np.bincount(h, Xm[:, j], minlength=D.H)[h] / den for j in range(Xm.shape[1])])
        yc = ym - np.bincount(h, ym, minlength=D.H)[h] / den
        beta = np.linalg.solve(Xc.T @ Xc, Xc.T @ yc)
        res = yc - Xc @ beta
        self.coef[mode] = {'beta': beta, 'n': int(keep.sum()), 'horses_ge2': int((cnt >= 2).sum()),
                           'se': np.sqrt(np.diag(np.linalg.inv(Xc.T @ Xc)) * (res @ res) / max(len(yc) - int((cnt >= 1).sum()) - Xc.shape[1], 1))}
        return beta

    def adjust(self, D, q, mode):
        """F_adj と、補正が掛かっていない（pace か位置の区分が欠け、補正 0）走のフラグ。mode='none' は F のまま。"""
        F = q['F']
        if mode == 'none':
            return F.copy(), np.zeros(len(F), bool)
        beta = self.coef[mode]['beta']
        pace = q['pace']
        if mode == 'pos3':
            ok = ~np.isnan(pace) & (D.bucket >= 0)
            fit = np.where(ok, pace * beta[np.clip(D.bucket, 0, 2)], 0.0)
        else:
            ok = ~np.isnan(pace)
            fit = np.where(ok, pace * beta[0], 0.0)
        return F - fit, ~ok


# ------------------------------------------------------------------------------------------------ 状態空間（制限版）
def delta_np(prm, ag, rest):
    dage = np.array([prm['d_age2'], prm['d_age3'], prm['d_age4'], prm['d_age5p']])
    return prm['d0'] + dage[ag] * rest / 30.0 + prm['d_long'] * (rest >= LONG_REST)


def kalman_filter(D, Y, prm, smooth=True):
    """全走のフィルター（numpy、四則演算だけなので同じ入力は同じビットになる）。Y = 各走の観測（NaN は観測なし）。
    図は走ごとに：figure_pre（観測前の予測平均、delta 後）、figure_sd、nofeat_filtprev（前の観測後の濾過値）、nofeat_updated（この走の更新後）、
    nofeat_smoothed（平滑化値、観測のある走だけ）、n_obs_before。"""
    n = len(Y)
    mu0, P0 = prm['mu0'], np.exp(prm['log_P0'])
    q, r = np.exp(prm['log_q']), np.exp(prm['log_r'])
    m, P = np.zeros(D.H), np.zeros(D.H)
    last = np.zeros(D.H, np.int64)
    nobs = np.zeros(D.H, np.int64)
    pre, pvar = np.full(n, np.nan), np.full(n, np.nan)
    fprev, upd = np.full(n, np.nan), np.full(n, np.nan)
    mfil, Pfil = np.full(n, np.nan), np.full(n, np.nan)
    nb = np.zeros(n, np.int64)
    obs = ~np.isnan(Y)
    for k in range(int(D.len.max())):
        nk = int((D.len > k).sum())
        hk = D.hs[:nk]
        idx = D.start[hk] + k
        has = nobs[hk] > 0
        rest = (D.dayn[idx] - last[hk]).astype(float)
        dl = delta_np(prm, D.ag[idx], rest)
        mp = np.where(has, m[hk] + dl, mu0)
        Pp = np.where(has, P[hk] + q, P0)
        pre[idx], pvar[idx] = mp, Pp
        fprev[idx] = np.where(has, m[hk], np.nan)
        nb[idx] = nobs[hk]
        o = obs[idx]
        S = Pp + r
        Kg = Pp / S
        mn = mp + Kg * (np.where(o, Y[idx], 0.0) - mp)
        Pn = (1.0 - Kg) * Pp
        ho = hk[o]
        m[ho], P[ho] = mn[o], Pn[o]
        last[ho] = D.dayn[idx[o]]
        nobs[ho] += 1
        upd[idx[o]] = mn[o]
        mfil[idx[o]], Pfil[idx[o]] = mn[o], Pn[o]
    out = {'figure_pre': pre, 'figure_sd': np.sqrt(pvar), 'nofeat_filtprev': fprev, 'nofeat_updated': upd, 'n_obs_before': nb}
    sm = np.full(n, np.nan)
    if smooth:
        o = np.flatnonzero(obs)
        ho = D.hid[o]
        sm_o = mfil[o].copy()
        same = np.r_[ho[1:] == ho[:-1], False]
        brk = np.r_[True, ho[1:] != ho[:-1]]
        grp = np.cumsum(brk) - 1
        rk = np.arange(len(o)) - np.flatnonzero(brk)[grp]
        ln = np.bincount(grp)[grp]
        for j in range(int(ln.max()) - 2, -1, -1):
            sel = np.flatnonzero((rk == j) & same)
            if len(sel) == 0:
                continue
            a, b = o[sel], o[sel + 1]
            C = Pfil[a] / pvar[b]
            sm_o[sel] = mfil[a] + C * (sm_o[sel + 1] - pre[b])
        sm[o] = sm_o
    out['nofeat_smoothed'] = sm
    return out


def estimate(D, Y, lo, cut, init=None, max_outer=6, verbose=False):
    """周辺（カルマン）尤度の最大化。観測は日付 < cut の走（フィルターは馬の全履歴をその範囲で通す）、尤度への寄与は lo 以降の観測だけ。"""
    obs = ~np.isnan(Y) & (D.date < cut)
    o = np.flatnonzero(obs)
    h = D.hid[o]
    ln = np.bincount(h, minlength=D.H)
    hs = np.argsort(-ln, kind='stable')
    rk_of = np.empty(D.H, np.int64)
    rk_of[hs] = np.arange(D.H)
    brk = np.r_[True, h[1:] != h[:-1]]
    grp = np.cumsum(brk) - 1
    kk = np.arange(len(o)) - np.flatnonzero(brk)[grp]
    K = int(ln.max())
    Fm = np.full((D.H, K), np.nan)
    Rm = np.zeros((D.H, K))
    Am = np.zeros((D.H, K), np.int64)
    Mm = np.zeros((D.H, K))
    Fm[rk_of[h], kk] = Y[o]
    day = D.dayn[o]
    prev = np.r_[0, day[:-1]]
    Rm[rk_of[h], kk] = np.where(kk > 0, day - prev, 0)
    Am[rk_of[h], kk] = D.ag[o]
    inper = np.ones(len(o)) if lo is None else (D.date[o] >= lo).astype(float)
    Mm[rk_of[h], kk] = inper
    nks = [int((ln > k).sum()) for k in range(K)]
    steps = []
    for k in range(K):
        n = nks[k]
        steps.append((n, torch.tensor(Fm[:n, k], dtype=TORCH_DT), torch.tensor(Rm[:n, k], dtype=TORCH_DT),
                      torch.nn.functional.one_hot(torch.tensor(Am[:n, k]), 4).to(TORCH_DT), torch.tensor(Mm[:n, k], dtype=TORCH_DT)))
    n_contrib = float(Mm[Fm == Fm].sum())
    if init is None:
        f0 = Fm[:, 0][~np.isnan(Fm[:, 0])]
        v = float(np.nanvar(Y[o]))
        init = [0.0, 0, 0, 0, 0, 0, np.log(0.15 * v), np.log(0.5 * v), float(f0.mean()), np.log(max(float(f0.var()), 1e-4))]
    if isinstance(init, dict):
        init = [init[k] for k in PARAM_NAMES]
    p = torch.tensor(np.asarray(init, float), dtype=TORCH_DT, requires_grad=True)

    def nll(p):
        d0, dage, dlong = p[0], p[1:5], p[5]
        q, r, mu0, P0 = p[6].exp(), p[7].exp(), p[8], p[9].exp()
        ll = torch.zeros((), dtype=TORCH_DT)
        m = P = None
        for k, (n, F, rest, A, M) in enumerate(steps):
            if k == 0:
                mp, Pp = mu0.expand(n), P0.expand(n)
            else:
                dl = d0 + (A @ dage) * rest / 30.0 + dlong * (rest >= LONG_REST).to(TORCH_DT)
                mp, Pp = m[:n] + dl, P[:n] + q
            S = Pp + r
            e = F - mp
            ll = ll - 0.5 * (M * (torch.log(2 * np.pi * S) + e * e / S)).sum()
            Kg = Pp / S
            m, P = mp + Kg * e, (1 - Kg) * Pp
        return -ll / n_contrib
    opt = torch.optim.LBFGS([p], lr=1.0, max_iter=150, tolerance_grad=1e-9, tolerance_change=1e-13, history_size=20, line_search_fn='strong_wolfe')

    def closure():
        opt.zero_grad()
        v = nll(p)
        v.backward()
        return v
    last = None
    n_eval = 0
    for it in range(max_outer):
        v = float(opt.step(closure).detach())
        n_eval += 1
        if verbose:
            print(f'   outer {it} nll/obs {v:.6f}', flush=True)
        if last is not None and abs(last - v) < 1e-9:
            break
        last = v
    val = float(nll(p).detach())
    prm = dict(zip(PARAM_NAMES, [float(x) for x in p.detach().numpy()]))
    prm.update({'q': float(np.exp(prm['log_q'])), 'r': float(np.exp(prm['log_r'])), 'P0': float(np.exp(prm['log_P0'])),
                'loglik': -val * n_contrib, 'loglik_per_obs': -val, 'n_obs_contrib': int(n_contrib), 'n_obs_filter': int(len(o)),
                'n_horses': int((ln > 0).sum()), 'outer_iters': n_eval,
                'obs_last_day': str(D.date[o].max()), 'obs_on_or_after_cut': int((D.date[o] >= cut).sum())})
    return prm


# ------------------------------------------------------------------------------------------------ 系統ごとのフィット
VARIANTS = {'c': 'pos3', 'p': 'pace', 'u': 'none'}   # c = 主（ペース × 位置の補正）、p = ペースだけの補正（F-24 が不合格のときの形）、u = 補正なし


class Model:
    """1 系統の尺度とパラメーター（凍結して別のデータに当てられる）。"""

    def __init__(self, name, lo, cut, scales, prms):
        self.name, self.lo, self.cut, self.scales, self.prms = name, lo, cut, scales, prms
        self.frames = {}

    def apply(self, D, variants=('c', 'u'), smooth=True):
        """凍結した尺度・パラメーターを D に当てる。返り値 {'F', 'Fadj_<v>', flags, 'fig_<v>': filter outputs}。"""
        q = self.scales.quantities(D)
        out = {'F': q['F'], 'clock_missing': q['clock_missing']}
        for v in variants:
            mode = VARIANTS[v]
            Fa, miss = self.scales.adjust(D, q, mode)
            out[f'Fadj_{v}'] = Fa
            out[f'pace_corr_missing_{v}'] = miss
            out[f'fig_{v}'] = kalman_filter(D, Fa, self.prms[v], smooth=smooth)
        return out


def fit_model(D, name, lo, cut, variants=('c', 'u'), init=None, verbose=False):
    """系統 name の尺度とパラメーターを [lo, cut) のデータで作る。"""
    sc = Scales(D.t, lo, cut)
    q = sc.quantities(D)
    prms = {}
    for v in variants:
        mode = VARIANTS[v]
        if mode != 'none':
            sc.fit_pace(D, q, mode)
        Fa, _ = sc.adjust(D, q, mode)
        t0 = time.time()
        prms[v] = estimate(D, Fa, lo, cut, init=None if init is None else init.get(v), verbose=verbose)
        prms[v]['seconds_estimate'] = round(time.time() - t0, 1)
    mdl = Model(name, lo, cut, sc, prms)
    # リークの表（retro_gi.leakCheck と同じ形）：尺度・推定の入力の枠の中の、締切以降の行と対象レースの行
    base = (D.date < cut) if lo is None else ((D.date >= lo) & (D.date < cut))
    mdl.frames = {
        'par_and_norm_base_races': {'rows': sc.n_base_races, 'last_day': str(D.t.loc[sc.base_codes].date.max()),
                                    'rows_on_or_after_cut': int((D.t.loc[sc.base_codes].date >= cut).sum())},
        'estimation_obs': {'rows': prms[variants[0]]['n_obs_filter'], 'rows_on_or_after_cut': prms[variants[0]]['obs_on_or_after_cut'],
                           'last_day': prms[variants[0]]['obs_last_day']},
        'pace_ols_rows': {m: sc.coef[m]['n'] for m in sc.coef},
    }
    return mdl


def to_frame(D, systems_out, models):
    """走ごとの出力表（元の runs.pkl の行の順）。"""
    cols = {'RACE_CODE': D.runs.RACE_CODE.to_numpy(), 'UMABAN': D.runs.UMABAN.to_numpy(), 'horse': D.runs.horse.to_numpy(), 'date': D.runs.date.to_numpy()}
    for s, o in systems_out.items():
        cols[f'F_{s}'] = o['F']
        cols[f'clock_missing_{s}'] = o['clock_missing']
        for key in o:
            if key.startswith('Fadj_'):
                v = key[5:]
                cols[f'Fadj_{v}_{s}'] = o[key]
                cols[f'pace_corr_missing_{v}_{s}'] = o[f'pace_corr_missing_{v}']
                f = o[f'fig_{v}']
                for nm, a in f.items():
                    cols[f'{nm}_{v}_{s}'] = a
    df = pd.DataFrame(cols)
    inv = np.empty(len(df), np.int64)
    inv[D.orig] = np.arange(len(df))
    return df.iloc[inv].reset_index(drop=True)


def build_all(D, variants=('c', 'u'), verbose=True, systems=None):
    models, outs = {}, {}
    for s, (lo, cut) in (systems or SYSTEMS).items():
        t0 = time.time()
        models[s] = fit_model(D, s, lo, cut, variants=variants, verbose=False)
        outs[s] = models[s].apply(D, variants)
        if verbose:
            print(f'[{s}] fitted in {time.time() - t0:.0f}s', {v: {k: round(x, 5) for k, x in models[s].prms[v].items() if k in PARAM_NAMES} for v in variants}, flush=True)
    return models, outs


# ------------------------------------------------------------------------------------------------ fit_at
_DATA = {}


def get_data():
    if 'D' not in _DATA:
        runs = pd.read_pickle(OUT / 'runs.pkl')
        races = pd.read_pickle(OUT / 'races.pkl')
        _DATA['runs'], _DATA['races'], _DATA['ageg'] = runs, races, load_ageg()
        _DATA['D'] = Data(runs, races, _DATA['ageg'])
    return _DATA['D']


def fit_at(cut, base_start=None, data=None, variants=('c',), init=None, with_model=False):
    """乗り替わりの確認（7.4 の 4、月ごとの締切）などから呼ぶ関数。

    cut         締切（'YYYYMMDD' の文字列）。すべての尺度を日付が base_start 以上 cut 未満のレースだけで作る：
                能力指数用のパー、クラス別パー（日の時計の補正用）、ペースのコース標準、ペース補正の係数（馬の固定効果の OLS）、
                q・r・delta・mu0・P0（観測は日付 < cut、尤度は base_start 以降の観測）。
    base_start  None なら先頭（2020 年）から。期間内推定（P1/P2 型）なら期間の始め。
    data        Data（既定は get_data() の runs.pkl・races.pkl）。
    variants    'c'（ペース × 位置の補正）、'u'（補正なし）、'p'（ペースだけの補正）。既定は 'c' だけ（変えない）。
                フェーズ A が使うのは variants=('p',)：F-24 が不合格（outputs/v4/b1_checks.json の f24）だったので、8.1 に従い
                位置別に分けないペースだけの補正に戻した版。フェーズ A・乗り替わりの確認（7.4 の 4）は ('p',) で呼ぶ。
    init        前の締切の prms（{variant: dict}）を渡すと、最適化をそこから始める（結果は同じ尤度の山。速くなる）。
    返り値      各走（締切の前後どちらも。runs.pkl の元の行の順）の RACE_CODE, UMABAN, horse, date, figure_pre_<v>, figure_sd_<v>,
                n_obs_before_<v>, F, Fadj_<v> の DataFrame（各走の figure_pre は、その走の日付より厳密に前の走だけを使う。
                締切以降の走は、締切より前の尺度で作った F を、凍結したパラメーターで濾過する）。attrs に fit_end、max_source_date、prms。
                with_model=True なら (DataFrame, Model)。
    """
    D = data or get_data()
    mdl = fit_model(D, 'fit_at', base_start, cut, variants=variants, init=init)
    o = mdl.apply(D, variants, smooth=False)
    df = to_frame(D, {'at': o}, {'at': mdl})
    keep = ['RACE_CODE', 'UMABAN', 'horse', 'date', 'F_at'] + [f'{n}_{v}_at' for v in variants for n in ('Fadj', 'figure_pre', 'figure_sd', 'n_obs_before')]
    df = df[keep].rename(columns=lambda c: c[:-3] if c.endswith('_at') else c)
    df.attrs.update({'fit_end': cut, 'base_start': base_start, 'max_source_date': D.max_source_date, 'prms': mdl.prms, 'frames': mdl.frames})
    return (df, mdl) if with_model else df


# ------------------------------------------------------------------------------------------------ 検査
def pc_from_sums(S):
    """S: (B, 10) = n, Sx, Sy, Sf, Sxx, Syy, Sff, Sxy, Sxf, Syf。x を条件にした y と f の偏相関（x への OLS 残差どうしの相関）。"""
    n, Sx, Sy, Sf, Sxx, Syy, Sff, Sxy, Sxf, Syf = [S[:, i] for i in range(10)]
    vx, vy, vf = Sxx - Sx * Sx / n, Syy - Sy * Sy / n, Sff - Sf * Sf / n
    cxy, cxf, cyf = Sxy - Sx * Sy / n, Sxf - Sx * Sf / n, Syf - Sy * Sf / n
    rxy, rxf, ryf = cxy / np.sqrt(vx * vy), cxf / np.sqrt(vx * vf), cyf / np.sqrt(vy * vf)
    return (ryf - rxy * rxf) / np.sqrt((1 - rxy ** 2) * (1 - rxf ** 2))


def race_sums(race, x, y, f):
    """レースごとの十分統計量（行 = レース）。"""
    codes, inv = np.unique(race, return_inverse=True)
    cols = [np.ones(len(x)), x, y, f, x * x, y * y, f * f, x * y, x * f, y * f]
    return np.column_stack([np.bincount(inv, c, minlength=len(codes)) for c in cols])


def bootstrap_pc(race, x, y, fs, pairs=(), seeds=(42, 7), B=2000):
    """fs = {name: f}。偏相関（x を条件、y と f）の点推定とレース単位のブートストラップ（B 回、seed ごと）の 95% 区間。
    pairs = [(name_a, name_b)]：同じ再標本での (a の偏相関 − b の偏相関) の区間も返す。"""
    S = {k: race_sums(race, x, y, f) for k, f in fs.items()}
    R = len(next(iter(S.values())))
    res = {'n_rows': int(len(x)), 'n_races': int(R), 'point': {k: float(pc_from_sums(S[k].sum(0)[None])[0]) for k in S}}
    for a, b in pairs:
        res['point'][f'{a}-{b}'] = res['point'][a] - res['point'][b]
    res['seeds'] = {}
    for seed in seeds:
        rng = np.random.default_rng(seed)
        idx = rng.integers(0, R, size=(B, R))
        W = np.stack([np.bincount(i, minlength=R) for i in idx]).astype(float)
        pcs = {k: pc_from_sums(W @ S[k]) for k in S}
        d = {}
        for k, v in list(pcs.items()):
            d[k] = v
        for a, b in pairs:
            d[f'{a}-{b}'] = pcs[a] - pcs[b]
        res['seeds'][str(seed)] = {k: {'lo': float(np.percentile(v, 2.5)), 'hi': float(np.percentile(v, 97.5)), 'mean': float(v.mean())} for k, v in d.items()}
    return res


def ewma_pre(D, Y, alpha=0.2):
    """各走の、その馬の厳密に前の観測 Y の指数加重平均（古い方へ (1-alpha)^k）。前に観測がなければ NaN。"""
    num, den = np.zeros(D.H), np.zeros(D.H)
    out = np.full(len(Y), np.nan)
    obs = ~np.isnan(Y)
    for k in range(int(D.len.max())):
        hk = D.hs[:int((D.len > k).sum())]
        idx = D.start[hk] + k
        out[idx] = np.where(den[hk] > 0, num[hk] / np.where(den[hk] > 0, den[hk], 1), np.nan)
        o = obs[idx]
        ho = hk[o]
        num[ho] = (1 - alpha) * num[ho] + Y[idx[o]]
        den[ho] = (1 - alpha) * den[ho] + 1.0
    return out


def lead_rate_pre(D):
    """各走の、その馬の厳密に前の走の逃げ率（最初に観測された角の順位が先頭＝1 位）。最初の観測のある前走がなければ NaN。"""
    ld = D.lead
    ok = ~np.isnan(ld)
    s, c = np.zeros(D.H), np.zeros(D.H)
    out = np.full(len(ld), np.nan)
    for k in range(int(D.len.max())):
        hk = D.hs[:int((D.len > k).sum())]
        idx = D.start[hk] + k
        out[idx] = np.where(c[hk] > 0, s[hk] / np.where(c[hk] > 0, c[hk], 1), np.nan)
        o = ok[idx]
        ho = hk[o]
        s[ho] += ld[idx[o]]
        c[ho] += 1
    return out


def same_bits(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return bool(np.array_equal(a.view(np.int64), b.view(np.int64)))


def truncation_a(D, models, variants, ds, runs, races, ageg, seed=0):
    """(a) 尺度・パラメーターを固定したまま、日付 d 以降のデータを乱数に置き換えても、d 以前の行の figure_pre/sd が 1 ビットも変わらない。"""
    res = {}
    for d in ds:
        Dp = D.perturbed(d, seed, runs, races, ageg)
        assert (Dp.runs.RACE_CODE.to_numpy() == D.runs.RACE_CODE.to_numpy()).all()
        row = {}
        early = D.date <= d
        for s, mdl in models.items():
            base = mdl.apply(D, variants, smooth=False)
            pert = mdl.apply(Dp, variants, smooth=False)
            for v in variants:
                fb, fp = base[f'fig_{v}'], pert[f'fig_{v}']
                row[f'{s}_{v}'] = {'rows_le_d': int(early.sum()),
                                   'figure_pre_identical': same_bits(fb['figure_pre'][early], fp['figure_pre'][early]),
                                   'figure_sd_identical': same_bits(fb['figure_sd'][early], fp['figure_sd'][early]),
                                   'rows_gt_d_changed': int((~np.isclose(fb['figure_pre'][~early], fp['figure_pre'][~early], equal_nan=True, rtol=0, atol=0)).sum())}
        res[d] = row
    return res


def truncation_b(D, variants, ds, runs, races, ageg, base_models, seed=0):
    """(b) 全工程（尺度も推定し直す）。d >= 2025-06-01 のデータを乱数に置き換えても、d 以前の行が 1 ビットも変わらない。"""
    res = {}
    for d in ds:
        Dp = D.perturbed(d, seed, runs, races, ageg)
        early = D.date <= d
        row = {}
        for s, (lo, cut) in SYSTEMS.items():
            m2 = fit_model(Dp, s, lo, cut, variants=variants)
            o2 = m2.apply(Dp, variants, smooth=False)
            o1 = base_models[s].apply(D, variants, smooth=False)
            for v in variants:
                a, b = o1[f'fig_{v}'], o2[f'fig_{v}']
                same_p = all(base_models[s].prms[v][k] == m2.prms[v][k] for k in PARAM_NAMES)
                row[f'{s}_{v}'] = {'rows_le_d': int(early.sum()), 'params_identical': bool(same_p),
                                   'figure_pre_identical': same_bits(a['figure_pre'][early], b['figure_pre'][early]),
                                   'figure_sd_identical': same_bits(a['figure_sd'][early], b['figure_sd'][early])}
        res[d] = row
    return res


def leak_counts(D, targets, variants=('c', 'u')):
    """retro_gi.leakCheck と同じ形：対象レースの前日までの枠（fit_at(cut = 対象日)）の中の、対象日以降の行と対象レースの行。"""
    res = {}
    for code in targets:
        day = D.t.loc[code, 'date']
        t0 = time.time()
        df, mdl = fit_at(day, variants=variants, data=D, with_model=True)
        tr = df[df.RACE_CODE == code]
        in_base = D.date < day
        res[code] = {
            'raceDay': day, 'fitEnd': day,
            'parAndNormBaseRaces': mdl.frames['par_and_norm_base_races']['rows'],
            'parAndNormBaseRacesOnOrAfterRaceDay': mdl.frames['par_and_norm_base_races']['rows_on_or_after_cut'],
            'parAndNormBaseTargetRaceRows': int(np.isin(code, mdl.scales.base_codes).sum()),
            'estimationObsRows': mdl.frames['estimation_obs']['rows'],
            'estimationObsRowsOnOrAfterRaceDay': mdl.frames['estimation_obs']['rows_on_or_after_cut'],
            'estimationObsTargetRaceRows': int(((D.runs.RACE_CODE.to_numpy() == code) & in_base).sum()),
            'paceOlsRows': mdl.frames['pace_ols_rows'],
            'estimationLastDay': mdl.frames['estimation_obs']['last_day'],
            'targetRunnersWithFigurePre': int(tr.figure_pre_c.notna().sum()), 'targetRunners': int(len(tr)),
            'fitSeconds': round(time.time() - t0, 1)}
    return res


def checks(D, runs, races, ageg, models, outs, fig, out_path):
    t00 = time.time()
    res = {'registered': 'outputs/v4/b1_prereg.json', 'definition_notes': {}}
    win = (fig.date >= SELECTION[0]) & (fig.date <= SELECTION[1])
    # ---- 欠損・被覆
    yr = fig.date.str[:4]
    cov = {}
    for s in SYSTEMS:
        cov[s] = {'F_valid_share_by_year': pd.Series(fig[f'F_{s}'].notna()).groupby(yr).mean().round(4).to_dict(),
                  'figure_pre_c_with_prior_obs_share_by_year': (fig[f'n_obs_before_c_{s}'] >= 1).groupby(yr).mean().round(4).to_dict(),
                  'figure_pre_c_non_nan_share_by_year': fig[f'figure_pre_c_{s}'].notna().groupby(yr).mean().round(4).to_dict(),
                  'clock_full_missing_share_of_valid_F_runs': float(fig[f'clock_missing_{s}'][fig[f'F_{s}'].notna()].mean()),
                  'clock_full_missing_share_of_valid_F_runs_by_year': fig[f'clock_missing_{s}'][fig[f'F_{s}'].notna()].groupby(yr[fig[f'F_{s}'].notna()]).mean().round(4).to_dict(),
                  'pace_corr_missing_share_of_valid_F_runs': float(fig[f'pace_corr_missing_c_{s}'][fig[f'F_{s}'].notna()].mean())}
    res['coverage'] = cov
    res['parameters'] = {s: {v: {k: models[s].prms[v][k] for k in models[s].prms[v]} for v in models[s].prms} for s in models}
    res['pace_coefficients'] = {s: {m: {'beta': models[s].scales.coef[m]['beta'].tolist(), 'se_homoskedastic': models[s].scales.coef[m]['se'].tolist(),
                                       'n_rows': models[s].scales.coef[m]['n'], 'horses_ge2': models[s].scales.coef[m]['horses_ge2']}
                                 for m in models[s].scales.coef} for s in models}
    # ---- 予測力（選定期間、公開系、補正あり）
    D_o = D
    Fadj = outs['public']['Fadj_c']
    ewma = ewma_pre(D_o, Fadj)
    fig_ew = np.empty(len(fig))
    fig_ew[D.orig] = ewma
    fig['ewma_Fadj_public'] = fig_ew
    base_m = win & fig.Fadj_c_public.notna() & fig.figure_pre_c_public.notna() & fig.rating_pre.notna()
    rows = fig[base_m]
    lit = bootstrap_pc(rows.RACE_CODE.to_numpy(), rows.rating_pre.to_numpy(float), rows.Fadj_c_public.to_numpy(float),
                       {'figure_pre': rows.figure_pre_c_public.to_numpy(float)})
    sub = rows[rows.ewma_Fadj_public.notna()]
    sub_res = bootstrap_pc(sub.RACE_CODE.to_numpy(), sub.rating_pre.to_numpy(float), sub.Fadj_c_public.to_numpy(float),
                           {'figure_pre': sub.figure_pre_c_public.to_numpy(float), 'ewma': sub.ewma_Fadj_public.to_numpy(float)},
                           pairs=[('figure_pre', 'ewma')])
    pr = {'selection_window': SELECTION, 'definition': 'partial Pearson correlation (rating_pre partialled out by OLS) of figure_pre (public, corrected) with F_adj (public, corrected) of the same run; bootstrap over RACE_CODE, B=2000',
          'all_runs_with_F_adj_incl_debut_rows': lit,
          'runs_with_prior_F_adj_and_ewma': sub_res}
    pass_pos = {sd: bool(lit['seeds'][sd]['figure_pre']['lo'] > 0) for sd in lit['seeds']}
    pass_pos_sub = {sd: bool(sub_res['seeds'][sd]['figure_pre']['lo'] > 0) for sd in sub_res['seeds']}
    pass_ew = {sd: bool(sub_res['seeds'][sd]['figure_pre-ewma']['hi'] >= 0) for sd in sub_res['seeds']}
    pr['rule_positive_interval_excludes_0_all_runs'] = pass_pos
    pr['rule_positive_interval_excludes_0_prior_runs_only'] = pass_pos_sub
    pr['rule_not_worse_than_ewma_interval_not_entirely_below_0'] = pass_ew
    pr['pass_literal_all_runs'] = bool(all(pass_pos.values()) and all(pass_ew.values()))
    pr['pass_prior_runs_only'] = bool(all(pass_pos_sub.values()) and all(pass_ew.values()))
    res['predictive'] = pr
    # ---- F-24（逃げ馬の脚質の漏れ）
    perf = ri.ratings(ci.cached_runs())[['RACE_CODE', 'UMABAN', 'perf']].astype({'UMABAN': int})
    fig = fig.merge(perf, on=['RACE_CODE', 'UMABAN'], how='left')
    lead = np.empty(len(fig))
    lead[D.orig] = lead_rate_pre(D)
    fig['lead_rate_pre'] = lead
    own = np.empty(len(fig))
    own[D.orig] = D.lead
    fig['lead_own'] = own
    res['f24'] = f24(fig, win, models)
    res['seconds_checks_part1'] = round(time.time() - t00, 1)
    return res, fig


def predictive_v(D, fig, outs, v):
    """選定期間・公開系・変種 v の予測力の検査（checks() の predictive と同じ定義。fig は元の行の順）。"""
    win = (fig.date >= SELECTION[0]) & (fig.date <= SELECTION[1])
    ew = np.empty(len(fig))
    ew[D.orig] = ewma_pre(D, outs['public'][f'Fadj_{v}'])
    f = fig.assign(ewma=ew)
    fc, ac = f[f'figure_pre_{v}_public'], f[f'Fadj_{v}_public']
    rows = f[win & ac.notna() & fc.notna() & f.rating_pre.notna()]
    lit = bootstrap_pc(rows.RACE_CODE.to_numpy(), rows.rating_pre.to_numpy(float), rows[f'Fadj_{v}_public'].to_numpy(float),
                       {'figure_pre': rows[f'figure_pre_{v}_public'].to_numpy(float)})
    sub = rows[rows.ewma.notna()]
    sr = bootstrap_pc(sub.RACE_CODE.to_numpy(), sub.rating_pre.to_numpy(float), sub[f'Fadj_{v}_public'].to_numpy(float),
                      {'figure_pre': sub[f'figure_pre_{v}_public'].to_numpy(float), 'ewma': sub.ewma.to_numpy(float)}, pairs=[('figure_pre', 'ewma')])
    pr = {'variant': v, 'selection_window': SELECTION, 'all_runs_with_F_adj_incl_debut_rows': lit, 'runs_with_prior_F_adj_and_ewma': sr}
    pr['rule_positive_interval_excludes_0_all_runs'] = {sd: bool(lit['seeds'][sd]['figure_pre']['lo'] > 0) for sd in lit['seeds']}
    pr['rule_positive_interval_excludes_0_prior_runs_only'] = {sd: bool(sr['seeds'][sd]['figure_pre']['lo'] > 0) for sd in sr['seeds']}
    pr['rule_not_worse_than_ewma_interval_not_entirely_below_0'] = {sd: bool(sr['seeds'][sd]['figure_pre-ewma']['hi'] >= 0) for sd in sr['seeds']}
    ew_ok = all(pr['rule_not_worse_than_ewma_interval_not_entirely_below_0'].values())
    pr['pass_literal_all_runs'] = bool(all(pr['rule_positive_interval_excludes_0_all_runs'].values()) and ew_ok)
    pr['pass_prior_runs_only'] = bool(all(pr['rule_positive_interval_excludes_0_prior_runs_only'].values()) and ew_ok)
    return pr


def add_p():
    """変種 p（ペースだけの補正）を figure.pkl に足し、b1_checks.json に p の結果を足す（c・u の列と結果は変えない）。"""
    t0 = time.time()
    D = get_data()
    runs, races, ageg = _DATA['runs'], _DATA['races'], _DATA['ageg']
    variants = ('c', 'u', 'p')
    models, outs = build_all(D, variants)
    fig = to_frame(D, outs, models)
    fig['rating_pre'] = runs.rating_pre.to_numpy()
    old = pd.read_pickle(OUT / 'figure.pkl')
    oc = [c for c in old.columns]
    same = {c: bool(old[c].equals(fig[c])) for c in oc}
    assert all(same.values()), [c for c, v in same.items() if not v]
    attrs = dict(old.attrs)
    attrs['parameters'] = {s: {v: models[s].prms[v] for v in variants} for s in models}
    attrs['pace_coefficients'] = {s: {m: models[s].scales.coef[m]['beta'].tolist() for m in models[s].scales.coef} for s in models}
    attrs['columns'] = attrs['columns'] + '; p = pace-only corrected (no position split), the variant phase A uses (F-24 failed, design 8.1)'
    out = fig[oc[:4] + [c for c in fig.columns if c not in oc and c != 'rating_pre'] + oc[4:]] if False else fig.drop(columns=['rating_pre'])
    out.attrs.update(attrs)
    out.to_pickle(OUT / 'figure.pkl')
    print(f'figure.pkl rewritten with p ({time.time() - t0:.0f}s); c/u columns identical to the previous file', flush=True)
    res = json.loads((OUT / 'b1_checks.json').read_text(encoding='utf-8'))
    res['parameters_p'] = {s: models[s].prms['p'] for s in models}
    res['pace_slope_p'] = {s: {'beta': models[s].scales.coef['pace']['beta'].tolist(), 'se_homoskedastic': models[s].scales.coef['pace']['se'].tolist(),
                               'n_rows': models[s].scales.coef['pace']['n'], 'horses_ge2': models[s].scales.coef['pace']['horses_ge2']} for s in models}
    res['predictive_p'] = predictive_v(D, fig, outs, 'p')
    res['truncation_a_p'] = truncation_a(D, models, ('p',), ['20230101', '20250101', '20250801', '20260301'], runs, races, ageg)
    res['truncation_b_p'] = truncation_b(D, ('p',), ['20250801', '20260101'], runs, races, ageg, models)
    res['seconds_add_p'] = round(time.time() - t0, 1)
    (OUT / 'b1_checks.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('b1_checks.json updated', flush=True)


def f24(fig, win, models, mode_p=None):
    base = win & (fig.lead_rate_pre >= 0.5) & fig.rating_pre.notna() & fig.figure_pre_c_public.notna() & fig.figure_pre_u_public.notna()
    out = {'definition': 'front-runner = lead_rate_pre >= 0.5 (share of the horse\'s earlier runs, with a first observed corner, whose first observed corner rank was 0), >= 1 earlier run; evaluated run in the selection window; partial correlation of figure_pre (public) with the same run\'s target, rating_pre partialled out; difference = corrected - uncorrected; bootstrap over RACE_CODE, B=2000'}
    targets = {'F_uncorrected': fig.F_public, 'rating_index_perf': fig.perf}
    rule = {}
    for nm, y in targets.items():
        m = base & y.notna()
        r = fig[m]
        bs = bootstrap_pc(r.RACE_CODE.to_numpy(), r.rating_pre.to_numpy(float), y[m].to_numpy(float),
                          {'corrected': r.figure_pre_c_public.to_numpy(float), 'uncorrected': r.figure_pre_u_public.to_numpy(float)},
                          pairs=[('corrected', 'uncorrected')])
        out[nm] = bs
        rule[nm] = {sd: bool(bs['seeds'][sd]['corrected-uncorrected']['hi'] >= 0) for sd in bs['seeds']}
    out['rule_interval_not_entirely_below_0'] = rule
    out['pass'] = bool(all(v for t in rule.values() for v in t.values()))
    # 逃げ率との相関（補正の前後、選定期間の全走と、基礎期間の全走）
    cors = {}
    for lab, mask in (('selection_window', win), ('before_20250601', fig.date < PUBLIC_CUT)):
        m = mask & fig.lead_rate_pre.notna()
        r = fig[m]
        c = {'n': int(m.sum())}
        for nm, col in (('F_uncorrected', 'F_public'), ('F_adj_pos3', 'Fadj_c_public'), ('figure_pre_uncorrected', 'figure_pre_u_public'),
                        ('figure_pre_corrected', 'figure_pre_c_public')):
            mm = r[col].notna()
            c[f'corr_with_lead_rate_pre__{nm}'] = float(r.lead_rate_pre[mm].corr(r[col][mm]))
        m2 = mask & fig.lead_own.notna()
        r2 = fig[m2]
        for nm, col in (('F_uncorrected', 'F_public'), ('F_adj_pos3', 'Fadj_c_public')):
            mm = r2[col].notna()
            c[f'corr_with_own_lead_indicator__{nm}'] = float(r2.lead_own[mm].corr(r2[col][mm]))
        cors[lab] = c
    out['lead_rate_correlations'] = cors
    return out


# ------------------------------------------------------------------------------------------------ main
def pick_targets(D, n=3):
    t = D.t[(D.t.date >= SELECTION[0]) & (D.t.date <= SELECTION[1])]
    t = t.sort_values(['cls', 'field'], ascending=False)
    seen, out = set(), []
    for code, r in t.iterrows():
        if r.date not in seen:
            seen.add(r.date)
            out.append(code)
        if len(out) == n:
            break
    return out


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--build', action='store_true')
    ap.add_argument('--checks', action='store_true')
    ap.add_argument('--time', action='store_true')
    ap.add_argument('--add-p', action='store_true')
    args = ap.parse_args()
    if args.add_p:
        add_p()
        return
    t0 = time.time()
    D = get_data()
    runs, races, ageg = _DATA['runs'], _DATA['races'], _DATA['ageg']
    print(f'data loaded {time.time() - t0:.0f}s: runs {len(D.runs)} races {len(D.t)} horses {D.H}', flush=True)
    if args.time:
        t1 = time.time()
        df = fit_at('20240601', data=D)
        print('fit_at(20240601, variants=c):', round(time.time() - t1, 1), 's', df.attrs['prms']['c']['seconds_estimate'], 's of it estimating', flush=True)
        t1 = time.time()
        df = fit_at('20240701', data=D, init=df.attrs['prms'])
        print('fit_at(20240701, warm start):', round(time.time() - t1, 1), 's', flush=True)
        return
    variants = ('c', 'u')
    models, outs = build_all(D, variants)
    fig = to_frame(D, outs, models)
    fig['rating_pre'] = runs.rating_pre.to_numpy()
    fig.attrs.update({'fit_end': {s: SYSTEMS[s][1] for s in SYSTEMS}, 'base_start': {s: SYSTEMS[s][0] for s in SYSTEMS},
                      'max_source_date': D.max_source_date,
                      'parameters': {s: {v: models[s].prms[v] for v in variants} for s in models},
                      'pace_coefficients': {s: {m: models[s].scales.coef[m]['beta'].tolist() for m in models[s].scales.coef} for s in models},
                      'columns': 'F_<sys>, Fadj_<v>_<sys>, figure_pre_/figure_sd_<v>_<sys>; v: c = pace x position corrected, u = uncorrected; nofeat_* are NOT features'})
    fig.drop(columns=['rating_pre']).to_pickle(OUT / 'figure.pkl')
    print(f'figure.pkl written ({len(fig)} rows) {time.time() - t0:.0f}s', flush=True)
    if args.checks:
        res, fig2 = checks(D, runs, races, ageg, models, outs, fig, OUT / 'b1_checks.json')
        tg = pick_targets(D)
        res['leak_counts'] = leak_counts(D, tg)
        res['leak_targets'] = tg
        res['truncation_a'] = truncation_a(D, models, variants, ['20230101', '20250101', '20250801', '20260301'], runs, races, ageg)
        res['truncation_b'] = truncation_b(D, variants, ['20250801', '20260101'], runs, races, ageg, models)
        if not res['f24']['pass']:
            res['f24_pace_only_rebuild'] = pace_only_rebuild(D, fig2, models, runs)
        res['seconds_total'] = round(time.time() - t0, 1)
        (OUT / 'b1_checks.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        print('b1_checks.json written', flush=True)


def pace_only_rebuild(D, fig, models, runs):
    """F-24 が不合格のとき（8.1）：位置別に分けないペースだけの補正で作り直し、同じ比較を出す。"""
    lo, cut = SYSTEMS['public']
    mdl = fit_model(D, 'public', lo, cut, variants=('p', 'u'))
    o = mdl.apply(D, ('p',), smooth=False)
    inv = np.empty(len(fig), np.int64)
    inv[D.orig] = np.arange(len(fig))
    f2 = fig.copy()
    f2['figure_pre_c_public'] = o['fig_p']['figure_pre'][np.argsort(D.orig)]
    f2['Fadj_c_public'] = o['Fadj_p'][np.argsort(D.orig)]
    win = (f2.date >= SELECTION[0]) & (f2.date <= SELECTION[1])
    res = f24(f2, win, models)
    res['pace_only_beta'] = mdl.scales.coef['pace']['beta'].tolist()
    res['prms_p'] = mdl.prms['p']
    return res


if __name__ == '__main__':
    main()
