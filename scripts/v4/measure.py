"""v4 第 11 章の計測（F-08）：A0 の直後に、工程 3（A1〜A3）・4（B2〜B5）の計算量を実測して総時間を見積もる。

  python -I scripts/v4/measure.py [all|env|svi|perm|switch|ssm|b0] [--quick]   -> outputs/v4/measure.json

ここで動かすのは**計測用の試作**で、A1・B の本番の推定ではない（結果の数値は使わない。時間だけを測る）。各項目の作りは
設計書の該当節の計算の形に合わせ、実装の決まり（第 11 章：bincount と十分統計量、ループの中で groupby を回さない、
組ごと・入れ替えごとに確率モデルを学習し直さない）に従う。
  env     実行環境（GPU の有無と型、メモリ、CPU）、ID の数、区分ごとの行数
  svi     7.3 の模型（Student-t、状態・文脈・能力の線形＋ヒンジ基底、騎手の切片とセル効果（件数で重み付けた和ゼロ）、馬の効果、
          非中心化、ミニバッチの尤度の拡大、guide は大域が低ランク多変量正規・騎手と馬が平均場）を PyTorch で直接書いた SVI。
          Pyro が未導入のため（工程 0 の確認）、Pyro と同じ計算を手で書いたもの。区分ごとに 1 エポックの時間と、S1 で収束の
          判定（2,000 ステップの ELBO の相対変化 1e-4 未満）までのステップ数を測る
  perm    7.4 の入れ替え 20 回（騎乗単位、開催日×場×クラスの層の中、期間 P1・P2 の経験ベイズの同時推定とモーメント法の τ、
          最大統計量）。帰無モデルの残差は計測用にリッジ回帰と馬の経験ベイズで作る（本番は帰無モデルを区分・期間ごとに 1 回推定）
  switch  7.4 の乗り替わり検証の 1 か月分の締切（記号の秒の再校正と秒差の作り直し、スプライン基底のリッジ回帰（閉じた形）、
          経験ベイズの十分統計量から対象馬の寄与を引く、組の予測）
  ssm     8.2 の状態空間モデル（a と 6 つの b を状態に持つカルマンフィルタ）の尤度 1 回と勾配 1 回。観測は計測用の代用の指数
  b0      B-0 の合成データ 1 セット（既知の vc・W で 25m 刻みの走りを作り、t600・上がり・ゴール・先頭の累積時刻の形に落とし、
          緩めた走りを混ぜ、区間一定の近似と F-07 の混合密度で馬ごとの (vc, W) を推定する）の時間
"""
import argparse
import ctypes
import warnings
import json
import os
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
ROOT = HERE.parents[1]
OUT = ROOT / 'outputs' / 'v4'
DEV = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
CATS = ['S0', 'S1', 'S2', 'S3']


def sync():
    if DEV.type == 'cuda':
        torch.cuda.synchronize()


def load():
    return pd.read_pickle(OUT / 'transitions.pkl'), pd.read_pickle(OUT / 'runs.pkl'), pd.read_pickle(OUT / 'races.pkl')


# ------------------------------------------------------------------------------------------------ env
def ram_gb():
    class MS(ctypes.Structure):
        _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong), ('ullTotalPhys', ctypes.c_ulonglong),
                    ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    try:
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return round(m.ullTotalPhys / 2 ** 30, 1), round(m.ullAvailPhys / 2 ** 30, 1)
    except Exception:
        return None, None


def env(t):
    tot, avail = ram_gb()
    out = {'python': platform.python_version(), 'os': platform.platform(), 'cpu': platform.processor(), 'cpu_count': os.cpu_count(),
           'ram_gb_total': tot, 'ram_gb_available': avail, 'torch': torch.__version__, 'cuda': torch.cuda.is_available()}
    if torch.cuda.is_available():
        p = torch.cuda.get_device_properties(0)
        out.update({'gpu': p.name, 'gpu_mem_gb': round(p.total_memory / 2 ** 30, 1)})
    for mod in ('pyro', 'statsmodels', 'scipy', 'lightgbm', 'numpyro', 'jax'):
        try:
            m = __import__(mod)
            out[mod] = getattr(m, '__version__', 'yes')
        except Exception:
            out[mod] = None
    rides = t.drop_duplicates('ride_id')
    out['ids'] = {'jockeys': int(t.jockey.nunique()), 'horses': int(t.horse.nunique()), 'trainers': int(t.trainer.nunique()),
                  'rides': int(len(rides)), 'races': int(t.RACE_CODE.nunique()),
                  'jockeys_200_rides_P1_and_P2': int(jockeys_both(t))}
    out['rows_by_cat'] = t.groupby('seg_cat').size().astype(int).to_dict()
    out['rows'] = int(len(t))
    out['transitions_mb'] = round(t.memory_usage(deep=True).sum() / 2 ** 20)
    return out


