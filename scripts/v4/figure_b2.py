"""v4 B2：発揮度を含む最終の状態空間モデル figure_pre（設計 8.2、登録 outputs/v4/b_prereg.json の "B2_state_space"）。

  python -I scripts/v4/figure_b2.py --build     -> outputs/v4/figure_b2.pkl, b2_kept_buckets.json, b2_models.pkl（バケツの検定と最終フィット）
  python -I scripts/v4/figure_b2.py --checks    -> outputs/v4/b2_checks.json（--build の後）
  python -I scripts/v4/figure_b2.py --time      -> fit_at 1 回の所要時間

モデル（B1 = figure_index.py の制限版に、x_t θ と z_t b_h を足したもの。B1 と B2 は 1 本のモデル）：
  状態  a_t = a_{t-1} + delta(age, rest) + eta (var q)，  b_h ∈ R^nb（時間で変わらない。馬の最初の走で b_h,c ~ N(0, tau_b,c^2)）
  観測  F_adj,t = a_t + x_t θ + z_t b_h + eps (var r)
  x_t（全体共通の θ、15 個）：dist_change/400（前走 = 観測の有無によらず直前の走、初走は 0）、going(2/3/4) × 芝/ダートの 6 ダミー、(field-14)/4、cls 1..7 のダミー
  z_t（6 バケツ）：big_field（16 頭以上）、fast_pace（その系統の土台レースの、同じ芝ダの（early3 − コース標準）の下位 3 分位以下。pace 欠損は 0）、
                  longer（前走比 +200m 以上）、shorter（-200m 以下）、heavy（going 3/4）、layoff（前走から 112 日以上、初走は 0）
  tau_b は標準偏差（登録の "N(0, tau_b)" の解釈。open point）。tau_b を 0 に固定したバケツは状態から外す。

figure_pre は「観測前の予測平均（a_t、delta 後）」。fast_pace は結果（レースのペース）なので、過去走の観測式にだけ入り、その走自身の figure_pre
や b_pre には入らない。nofeat_ctx・rho0・rho・rho_plus はその走の結果側の列で、特徴量には使わない。

出力のフィルター（kalman_b2）は numpy の float64・要素ごとの四則演算だけ（行列積に BLAS を使わない）なので、同じ入力は同じビットになる
（打ち切り不変性）。推定（estimate_b2）は torch float64（CPU）。
"""
import argparse
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import figure_index as fi  # noqa: E402
import context_index as ci  # noqa: E402
import rating_index as ri  # noqa: E402

OUT = fi.OUT
SYSTEMS = fi.SYSTEMS
PUBLIC_CUT = fi.PUBLIC_CUT
SELECTION = fi.SELECTION
PARAM_NAMES = fi.PARAM_NAMES
VARIANTS = fi.VARIANTS
TORCH_DT = torch.float64
import os
DEV = torch.device(os.environ.get('FIGB2_DEVICE', 'cpu'))
BUCKETS = ['big_field', 'fast_pace', 'longer', 'shorter', 'heavy', 'layoff']
THETA_NAMES = (['dist_change', 'turf_yaya', 'turf_heavy', 'turf_bad', 'dirt_yaya', 'dirt_heavy', 'dirt_bad', 'field']
               + [f'cls{i}' for i in range(1, 8)])
LOG_TAU_INIT = float(np.log(0.05))    # 初期値（open point：最尤の解には影響しないはずだが局所解は動き得る）
KEPT_PATH = OUT / 'b2_kept_buckets.json'
Data, Scales, to_frame, load_ageg, get_data = fi.Data, fi.Scales, fi.to_frame, fi.load_ageg, fi.get_data


def load_kept():
    """最終モデルの採用バケツ（バケツの検定の後に b2_kept_buckets.json に保存される）。検定の前は 6 つ全部。"""
    if KEPT_PATH.exists():
        return list(json.loads(KEPT_PATH.read_text(encoding='utf-8'))['kept'])
    return list(BUCKETS)


# ------------------------------------------------------------------------------------------------ 共変量
def fast_pace_threshold(D, sc):
    """系統の土台レース（Scales の [lo, cut)）の、同じ芝ダの（early3 − コース標準）の下位 3 分位。芝 = surface 0、ダート = surface 1。"""
    tb = D.t.loc[sc.base_codes]
    pace = (tb.early3 - sc.norm(tb)).to_numpy(float)
    thr = {}
    for s in (0, 1):
        m = (tb.surface.to_numpy() == s) & ~np.isnan(pace)
        thr[s] = float(np.quantile(pace[m], 1.0 / 3.0))
    return thr


def covariates(D, thr, pace):
    """X (n, 15)、Z (n, 6)（BUCKETS の順）。結果の列（pace）を使うのは fast_pace だけ。"""
    t, rp = D.t, D.rpos
    n = len(D.runs)
    same = np.r_[False, D.hid[1:] == D.hid[:-1]]
    prev_d = np.r_[np.nan, D.distance[:-1]]
    prev_day = np.r_[0, D.dayn[:-1]]
    dch = np.where(same, D.distance - prev_d, 0.0)
    rest_any = np.where(same, D.dayn - prev_day, 0)
    going = t.going.to_numpy(float)[rp]
    surf = t.surface.to_numpy()[rp]
    field = t.field.to_numpy(float)[rp]
    cls = t.cls.to_numpy(float)[rp]
    X = np.zeros((n, 15))
    X[:, 0] = dch / 400.0
    for s, base in ((0, 1), (1, 4)):
        for g, j in ((2, 0), (3, 1), (4, 2)):
            X[:, base + j] = ((surf == s) & (going == g)).astype(float)
    X[:, 7] = (field - 14.0) / 4.0
    for c in range(1, 8):
        X[:, 7 + c] = (cls == c).astype(float)
    thr_run = np.where(surf == 0, thr[0], thr[1])
    fast = np.where(np.isnan(pace), 0.0, (pace <= thr_run).astype(float))
    Z = np.column_stack([(field >= 16).astype(float), fast, (dch >= 200).astype(float), (dch <= -200).astype(float),
                         np.isin(going, (3, 4)).astype(float), (same & (rest_any >= fi.LONG_REST)).astype(float)])
    return X, Z


