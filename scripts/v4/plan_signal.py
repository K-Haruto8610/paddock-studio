"""v4 A3：当日プランの応答シグナル（docs/race-simulator-v4-design.md 7.5、判定は outputs/v4/a_prereg.json の plan_response）。

  python -I scripts/v4/plan_signal.py run [--seeds 42 7] [--steps N] [--draws 1000] [--refit]   -> outputs/v4/a3_signal.json
  python -I scripts/v4/plan_signal.py smoke                                                     -> 小さい試走（確認用）

入力は outputs/v4/transitions.pkl（S0 の seg_to が最初の観測点、過去走のスタイル列）・runs.pkl・races.pkl。DB は読まない。
日付が 20250831 を超える走は読み込み時に捨てる（報告期間は使わない）。

結果変数：レースの最初の観測点の上位 5 頭の並び。併走（通過順表記の () の中）は同順位の群、PL の尤度は群ごとに Breslow の形
  prod_i exp(u_i) / (残りの馬の exp(u) の和)^|群|。f600 を含む点（600m 地点）は t600 の同タイムを同順位の群とする。上位 5 頭に
  掛かる群は群ごと含める（5 頭を超えることがある）。観測されなかった馬（表記の末尾の馬など）は、出走馬としては「残り」に入る。
選択肢の集合：どこかの観測点（角・600m 地点・ゴール）に値のある馬（取消・除外で値のない馬は含まない）。
効用：u_i = ψ(style_i) + Σ_{m,k} θ_{m,k} style_{i,m} comp_{i,k} + a_j + a_h + (s_j + s_h) comp_i^resp
  style = （過去走の最初の観測点の正規化順位、先頭だった割合）の標準化値（欠測は平均で埋め、欠測の指標を ψ に入れる）
  ψ = 1 次・2 次・交差の項 + 欠測の指標（6 項）。comp = （自分より先頭率の高い馬の数、他馬の最大の先頭率、頭数、log 距離、枠）の標準化値
  comp^resp = 1 番目（自分より先頭率の高い馬の数）。全馬共通の項は style との交差でしか入れない（softmax で消えるため）。
推定は Pyro（SVI、AutoNormal、全データのバッチ）。事後の中央値を代入して評価する（plug-in）。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import pyro
import pyro.distributions as dist
from pyro.infer import SVI, Trace_ELBO
from pyro.infer.autoguide import AutoNormal, init_to_median
from pyro.optim import ClippedAdam
from scipy.stats import spearmanr, chi2

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / 'outputs' / 'v4'
FIT_DIR = OUT / 'a3_fits_run2'
PREREG = json.loads((OUT / 'a_prereg.json').read_text(encoding='utf-8'))
W = PREREG['windows']
FIT_END = W['public_fit_end']                       # '20250601'
P1, P2, SEL = W['P1'], W['P2'], W['selection']
SEEDS = W['seeds']
LEADER_FLOOR = 1e-3                                 # leader_definition（登録済み）
N_BOOT = 2000                                       # R1 の区間（登録済み）
TOPK = 5
CHECK_EVERY, ELBO_WINDOW, ELBO_PARTICLES = 1000, 5000, 4   # 判断 7 の停止則（1,000 ステップごと、5,000 ステップの窓）
NPSI, NSTYLE, NCOMP = 6, 2, 5
import os
DEV = torch.device(os.environ.get('A3_DEVICE') or ('cuda' if torch.cuda.is_available() else 'cpu'))
MIN_JOCKEY_RIDES = 200                              # C1 と同じ（A3 では未登録。TODO として報告）
MIN_HORSE_RIDES = 4                                 # 未登録（TODO として報告）


# ------------------------------------------------------------------------------------------------ データ
def build_dataset(max_date=SEL[1]):
    """選択肢の集合の馬（走）の表。1 行 ＝ 1 走。列：race, umaban, horse, jockey, date, waku, distance, field, lead, frank, nfirst,
    key（最初の観測点の群の番号 0..4、上位 5 頭に入らない馬は -1）、pos（群の先頭の位置 ＝ それより前の群の馬の数）、kind。"""
    t = pd.read_pickle(OUT / 'transitions.pkl')
    runs = pd.read_pickle(OUT / 'runs.pkl')
    kind = t[t.seg_cat == 'S0'].groupby('RACE_CODE').seg_to.first()
    attr = t.sort_values('seg_no').drop_duplicates('ride_id')[
        ['RACE_CODE', 'UMABAN', 'horse', 'jockey', 'date', 'waku', 'distance', 'field', 'past_lead_rate', 'past_first_rank',
         'past_first_n']].rename(columns={'RACE_CODE': 'race', 'UMABAN': 'umaban', 'past_lead_rate': 'lead',
                                          'past_first_rank': 'frank', 'past_first_n': 'nfirst'})
    del t
    runs = runs[runs.date <= max_date]
    obs = runs[['c1_order', 'c2_order', 'c3_order', 'c4_order', 't600', 'fin', 'soha', 'finish_gap', 'r1', 'r2', 'r3', 'r4']].notna().any(axis=1)
    r = runs[obs].copy()
    r['kind'] = r.RACE_CODE.map(kind)
    n_obs = len(r)
    r = r[r.kind.notna()]
    r = r.rename(columns={'RACE_CODE': 'race', 'UMABAN': 'umaban'})
    # 最初の観測点の群：角の点は 表記の中の並び − 併走記号の累積数（併走群は同じ値）、600m 地点を含む点は t600 の同タイム
    is600 = r.kind.str.contains('f600')
    unit = pd.Series(np.nan, index=r.index)
    for c in (1, 2, 3, 4):
        m = (r.kind == f'c{c}')
        unit[m] = (r[f'c{c}_order'] - r[f'c{c}_ab'])[m]
    t6 = r.t600.where(is600)
    unit[is600] = t6[is600].groupby(r.race[is600]).rank(method='dense') - 1
    r['unit'] = unit
    pos = unit.groupby(r.race).rank(method='min') - 1
    r['pos'] = pos
    r['key'] = np.where(unit.notna() & (pos < TOPK), unit, -1).astype(int)
    r = r[['race', 'umaban', 'horse', 'jockey', 'kind', 'key', 'pos']].merge(attr.drop(columns=['horse', 'jockey']), on=['race', 'umaban'], how='left')
    r['jockey'] = r.jockey.astype(str)
    no_attr = r.date.isna()
    info = {'rides_with_observation': int(n_obs), 'rides_in_races_without_first_point': int(n_obs - runs[obs].RACE_CODE.isin(kind.index).sum()),
            'rides_dropped_no_transitions_row': int(no_attr.sum())}
    r = r[~no_attr].reset_index(drop=True)
    # 先頭の群（key == 0）が観測されないレースは除く
    has = r.groupby('race').key.transform(lambda k: (k == 0).any())
    info['races_dropped_no_leader_group'] = int(r.race[~has].nunique())
    r = r[has].reset_index(drop=True)
    r['pos'] = r.pos.fillna(-1)
    r = r.sort_values(['race', 'umaban']).reset_index(drop=True)
    info['races'] = int(r.race.nunique())
    info['rides'] = int(len(r))
    info['first_point_kinds'] = r.groupby('race').kind.first().value_counts().to_dict()
    info['group_sizes_top'] = {int(k): int(v) for k, v in r[r.key >= 0].groupby(['race', 'key']).size().value_counts().sort_index().items()}
    info['top_set_size'] = {int(k): int(v) for k, v in (r.key >= 0).groupby(r.race).sum().value_counts().sort_index().items()}
    return r, info


def window(df, lo, hi=None):
    m = df.date >= lo
    if hi is not None:
        m &= df.date <= hi
    return df[m]


class Arr:
    """レースごとに詰めた配列 [R, N]。"""

    def __init__(self, df):
        df = df.sort_values(['race', 'umaban'])
        codes, first = np.unique(df.race.to_numpy(), return_index=True)
        self.codes = codes
        self.R = len(codes)
        ridx = np.repeat(np.arange(self.R), np.diff(np.append(first, len(df))))
        cidx = np.arange(len(df)) - np.repeat(first, np.diff(np.append(first, len(df))))
        self.N = int(cidx.max()) + 1
        self.mask = np.zeros((self.R, self.N), bool)
        self.mask[ridx, cidx] = True

        def put(col, fill, dtype=float):
            a = np.full((self.R, self.N), fill, dtype)
            a[ridx, cidx] = df[col].to_numpy()
            return a
        self.lead, self.frank, self.nfirst = put('lead', np.nan), put('frank', np.nan), put('nfirst', 0.0)
        self.waku, self.distance, self.field = put('waku', 0.0), put('distance', 0.0), put('field', 0.0)
        self.key = put('key', -1, int)
        self.pos = put('pos', -1.0)
        self.jockey = np.full((self.R, self.N), '', object)
        self.jockey[ridx, cidx] = df.jockey.to_numpy()
        self.horse = np.full((self.R, self.N), '', object)
        self.horse[ridx, cidx] = df.horse.to_numpy()
        self.date = df.groupby('race').date.first().reindex(codes).to_numpy()


def fit_scales(a):
    m = a.mask
    lead_ok = m & (a.nfirst > 0) & ~np.isnan(a.lead)
    rank_ok = m & (a.nfirst > 0) & ~np.isnan(a.frank)
    sc = {'lead_mean': float(a.lead[lead_ok].mean()), 'lead_sd': float(a.lead[lead_ok].std()),
          'rank_mean': float(a.frank[rank_ok].mean()), 'rank_sd': float(a.frank[rank_ok].std())}
    comp = raw_comps(a, sc)
    sc['comp_mean'] = [float(comp[..., k][m].mean()) for k in range(NCOMP)]
    sc['comp_sd'] = [float(comp[..., k][m].std()) for k in range(NCOMP)]
    return sc


def raw_comps(a, sc):
    m = a.mask
    lead = np.where((a.nfirst > 0) & ~np.isnan(a.lead), a.lead, sc['lead_mean'])
    lf = np.where(m, lead, -np.inf)
    higher = (lf[:, None, :] > lf[:, :, None]).sum(2).astype(float)
    srt = -np.sort(-lf, axis=1)
    s1, s2 = srt[:, 0:1], srt[:, 1:2]
    others_max = np.where(lf == s1, s2, s1)
    others_max = np.where(np.isfinite(others_max), others_max, sc['lead_mean'])
    return np.stack([higher, others_max, a.field, np.log(np.maximum(a.distance, 1.0)), a.waku], -1)


def features(a, sc):
    """（psi の説明変数 [R,N,6]、style [R,N,2]、comp [R,N,5]）"""
    miss = (a.nfirst <= 0) | np.isnan(a.lead) | np.isnan(a.frank)
    zl = np.where(miss, 0.0, (a.lead - sc['lead_mean']) / sc['lead_sd'])
    zr = np.where(miss, 0.0, (a.frank - sc['rank_mean']) / sc['rank_sd'])
    zl = np.nan_to_num(zl)
    zr = np.nan_to_num(zr)
    psi = np.stack([zl, zr, zl ** 2, zr ** 2, zl * zr, miss.astype(float)], -1)
    comp = (raw_comps(a, sc) - np.array(sc['comp_mean'])) / np.array(sc['comp_sd'])
    style = np.stack([zl, zr], -1)
    return psi, style, comp


def vocab_of(arr_list, attr):
    ids = sorted({x for a in arr_list for x in np.unique(getattr(a, attr)[a.mask])})
    return {k: i for i, k in enumerate(ids)}


def tensorize(a, sc, vj, vh):
    psi, style, comp = features(a, sc)
    J, H = len(vj), len(vh)
    jidx = np.where(a.mask, np.vectorize(lambda x: vj.get(x, J), otypes=[int])(a.jockey), J)
    hidx = np.where(a.mask, np.vectorize(lambda x: vh.get(x, H), otypes=[int])(a.horse), H)
    f = lambda x, dt=torch.float32: torch.as_tensor(np.asarray(x), dtype=dt, device=DEV)
    return {'psi': f(psi), 'style': f(style), 'comp': f(comp), 'jidx': f(jidx, torch.long), 'hidx': f(hidx, torch.long),
            'mask': f(a.mask, torch.bool), 'key': f(a.key, torch.long), 'pos': f(a.pos), 'J': J, 'H': H}


# ------------------------------------------------------------------------------------------------ Plackett–Luce（Breslow）
def utility(T, P):
    """P：w[6], theta[2,5], a_j[J], a_h[H], s_j[J], s_h[H]（テンソル）。未知の騎手・馬（索引 J・H）は効果 0。"""
    z = lambda v: torch.cat([v, v.new_zeros(1)])
    u = T['psi'] @ P['w']
    u = u + torch.einsum('rnm,mk,rnk->rn', T['style'], P['theta'], T['comp'])
    u = u + z(P['a_j'])[T['jidx']] + z(P['a_h'])[T['hidx']]
    u = u + (z(P['s_j'])[T['jidx']] + z(P['s_h'])[T['hidx']]) * T['comp'][..., 0]
    return u


def pl_loglik(u, key, mask):
    """レースごとの上位 5 頭の並びの対数尤度（群は Breslow）。u：[R,N]。"""
    ll = (u * (key >= 0)).sum(1)
    ninf = torch.full_like(u, float('-inf'))
    for k in range(TOPK):
        M = mask & ((key >= k) | (key == -1))
        mk = (key == k).sum(1)
        D = torch.logsumexp(torch.where(M, u, ninf), 1)
        ll = ll - torch.where(mk > 0, mk * D, torch.zeros_like(D))
    return ll


def pl_grad_hess(u, key, mask):
    """u に関する対数尤度の勾配と、ヘッセ行列の対角（レース内で 1 頭ずつ）。"""
    ninf = torch.full_like(u, float('-inf'))
    grad = (key >= 0).to(u.dtype)
    hess = torch.zeros_like(u)
    for k in range(TOPK):
        M = mask & ((key >= k) | (key == -1))
        mk = (key == k).sum(1, keepdim=True).to(u.dtype)
        D = torch.logsumexp(torch.where(M, u, ninf), 1, keepdim=True)
        p = torch.where(M & (mk > 0), torch.exp(u - D), torch.zeros_like(u))
        grad = grad - mk * p
        hess = hess - mk * p * (1 - p)
    return torch.where(mask, grad, torch.zeros_like(u)), torch.where(mask, hess, torch.zeros_like(u))


def evaluate(u, T):
    """レースごとの：対数尤度、先頭馬の確率の対数損失、的中、上位 3 頭の一致数。"""
    mask, key = T['mask'], T['key']
    um = torch.where(mask, u, torch.full_like(u, float('-inf')))
    ll = pl_loglik(u, key, mask)
    p = torch.softmax(um, 1)
    p = torch.where(mask, p.clamp_min(LEADER_FLOOR), torch.zeros_like(p))
    p = p / p.sum(1, keepdim=True)
    pset = (p * (key == 0)).sum(1)
    logloss = -torch.log(pset)
    best = um.argmax(1)
    hit = (key.gather(1, best[:, None])[:, 0] == 0).float()
    top3 = um.topk(3, 1).indices
    actual3 = (key >= 0) & (T['pos'] < 3)
    match = actual3.gather(1, top3).float().sum(1)
    return {'ll': ll, 'logloss': logloss, 'hit': hit, 'top3': match}


# ------------------------------------------------------------------------------------------------ Pyro
def fit_pyro(T, null, seed, steps, lr=0.02, log=None):
    J, H = T['J'], T['H']
    f32 = lambda x: torch.tensor(x, dtype=torch.float32, device=DEV)

    def model():
        w = pyro.sample('w', dist.Normal(f32(0.), f32(2.)).expand([NPSI]).to_event(1))
        tau_j = pyro.sample('tau_j', dist.HalfNormal(f32(1.)))
        tau_h = pyro.sample('tau_h', dist.HalfNormal(f32(1.)))
        zj = pyro.sample('zj', dist.Normal(f32(0.), f32(1.)).expand([J]).to_event(1))
        zh = pyro.sample('zh', dist.Normal(f32(0.), f32(1.)).expand([H]).to_event(1))
        if null:
            theta = torch.zeros(NSTYLE, NCOMP, device=DEV)
            s_j, s_h = torch.zeros(J, device=DEV), torch.zeros(H, device=DEV)
        else:
            theta = pyro.sample('theta', dist.Normal(f32(0.), f32(1.)).expand([NSTYLE, NCOMP]).to_event(2))
            sg_j = pyro.sample('sig_sj', dist.HalfNormal(f32(0.5)))
            sg_h = pyro.sample('sig_sh', dist.HalfNormal(f32(0.5)))
            s_j = sg_j * pyro.sample('zsj', dist.Normal(f32(0.), f32(1.)).expand([J]).to_event(1))
            s_h = sg_h * pyro.sample('zsh', dist.Normal(f32(0.), f32(1.)).expand([H]).to_event(1))
        P = {'w': w, 'theta': theta, 'a_j': tau_j * zj, 'a_h': tau_h * zh, 's_j': s_j, 's_h': s_h}
        pyro.factor('pl', pl_loglik(utility(T, P), T['key'], T['mask']).sum())

    pyro.clear_param_store()
    pyro.set_rng_seed(seed)
    guide = AutoNormal(model, init_loc_fn=init_to_median(num_samples=15), init_scale=0.05)
    svi = SVI(model, guide, ClippedAdam({'lr': lr, 'lrd': 0.05 ** (1.0 / steps)}), Trace_ELBO())
    losses = []
    evaler = Trace_ELBO(num_particles=ELBO_PARTICLES)
    ck = []                     # チェックポイントごとの記録
    prev = None
    stop = {'reason': 'cap', 'step': steps}
    for i in range(steps):
        losses.append(svi.step())
        n = i + 1
        if n % CHECK_EVERY:
            continue
        # 固定した guide の標本（乱数を固定）での全データの ELBO（損失 ＝ −ELBO）
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(12345)
            elbo = -float(evaler.loss(model, guide))
        with torch.no_grad():
            m = {k: v.detach().cpu().numpy() for k, v in guide.median().items()}
        cur = {'step': n, 'elbo': elbo, 'a_j': float(m['tau_j']) * m['zj'],
               'scales': {'tau_j': float(m['tau_j']), 'tau_h': float(m['tau_h'])}}
        if not null:
            cur['scales'].update({'sig_sj': float(m['sig_sj']), 'sig_sh': float(m['sig_sh'])})
            cur['theta_norm'] = float(np.linalg.norm(m['theta']))
        info = {'step': n, 'elbo': elbo}
        if prev is not None:
            info['rank_corr_a_j'] = float(spearmanr(cur['a_j'], prev['a_j']).statistic)
            info['rel_change'] = {k: abs(v - prev['scales'][k]) / max(abs(prev['scales'][k]), 1e-12) for k, v in cur['scales'].items()}
            if not null:
                info['rel_change']['theta_norm'] = abs(cur['theta_norm'] - prev['theta_norm']) / max(prev['theta_norm'], 1e-12)
        back = [c for c in ck if c['step'] == n - ELBO_WINDOW]
        if back:
            info['elbo_rel_change_window'] = abs(elbo - back[0]['elbo']) / abs(elbo)
        ck.append(info)
        if log:
            print(f'  step {n} loss {np.mean(losses[-200:]):.1f} fixed-sample ELBO {elbo:.1f} ' +
                  ' '.join(f'{k}={v:.4g}' for k, v in info.items() if k not in ('step', 'elbo', 'rel_change')) +
                  ' ' + ' '.join(f'd{k}={v:.3g}' for k, v in info.get('rel_change', {}).items()), file=log, flush=True)
        ok = ('elbo_rel_change_window' in info and info['elbo_rel_change_window'] < 1e-3 and info.get('rank_corr_a_j', 0) >= 0.995
              and all(v < 0.01 for v in info['rel_change'].values()))
        prev = cur
        if ok:
            stop = {'reason': 'rule', 'step': n}
            break
    steps = stop['step']
    med = guide.median()
    q = guide.quantiles([0.025, 0.5, 0.975])
    P = {k: v.detach().cpu().numpy() for k, v in med.items()}
    Q = {k: [float(x) for x in v.detach().cpu().numpy().reshape(-1)[:3]] if v.numel() == 3 else None for k, v in q.items()}
    sd = {k: v.detach().cpu().numpy() for k, v in guide.scale.items()} if hasattr(guide, 'scale') else {}
    out = {'w': P['w'], 'theta': P['theta'] if not null else np.zeros((NSTYLE, NCOMP), np.float32),
           'tau_j': float(P['tau_j']), 'tau_h': float(P['tau_h']),
           'a_j': float(P['tau_j']) * P['zj'], 'a_h': float(P['tau_h']) * P['zh']}
    if null:
        out['s_j'], out['s_h'], out['sig_sj'], out['sig_sh'] = np.zeros(J, np.float32), np.zeros(H, np.float32), 0.0, 0.0
    else:
        out['sig_sj'], out['sig_sh'] = float(P['sig_sj']), float(P['sig_sh'])
        out['s_j'], out['s_h'] = out['sig_sj'] * P['zsj'], out['sig_sh'] * P['zsh']
    out['quantiles'] = {k: v for k, v in Q.items() if v is not None}
    out['loss_first'], out['loss_last'] = float(np.mean(losses[:100])), float(np.mean(losses[-200:]))
    out['loss_tail_range'] = [float(np.min(losses[-1000:])), float(np.max(losses[-1000:]))]
    out['steps'] = steps
    out['stop'] = stop
    out['final_elbo'] = ck[-1]['elbo'] if ck else float('nan')
    out['checkpoints'] = ck
    return out


def to_P(par):
    return {k: torch.as_tensor(np.asarray(par[k]), dtype=torch.float32, device=DEV) for k in ('w', 'theta', 'a_j', 'a_h', 's_j', 's_h')}


class Fit:
    """推定の結果と、その尺度・語彙。pickle に保存する。"""

    def __init__(self, par, sc, vj, vh, meta):
        self.par, self.sc, self.vj, self.vh, self.meta = par, sc, vj, vh, meta

    def utilities(self, arr):
        T = tensorize(arr, self.sc, self.vj, self.vh)
        return utility(T, to_P(self.par)), T




def load_pickle(path):
    """__main__.Fit で保存された古い pickle も読む。"""
    import pickle

    class U(pickle.Unpickler):
        def find_class(self, module, name):
            return Fit if name == 'Fit' else super().find_class(module, name)
    with open(path, 'rb') as f:
        return U(f).load()


def get_fit(name, seed, train_arr, null, steps, refit, log):
    FIT_DIR.mkdir(parents=True, exist_ok=True)
    path = FIT_DIR / f'{name}_seed{seed}.pkl'
    if path.exists() and not refit:
        return load_pickle(path)
    sc = fit_scales(train_arr)
    vj, vh = vocab_of([train_arr], 'jockey'), vocab_of([train_arr], 'horse')
    T = tensorize(train_arr, sc, vj, vh)
    t0 = time.time()
    par = fit_pyro(T, null, seed, steps, log=log)
    meta = {'name': name, 'seed': seed, 'null': null, 'seconds': time.time() - t0, 'races': int(train_arr.R), 'jockeys': len(vj), 'horses': len(vh),
            'max_source_date': str(train_arr.date.max()), 'min_date': str(train_arr.date.min())}
    fit = Fit(par, sc, vj, vh, meta)
    pd.to_pickle(fit, path)
    del T
    torch.cuda.empty_cache()
    return fit


# ------------------------------------------------------------------------------------------------ フェーズ C 用：出走馬全体 → 最初の観測点の順位の分布（9.1）
class PlanModel:
    """A3 の PL。field は 1 レース分の DataFrame（列：horse, jockey, waku, distance, field, lead, frank, nfirst。lead・frank・nfirst は
    その馬の過去走だけから作ったもの）。fit は公開系で推定した Fit（既定は null=False）。"""

    def __init__(self, fit):
        self.fit = fit

    @classmethod
    def load(cls, path):
        o = load_pickle(path)
        return cls(o['full'] if isinstance(o, dict) else o)

    def utilities(self, field):
        d = field.copy()
        d['race'], d['umaban'] = 'X', np.arange(len(d))
        d['key'], d['pos'], d['date'] = -1, -1.0, '99999999'
        u, T = self.fit.utilities(Arr(d))
        return u[0, :len(field)]

    def first_choice_probs(self, field):
        return torch.softmax(self.utilities(field), 0).cpu().numpy()

    def sample_orders(self, field, n, k=TOPK, seed=None):
        """PL（Gumbel の上位 k）で最初の観測点の並びを n 回引く。返り値は [n, k] の馬の位置（field の行）。"""
        u = self.utilities(field)
        g = torch.Generator(device=u.device)
        if seed is not None:
            g.manual_seed(seed)
        gum = -torch.log(-torch.log(torch.rand(n, len(u), generator=g, device=u.device).clamp(1e-12, 1 - 1e-12)))
        return (u[None] + gum).topk(min(k, len(u)), 1).indices.cpu().numpy()

    def order_logprob(self, field, order):
        """order：馬の位置の並び（群なし）の対数確率。"""
        u = self.utilities(field)
        lp, rest = 0.0, torch.ones(len(u), dtype=torch.bool, device=u.device)
        for i in order:
            lp = lp + u[i] - torch.logsumexp(u[rest], 0)
            rest[i] = False
        return float(lp)


# ------------------------------------------------------------------------------------------------ (a) 選定期間
def paired_boot(d, rng, n=N_BOOT):
    idx = rng.integers(0, len(d), size=(n, len(d)))
    m = d[idx].mean(1)
    return [float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))]


def part_a(full, null, arr_sel, seed):
    rng = np.random.default_rng(seed)
    uf, T = full.utilities(arr_sel)
    un, _ = null.utilities(arr_sel)
    ef, en = evaluate(uf, T), evaluate(un, T)
    ef = {k: v.detach().cpu().numpy() for k, v in ef.items()}
    en = {k: v.detach().cpu().numpy() for k, v in en.items()}
    res = {'races': int(arr_sel.R)}
    d = ef['ll'] - en['ll']
    res['loglik'] = {'model_total': float(ef['ll'].sum()), 'null_total': float(en['ll'].sum()), 'diff_total': float(d.sum()),
                     'diff_per_race': float(d.mean()), 'boot95_per_race': paired_boot(d, rng), 'boot_n': N_BOOT,
                     'se_per_race': float(d.std(ddof=1) / np.sqrt(len(d)))}
    dl = en['logloss'] - ef['logloss']
    res['leader_logloss'] = {'model': float(ef['logloss'].mean()), 'null': float(en['logloss'].mean()), 'improvement': float(dl.mean()),
                             'boot95': paired_boot(dl, rng)}
    dh = ef['hit'] - en['hit']
    res['leader_hit'] = {'model': float(ef['hit'].mean()), 'null': float(en['hit'].mean()), 'improvement': float(dh.mean()),
                         'boot95': paired_boot(dh, rng)}
    d3 = ef['top3'] - en['top3']
    res['top3_match'] = {'model': float(ef['top3'].mean()), 'null': float(en['top3'].mean()), 'improvement': float(d3.mean()),
                         'boot95': paired_boot(d3, rng)}
    res['R1'] = bool(d.sum() > 0 and res['loglik']['boot95_per_race'][0] > 0)
    res['R2'] = bool(dl.mean() > 0 and dh.mean() > 0)
    return res


# ------------------------------------------------------------------------------------------------ 選定期間より前のスコア統計量
def score_stats(null, arr_train):
    """帰無モデル（公開系）の推定値での、θ の効率的スコア統計量（ψ の 6 係数を局所の妨害母数として射影、レース単位の外積で分散）と、
    s の分散成分のスコア（騎手・馬ごとの U_g² − I_g の標準化和）。a_j・a_h の推定による自由度の目減りは扱わない。"""
    u, T = null.utilities(arr_train)
    grad, hess = pl_grad_hess(u, T['key'], T['mask'])
    feat_t = torch.einsum('rnm,rnk->rnmk', T['style'], T['comp']).reshape(*u.shape, -1)
    g_t = (grad[..., None] * feat_t).sum(1).double()
    g_w = (grad[..., None] * T['psi']).sum(1).double()
    g = torch.cat([g_t, g_w], 1)
    S = g.sum(0)
    V = g.T @ g
    k = g_t.shape[1]
    Vtt, Vtw, Vww = V[:k, :k], V[:k, k:], V[k:, k:]
    St = S[:k] - Vtw @ torch.linalg.solve(Vww, S[k:])
    Vc = Vtt - Vtw @ torch.linalg.solve(Vww, Vtw.T)
    stat = float(St @ torch.linalg.solve(Vc, St))
    out = {'theta_score_stat': stat, 'df': int(k), 'p_value': float(chi2.sf(stat, k)), 'n_races': int(arr_train.R)}
    c = T['comp'][..., 0]
    for name, idx, n in (('jockey', T['jidx'], T['J']), ('horse', T['hidx'], T['H'])):
        U = torch.zeros(n + 1, device=DEV, dtype=torch.double).index_add_(0, idx[T['mask']], (c * grad)[T['mask']].double())
        I = torch.zeros(n + 1, device=DEV, dtype=torch.double).index_add_(0, idx[T['mask']], (c * c * (-hess))[T['mask']].double())
        U, I = U[:n], I[:n]
        out[f's_variance_score_z_{name}'] = float(((U ** 2 - I).sum()) / torch.sqrt(2 * (I ** 2).sum()))
    return out


# ------------------------------------------------------------------------------------------------ (b) s の再現性
def onestep(u, T, gname, prior_var, key=None):
    """帰無モデルの u から、s_g の 1 ステップのリッジ推定（スコア ÷（情報 + 1/事前分散））。"""
    key = T['key'] if key is None else key
    grad, hess = pl_grad_hess(u, key, T['mask'])
    idx, n = (T['jidx'], T['J']) if gname == 'jockey' else (T['hidx'], T['H'])
    c = T['comp'][..., 0]
    m = T['mask']
    U = torch.zeros(n + 1, device=DEV, dtype=torch.double).index_add_(0, idx[m], (c * grad)[m].double())[:n]
    I = torch.zeros(n + 1, device=DEV, dtype=torch.double).index_add_(0, idx[m], (c * c * (-hess))[m].double())[:n]
    return U / (I + 1.0 / prior_var)


def sample_key(u, T, gen):
    """帰無モデルの PL から上位 5 頭の並び（群なし）を引き、key を作る。"""
    mask = T['mask']
    gum = -torch.log(-torch.log(torch.rand(u.shape, generator=gen, device=u.device).clamp(1e-12, 1 - 1e-12)))
    g = torch.where(mask, u + gum, torch.full_like(u, float('-inf')))
    top = g.topk(TOPK, 1)
    valid = torch.isfinite(top.values)
    key = torch.full(u.shape, -1, dtype=torch.long, device=u.device)
    rr = torch.arange(u.shape[0], device=u.device)[:, None].expand_as(top.indices)
    kk = torch.arange(TOPK, device=u.device)[None].expand_as(top.indices)
    key[rr[valid], top.indices[valid]] = kk[valid]
    return key


def stop_info(fit):
    return {'steps': fit.par['steps'], 'stop_reason': fit.par['stop']['reason'], 'final_elbo': fit.par['final_elbo'],
            'checkpoints': fit.par['checkpoints'], 'seconds': fit.meta['seconds']}


def nesting(full, null, arr):
    uf, T = full.utilities(arr)
    un, _ = null.utilities(arr)
    m, n = float(pl_loglik(uf, T['key'], T['mask']).mean()), float(pl_loglik(un, T['key'], T['mask']).mean())
    return {'model_per_race': m, 'null_per_race': n, 'pass': bool(m >= n)}


def part_b(arr1, arr2, seed, steps, draws, refit, log):
    out = {}
    fits = {}
    for per, arr in (('P1', arr1), ('P2', arr2)):
        full = get_fit(f'{per}_full', seed, arr, False, steps, refit, log)
        null = get_fit(f'{per}_null', seed, arr, True, steps, refit, log)
        fits[per] = (full, null, arr)
        out[f'{per}_fit'] = {'races': int(arr.R), 'jockeys': len(full.vj), 'horses': len(full.vh), 'sig_sj': full.par['sig_sj'],
                             'sig_sh': full.par['sig_sh'], 'quantiles': full.par['quantiles'], 'seconds_full': full.meta['seconds'],
                             'seconds_null': null.meta['seconds'], 'max_source_date': full.meta['max_source_date'],
                             'loss_last_full': full.par['loss_last'], 'loss_last_null': null.par['loss_last'],
                             'stop_full': stop_info(full), 'stop_null': stop_info(null), 'nesting_check_training': nesting(full, null, arr)}
    gen = torch.Generator(device=DEV)
    gen.manual_seed(seed)
    for gname, minr in (('jockey', MIN_JOCKEY_RIDES), ('horse', MIN_HORSE_RIDES)):
        cnt = []
        for per in ('P1', 'P2'):
            a = fits[per][2]
            ids, c = np.unique(getattr(a, gname)[a.mask], return_counts=True)
            cnt.append(dict(zip(ids, c)))
        elig = sorted(k for k in cnt[0] if cnt[0][k] >= minr and cnt[1].get(k, 0) >= minr)
        res = {'min_rides': minr, 'n_eligible': len(elig)}
        # Pyro の推定（全模型、期間内の尺度）の s の事後中央値
        sv = []
        for per in ('P1', 'P2'):
            full = fits[per][0]
            voc, s = (full.vj, full.par['s_j']) if gname == 'jockey' else (full.vh, full.par['s_h'])
            sv.append(np.array([s[voc[k]] for k in elig]))
        res['pyro_spearman'] = float(spearmanr(sv[0], sv[1]).statistic) if len(elig) > 2 else None
        # スコア基準の 1 ステップ推定：実データ
        st, ctx = [], []
        for per in ('P1', 'P2'):
            full, null, arr = fits[per]
            u, T = null.utilities(arr)
            pv = (full.par['sig_sj'] if gname == 'jockey' else full.par['sig_sh']) ** 2
            pv = max(pv, 1e-4)
            voc = null.vj if gname == 'jockey' else null.vh
            sel = torch.as_tensor([voc[k] for k in elig], device=DEV)
            ctx.append((u, T, pv, sel))
            st.append(onestep(u, T, gname, pv)[sel].cpu().numpy())
        res['onestep_prior_sd'] = [float(np.sqrt(c[2])) for c in ctx]
        obs = float(spearmanr(st[0], st[1]).statistic) if len(elig) > 2 else float('nan')
        res['onestep_spearman'] = obs
        # スコア基準のパラメトリックブートストラップ（帰無モデルの再推定なし）
        t0 = time.time()
        null_r = np.empty(draws)
        for b in range(draws):
            ss = []
            for u, T, pv, sel in ctx:
                key = sample_key(u, T, gen)
                ss.append(onestep(u, T, gname, pv, key)[sel])
            null_r[b] = spearmanr(ss[0].cpu().numpy(), ss[1].cpu().numpy()).statistic
        res['bootstrap'] = {'draws': draws, 'refit': False, 'seconds': time.time() - t0, 'null_mean': float(np.mean(null_r)),
                            'null_sd': float(np.std(null_r)), 'null_q95': float(np.percentile(null_r, 95)),
                            'null_q99': float(np.percentile(null_r, 99)),
                            'p_onestep': float((1 + (null_r >= obs).sum()) / (draws + 1)),
                            'p_pyro_vs_same_null': float((1 + (null_r >= res['pyro_spearman']).sum()) / (draws + 1)) if res['pyro_spearman'] is not None else None}
        out[f's_spearman_{gname}'] = res
    return out


# ------------------------------------------------------------------------------------------------ 実行
def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return o


def add_rules(res):
    sel = {s: res['seeds'][s]['selection'] for s in res['seeds']}
    res['rules'] = {'R1': {s: sel[s]['R1'] for s in sel}, 'R1_all_seeds': all(sel[s]['R1'] for s in sel),
                    'R2': {s: sel[s]['R2'] for s in sel}, 'R2_all_seeds': all(sel[s]['R2'] for s in sel)}
    res['rules']['response_present_R1_and_R2'] = res['rules']['R1_all_seeds'] and res['rules']['R2_all_seeds']


def merge(seeds):
    parts = [json.loads((OUT / f'a3_signal_seed{s}.json').read_text(encoding='utf-8')) for s in seeds]
    res = parts[0]
    seeds_all = {}
    for p in parts:
        seeds_all.update(p['seeds'])
    res['seeds'] = {}
    for p in [{'seeds': seeds_all}]:
        res['seeds'].update(p['seeds'])
    res['seconds_total'] = {str(s): p['seconds_total'] for s, p in zip(seeds, parts)}
    add_rules(res)
    (OUT / 'a3_signal.json').write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding='utf-8')
    print(res['rules'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'smoke', 'merge', 'diag'])
    ap.add_argument('--seeds', type=int, nargs='+', default=SEEDS)
    ap.add_argument('--steps', type=int, default=20000)   # 上限（cap）
    ap.add_argument('--draws', type=int, default=1000)
    ap.add_argument('--refit', action='store_true')
    ap.add_argument('--out', default=None)
    args = ap.parse_args()
    if args.cmd == 'merge':
        merge(args.seeds)
        return
    if args.cmd == 'diag':   # 登録外の確認：公開系の推定だけを別のシードで回し、選定期間の (a) だけを出す（判定に使わない）
        df, _ = build_dataset()
        a_pub, a_sel = Arr(window(df, '00000000', '20250531')), Arr(window(df, SEL[0], SEL[1]))
        out = {}
        for seed in args.seeds:
            full = get_fit('public_full', seed, a_pub, False, args.steps, args.refit, sys.stdout)
            null = get_fit('public_null', seed, a_pub, True, args.steps, args.refit, sys.stdout)
            out[str(seed)] = part_a(full, null, a_sel, seed)
            print(seed, out[str(seed)]['loglik'], flush=True)
        (OUT / f'a3_diag_seeds_{"_".join(map(str, args.seeds))}.json').write_text(json.dumps(jsonable(out), indent=1), encoding='utf-8')
        return
    if args.out is None:
        args.out = str(OUT / ('a3_signal.json' if len(args.seeds) > 1 else f'a3_signal_seed{args.seeds[0]}.json'))
    (OUT / 'logs').mkdir(exist_ok=True)
    log = sys.stdout
    t00 = time.time()
    df, info = build_dataset()
    print('dataset', {k: v for k, v in info.items() if k != 'first_point_kinds'}, flush=True)
    train = window(df, '00000000', '20250531')
    a_pub = Arr(train)
    a_sel = Arr(window(df, SEL[0], SEL[1]))
    a_p1, a_p2 = Arr(window(df, P1[0], P1[1])), Arr(window(df, P2[0], P2[1]))
    if args.cmd == 'smoke':
        global FIT_DIR
        FIT_DIR = OUT / 'a3_fits_smoke'
        args.steps, args.draws = 300, 20
    res = {'title': 'v4 A3 plan-response signal', 'prereg': 'outputs/v4/a_prereg.json (plan_response)', 'dataset': info,
           'fit_end': FIT_END, 'max_source_date_train': str(a_pub.date.max()), 'max_source_date_eval': str(a_sel.date.max()),
           'windows': {'public_fit': ['', '20250531'], 'P1': P1, 'P2': P2, 'selection': SEL}, 'report_window_used': False,
           'steps': args.steps, 'device': str(DEV), 'seeds': {}, 'races': {'public_train': int(a_pub.R), 'selection': int(a_sel.R),
                                                                              'P1': int(a_p1.R), 'P2': int(a_p2.R)}}
    for seed in args.seeds:
        t0 = time.time()
        print(f'=== seed {seed}', flush=True)
        full = get_fit('public_full', seed, a_pub, False, args.steps, args.refit, log)
        null = get_fit('public_null', seed, a_pub, True, args.steps, args.refit, log)
        r = {'fit': {'seconds_full': full.meta['seconds'], 'seconds_null': null.meta['seconds'], 'races': full.meta['races'],
                     'jockeys': full.meta['jockeys'], 'horses': full.meta['horses'], 'max_source_date': full.meta['max_source_date'],
                     'loss_first_last_full': [full.par['loss_first'], full.par['loss_last']],
                     'loss_first_last_null': [null.par['loss_first'], null.par['loss_last']],
                     'loss_tail_range_full': full.par['loss_tail_range'], 'loss_tail_range_null': null.par['loss_tail_range']},
             'parameters': {'w': full.par['w'], 'theta': full.par['theta'], 'tau_j': full.par['tau_j'], 'tau_h': full.par['tau_h'],
                            'sig_sj': full.par['sig_sj'], 'sig_sh': full.par['sig_sh'], 'posterior_quantiles': full.par['quantiles'],
                            'null_w': null.par['w'], 'null_tau_j': null.par['tau_j'], 'null_tau_h': null.par['tau_h']}}
        r['stop_full'], r['stop_null'] = stop_info(full), stop_info(null)
        r['selection'] = part_a(full, null, a_sel, seed)
        r['score_before_selection'] = score_stats(null, a_pub)
        # 訓練期間の尤度（参考：過学習の確認）
        uf, T = full.utilities(a_pub)
        un, _ = null.utilities(a_pub)
        r['train_loglik_per_race'] = {'model': float(pl_loglik(uf, T['key'], T['mask']).mean()), 'null': float(pl_loglik(un, T['key'], T['mask']).mean())}
        r['nesting_check_public'] = {**r['train_loglik_per_race'], 'pass': bool(r['train_loglik_per_race']['model'] >= r['train_loglik_per_race']['null'])}
        print('part a done', time.time() - t0, flush=True)
        r['b'] = part_b(a_p1, a_p2, seed, args.steps, args.draws, args.refit, log)
        r['seconds_total'] = time.time() - t0
        res['seeds'][str(seed)] = r
        pd.to_pickle({'full': full, 'null': null}, FIT_DIR / f'params_public_seed{seed}.pkl')
    add_rules(res)
    res['seconds_total'] = time.time() - t00
    Path(args.out if args.cmd == 'run' else str(OUT / 'a3_smoke.json')).write_text(json.dumps(jsonable(res), indent=1, ensure_ascii=False), encoding='utf-8')
    print('done', res['seconds_total'], res['rules'], flush=True)


if __name__ == '__main__':
    main()