def jockeys_both(t, n=200):
    r = t.drop_duplicates('ride_id')
    p1 = r[r.date < '20240101'].groupby('jockey').size()
    p2 = r[(r.date >= '20240101') & (r.date < '20250601')].groupby('jockey').size()
    return ((p1.reindex(p2.index).fillna(0) >= n) & (p2 >= n)).sum()


# ------------------------------------------------------------------------------------------------ 設計行列（計測用）
STATE = {'S0': ['pace_expected', 'past_first_rank', 'past_lead_rate'],
         'S': ['rank_start', 'gap_start', 'gap_ahead', 'n_ahead_03', 'gap_behind_prev', 'dist_remaining', 'seg_len', 'pace_actual',
               'pace_expected', 'effort_proxy', 'lane_start']}
HINGE = {'S0': ['pace_expected', 'past_first_rank'], 'S': ['rank_start', 'gap_start', 'dist_remaining', 'pace_actual']}
CTX_NUM = ['distance', 'field', 'seg_max_curv', 'seg_grad']
CTX_CAT = ['venue', 'surface', 'kind', 'going', 'cls', 'waku', 'minarai']
ABIL = ['rating_pre'] + [f'past_{k}{c}' for k in 'rg' for c in (1, 2, 3, 4)] + ['past_last3', 'bw_prior', 'bw_prior_imputed']


def design(q, cat):
    """（行列 X、セル、騎手、馬、y、騎乗）。欠けは 0 で埋めて欠けの指示を足す。標準化は計測用（全行）。"""
    key = 'S0' if cat == 'S0' else 'S'
    cols = []
    for c in STATE[key] + CTX_NUM + ABIL:
        v = q[c].to_numpy(np.float64)
        miss = np.isnan(v)
        mu, sd = np.nanmean(v), np.nanstd(v) or 1.0
        z = np.where(miss, 0.0, (v - mu) / sd)
        cols.append(z)
        if miss.any():
            cols.append(miss.astype(float))
        if c in HINGE[key]:
            for k in np.nanquantile(z[~miss], [.1, .3, .5, .7, .9]):
                cols.append(np.maximum(z - k, 0))
    if key == 'S':
        z = {c: np.nan_to_num((q[c].to_numpy(float) - np.nanmean(q[c])) / np.nanstd(q[c])) for c in ('rank_start', 'pace_actual', 'dist_remaining')}
        cols += [z['rank_start'] * z['pace_actual'], z['rank_start'] * z['dist_remaining'], z['pace_actual'] * z['dist_remaining']]
    for c in CTX_CAT:
        codes = pd.Series(q[c]).astype('category').cat.codes.to_numpy()
        for k in range(1, codes.max() + 1):
            cols.append((codes == k).astype(float))
    X = np.column_stack(cols).astype(np.float32)
    if cat == 'S0':
        pe = q.pace_expected.to_numpy(float)
        a = np.digitize(np.nan_to_num(pe, nan=np.nanmedian(pe)), np.nanquantile(pe, [1 / 3, 2 / 3]))
        b = np.digitize(q.waku.to_numpy(float), [3.5, 5.5])
    else:
        a = np.digitize(q.rank_start.to_numpy(float), np.nanquantile(q.rank_start, [1 / 3, 2 / 3]))
        pa = q.pace_actual.to_numpy(float)
        b = np.digitize(np.nan_to_num(pa, nan=np.nanmedian(pa)), np.nanquantile(pa, [1 / 3, 2 / 3]))
    cell = (a * 3 + b).astype(np.int64)
    jockey = q.jockey.astype('category').cat.codes.to_numpy().astype(np.int64)
    horse = q.horse.astype('category').cat.codes.to_numpy().astype(np.int64)
    y = q.d_gap.to_numpy(np.float32)
    ride = q.ride_id.astype('category').cat.codes.to_numpy().astype(np.int64)
    return X, cell, jockey, horse, y, ride