def _dot_cols(M, w):
    """行ごとの Σ_j M[:, j] w_j を列ごとの逐次加算で（BLAS を使わない。行の位置に依らず同じビット）。"""
    out = np.zeros(M.shape[0])
    for j in range(M.shape[1]):
        out = out + M[:, j] * w[j]
    return out


# ------------------------------------------------------------------------------------------------ 出力用フィルター（numpy、決定的）
def kalman_b2(D, Y, X, Z, prm, kept):
    """全走のフィルター。Y = 各走の F_adj（NaN は観測なし）。出力は走ごとの配列（元の D の順）。"""
    n = len(Y)
    nb = len(kept)
    d = 1 + nb
    ki = [BUCKETS.index(b) for b in kept]
    theta = np.asarray(prm['theta'], float)
    xt = _dot_cols(X, theta)
    Zk = Z[:, ki] if nb else np.zeros((n, 0))
    mu0, P0 = prm['mu0'], np.exp(prm['log_P0'])
    q, r = np.exp(prm['log_q']), np.exp(prm['log_r'])
    tau = np.array([np.exp(prm['log_tau_b'][b]) for b in kept])
    m = np.zeros((D.H, d))
    m[:, 0] = mu0
    P = np.zeros((D.H, d, d))
    P[:, 0, 0] = P0
    for j in range(nb):
        P[:, 1 + j, 1 + j] = tau[j] ** 2
    last = np.zeros(D.H, np.int64)
    nobs = np.zeros(D.H, np.int64)
    pre, pvar = np.full(n, np.nan), np.full(n, np.nan)
    bpre = np.full((n, nb), np.nan)
    rho_plus = np.full(n, np.nan)
    nb_obs = np.zeros(n, np.int64)
    obs = ~np.isnan(Y)
    for k in range(int(D.len.max())):
        nk = int((D.len > k).sum())
        hk = D.hs[:nk]
        idx = D.start[hk] + k
        has = nobs[hk] > 0
        rest = (D.dayn[idx] - last[hk]).astype(float)
        dl = fi.delta_np(prm, D.ag[idx], rest)
        mp = m[hk].copy()
        Pp = P[hk].copy()
        mp[:, 0] = np.where(has, mp[:, 0] + dl, mp[:, 0])
        Pp[:, 0, 0] = np.where(has, Pp[:, 0, 0] + q, Pp[:, 0, 0])
        pre[idx], pvar[idx] = mp[:, 0], Pp[:, 0, 0]
        bpre[idx] = mp[:, 1:]
        nb_obs[idx] = nobs[hk]
        o = obs[idx]
        if not o.any():
            continue
        # 観測のある馬だけ更新（要素ごとの四則演算）
        sel = np.flatnonzero(o)
        ho, ix = hk[sel], idx[sel]
        mo, Po = mp[sel], Pp[sel]
        h = [np.ones(len(sel))] + [Zk[ix, j] for j in range(nb)]
        Ph = []
        for i in range(d):
            acc = Po[:, i, 0] * h[0]
            for j in range(1, d):
                acc = acc + Po[:, i, j] * h[j]
            Ph.append(acc)
        S = Ph[0] * h[0]
        for i in range(1, d):
            S = S + Ph[i] * h[i]
        S = S + r
        hm = mo[:, 0] * h[0]
        for i in range(1, d):
            hm = hm + mo[:, i] * h[i]
        e = (Y[ix] - xt[ix]) - hm
        mn = np.empty_like(mo)
        for i in range(d):
            mn[:, i] = mo[:, i] + Ph[i] / S * e
        Pn = np.empty_like(Po)
        for i in range(d):
            for j in range(d):
                Pn[:, i, j] = Po[:, i, j] - Ph[i] * Ph[j] / S
        m[ho], P[ho] = mn, Pn
        last[ho] = D.dayn[ix]
        nobs[ho] += 1
        hmn = mn[:, 0] * h[0]
        for i in range(1, d):
            hmn = hmn + mn[:, i] * h[i]
        rho_plus[ix] = (Y[ix] - xt[ix]) - hmn
    ctx = xt.copy()
    for j in range(nb):
        ctx = ctx + Zk[:, j] * bpre[:, j]
    rho0 = Y - pre
    out = {'figure_pre': pre, 'figure_sd': np.sqrt(pvar), 'n_obs_before': nb_obs}
    for b in BUCKETS:
        out[f'b_pre_{b}'] = bpre[:, kept.index(b)] if b in kept else np.zeros(n)
    out.update({'nofeat_ctx': ctx, 'rho0': rho0, 'rho': rho0 - ctx, 'rho_plus': rho_plus})
    return out