# ------------------------------------------------------------------------------------------------ svi（7.3）
class Model7_3:
    """7.3 の模型と guide（Pyro の SVI と同じ計算を手で書いたもの）。"""

    def __init__(self, X, cell, jockey, horse, y, rank=10, seed=0):
        torch.manual_seed(seed)
        self.N, self.P = X.shape
        self.J, self.K = int(jockey.max()) + 1, int(horse.max()) + 1
        self.X, self.cell, self.j, self.h = (torch.tensor(X, device=DEV), torch.tensor(cell, device=DEV), torch.tensor(jockey, device=DEV),
                                             torch.tensor(horse, device=DEV))
        self.y = torch.tensor(y, device=DEV)
        n = np.bincount(jockey * 9 + cell, minlength=self.J * 9).reshape(self.J, 9).astype(np.float32)
        self.n_jc = torch.tensor(n, device=DEV)
        self.n_j = self.n_jc.sum(1, keepdim=True).clamp(min=1)
        G = self.P + 6        # 係数 P、切片、log τα、log τβ、log τγ、log σ、log(ν−2)
        self.G = G
        p = lambda *s: torch.zeros(*s, device=DEV, requires_grad=True)  # noqa: E731
        self.g_loc, self.g_fac, self.g_logd = p(G), (0.01 * torch.randn(G, rank, device=DEV)).requires_grad_(), p(G)
        self.a_loc, self.a_ls = p(self.J), p(self.J)
        self.b_loc, self.b_ls = p(self.J, 9), p(self.J, 9)
        self.c_loc, self.c_ls = p(self.K), p(self.K)
        with torch.no_grad():
            self.g_logd.fill_(-3.0)
            self.a_ls.fill_(-3.0)
            self.b_ls.fill_(-3.0)
            self.c_ls.fill_(-3.0)
            self.g_loc[self.P + 1:self.P + 4] = np.log(0.1)
            self.g_loc[self.P + 4] = float(np.log(np.std(y)))
            self.g_loc[self.P + 5] = np.log(3.0)
        self.params = [self.g_loc, self.g_fac, self.g_logd, self.a_loc, self.a_ls, self.b_loc, self.b_ls, self.c_loc, self.c_ls]

    def loss(self, idx):
        q_g = torch.distributions.LowRankMultivariateNormal(self.g_loc, self.g_fac, self.g_logd.exp())
        g = q_g.rsample()
        za = self.a_loc + self.a_ls.exp() * torch.randn_like(self.a_loc)
        zb = self.b_loc + self.b_ls.exp() * torch.randn_like(self.b_loc)
        zc = self.c_loc + self.c_ls.exp() * torch.randn_like(self.c_loc)
        w, b0 = g[:self.P], g[self.P]
        ta, tb, tg, sig, nu = g[self.P + 1].exp(), g[self.P + 2].exp(), g[self.P + 3].exp(), g[self.P + 4].exp(), g[self.P + 5].exp() + 2
        bt = tb * zb
        beta = bt - (self.n_jc * bt).sum(1, keepdim=True) / self.n_j      # 件数で重み付けた和ゼロ（F-01）
        X, j, c, h, y = self.X[idx], self.j[idx], self.cell[idx], self.h[idx], self.y[idx]
        mu = X @ w + b0 + ta * za[j] + beta[j, c] + tg * zc[h]
        ll = torch.distributions.StudentT(nu, mu, sig).log_prob(y).sum() * (self.N / len(idx))
        N01 = torch.distributions.Normal(0.0, 1.0)
        lp = (N01.log_prob(za).sum() + N01.log_prob(zb).sum() + N01.log_prob(zc).sum()
              + torch.distributions.Normal(0.0, 2.0).log_prob(w).sum() + torch.distributions.Normal(0.0, 5.0).log_prob(b0)
              + torch.distributions.Normal(np.log(0.1), 1.5).log_prob(g[self.P + 1:self.P + 4]).sum()
              + torch.distributions.Normal(0.0, 2.0).log_prob(g[self.P + 4:]).sum())
        lq = (q_g.log_prob(g) + torch.distributions.Normal(self.a_loc, self.a_ls.exp()).log_prob(za).sum()
              + torch.distributions.Normal(self.b_loc, self.b_ls.exp()).log_prob(zb).sum()
              + torch.distributions.Normal(self.c_loc, self.c_ls.exp()).log_prob(zc).sum())
        return -(ll + lp - lq)


def svi_epoch(t, cat, batch, epochs=1, seed=0):
    q = t[t.seg_cat == cat]
    X, cell, j, h, y, _ = design(q, cat)
    m = Model7_3(X, cell, j, h, y, seed=seed)
    opt = torch.optim.Adam(m.params, lr=0.01)
    gen = torch.Generator(device=DEV).manual_seed(seed)
    steps = int(np.ceil(m.N / batch))
    # 予熱（初回のカーネルの読み込みを測らない）
    for _ in range(5):
        opt.zero_grad()
        m.loss(torch.randint(0, m.N, (batch,), device=DEV, generator=gen)).backward()
        opt.step()
    sync()
    t0 = time.time()
    for _ in range(epochs):
        perm = torch.randperm(m.N, device=DEV, generator=gen)
        for k in range(steps):
            opt.zero_grad()
            m.loss(perm[k * batch:(k + 1) * batch]).backward()
            opt.step()
    sync()
    sec = (time.time() - t0) / epochs
    return {'rows': int(m.N), 'P': int(m.P), 'jockeys': int(m.J), 'horses': int(m.K), 'batch': batch, 'steps_per_epoch': steps,
            'seconds_per_epoch': round(sec, 2), 'ms_per_step': round(1000 * sec / steps, 2)}