# ------------------------------------------------------------------------------------------------ 推定（torch、周辺尤度）
def estimate_b2(D, Y, X, Z, lo, cut, kept, init=None, max_outer=12, verbose=False):
    nb = len(kept)
    d = 1 + nb
    ki = [BUCKETS.index(b) for b in kept]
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
    day = D.dayn[o]
    prev = np.r_[0, day[:-1]]
    rest = np.where(kk > 0, day - prev, 0).astype(float)
    inper = np.ones(len(o)) if lo is None else (D.date[o] >= lo).astype(float)
    ag = D.ag[o]
    rkh = rk_of[h]
    steps = []
    n_contrib = 0.0
    for k in range(K):
        sel = np.flatnonzero(kk == k)
        sel = sel[np.argsort(rkh[sel], kind='stable')]
        rows = o[sel]
        n = len(sel)
        assert n == int((ln > k).sum()) and (rkh[sel] == np.arange(n)).all()
        n_contrib += float(inper[sel].sum())
        steps.append((n, torch.tensor(Y[rows], dtype=TORCH_DT, device=DEV), torch.tensor(rest[sel], dtype=TORCH_DT, device=DEV),
                      torch.nn.functional.one_hot(torch.tensor(ag[sel], device=DEV), 4).to(TORCH_DT), torch.tensor(inper[sel], dtype=TORCH_DT, device=DEV),
                      torch.tensor(X[rows], dtype=TORCH_DT, device=DEV), torch.tensor(Z[rows][:, ki], dtype=TORCH_DT, device=DEV)))
    if init is None:
        # warm start: the B1 maximum (figure_index.estimate, seconds) on the same observations; theta = 0, log tau_b = LOG_TAU_INIT
        init = {k: v for k, v in fi.estimate(D, Y, lo, cut).items() if k in PARAM_NAMES}
    th0 = np.asarray(init.get('theta', np.zeros(15)), float)
    lt0 = np.array([init.get('log_tau_b', {}).get(b, LOG_TAU_INIT) for b in kept], float)
    p = torch.tensor(np.concatenate([[init[k] for k in PARAM_NAMES], th0, lt0]), dtype=TORCH_DT, device=DEV, requires_grad=True)
    e00 = torch.zeros(d, d, dtype=TORCH_DT, device=DEV)
    e00[0, 0] = 1.0
    e0 = torch.zeros(d, dtype=TORCH_DT, device=DEV)
    e0[0] = 1.0

    def nll(p):
        d0, dage, dlong = p[0], p[1:5], p[5]
        q, r, mu0, P0 = p[6].exp(), p[7].exp(), p[8], p[9].exp()
        theta = p[10:25]
        tau = p[25:25 + nb].exp()
        ll = torch.zeros((), dtype=TORCH_DT, device=DEV)
        m = P = None
        for k, (n, F, rs, A, M, Xk, Zk) in enumerate(steps):
            if k == 0:
                m0 = torch.zeros(d, dtype=TORCH_DT, device=DEV) + mu0 * e0
                P_0 = torch.diag(torch.cat([P0.reshape(1), tau ** 2]))
                mp, Pp = m0.expand(n, d), P_0.expand(n, d, d)
            else:
                dl = d0 + (A @ dage) * rs / 30.0 + dlong * (rs >= fi.LONG_REST).to(TORCH_DT)
                mp = m[:n] + dl[:, None] * e0
                Pp = P[:n] + q * e00
            hk = torch.cat([torch.ones(n, 1, dtype=TORCH_DT, device=DEV), Zk], 1)
            Ph = torch.bmm(Pp, hk[:, :, None])[:, :, 0]
            S = (hk * Ph).sum(1) + r
            e = F - Xk @ theta - (hk * mp).sum(1)
            ll = ll - 0.5 * (M * (torch.log(2 * np.pi * S) + e * e / S)).sum()
            m = mp + Ph * (e / S)[:, None]
            P = Pp - Ph[:, :, None] * Ph[:, None, :] / S[:, None, None]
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
    opt.zero_grad()
    val = nll(p)
    val.backward()
    gnorm = float(p.grad.abs().max())
    pv = p.detach().cpu().numpy().copy()
    prm = dict(zip(PARAM_NAMES, [float(x) for x in pv[:10]]))
    prm.update({'q': float(np.exp(prm['log_q'])), 'r': float(np.exp(prm['log_r'])), 'P0': float(np.exp(prm['log_P0'])),
                'theta': [float(x) for x in pv[10:25]], 'theta_names': THETA_NAMES,
                'log_tau_b': {b: float(pv[25 + i]) for i, b in enumerate(kept)}, 'tau_b': {b: float(np.exp(pv[25 + i])) for i, b in enumerate(kept)},
                'kept_buckets': list(kept),
                'loglik': -float(val.detach()) * n_contrib, 'loglik_per_obs': -float(val.detach()), 'n_obs_contrib': int(n_contrib), 'n_obs_filter': int(len(o)),
                'n_horses': int((ln > 0).sum()), 'outer_iters': n_eval, 'max_abs_grad_final': gnorm,
                'obs_last_day': str(D.date[o].max()), 'obs_on_or_after_cut': int((D.date[o] >= cut).sum())})
    return prm


# ------------------------------------------------------------------------------------------------ 系統ごとのフィット
class ModelB2:
    """1 系統の尺度・fast_pace の閾値・パラメーター（凍結して別のデータに当てられる）。figure_index.Model と同じ使い方。"""

    def __init__(self, name, lo, cut, scales, prms, thr, kept):
        self.name, self.lo, self.cut, self.scales, self.prms, self.thr, self.kept = name, lo, cut, scales, prms, thr, list(kept)
        self.frames = {}

    def apply(self, D, variants=('p',), smooth=False):
        """凍結した尺度・パラメーターを D に当てる。smooth は互換のための引数で無視（平滑化値は出さない）。"""
        q = self.scales.quantities(D)
        X, Z = covariates(D, self.thr, q['pace'])
        out = {'F': q['F'], 'clock_missing': q['clock_missing']}
        for v in variants:
            Fa, miss = self.scales.adjust(D, q, VARIANTS[v])
            out[f'Fadj_{v}'] = Fa
            out[f'pace_corr_missing_{v}'] = miss
            out[f'fig_{v}'] = kalman_b2(D, Fa, X, Z, self.prms[v], self.kept)
        return out