def svi_converge(t, cat, batch, max_steps, window=2000, tol=1e-4, seed=0):
    """収束の判定（2,000 ステップの窓の ELBO の平均の相対変化 < 1e-4）までのステップ数。上限で止めたら None。"""
    q = t[t.seg_cat == cat]
    X, cell, j, h, y, _ = design(q, cat)
    m = Model7_3(X, cell, j, h, y, seed=seed)
    opt = torch.optim.Adam(m.params, lr=0.01)
    gen = torch.Generator(device=DEV).manual_seed(seed)
    losses, means, hit = [], [], None
    sync()
    t0 = time.time()
    for s in range(1, max_steps + 1):
        opt.zero_grad()
        loss = m.loss(torch.randint(0, m.N, (batch,), device=DEV, generator=gen))
        loss.backward()
        opt.step()
        losses.append(loss.detach())
        if s % window == 0:
            mean = float(torch.stack(losses[-window:]).mean())
            if means and abs(mean - means[-1]) / abs(means[-1]) < tol:
                hit = s
                means.append(mean)
                break
            means.append(mean)
    sync()
    return {'steps_to_tol': hit, 'steps_run': s, 'epochs_to_tol': round(hit * batch / m.N, 1) if hit else None,
            'seconds': round(time.time() - t0, 1), 'window_means': [round(v / m.N, 5) for v in means], 'batch': batch}


# ------------------------------------------------------------------------------------------------ perm（7.4 の 2）
def null_residuals(q, X, horse, y, lam=1.0):
    """計測用の帰無モデルの残差：状態・文脈・能力のリッジ回帰（閉じた形）＋馬の経験ベイズ。Student-t の尺度で打ち切る。"""
    Xd = np.column_stack([X, np.ones(len(X), np.float32)]).astype(np.float64)
    w = np.linalg.solve(Xd.T @ Xd + lam * np.eye(Xd.shape[1]), Xd.T @ y)
    r = y - Xd @ w
    n = np.bincount(horse)
    s = np.bincount(horse, r)
    s2 = np.var(r)
    tau2 = max(np.var(s[n > 0] / n[n > 0]) - np.mean(s2 / n[n > 0]), 1e-6)
    gam = s / (n + s2 / tau2)
    r = r - gam[horse]
    scale = 1.4826 * np.median(np.abs(r - np.median(r)))
    return np.clip(r, -4 * scale, 4 * scale)


def eb_effects(r, j, c, J, w=None):
    """騎手の切片とセル効果の経験ベイズの同時推定（モーメント法の τ、件数で重み付けた和ゼロ）。bincount だけで書く。"""
    n_j = np.bincount(j, minlength=J).astype(float)
    s_j = np.bincount(j, r, minlength=J)
    n_jc = np.bincount(j * 9 + c, minlength=J * 9).astype(float)
    s_jc = np.bincount(j * 9 + c, r, minlength=J * 9)
    s2 = np.mean(r ** 2)
    ok = n_j > 0
    m_j = np.where(ok, s_j / np.maximum(n_j, 1), 0)
    ta2 = max(np.average((m_j[ok]) ** 2, weights=n_j[ok]) - np.mean(s2 / n_j[ok]), 1e-8)
    alpha = s_j / (n_j + s2 / ta2)
    m_jc = np.where(n_jc > 0, s_jc / np.maximum(n_jc, 1), 0) - np.repeat(m_j, 9)
    okc = n_jc > 0
    tb2 = max(np.average(m_jc[okc] ** 2, weights=n_jc[okc]) - np.mean(s2 / n_jc[okc]), 1e-8)
    beta = (n_jc / (n_jc + s2 / tb2)) * m_jc
    return alpha, beta.reshape(J, 9)


def rankdata(a):
    o = np.argsort(a, kind='stable')
    r = np.empty(len(a))
    r[o] = np.arange(len(a))
    return r


def spearman(a, b):
    ra, rb = rankdata(a), rankdata(b)
    ra -= ra.mean()
    rb -= rb.mean()
    return float((ra * rb).sum() / np.sqrt((ra ** 2).sum() * (rb ** 2).sum()))


def perm_setup(t):
    """区分 × 期間ごとの帰無の残差・騎手・セル・騎乗と、騎乗の層。"""
    t = t[t.date < '20250601']
    rides = t.drop_duplicates('ride_id')[['ride_id', 'jockey', 'date', 'venue', 'cls']].reset_index(drop=True)
    rides['strat'] = pd.factorize(rides.date + '-' + rides.venue.astype(str) + '-' + rides.cls.astype(str))[0]
    jcode = pd.Categorical(rides.jockey)
    rides['j'] = jcode.codes
    ride_of = pd.Series(np.arange(len(rides)), index=rides.ride_id)
    parts = {}
    for cat in CATS:
        q = t[t.seg_cat == cat]
        X, cell, _, horse, y, _ = design(q, cat)
        rid = ride_of.reindex(q.ride_id).to_numpy()
        for per, lo, hi in (('P1', '20200101', '20240101'), ('P2', '20240101', '20250601')):
            k = ((q.date >= lo) & (q.date < hi)).to_numpy()
            parts[(cat, per)] = {'r': null_residuals(q[k], X[k], pd.factorize(horse[k])[0], y[k].astype(float)),
                                 'cell': cell[k], 'ride': rid[k]}
    n1 = np.bincount(rides.j[rides.date < '20240101'], minlength=len(jcode.categories))
    n2 = np.bincount(rides.j[(rides.date >= '20240101')], minlength=len(jcode.categories))
    elig = np.flatnonzero((n1 >= 200) & (n2 >= 200))
    return rides, parts, elig, len(jcode.categories)


def perm_stat(jr, parts, elig, J):
    """1 回分：各区分の α と 9 セルの β の、P1・P2 の騎手効果の Spearman の最大（最大統計量）。jr は騎乗ごとの騎手。"""
    best = -1.0
    for cat in CATS:
        est = {}
        for per in ('P1', 'P2'):
            p = parts[(cat, per)]
            est[per] = eb_effects(p['r'], jr[p['ride']], p['cell'], J)
        best = max(best, spearman(est['P1'][0][elig], est['P2'][0][elig]))
        for c in range(9):
            best = max(best, spearman(est['P1'][1][elig, c], est['P2'][1][elig, c]))
    return best


def permute(rides, rng):
    strat = rides.strat.to_numpy()
    j = rides.j.to_numpy()
    idx_s = np.lexsort((np.arange(len(j)), strat))
    idx_r = np.lexsort((rng.random(len(j)), strat))
    out = np.empty_like(j)
    out[idx_s] = j[idx_r]
    return out


def perm(t, n=20):
    t0 = time.time()
    rides, parts, elig, J = perm_setup(t)
    setup = time.time() - t0
    rng = np.random.default_rng(42)
    # 実データの統計量は計算しない（7.7：判定の数値と対象は結果を見る前に固定する。ここは時間だけを測る）
    t1 = time.time()
    for _ in range(n):
        perm_stat(permute(rides, rng), parts, elig, J)
    sec = time.time() - t1
    per = sec / n
    return {'eligible_jockeys': int(len(elig)), 'targets': len(CATS) * 10, 'setup_seconds': round(setup, 1),
            'permutations': n, 'seconds': round(sec, 1), 'seconds_per_permutation': round(per, 3),
            'extrapolated_1000_s': round(per * 1000), 'extrapolated_fpr_200x1000_h': round(per * 1000 * 200 / 3600, 1)}


# ------------------------------------------------------------------------------------------------ switch（7.4 の 4）
def switch_pairs(t):
    r = t.drop_duplicates('ride_id')[['ride_id', 'horse', 'jockey', 'date', 'distance', 'surface']].sort_values(['horse', 'date'])
    nxt = r.groupby('horse').shift(-1)
    ok = nxt.jockey.notna() & (nxt.jockey != r.jockey) & ((nxt.distance - r.distance).abs() <= 200) & (nxt.surface == r.surface)
    p = r[ok].assign(month=lambda d: d.date.str[:6])
    return p


def regap_setup(t, runs):
    """角が始点・終点の行について、記号別の累積数を行に引き当てる（締切ごとの再校正で秒差を作り直すため）。"""
    key = pd.MultiIndex.from_arrays([runs.RACE_CODE, runs.UMABAN])
    pos = pd.Series(np.arange(len(runs)), index=key)
    run = pos.reindex(pd.MultiIndex.from_arrays([t.RACE_CODE, t.UMABAN])).to_numpy()
    seps = ['ab', 'none', 'comma', 'dash', 'eq']
    counts = {c: runs[[f'c{c}_{s}' for s in seps]].to_numpy(np.float32) for c in (1, 2, 3, 4)}
    frm = t.seg_from.str.extract(r'^c(\d)$')[0].astype(float).to_numpy()
    to = t.seg_to.str.extract(r'^c(\d)$')[0].astype(float).to_numpy()
    return run, counts, frm, to


def regap(run, counts, frm, to, widths):
    """新しい記号の秒で、角が始点・終点の行の始点の秒差と Δ秒差を作り直す（ベクトル化）。"""
    g0 = np.zeros(len(run), np.float32)
    g1 = np.zeros(len(run), np.float32)
    for c in (1, 2, 3, 4):
        w = np.asarray(widths[c], np.float32)
        a, b = frm == c, to == c
        g0[a] = counts[c][run[a]] @ w
        g1[b] = counts[c][run[b]] @ w
    return g0, g1 - g0