def fit_model(D, name, lo, cut, variants=('p',), init=None, kept=None, verbose=False):
    """系統 name の尺度とパラメーターを [lo, cut) のデータで作る（figure_index.fit_model と同じ形）。kept = 状態に入れるバケツ（既定は採用バケツ）。"""
    kept = load_kept() if kept is None else list(kept)
    sc = Scales(D.t, lo, cut)
    q = sc.quantities(D)
    thr = fast_pace_threshold(D, sc)
    X, Z = covariates(D, thr, q['pace'])
    prms = {}
    for v in variants:
        mode = VARIANTS[v]
        if mode != 'none':
            sc.fit_pace(D, q, mode)
        Fa, _ = sc.adjust(D, q, mode)
        t0 = time.time()
        prms[v] = estimate_b2(D, Fa, X, Z, lo, cut, kept, init=None if init is None else init.get(v), verbose=verbose)
        prms[v]['seconds_estimate'] = round(time.time() - t0, 1)
        prms[v]['fast_pace_threshold'] = {'turf': thr[0], 'dirt': thr[1]}
    mdl = ModelB2(name, lo, cut, sc, prms, thr, kept)
    v0 = variants[0]
    mdl.frames = {
        'par_and_norm_base_races': {'rows': sc.n_base_races, 'last_day': str(D.t.loc[sc.base_codes].date.max()),
                                    'rows_on_or_after_cut': int((D.t.loc[sc.base_codes].date >= cut).sum())},
        'estimation_obs': {'rows': prms[v0]['n_obs_filter'], 'rows_on_or_after_cut': prms[v0]['obs_on_or_after_cut'], 'last_day': prms[v0]['obs_last_day']},
        'pace_ols_rows': {m: sc.coef[m]['n'] for m in sc.coef},
    }
    return mdl


def fit_at(cut, base_start=None, data=None, variants=('p',), init=None, with_model=False):
    """figure_index.fit_at と同じ呼び方（a2_c3.py の月ごとの締切フィットを import の差し替えだけで B2 にできる）。
    各尺度（par、クラス別パー、ペース標準、ペース補正の係数、fast_pace の閾値）は [base_start, cut) のレースだけで作り、q・r・delta・mu0・P0・θ・tau_b を
    同じ範囲の観測で再推定する。採用バケツは固定（b2_kept_buckets.json）。init は前の締切の prms（{variant: dict}）。
    返り値は figure_pre_<v>, figure_sd_<v>, n_obs_before_<v>, F, Fadj_<v>（figure_index.fit_at と同じ列）に b_pre_*・nofeat_ctx・rho0・rho・rho_plus を足したもの。"""
    D = data or get_data()
    mdl = fit_model(D, 'fit_at', base_start, cut, variants=variants, init=init)
    o = mdl.apply(D, variants, smooth=False)
    df = to_frame(D, {'at': o}, {'at': mdl})
    names = ('Fadj', 'figure_pre', 'figure_sd', 'n_obs_before') + tuple(f'b_pre_{b}' for b in BUCKETS) + ('nofeat_ctx', 'rho0', 'rho', 'rho_plus')
    keep = ['RACE_CODE', 'UMABAN', 'horse', 'date', 'F_at'] + [f'{n}_{v}_at' for v in variants for n in names]
    df = df[keep].rename(columns=lambda c: c[:-3] if c.endswith('_at') else c)
    df.attrs.update({'fit_end': cut, 'base_start': base_start, 'max_source_date': D.max_source_date, 'prms': mdl.prms, 'frames': mdl.frames,
                     'kept_buckets': mdl.kept})
    return (df, mdl) if with_model else df


def build_all(D, variants_by_sys, kept, init=None, verbose=True):
    models, outs = {}, {}
    for s, (lo, cut) in SYSTEMS.items():
        t0 = time.time()
        vs = variants_by_sys[s]
        models[s] = fit_model(D, s, lo, cut, variants=vs, init=None if init is None else init.get(s), kept=kept)
        outs[s] = models[s].apply(D, vs)
        if verbose:
            print(f'[{s}] fitted in {time.time() - t0:.0f}s', {v: {k: round(models[s].prms[v][k], 5) for k in PARAM_NAMES} for v in vs}, flush=True)
            for v in vs:
                print(f'    {v}: tau_b', {b: round(x, 5) for b, x in models[s].prms[v]['tau_b'].items()}, 'loglik/obs', round(models[s].prms[v]['loglik_per_obs'], 6),
                      'grad', f"{models[s].prms[v]['max_abs_grad_final']:.2e}", flush=True)
    return models, outs


# ------------------------------------------------------------------------------------------------ バケツの検定
def slope_sums(race, x, y):
    codes, inv = np.unique(race, return_inverse=True)
    cols = [np.ones(len(x)), x, y, x * x, x * y]
    return np.column_stack([np.bincount(inv, c, minlength=len(codes)) for c in cols])


def slope_from_sums(S):
    n, Sx, Sy, Sxx, Sxy = [S[:, i] for i in range(5)]
    with np.errstate(invalid='ignore', divide='ignore'):
        return (Sxy - Sx * Sy / n) / (Sxx - Sx * Sx / n)


def bootstrap_slope(race, x, y, seeds=(42, 7), B=2000):
    S = slope_sums(race, x, y)
    R = len(S)
    res = {'n_rows': int(len(x)), 'n_races': int(R), 'slope': float(slope_from_sums(S.sum(0)[None])[0])}
    res['intercept'] = float(y.mean() - res['slope'] * x.mean())
    res['seeds'] = {}
    for seed in seeds:
        rng = np.random.default_rng(seed)
        idx = rng.integers(0, R, size=(B, R))
        W = np.stack([np.bincount(i, minlength=R) for i in idx]).astype(float)
        sl = slope_from_sums(W @ S)
        lo, hi = float(np.nanpercentile(sl, 2.5)), float(np.nanpercentile(sl, 97.5))
        res['seeds'][str(seed)] = {'lo': lo, 'hi': hi, 'mean': float(np.nanmean(sl)), 'excludes_0_above': bool(lo > 0), 'contains_1': bool(lo <= 1 <= hi)}
    return res


def prior_bucket_obs(D, Y, Z):
    """各走の、その馬の厳密に前の観測のあった走のうちバケツ c に当たる走の数（6 列）。D の順（馬 × 日付）。"""
    obs = ~np.isnan(Y)
    out = np.zeros((len(Y), Z.shape[1]), np.int64)
    for j in range(Z.shape[1]):
        a = (obs & (Z[:, j] > 0)).astype(np.int64)
        cs = pd.Series(a).groupby(D.hid).cumsum().to_numpy()
        out[:, j] = cs - a
    return out


def bucket_check(D, mdl, outs_p, seeds=(42, 7)):
    """公開系・変種 p・選定期間。バケツ c の走（観測あり・馬に同じバケツの観測済みの前走が 1 走以上）で、y = rho0 − x θ を x = b_pre_c に OLS（切片あり）。"""
    q = mdl.scales.quantities(D)
    X, Z = covariates(D, mdl.thr, q['pace'])
    prm = mdl.prms['p']
    xt = _dot_cols(X, np.asarray(prm['theta']))
    fg = outs_p['fig_p']
    Fa = outs_p['Fadj_p']
    pb = prior_bucket_obs(D, Fa, Z)
    win = (D.date >= SELECTION[0]) & (D.date <= SELECTION[1])
    res = {}
    for j, b in enumerate(BUCKETS):
        m = win & ~np.isnan(Fa) & (Z[:, j] > 0) & (pb[:, j] >= 1)
        x = fg[f'b_pre_{b}'][m]
        y = (fg['rho0'] - xt)[m]
        info = {'tau_b_first_fit': prm['tau_b'][b], 'n_window_runs_in_bucket': int((win & ~np.isnan(Fa) & (Z[:, j] > 0)).sum()), 'x_sd': float(x.std()) if len(x) else None}
        if len(x) < 10 or not np.isfinite(x.std()) or x.std() < 1e-12:
            info.update({'n_rows': int(len(x)), 'slope': None, 'keep': False, 'reason': 'x has no variation (tau_b ~ 0) or too few rows'})
        else:
            bs = bootstrap_slope(D.runs.RACE_CODE.to_numpy()[m], x, y, seeds)
            keep = bool(bs['slope'] > 0 and all(bs['seeds'][str(s)]['lo'] > 0 for s in seeds))
            info.update(bs)
            info['keep'] = keep
        res[b] = info
    return res


# ------------------------------------------------------------------------------------------------ 検査（B-1、F-24、record-only）
def bit_same(a, b):
    return fi.same_bits(a, b)


def truncation_a(D, models, variants, ds, runs, races, ageg, seed=0):
    res = {}
    cmp_keys = ['figure_pre', 'figure_sd'] + [f'b_pre_{b}' for b in BUCKETS]
    for d in ds:
        Dp = D.perturbed(d, seed, runs, races, ageg)
        assert (Dp.runs.RACE_CODE.to_numpy() == D.runs.RACE_CODE.to_numpy()).all()
        early = D.date <= d
        row = {}
        for s, mdl in models.items():
            base = mdl.apply(D, variants)
            pert = mdl.apply(Dp, variants)
            for v in variants:
                fb, fp = base[f'fig_{v}'], pert[f'fig_{v}']
                row[f'{s}_{v}'] = {'rows_le_d': int(early.sum()), 'rows_gt_d_figure_pre_changed': int((fb['figure_pre'][~early] != fp['figure_pre'][~early]).sum()),
                                   **{f'{k}_identical': bit_same(fb[k][early], fp[k][early]) for k in cmp_keys}}
                row[f'{s}_{v}']['all_identical'] = bool(all(row[f'{s}_{v}'][f'{k}_identical'] for k in cmp_keys))
        res[d] = row
    return res


def truncation_b(D, variants_by_sys, ds, runs, races, ageg, base_models, seed=0):
    res = {}
    cmp_keys = ['figure_pre', 'figure_sd'] + [f'b_pre_{b}' for b in BUCKETS]
    for d in ds:
        Dp = D.perturbed(d, seed, runs, races, ageg)
        early = D.date <= d
        row = {}
        for s, (lo, cut) in SYSTEMS.items():
            vs = variants_by_sys[s]
            m2 = fit_model(Dp, s, lo, cut, variants=vs, kept=base_models[s].kept)
            o2 = m2.apply(Dp, vs)
            o1 = base_models[s].apply(D, vs)
            for v in vs:
                a, b = o1[f'fig_{v}'], o2[f'fig_{v}']
                same_p = (all(base_models[s].prms[v][k] == m2.prms[v][k] for k in PARAM_NAMES) and base_models[s].prms[v]['theta'] == m2.prms[v]['theta']
                          and base_models[s].prms[v]['log_tau_b'] == m2.prms[v]['log_tau_b'])
                row[f'{s}_{v}'] = {'rows_le_d': int(early.sum()), 'params_identical': bool(same_p),
                                   **{f'{k}_identical': bit_same(a[k][early], b[k][early]) for k in cmp_keys}}
                row[f'{s}_{v}']['all_identical'] = bool(same_p and all(row[f'{s}_{v}'][f'{k}_identical'] for k in cmp_keys))
        res[d] = row
    return res


def leak_counts(D, targets, variants=('p',)):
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
            'fastPaceBaseRaceRowsOnOrAfterRaceDay': mdl.frames['par_and_norm_base_races']['rows_on_or_after_cut'],
            'targetRunnersWithFigurePre': int(tr[f'figure_pre_{variants[0]}'].notna().sum()), 'targetRunners': int(len(tr)),
            'fitSeconds': round(time.time() - t0, 1)}
    return res