def switch(t, runs, races, month='202406'):
    import transitions as tr
    pairs = switch_pairs(t)
    months = sorted(pairs.month.unique())
    in_scope = [m for m in months if '202002' <= m <= '202505']
    cut = month + '01'
    targets = set(pairs.horse[pairs.month == month])
    res = {'pairs_total_before_202506': int((pairs.month <= '202505').sum()), 'monthly_cutoffs_in_scope': len(in_scope),
           'pairs_this_month': int((pairs.month == month).sum())}
    t0 = time.time()
    # 1. 尺度：記号の秒を締切までのデータで校正し直し、秒差を作り直す
    w = tr.e2_widths(runs[~runs.horse.isin(targets)], races, cut)
    widths = {c: [w[c]['seconds'][s] for s in tr.SEPS] for c in (1, 2, 3, 4)}
    run, counts, frm, to = regap_setup(t, runs)
    t_setup = time.time() - t0
    t1 = time.time()
    g0, dg = regap(run, counts, frm, to, widths)
    t_regap = time.time() - t1
    # 2. 状態の部分：区分ごとにスプライン基底のリッジ回帰（閉じた形）、対象馬を除く
    t2 = time.time()
    coefs, eb = {}, {}
    for cat in CATS:
        q = t[(t.seg_cat == cat)]
        X, cell, j, h, y, _ = design(q, cat)
        k = ((q.date < cut) & ~q.horse.isin(targets)).to_numpy()
        Xd = np.column_stack([X[k], np.ones(k.sum(), np.float32)]).astype(np.float64)
        coefs[cat] = np.linalg.solve(Xd.T @ Xd + np.eye(Xd.shape[1]), Xd.T @ y[k])
        r = y[k] - Xd @ coefs[cat]
        # 3. 騎手効果：十分統計量（全体）から対象馬の寄与を引く
        J = int(j.max()) + 1
        full = np.bincount(j[k] * 9 + cell[k], r, minlength=J * 9)
        eb[cat] = eb_effects(r, j[k], cell[k], J)
    t_fit = time.time() - t2
    sec = time.time() - t0
    res.update({'seconds_one_month': round(sec, 1), 'seconds_scale_setup': round(t_setup, 1), 'seconds_regap': round(t_regap, 2),
                'seconds_fit': round(t_fit, 1), 'extrapolated_all_months_min': round(sec * len(in_scope) / 60, 1)})
    return res


# ------------------------------------------------------------------------------------------------ ssm（8.2）
def ssm_inputs(runs, races):
    """計測用の代用の観測 F（距離 / 走破時計 − 距離 / （場・コース・距離）の勝ち時計の中央値）と x・z・δ の入力。"""
    r = runs[runs.soha.notna() & runs.normal].merge(races[['distance', 'venue', 'track', 'field']], left_on='RACE_CODE', right_index=True)
    win = r[r.fin == 1].groupby(['venue', 'track', 'distance']).soha.median()
    par = pd.Series(win.reindex(pd.MultiIndex.from_arrays([r.venue, r.track, r.distance])).to_numpy(), index=r.index)
    r['F'] = r.distance / r.soha - r.distance / par
    r = r[r.F.notna()].sort_values(['horse', 'date'])
    r['k'] = r.groupby('horse').cumcount()
    r['h'] = pd.factorize(r.horse)[0]
    prev_d = r.groupby('horse').distance.shift()
    rest = (pd.to_datetime(r.date) - pd.to_datetime(r.groupby('horse').date.shift())).dt.days
    r['x1'] = ((r.distance - prev_d) / 400).fillna(0)
    r['x2'] = (r.field - 12) / 4
    z = np.column_stack([(r.field >= 16), (r.x1 > 0), (r.x1 < 0), (rest >= 112), np.zeros(len(r)), np.zeros(len(r))]).astype(np.float32)
    return r, z, rest.fillna(0).to_numpy(np.float32)


def kalman_ll(F, z, x, rest, kk, hh, H, Kmax, theta, logq, logr, logtb, delta, dev, dtype):
    """全馬を並べて k 走目ごとに進めるカルマンフィルタ（状態 = [a, b1..b6]）の対数尤度。"""
    q, r_, tb = logq.exp(), logr.exp(), logtb.exp()
    m = torch.zeros(H, 7, device=dev, dtype=dtype)
    P = torch.zeros(H, 7, 7, device=dev, dtype=dtype)
    P[:, 0, 0] = 4.0
    idx = torch.arange(1, 7, device=dev)
    P[:, idx, idx] = tb ** 2
    ll = torch.zeros((), device=dev, dtype=dtype)
    for k in range(Kmax):
        sel = kk == k
        hs = hh[sel]
        mk, Pk = m[hs], P[hs]
        mk = mk.clone()
        mk[:, 0] = mk[:, 0] + delta[0] + delta[1] * torch.log1p(rest[sel] / 30)
        Pk = Pk.clone()
        Pk[:, 0, 0] = Pk[:, 0, 0] + q
        Hv = torch.cat([torch.ones(len(hs), 1, device=dev, dtype=dtype), z[sel]], 1)
        pred = (Hv * mk).sum(1) + x[sel] @ theta
        PH = (Pk @ Hv.unsqueeze(2)).squeeze(2)
        S = (Hv * PH).sum(1) + r_
        e = F[sel] - pred
        ll = ll - 0.5 * (torch.log(2 * np.pi * S) + e ** 2 / S).sum()
        Kg = PH / S.unsqueeze(1)
        mk = mk + Kg * e.unsqueeze(1)
        Pk = Pk - Kg.unsqueeze(2) * PH.unsqueeze(1)
        m = m.index_copy(0, hs, mk)
        P = P.index_copy(0, hs, Pk)
    return ll