def f24_b2(fig, win):
    """figure_index.f24 と同じ定義で、補正あり = 変種 p、補正なし = 変種 u（どちらも最終モデル、同じ採用バケツ）。"""
    base = win & (fig.lead_rate_pre >= 0.5) & fig.rating_pre.notna() & fig.figure_pre_p_public.notna() & fig.figure_pre_u_public.notna()
    out = {'definition': 'front-runner = lead_rate_pre >= 0.5 (share of the horse\'s earlier runs, with a first observed corner, whose first observed corner rank was 0), >= 1 earlier run; evaluated run in the selection window; partial correlation of figure_pre (public, final model) with the same run\'s target, rating_pre partialled out; difference = p - u; bootstrap over RACE_CODE, B=2000'}
    targets = {'F_uncorrected': fig.F_public, 'rating_index_perf': fig.perf}
    rule = {}
    for nm, y in targets.items():
        m = base & y.notna()
        r = fig[m]
        bs = fi.bootstrap_pc(r.RACE_CODE.to_numpy(), r.rating_pre.to_numpy(float), y[m].to_numpy(float),
                             {'p': r.figure_pre_p_public.to_numpy(float), 'u': r.figure_pre_u_public.to_numpy(float)}, pairs=[('p', 'u')])
        out[nm] = bs
        rule[nm] = {sd: bool(bs['seeds'][sd]['p-u']['hi'] >= 0) for sd in bs['seeds']}
    out['rule_interval_not_entirely_below_0'] = rule
    out['pass_F_target'] = bool(all(rule['F_uncorrected'].values()))
    out['pass_perf_target'] = bool(all(rule['rating_index_perf'].values()))
    out['pass'] = bool(out['pass_F_target'] and out['pass_perf_target'])
    if out['pass']:
        out['registered_handling_outcome'] = 'pass on both targets: keep variant p'
    elif out['pass_perf_target']:
        out['registered_handling_outcome'] = 'F fails, perf passes: keep variant p and record the F result (Muse 2026-12-05, as B1); the variant is not changed'
    else:
        out['registered_handling_outcome'] = 'perf fails: STOP and report for judgement; the implementer does not change the variant'
    cors = {}
    for lab, mask in (('selection_window', win), ('before_20250601', fig.date < PUBLIC_CUT)):
        m = mask & fig.lead_rate_pre.notna()
        r = fig[m]
        c = {'n': int(m.sum())}
        for nm, col in (('F_uncorrected', 'F_public'), ('F_adj_p', 'Fadj_p_public'), ('figure_pre_uncorrected_u', 'figure_pre_u_public'),
                        ('figure_pre_corrected_p', 'figure_pre_p_public')):
            mm = r[col].notna()
            c[f'corr_with_lead_rate_pre__{nm}'] = float(r.lead_rate_pre[mm].corr(r[col][mm]))
        m2 = mask & fig.lead_own.notna()
        r2 = fig[m2]
        for nm, col in (('F_uncorrected', 'F_public'), ('F_adj_p', 'Fadj_p_public')):
            mm = r2[col].notna()
            c[f'corr_with_own_lead_indicator__{nm}'] = float(r2.lead_own[mm].corr(r2[col][mm]))
        cors[lab] = c
    out['lead_rate_correlations'] = cors
    return out


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


# ------------------------------------------------------------------------------------------------ main
def variants_by_system():
    return {'public': ('p', 'u'), 'P1': ('p',), 'P2': ('p',)}


def build():
    t0 = time.time()
    D = get_data()
    runs = fi._DATA['runs']
    print(f'data loaded: runs {len(D.runs)} races {len(D.t)} horses {D.H}', flush=True)
    lo, cut = SYSTEMS['public']
    # ---- 1. 6 バケツ全部を入れた第 1 フィット（公開系・変種 p）とバケツの検定
    t1 = time.time()
    m1 = fit_model(D, 'public_first', lo, cut, variants=('p',), kept=BUCKETS, verbose=True)
    o1 = m1.apply(D, ('p',))
    print(f'first fit {time.time() - t1:.0f}s', flush=True)
    chk = bucket_check(D, m1, o1)
    kept = [b for b in BUCKETS if chk[b]['keep']]
    for b in BUCKETS:
        c = chk[b]
        print('bucket', b, 'n', c.get('n_rows'), 'slope', c.get('slope'), {s: (round(v['lo'], 3), round(v['hi'], 3)) for s, v in c.get('seeds', {}).items()}, 'KEEP' if c['keep'] else 'drop', flush=True)
    KEPT_PATH.write_text(json.dumps({'kept': kept, 'dropped': [b for b in BUCKETS if b not in kept], 'registered': 'outputs/v4/b_prereg.json B2_state_space.bucket_check',
                                     'note': 'written by figure_b2.py --build after the bucket check; fit_at / fit_model read this file'}, indent=1), encoding='utf-8')
    first = {'parameters': m1.prms['p'], 'bucket_check': chk, 'kept': kept, 'seconds': round(time.time() - t1, 1),
             'pace_coefficient': m1.scales.coef['pace']['beta'].tolist()}
    # ---- 2. 最終の再フィット（全系統・全変種、1 回）
    # the refit starts from the B1 warm start (init=None), NOT from the first fit: the final model is then a deterministic function of the data and the
    # kept buckets alone, which is what the truncation test (b) needs (a refit on perturbed data must reproduce it bit for bit)
    models, outs = build_all(D, variants_by_system(), kept, init=None)
    fig = to_frame(D, outs, models)
    fig.attrs.update({'fit_end': {s: SYSTEMS[s][1] for s in SYSTEMS}, 'base_start': {s: SYSTEMS[s][0] for s in SYSTEMS}, 'max_source_date': D.max_source_date,
                      'parameters': {s: {v: models[s].prms[v] for v in variants_by_system()[s]} for s in models},
                      'pace_coefficients': {s: {m: models[s].scales.coef[m]['beta'].tolist() for m in models[s].scales.coef} for s in models},
                      'kept_buckets': kept, 'first_fit_public_p': first['parameters'],
                      'columns': ('F_<sys>, Fadj_<v>_<sys>, figure_pre_/figure_sd_/n_obs_before_<v>_<sys> (predictive a_t before observing the run, after delta), '
                                  'b_pre_<bucket>_<v>_<sys> (predictive mean of b before the run; 0 for dropped buckets), nofeat_ctx = x theta + z b_pre, '
                                  'rho0 = F_adj - figure_pre, rho = rho0 - nofeat_ctx (hakki-do), rho_plus = F_adj - filtered (a + x theta + z b) after the update. '
                                  'v: p = pace-only corrected (public, P1, P2), u = uncorrected (public only, for F-24). nofeat_*, rho0, rho, rho_plus are results of the run: NEVER features of that run')})
    fig.to_pickle(OUT / 'figure_b2.pkl')
    with open(OUT / 'b2_models.pkl', 'wb') as f:
        pickle.dump({'models': models, 'first': m1, 'first_check': first, 'kept': kept}, f)
    print(f'figure_b2.pkl written ({len(fig)} rows, {fig.shape[1]} columns) {time.time() - t0:.0f}s', flush=True)
    (OUT / 'b2_first_fit.json').write_text(json.dumps(jsonable({**first, 'fit_end': PUBLIC_CUT, 'max_source_date': D.max_source_date}), ensure_ascii=False, indent=1), encoding='utf-8')


def checks():
    t0 = time.time()
    D = get_data()
    runs, races, ageg = fi._DATA['runs'], fi._DATA['races'], fi._DATA['ageg']
    pk = pickle.load(open(OUT / 'b2_models.pkl', 'rb'))
    models, first, kept = pk['models'], pk['first_check'], pk['kept']
    fig = pd.read_pickle(OUT / 'figure_b2.pkl')
    vbs = variants_by_system()
    outs = {s: models[s].apply(D, vbs[s]) for s in models}
    # figure_pre の再現（保存した列と同じビット）
    same_saved = {f'{s}_{v}': bit_same(fig[f'figure_pre_{v}_{s}'].to_numpy()[D.orig], outs[s][f'fig_{v}']['figure_pre']) for s in models for v in vbs[s]}
    res = {'registered': 'outputs/v4/b_prereg.json (B2_state_space)', 'fit_end': {s: SYSTEMS[s][1] for s in SYSTEMS}, 'base_start': {s: SYSTEMS[s][0] for s in SYSTEMS},
           'max_source_date': D.max_source_date, 'saved_frame_reproduces_bits': same_saved, 'kept_buckets': kept}
    res['bucket_check_first_fit'] = first['bucket_check']
    res['first_fit_parameters_public_p'] = first['parameters']
    res['final_parameters'] = {s: {v: models[s].prms[v] for v in vbs[s]} for s in models}
    res['pace_coefficients'] = {s: {m: models[s].scales.coef[m]['beta'].tolist() for m in models[s].scales.coef} for s in models}
    res['theta_tau_summary'] = {s: {v: {'theta': dict(zip(THETA_NAMES, models[s].prms[v]['theta'])), 'tau_b': models[s].prms[v]['tau_b'],
                                        'q': models[s].prms[v]['q'], 'r': models[s].prms[v]['r'], 'd_long': models[s].prms[v]['d_long']} for v in vbs[s]} for s in models}
    # ---- B-1（変種 p、公開系、最終モデル）
    fig2 = fig.copy()
    fig2['rating_pre'] = runs.rating_pre.to_numpy()
    res['B1_on_final'] = {'predictive': fi.predictive_v(D, fig2, outs, 'p')}
    tg = fi.pick_targets(D)
    res['B1_on_final']['leak_targets'] = tg
    res['B1_on_final']['leak_counts'] = leak_counts(D, tg, ('p',))
    print('leak counts done', round(time.time() - t0), flush=True)
    res['B1_on_final']['truncation_a'] = truncation_a(D, models, ('p',), ['20230101', '20250101', '20250801', '20260301'], runs, races, ageg)
    print('trunc a done', round(time.time() - t0), flush=True)
    res['B1_on_final']['truncation_b'] = truncation_b(D, {s: ('p',) for s in SYSTEMS}, ['20250801', '20260101'], runs, races, ageg, models)
    print('trunc b done', round(time.time() - t0), flush=True)
    b1 = res['B1_on_final']
    b1['truncation_a_all_identical'] = bool(all(v['all_identical'] for d in b1['truncation_a'].values() for v in d.values()))
    b1['truncation_b_all_identical'] = bool(all(v['all_identical'] for d in b1['truncation_b'].values() for v in d.values()))
    b1['leak_all_zero'] = bool(all(c['parAndNormBaseRacesOnOrAfterRaceDay'] == 0 and c['parAndNormBaseTargetRaceRows'] == 0 and c['estimationObsRowsOnOrAfterRaceDay'] == 0
                                   and c['estimationObsTargetRaceRows'] == 0 for c in b1['leak_counts'].values()))
    p = b1['predictive']
    b1['pass'] = bool(p['pass_literal_all_runs'] and p['pass_prior_runs_only'] and b1['truncation_a_all_identical'] and b1['truncation_b_all_identical'] and b1['leak_all_zero'])
    # ---- F-24（p vs u）
    perf = ri.ratings(ci.cached_runs())[['RACE_CODE', 'UMABAN', 'perf']].astype({'UMABAN': int})
    f3 = fig2.merge(perf, on=['RACE_CODE', 'UMABAN'], how='left')
    lead = np.empty(len(f3))
    lead[D.orig] = fi.lead_rate_pre(D)
    f3['lead_rate_pre'] = lead
    own = np.empty(len(f3))
    own[D.orig] = D.lead
    f3['lead_own'] = own
    win = (f3.date >= SELECTION[0]) & (f3.date <= SELECTION[1])
    res['F24'] = f24_b2(f3, win)
    print('f24 done', round(time.time() - t0), flush=True)
    # ---- record only
    b1fig = pd.read_pickle(OUT / 'figure.pkl')
    assert (b1fig.RACE_CODE.to_numpy() == fig.RACE_CODE.to_numpy()).all() and (b1fig.UMABAN.to_numpy() == fig.UMABAN.to_numpy()).all()
    g = fig2.assign(b1=b1fig.figure_pre_p_public.to_numpy())
    rows = g[win & g.Fadj_p_public.notna() & g.figure_pre_p_public.notna() & g.b1.notna() & g.rating_pre.notna()]
    sub = rows[rows.n_obs_before_p_public >= 1]
    rec = {}
    for lab, r in (('all_runs_with_both_figures', rows), ('prior_obs_ge1', sub)):
        rec[lab] = fi.bootstrap_pc(r.RACE_CODE.to_numpy(), r.rating_pre.to_numpy(float), r.Fadj_p_public.to_numpy(float),
                                   {'b2_p': r.figure_pre_p_public.to_numpy(float), 'b1_p': r.b1.to_numpy(float)}, pairs=[('b2_p', 'b1_p')])
    res['record_only'] = {'partial_corr_final_p_minus_B1_p': rec,
                          'note_partial_corr': 'target = F_adj (variant p, identical in B1 and B2: same pace coefficients), rating_pre partialled out; selection window; race-level bootstrap B=2000',
                          'theta_and_tau_b_per_system': res['theta_tau_summary'],
                          'F0_measurement_quoted': ('exp/f-results README (F0 phase-0 check 4, 2026-11-19, differences from the horse\'s past average, closing 3F seconds; positive = slower): '
                                                    'distance extension (+1..+400 m): corner1 -0.010, corner4 -0.015, closing +0.41 s; extension >= 400 m: closing +1.05 s; '
                                                    'shortening: corner1 +0.055, corner4 +0.065, closing -0.35 s (SE 0.003-0.07). Rest >= 112 days: corner4 +0.035, closing +0.26 s '
                                                    '(14-27 days: corner4 +0.017, closing -0.02 s). docs/feature-results-f1-f3.md: long layoff closing about +0.26 s slower, small.'),
                          'F0_expected_signs_in_F_units': ('F = distance/T_adj - par speed (m/s, higher = faster). F0 closing-3F measures are a different quantity (last 600 m only), so the mapping is '
                                                           'qualitative: extension -> slower -> theta_dist_change < 0 and bucket longer < 0; shortening -> faster -> bucket shorter > 0 '
                                                           '(theta_dist_change < 0 means shortening is faster too); layoff >= 112 d -> slower -> bucket layoff < 0 / d_long < 0 (slower after a long rest)'),
                          }
    sg = {}
    for s in models:
        for v in vbs[s]:
            pr = models[s].prms[v]
            sg[f'{s}_{v}'] = {'theta_dist_change': pr['theta'][0], 'sign_theta_dist_change': 'negative' if pr['theta'][0] < 0 else 'positive', 'matches_F0_extension_slower': bool(pr['theta'][0] < 0),
                              'd_long': pr['d_long'], 'sign_d_long': 'negative' if pr['d_long'] < 0 else 'positive', 'matches_F0_layoff_slower': bool(pr['d_long'] < 0),
                              'kept_bucket_tau_b': pr['tau_b']}
    res['record_only']['sign_comparison'] = sg
    res['record_only']['rest_slopes_note'] = 'd_age2..d_age5p are the per-30-day rest slopes of delta by age group (parameters in final_parameters)'
    res['seconds_checks'] = round(time.time() - t0, 1)
    (OUT / 'b2_checks.json').write_text(json.dumps(jsonable(res), ensure_ascii=False, indent=1), encoding='utf-8')
    print('b2_checks.json written', round(time.time() - t0), flush=True)