def ssm(runs, races):
    r, z, rest = ssm_inputs(runs, races)
    out = {'observations': int(len(r)), 'horses': int(r.h.nunique()), 'max_runs_per_horse': int(r.k.max() + 1)}
    for dev, dtype in ((DEV, torch.float32), (torch.device('cpu'), torch.float64)):
        T = lambda a: torch.tensor(np.asarray(a), device=dev, dtype=dtype)  # noqa: E731
        F, Z, X, R = T(r.F.to_numpy()), T(z), T(r[['x1', 'x2']].to_numpy()), T(rest)
        kk, hh = torch.tensor(r.k.to_numpy(), device=dev), torch.tensor(r.h.to_numpy(), device=dev)
        theta = torch.zeros(2, device=dev, dtype=dtype, requires_grad=True)
        prm = [torch.tensor(v, device=dev, dtype=dtype, requires_grad=True) for v in (np.log(0.01), np.log(0.1), np.log(0.05))]
        delta = torch.zeros(2, device=dev, dtype=dtype, requires_grad=True)
        args = (F, Z, X, R, kk, hh, int(r.h.max()) + 1, int(r.k.max()) + 1)
        kalman_ll(*args, theta, *prm, delta, dev, dtype)  # 予熱
        sync()
        t0 = time.time()
        with torch.no_grad():
            ll = kalman_ll(*args, theta, *prm, delta, dev, dtype)
        sync()
        t_eval = time.time() - t0
        t0 = time.time()
        ll = kalman_ll(*args, theta, *prm, delta, dev, dtype)
        ll.backward()
        sync()
        t_grad = time.time() - t0
        out[f'{dev.type}_{str(dtype).split(".")[-1]}'] = {'seconds_likelihood': round(t_eval, 3), 'seconds_likelihood_and_gradient': round(t_grad, 3),
                                                          'loglik_per_obs': round(float(ll) / len(r), 3)}
    return out