def timing():
    D = get_data()
    t1 = time.time()
    df = fit_at('20240601', data=D)
    t_cold = time.time() - t1
    print('fit_at(20240601, variants=p), cold:', round(t_cold, 1), 's;', df.attrs['prms']['p']['seconds_estimate'], 's of it estimating; kept', df.attrs['kept_buckets'], flush=True)
    t1 = time.time()
    df2 = fit_at('20240701', data=D, init=df.attrs['prms'])
    print('fit_at(20240701, warm start):', round(time.time() - t1, 1), 's;', df2.attrs['prms']['p']['seconds_estimate'], 's estimating', flush=True)
    t1 = time.time()
    f1 = fi.fit_at('20240601', data=D, variants=('p',))
    print('figure_index.fit_at(20240601, p) for comparison:', round(time.time() - t1, 1), 's', flush=True)


def selection_truncation():
    """Repeat the two B-1 perturbation checks using rows through the selection window only."""
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    runs = runs[runs.date <= SELECTION[1]]
    races = races[races.date <= SELECTION[1]]
    ageg = fi.load_ageg()
    data = fi.Data(runs, races, ageg)
    with (OUT / 'b2_models.pkl').open('rb') as saved:
        models = pickle.load(saved)['models']
    cutoffs_a = ['20230101', '20250101', '20250801']
    cutoffs_b = ['20250801']
    a = truncation_a(data, models, ('p',), cutoffs_a, runs, races, ageg)
    print('selection-only truncation a done', flush=True)
    variants = {system: ('p',) for system in SYSTEMS}
    selection_models, selection_out = build_all(data, variants, load_kept())
    b = truncation_b(data, variants, cutoffs_b, runs, races, ageg, selection_models)
    saved_vs_refit = {}
    for system, model in models.items():
        saved = model.apply(data, ('p',))['fig_p']['figure_pre']
        refit = selection_out[system]['fig_p']['figure_pre']
        saved_vs_refit[system] = {
            'bit_identical': bit_same(saved, refit),
            'max_abs_diff': float(np.nanmax(np.abs(saved - refit))),
            'missing_mask_identical': bool(np.array_equal(np.isnan(saved), np.isnan(refit))),
        }
    result = {
        'registered': 'outputs/v4/b_prereg.json B2_state_space; outputs/v4/b1_prereg.json checks.leak',
        'fit_end': {system: cut for system, (_, cut) in SYSTEMS.items()},
        'max_source_date': data.max_source_date,
        'provisional_operational_choices': 'repeat the original cutoff dates through the selection window only',
        'truncation_a': a, 'truncation_b': b,
        'saved_full_frame_fit_vs_selection_only_refit': saved_vs_refit,
        'all_identical': all(item['all_identical'] for check in (a, b) for cutoff in check.values() for item in cutoff.values()),
    }
    (OUT / 'b2_truncation_selection.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
    print('selection-only truncation a and b:', result['all_identical'], flush=True)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--build', action='store_true')
    ap.add_argument('--checks', action='store_true')
    ap.add_argument('--selection-truncation', action='store_true')
    ap.add_argument('--time', action='store_true')
    args = ap.parse_args()
    if args.build:
        build()
    if args.checks:
        checks()
    if args.selection_truncation:
        selection_truncation()
    if args.time:
        timing()


if __name__ == '__main__':
    main()