# ------------------------------------------------------------------------------------------------ b0（8.6）
def b0(horses=2000, runs_per=8, field=12, eased=0.2, seed=0, iters=1500):
    """合成データ 1 セットの生成と推定。物理は v3 の臨界速度モデルの最小の形（巡航 vc、余力 W、使い切りなら最後に吐き出す）。"""
    g = torch.Generator(device=DEV).manual_seed(seed)
    H, R = horses, runs_per
    vc = 16.4 + 0.4 * torch.randn(H, device=DEV, generator=g)
    W = (140 + 35 * torch.randn(H, device=DEV, generator=g)).clamp(min=30)
    D = torch.tensor([1200., 1400., 1600., 1800., 2000., 2200., 2400., 2500.], device=DEV)[torch.randint(0, 8, (H, R), device=DEV, generator=g)]
    pace = 0.3 * torch.randn(H, R, device=DEV, generator=g)                 # 序盤の速さの違い（m/s、レースのペース）
    U = torch.where(torch.rand(H, R, device=DEV, generator=g) < eased, torch.distributions.Beta(2., 2.).sample((H, R)).to(DEV), torch.ones(H, R, device=DEV))
    t0 = time.time()
    # 25m 刻みの積分（序盤は vc + pace、残りの余力 U·W を最後の 600m で吐き出す）
    step = 25.0
    n = int(2500 / step)
    x = torch.arange(n, device=DEV) * step
    v_early = (vc[:, None] + pace)[..., None].expand(H, R, n)
    early_cost = ((vc[:, None] + pace - vc[:, None]).clamp(min=0) * (D - 600) / (vc[:, None] + pace))
    left = (U * W[:, None] - early_cost).clamp(min=0)
    v_late = vc[:, None] + left / (600 / vc[:, None])
    in_race = x[None, None, :] < D[..., None]
    late = x[None, None, :] >= (D - 600)[..., None]
    v = torch.where(late, v_late[..., None], v_early) * in_race
    dt = torch.where(in_race, step / v.clamp(min=1e-3), torch.zeros_like(v))
    T1 = (dt * (~late)).sum(-1)
    T2 = (dt * late).sum(-1)
    T1o = T1 + 0.1 * torch.randn(H, R, device=DEV, generator=g)            # 観測：t600・上がり（0.1 秒の丸めの雑音）
    T2o = T2 + 0.1 * torch.randn(H, R, device=DEV, generator=g)
    sync()
    t_gen = time.time() - t0
    # 推定：区間一定の近似で C = Σ (v_k − vc)+ t_k を作り、F-07 の混合密度（Beta の求積 16 点）で (vc, W) を MAP 推定
    t0 = time.time()
    p_vc = torch.full((H,), 16.4, device=DEV, requires_grad=True)
    p_lw = torch.full((H,), float(np.log(140)), device=DEV, requires_grad=True)
    p_g = torch.zeros(3, device=DEV, requires_grad=True)                     # logit π、log σ、（予備）
    nodes, wts = np.polynomial.legendre.leggauss(16)
    u = torch.tensor((nodes + 1) / 2, device=DEV, dtype=torch.float32)
    wu = torch.tensor(wts / 2, device=DEV, dtype=torch.float32)
    two = torch.tensor(2., device=DEV)
    beta_pdf = torch.distributions.Beta(two, two).log_prob(u.clamp(1e-4, 1 - 1e-4)).exp()
    opt = torch.optim.Adam([p_vc, p_lw, p_g], lr=0.02)
    for _ in range(iters):
        opt.zero_grad()
        v1 = (D - 600) / T1o
        v2 = 600 / T2o
        C = (v1 - p_vc[:, None]).clamp(min=0) * T1o + (v2 - p_vc[:, None]).clamp(min=0) * T2o
        Wh = p_lw.exp()[:, None]
        sig = p_g[1].exp() * 10 + 1
        full = torch.distributions.Normal(Wh, sig).log_prob(C).exp()
        part = (torch.distributions.Normal(u * Wh[..., None], sig).log_prob(C[..., None]).exp() * beta_pdf * wu).sum(-1)
        pi = torch.sigmoid(p_g[0])
        nll = -torch.log((1 - pi) * full + pi * part + 1e-12).sum()
        prior = (((p_vc - 16.4) / 0.6) ** 2).sum() / 2 + (((p_lw - np.log(140)) / 0.4) ** 2).sum() / 2
        (nll + prior).backward()
        opt.step()
    sync()
    t_fit = time.time() - t0
    corr_vc = float(np.corrcoef(p_vc.detach().cpu(), vc.cpu())[0, 1])
    corr_w = float(np.corrcoef(p_lw.detach().exp().cpu(), W.cpu())[0, 1])
    return {'horses': H, 'runs_per_horse': R, 'eased_share': eased, 'iters': iters, 'seconds_generate': round(t_gen, 2), 'seconds_estimate': round(t_fit, 1),
            'corr_vc_measurement_only': round(corr_vc, 3), 'corr_W_measurement_only': round(corr_w, 3)}


# ------------------------------------------------------------------------------------------------
def main():
    sys.stdout.reconfigure(encoding='utf-8')
    warnings.filterwarnings('ignore', category=RuntimeWarning)
    ap = argparse.ArgumentParser()
    ap.add_argument('what', nargs='?', default='all', choices=['all', 'env', 'svi', 'perm', 'switch', 'ssm', 'b0'])
    ap.add_argument('--quick', action='store_true')
    args = ap.parse_args()
    path = OUT / 'measure.json'
    res = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    t, runs, races = load()
    todo = ['env', 'svi', 'perm', 'switch', 'ssm', 'b0'] if args.what == 'all' else [args.what]
    for what in todo:
        t0 = time.time()
        if what == 'env':
            res['env'] = env(t)
        elif what == 'svi':
            res['svi'] = {'device': str(DEV), 'note': 'PyTorch で 7.3 の模型と guide を直接書いたもの（Pyro 未導入）'}
            for batch in (4096, 16384):
                res['svi'][f'epoch_b{batch}'] = {cat: svi_epoch(t, cat, batch) for cat in CATS}
                print(what, batch, res['svi'][f'epoch_b{batch}'], flush=True)
            res['svi']['converge_S1_b4096'] = svi_converge(t, 'S1', 4096, max_steps=20000 if args.quick else 120000)
        elif what == 'perm':
            res['perm'] = perm(t, n=5 if args.quick else 20)
        elif what == 'switch':
            res['switch'] = switch(t, runs, races)
        elif what == 'ssm':
            res['ssm'] = ssm(runs, races)
        elif what == 'b0':
            res['b0'] = {f'eased_{e}': b0(eased=e, iters=300 if args.quick else 1500) for e in (0.0, 0.3)}
        res.setdefault('wall_seconds', {})[what] = round(time.time() - t0, 1)
        print(what, json.dumps(res[what], ensure_ascii=False, default=str), flush=True)
        path.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


if __name__ == '__main__':
    main()
