"""v4 A1: hierarchical action model (docs/race-simulator-v4-design.md 7.3). Pyro SVI, one model per section class S0..S3.

  python -I scripts/v4/policy_signal.py class --cls S1 [--inits 0 1 2] [--cap 20000]   -> outputs/v4/a1_class_<cls>.json, a1_fit_<cls>_<init>.pt
  python -I scripts/v4/policy_signal.py nuts  [--cls S3] [--n-jockeys 50]               -> outputs/v4/a1_nuts.json
  python -I scripts/v4/policy_signal.py synth [--cls S3] [--n-jockeys 50]               -> outputs/v4/a1_synth.json
  python -I scripts/v4/policy_signal.py collect                                          -> outputs/v4/a1_summary.json

This package measures the model and its public-system fit only (A1 checks).  It computes none of the 7.7 judged
quantities (P1/P2 reproducibility, permutation nulls, selection-window gains, jockey-change slopes, A3) and never
touches the selection window (>= 20250601): `load_table` drops every row from FIT_END on.

Reuse by A2 (all functions take a row subset and prepared scales):
  prepare_scales(df, cls)                  public/period scales from the rows given (standardisation, fills, indicators, spline knots, terciles)
  make_design(df, scales, ids=None)        design bundle (numpy); ids = (jockeys, horses) of the fit rows, unseen -> -1
  fit_svi(D, cfg, ...)                     Pyro SVI; cfg['drop_jockey']=True gives the null model (no jockey term; horse effect + f+g+h)
  posterior_summary(fit), draws(fit, S), predict(fit, D)   posterior summaries and predictions (unseen ids: effect 0 / tau added in predictive_loglik)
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
import allowlist as al  # noqa: E402

import pyro  # noqa: E402
import pyro.distributions as dist  # noqa: E402
from pyro.infer import SVI, Trace_ELBO  # noqa: E402
from pyro.optim import ClippedAdam  # noqa: E402

ROOT = HERE.parents[1]
OUT = ROOT / 'outputs' / 'v4'
FIT_END = '20250601'
CLASSES = ['S0', 'S1', 'S2', 'S3']
DEV = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
NCELL = 9

# ------------------------------------------------------------------------------------------------ column sets (7.3, 6.3)
SPLINE_VARS = {'S0': ['pace_expected'], 'S': ['rank_start', 'gap_start', 'dist_remaining', 'pace_actual_z']}
LINEAR_STATE = {'S0': ['waku', 'field', 'past_first_rank', 'past_lead_rate', 'past_first_n'],
                'S': ['gap_ahead', 'n_ahead_03', 'gap_behind_prev', 'lane_start', 'seg_len', 'pace_actual', 'pace_mark', 'pace_expected',
                      'effort_proxy', 'past_first_rank', 'past_lead_rate', 'past_first_n']}
CTX_NUM = {'S0': ['distance', 'going', 'cls', 'weight', 'age', 'seg_max_curv', 'seg_grad', 'seg_grad_avail', 'surface', 'blinker'],
           'S': ['distance', 'going', 'cls', 'field', 'waku', 'weight', 'age', 'seg_max_curv', 'seg_grad', 'seg_grad_avail', 'surface', 'blinker']}
CTX_CAT = ['venue', 'track', 'kind', 'sex', 'minarai']
ABILITY = (['rating_pre'] + [f'past_{k}{c}' for k in 'rgl' for c in (1, 2, 3, 4)]
           + ['past_last3', 'bw_prior', 'bw_prior_imputed', 'figure_pre', 'figure_sd'])
ID_COLS = ['RACE_CODE', 'UMABAN', 'horse', 'jockey', 'date', 'seg_cat', 'ride_id']
MIN_CAT = 30   # a categorical level needs this many scale rows, else it joins the reference


def key_of(cls):
    return 'S0' if cls == 'S0' else 'S'


def used_columns(cls):
    k = key_of(cls)
    return sorted(set(SPLINE_VARS[k] + LINEAR_STATE[k] + CTX_NUM[k] + CTX_CAT + ABILITY))


# ------------------------------------------------------------------------------------------------ data
def load_table(cls=None):
    """transitions.pkl rows before FIT_END only (the selection window is never loaded).  al.check on every source frame."""
    t = pd.read_pickle(OUT / 'transitions.pkl')
    al.check(t.columns)
    meta = dict(t.attrs.get('meta', {}))
    t = t[t.date < FIT_END]
    if cls is not None:
        t = t[t.seg_cat == cls]
    t = t.reset_index(drop=True)
    al.check(t.columns)
    return t, meta


def split_validation(df, frac=0.1):
    """Last `frac` of the rows by date (whole days) is validation."""
    d = np.sort(df.date.to_numpy())
    cut = d[int(len(d) * (1 - frac))]
    return (df.date < cut).to_numpy(), cut


# ------------------------------------------------------------------------------------------------ design (scales of the given rows)
def rcs_basis(z, knots):
    """Restricted cubic spline (Harrell): k knots -> 1 linear + (k-2) nonlinear columns, linear beyond the outer knots."""
    k = len(knots)
    t = np.asarray(knots, float)
    cols = [z]
    if k < 3:
        return cols
    den = (t[-1] - t[-2])
    norm = (t[-1] - t[0]) ** 2
    p3 = lambda u: np.maximum(u, 0.0) ** 3  # noqa: E731
    for j in range(k - 2):
        c = p3(z - t[j]) - p3(z - t[-2]) * (t[-1] - t[j]) / den + p3(z - t[-1]) * (t[-2] - t[j]) / den
        cols.append(c / norm)
    return cols


def _val(df, c):
    return df[c].to_numpy(np.float64)


def prepare_scales(df, cls, max_source_date=None):
    """All scales of one scale system, from the rows given: mean/sd per numeric column, missing-value fill (the mean) and indicators for
    the columns with any missing value, spline knots, categorical levels, the two tercile boundaries of each cell variable, final
    column mean/sd.  Nothing else is learned from outside `df`."""
    k = key_of(cls)
    nums = SPLINE_VARS[k] + [c for c in LINEAR_STATE[k] + CTX_NUM[k] + ABILITY if c not in SPLINE_VARS[k]]
    nums = list(dict.fromkeys(nums))
    S0_dropped = [c for c in nums if df[c].isna().all()]      # e.g. gap_behind_prev in S1 (the previous point is the start)
    nums = [c for c in nums if c not in S0_dropped]
    S = {'cls': cls, 'rows': int(len(df)), 'fit_end': FIT_END, 'date_min': str(df.date.min()), 'date_max': str(df.date.max()),
         'max_source_date': max_source_date, 'dropped_all_nan': S0_dropped, 'num': {}, 'miss': [], 'knots': {}, 'cats': {}, 'nan_share': {}}
    for c in nums:
        v = _val(df, c)
        m = np.isnan(v)
        sd = np.nanstd(v)
        S['num'][c] = (float(np.nanmean(v)), float(sd) if sd > 0 else 1.0)
        S['nan_share'][c] = float(m.mean())
        if m.any():
            S['miss'].append(c)
    for c in SPLINE_VARS[k]:
        v = _val(df, c)
        z = (v[~np.isnan(v)] - S['num'][c][0]) / S['num'][c][1]
        kn = np.unique(np.quantile(z, [.05, .275, .5, .725, .95]))
        S['knots'][c] = kn.tolist()
    for c in CTX_CAT:
        vc = df[c].astype(str).value_counts()
        lv = [x for x in vc.index if vc[x] >= MIN_CAT]
        S['cats'][c] = lv[1:]   # lv[0] = most frequent = reference
    # cell variables (6.2: boundaries from the rows of the system)
    if cls == 'S0':
        pe = _val(df, 'pace_expected')
        S['terc'] = {'pace_expected': np.nanquantile(pe, [1 / 3, 2 / 3]).tolist()}
        S['waku_bands'] = [3.5, 5.5]
    else:
        S['terc'] = {'rank_start': np.nanquantile(_val(df, 'rank_start'), [1 / 3, 2 / 3]).tolist(),
                     'pace_actual_z': np.nanquantile(_val(df, 'pace_actual_z'), [1 / 3, 2 / 3]).tolist()}
    raw, names = _raw(df, cls, S)
    S['col_mean'] = raw.mean(0)
    sd = raw.std(0)
    S['keep'] = sd > 1e-9
    S['col_sd'] = np.where(S['keep'], sd, 1.0)
    S['names'] = [n for n, kp in zip(names, S['keep']) if kp]
    return S


def _raw(df, cls, S):
    k = key_of(cls)
    z = {}
    cols, names = [], []
    for c in S['num']:
        v = _val(df, c)
        m = np.isnan(v)
        zz = np.where(m, 0.0, (v - S['num'][c][0]) / S['num'][c][1])
        z[c] = zz
        if c in SPLINE_VARS[k]:
            for i, b in enumerate(rcs_basis(zz, S['knots'][c])):
                cols.append(b)
                names.append(f'f:{c}[{i}]')
        else:
            fam = 'f' if c in LINEAR_STATE[k] else ('h' if c in ABILITY else 'g')
            cols.append(zz)
            names.append(f'{fam}:{c}')
        if c in S['miss']:
            cols.append(m.astype(float))
            names.append(f'miss:{c}')
    sv = SPLINE_VARS[k]
    pairs = [(a, b) for i, a in enumerate(sv) for b in sv[i + 1:]]
    if k == 'S0':
        pairs = [('pace_expected', 'waku')]
    for a, b in pairs:
        cols.append(z[a] * z[b])
        names.append(f'f:{a}*{b}')
    for c in CTX_CAT:
        v = df[c].astype(str).to_numpy()
        for lv in S['cats'][c]:
            cols.append((v == lv).astype(float))
            names.append(f'g:{c}={lv}')
    return np.column_stack(cols), names


def cells_of(df, cls, S):
    """Cell index 0..8 (a*3+b); -1 where a cell variable is missing (no beta term; excluded from cell counts)."""
    if cls == 'S0':
        pe = _val(df, 'pace_expected')
        a = np.searchsorted(S['terc']['pace_expected'], pe, side='right')
        b = np.searchsorted(S['waku_bands'], _val(df, 'waku'), side='right')
        ok = ~np.isnan(pe) & ~np.isnan(_val(df, 'waku'))
    else:
        r, p = _val(df, 'rank_start'), _val(df, 'pace_actual_z')
        a = np.searchsorted(S['terc']['rank_start'], r, side='right')
        b = np.searchsorted(S['terc']['pace_actual_z'], p, side='right')
        ok = ~np.isnan(r) & ~np.isnan(p)
    return np.where(ok, a * 3 + b, -1).astype(np.int64)


def build_ids(df):
    return sorted(df.jockey.astype(str).unique()), sorted(df.horse.astype(str).unique())


def make_design(df, scales, ids=None, with_y=True):
    """Design bundle (numpy).  ids = (jockeys, horses) of the fit rows; ids absent from them get -1 (effect 0)."""
    cls = scales['cls']
    raw, _ = _raw(df, cls, scales)
    X = ((raw - scales['col_mean']) / scales['col_sd'])[:, scales['keep']].astype(np.float32)
    jk, hs = ids if ids is not None else build_ids(df)
    jmap = pd.Series(np.arange(len(jk)), index=jk)
    hmap = pd.Series(np.arange(len(hs)), index=hs)
    D = {'X': X, 'cell': cells_of(df, cls, scales),
         'jid': jmap.reindex(df.jockey.astype(str)).fillna(-1).to_numpy(np.int64),
         'hid': hmap.reindex(df.horse.astype(str)).fillna(-1).to_numpy(np.int64), 'jockeys': list(jk), 'horses': list(hs)}
    if with_y:
        D['y'] = df.d_gap.to_numpy(np.float32)
        if cls != 'S0':
            lab = df.act_02.astype('float').to_numpy()       # +1 advance, 0 keep, -1 retreat
            D['ylab'] = (1 - lab).astype(np.int64)          # ordinal code 0 advance < 1 keep < 2 retreat: same direction as d_gap
    return D


def to_device(D, dtype=torch.float32):
    T = {}
    for k, v in D.items():
        if isinstance(v, np.ndarray):
            T[k] = torch.tensor(v, device=DEV, dtype=dtype if v.dtype.kind == 'f' else torch.long)
    J, K = len(D['jockeys']), len(D['horses'])
    ok = (T['cell'] >= 0) & (T['jid'] >= 0)
    n = torch.zeros(max(J, 1) * NCELL, device=DEV, dtype=dtype)
    n.scatter_add_(0, (T['jid'][ok] * NCELL + T['cell'][ok]), torch.ones(int(ok.sum()), device=DEV, dtype=dtype))
    T['n_jc'] = n.view(max(J, 1), NCELL)
    T['N'], T['P'], T['J'], T['K'] = len(T['X']), T['X'].shape[1], J, K
    T['jockeys'], T['horses'] = D['jockeys'], D['horses']
    return T


# ------------------------------------------------------------------------------------------------ the model (7.3)
def layout(lik, P):
    """Index map of the global vector.  t: [w(P), b0, log tau_a, log tau_b, log tau_g, log sigma, log(nu-2)]; ordinal: [w, c1, log(c2-c1), log tau x3]."""
    if lik == 't':
        return {'G': P + 6, 'tau': [P + 1, P + 2, P + 3], 'b0': P, 'sig': P + 4, 'nu': P + 5}
    return {'G': P + 5, 'tau': [P + 2, P + 3, P + 4], 'c1': P, 'dc': P + 1}


def prior_of(lik, P, dtype):
    L = layout(lik, P)
    loc = torch.zeros(L['G'], device=DEV, dtype=dtype)
    sc = torch.full((L['G'],), 2.0, device=DEV, dtype=dtype)
    for i in L['tau']:
        loc[i], sc[i] = float(np.log(0.1)), 1.5
    if lik == 't':
        sc[L['b0']] = 5.0
    else:
        sc[L['c1']] = 5.0
    return loc, sc, L


def split_global(g, lik, P):
    L = layout(lik, P)
    out = {'w': g[..., :P], 'tau_a': g[..., L['tau'][0]].exp(), 'tau_b': g[..., L['tau'][1]].exp(), 'tau_g': g[..., L['tau'][2]].exp()}
    if lik == 't':
        out.update(b0=g[..., L['b0']], sigma=g[..., L['sig']].exp(), nu=g[..., L['nu']].exp() + 2)
    else:
        c1 = g[..., L['c1']]
        out.update(c1=c1, c2=c1 + g[..., L['dc']].exp())
    return out


def beta_of(zb, tb, n_jc):
    """beta_{j,c} = tau_b z - (count-weighted mean over the jockey's own cells): sum_c n_jc beta_jc = 0 (F-01)."""
    bt = tb * zb
    return bt - (n_jc * bt).sum(-1, keepdim=True) / n_jc.sum(-1, keepdim=True).clamp(min=1)


def mean_part(D, gp, rows=None):
    X = D['X'] if rows is None else D['X'][rows]
    return X @ gp['w'] + (gp['b0'] if 'b0' in gp else 0.0)


def make_model(D, cfg):
    lik, P, N, J, K = cfg['lik'], D['P'], D['N'], D['J'], D['K']
    dt = D['X'].dtype
    ploc, psc, L = prior_of(lik, P, dt)
    dj = cfg.get('drop_jockey', False)

    def model(idx=None):
        glob = pyro.sample('glob', dist.Normal(ploc, psc).to_event(1))
        gp = split_global(glob, lik, P)
        if not dj:
            za = pyro.sample('za', dist.Normal(torch.zeros(J, device=DEV, dtype=dt), 1.0).to_event(1))
            zb = pyro.sample('zb', dist.Normal(torch.zeros(J, NCELL, device=DEV, dtype=dt), 1.0).to_event(2))
            beta = beta_of(zb, gp['tau_b'], D['n_jc'])
        zc = pyro.sample('zc', dist.Normal(torch.zeros(K, device=DEV, dtype=dt), 1.0).to_event(1))
        with pyro.plate('data', N, subsample=idx):
            ii = idx if idx is not None else slice(None)
            mu = mean_part(D, gp, ii) + gp['tau_g'] * zc[D['hid'][ii]]
            if not dj:
                j, c = D['jid'][ii], D['cell'][ii]
                mu = mu + gp['tau_a'] * za[j] + torch.where(c >= 0, beta[j, c.clamp(min=0)], torch.zeros((), device=DEV, dtype=dt))
            if lik == 't':
                pyro.sample('obs', dist.StudentT(gp['nu'], mu, gp['sigma']), obs=D['y'][ii])
            else:
                pyro.sample('obs', dist.OrderedLogistic(mu, torch.stack([gp['c1'], gp['c2']])), obs=D['ylab'][ii])
    return model


def init_params(D, cfg, seed):
    """Seed-dependent initial values of the guide (the 'inits' of 7.3): coefficients, effects and log-taus are perturbed."""
    g = torch.Generator().manual_seed(seed)
    P, J, K, lik = D['P'], D['J'], D['K'], cfg['lik']
    dt = D['X'].dtype
    L = layout(lik, P)
    rn = lambda *s, sc=1.0: (sc * torch.randn(*s, generator=g)).to(device=DEV, dtype=dt)  # noqa: E731
    loc = rn(L['G'], sc=0.02)
    if lik == 't':   # start the coefficients at a ridge solution (same for every init; the inits differ by the perturbation, effects and taus)
        X, y = D['X'], D['y']
        A = X.T @ X + 10.0 * torch.eye(P, device=DEV, dtype=dt)
        w0 = torch.linalg.solve(A, X.T @ (y - y.mean()))
        loc[:P] += w0
        res = y - y.mean() - X @ w0
    tau0 = 0.05 * float(D['y'].std()) if lik == 't' else 0.2     # initial tau: a small fraction of the response scale
    for i in L['tau']:
        loc[i] = float(np.log(tau0)) + rn(1, sc=0.3)[0]
    if lik == 't':
        y = D['y']
        loc[L['b0']] = float(y.mean())
        loc[L['sig']] = float(torch.log(res.abs().median() * 1.4826 / 1.2))
        loc[L['nu']] = float(np.log(3.0))
    else:
        loc[L['c1']] = -0.5
        loc[L['dc']] = 0.0
    out_j = {}
    if cfg.get('guide') == 'joint':
        out_j['j_fac'] = rn(L['G'] + J * (1 + NCELL), cfg.get('rank', 10), sc=0.01)
    return {**out_j, 'g_loc': loc, 'g_fac': rn(L['G'], cfg.get('rank', 10), sc=0.001), 'g_diag': torch.full((L['G'],), 1e-6, device=DEV, dtype=dt),
            'a_loc': rn(J, sc=0.05), 'a_sc': torch.full((J,), 0.3, device=DEV, dtype=dt),
            'b_loc': rn(J, NCELL, sc=0.05), 'b_sc': torch.full((J, NCELL), 0.3, device=DEV, dtype=dt),
            'c_loc': rn(K, sc=0.05), 'c_sc': torch.full((K,), 0.3, device=DEV, dtype=dt)}


def make_guide(D, cfg, init):
    """Global parameters: low-rank multivariate normal; jockey/horse effects: mean field (7.3).  guide='joint' (the 7.3 fallback): one
    low-rank normal over the global parameters and all jockey effects (horses stay mean field)."""
    C = dist.constraints
    dj = cfg.get('drop_jockey', False)
    joint = cfg.get('guide', 'meanfield') == 'joint' and not dj
    J = D['J']
    G = init['g_loc'].shape[0]

    def guide(idx=None):
        gl = pyro.param('g_loc', init['g_loc'])
        fac = pyro.param('g_fac', init['g_fac'])
        dg = pyro.param('g_diag', init['g_diag'], constraint=C.positive)
        if joint:
            loc = torch.cat([gl, pyro.param('a_loc', init['a_loc']), pyro.param('b_loc', init['b_loc']).reshape(-1)])
            fj = pyro.param('j_fac', init['j_fac'])
            dj_ = torch.cat([dg, pyro.param('a_sc', init['a_sc'], constraint=C.positive) ** 2,
                             (pyro.param('b_sc', init['b_sc'], constraint=C.positive) ** 2).reshape(-1)])
            aux = pyro.sample('aux', dist.LowRankMultivariateNormal(loc, fj, dj_), infer={'is_auxiliary': True})
            pyro.sample('glob', dist.Delta(aux[:G], event_dim=1))
            if not dj:
                pyro.sample('za', dist.Delta(aux[G:G + J], event_dim=1))
                pyro.sample('zb', dist.Delta(aux[G + J:].reshape(J, NCELL), event_dim=2))
        else:
            pyro.sample('glob', dist.LowRankMultivariateNormal(gl, fac, dg))
            if not dj:
                pyro.sample('za', dist.Normal(pyro.param('a_loc', init['a_loc']), pyro.param('a_sc', init['a_sc'], constraint=C.positive)).to_event(1))
                pyro.sample('zb', dist.Normal(pyro.param('b_loc', init['b_loc']), pyro.param('b_sc', init['b_sc'], constraint=C.positive)).to_event(2))
        pyro.sample('zc', dist.Normal(pyro.param('c_loc', init['c_loc']), pyro.param('c_sc', init['c_sc'], constraint=C.positive)).to_event(1))
    return guide


# ------------------------------------------------------------------------------------------------ fit (decision 7 stopping rule)
def _rank_corr(a, b):
    from scipy.stats import spearmanr
    if np.std(a) == 0 or np.std(b) == 0:
        return float('nan')
    return float(spearmanr(a, b)[0])


def alpha_of(store, cfg, P):
    if cfg.get('drop_jockey'):
        return np.zeros(1)
    L = layout(cfg['lik'], P)
    return (float(store['g_loc'][L['tau'][0]].exp()) * store['a_loc']).detach().cpu().numpy()


def fit_svi(D, cfg, seed=0, cap=20000, batch=8192, lr=0.003, lrd=0.9998, every=1000, window=5000, eval_rows=16384, eval_draws=8, log=print):
    """cfg: lik 't'|'ordinal', drop_jockey, guide 'meanfield'|'joint', rank.  Stopping (decision 7), checked every `every` steps against the
    checkpoint `window` steps earlier: fixed-batch ELBO relative change < 1e-3, Spearman of the jockey effects alpha >= 0.995, the largest
    relative change of the three taus < 1%; cap steps otherwise."""
    pyro.clear_param_store()
    pyro.set_rng_seed(seed)
    torch.manual_seed(seed)
    P, N = D['P'], D['N']
    L = layout(cfg['lik'], P)
    model = make_model(D, cfg)
    init = init_params(D, cfg, seed)
    guide = make_guide(D, cfg, init)
    svi = SVI(model, guide, ClippedAdam({'lr': lr, 'lrd': lrd}), loss=Trace_ELBO())
    gen = torch.Generator(device=DEV).manual_seed(1000 + seed)
    ev = torch.randperm(N, device=DEV, generator=torch.Generator(device=DEV).manual_seed(12345))[:min(eval_rows, N)]   # fixed evaluation batch

    def snapshot():
        st = {k: v.detach().clone() for k, v in pyro.get_param_store().items()}
        with torch.random.fork_rng(devices=[0] if DEV.type == 'cuda' else []):
            torch.manual_seed(777)
            with torch.no_grad():
                elbo = -float(np.mean([svi.evaluate_loss(ev) for _ in range(eval_draws)]))
        gl = st['g_loc']
        taus = [float(gl[i].exp()) for i in L['tau']]
        return {'elbo': elbo, 'taus': taus, 'alpha': alpha_of(st, cfg, P)}

    t0 = time.time()
    hist, snaps = [], {}
    perm, pos, step, stop = None, 0, 0, None
    losses = []
    while step < cap:
        if perm is None or pos + batch > N:
            perm, pos = torch.randperm(N, device=DEV, generator=gen), 0
        idx = perm[pos:pos + batch]
        pos += batch
        losses.append(svi.step(idx))
        step += 1
        if step % every == 0:
            s = snapshot()
            snaps[step] = s
            rec = {'step': step, 'elbo': s['elbo'], 'tau': s['taus'], 'loss_mean_last': float(np.mean(losses[-every:])), 'seconds': round(time.time() - t0, 1)}
            p = snaps.get(step - window)
            if p is not None:
                rec['elbo_rel'] = abs(s['elbo'] - p['elbo']) / abs(p['elbo'])
                rec['alpha_rho'] = _rank_corr(s['alpha'], p['alpha']) if not cfg.get('drop_jockey') else 1.0
                rec['tau_rel'] = max(abs(a - b) / b for a, b in zip(s['taus'], p['taus']))
                rec['ok'] = bool(rec['elbo_rel'] < 1e-3 and rec['alpha_rho'] >= 0.995 and rec['tau_rel'] < 0.01)
                if rec['ok'] and stop is None:
                    stop = 'rule'
            hist.append(rec)
            log(json.dumps({k: (round(v, 5) if isinstance(v, float) else v) for k, v in rec.items() if k != 'tau'} | {'tau': [round(x, 4) for x in rec['tau']]}))
            if stop == 'rule':
                break
    params = {k: v.detach().cpu().clone() for k, v in pyro.get_param_store().items()}
    # lr at the end (ClippedAdam decays per step)
    fit = {'cfg': cfg, 'params': params, 'seed': seed, 'steps': step, 'stop': stop or 'cap', 'cap': cap, 'batch': batch, 'lr': lr, 'lrd': lrd,
           'lr_end': lr * lrd ** step, 'seconds': round(time.time() - t0, 1), 'history': hist, 'N': N, 'P': P, 'n_jc': D['n_jc'].cpu(),
           'jockeys': D['jockeys'], 'horses': D['horses']}
    return fit


# ------------------------------------------------------------------------------------------------ posterior summaries and predictions
def _gpu(params, dt=torch.float32):
    return {k: v.to(DEV, dt) for k, v in params.items()}


def _seeded_sample(q, S, seed):
    """q.sample は generator を受け取らず、プロセスごとに違う大域の乱数を使っていた（P7、2026-12-12 に発見：シミュレーターの方策の
    要約 α・γ・τ がプロセスごとに変わり、較正の比が ±0.005 ほど揺れた）。大域の乱数の状態を退避して seed で引き、元に戻す。"""
    with torch.random.fork_rng(devices=[DEV.index or 0] if DEV.type == 'cuda' else []):
        torch.manual_seed(seed)
        return q.sample((S,))


def draws(fit, S, seed=0, dt=torch.float32):
    """S posterior draws of (global parameters, za, zb, zc) from the fitted guide (the guide is a product of: low-rank normal for the
    global part and independent normals for the effects; for guide='joint' the joint low-rank normal is used)."""
    pr = _gpu(fit['params'], dt)
    cfg, P = fit['cfg'], fit['P']
    g = torch.Generator(device=DEV).manual_seed(seed)
    G = pr['g_loc'].shape[0]
    J, K = len(fit['jockeys']), len(fit['horses'])
    out = {}
    if cfg.get('guide') == 'joint' and not cfg.get('drop_jockey'):
        loc = torch.cat([pr['g_loc'], pr['a_loc'], pr['b_loc'].reshape(-1)])
        dg = torch.cat([pr['g_diag'], pr['a_sc'] ** 2, (pr['b_sc'] ** 2).reshape(-1)])
        q = torch.distributions.LowRankMultivariateNormal(loc, pr['j_fac'], dg)
        a = _seeded_sample(q, S, seed)
        out['glob'], out['za'], out['zb'] = a[:, :G], a[:, G:G + J], a[:, G + J:].reshape(S, J, NCELL)
    else:
        q = torch.distributions.LowRankMultivariateNormal(pr['g_loc'], pr['g_fac'], pr['g_diag'])
        out['glob'] = _seeded_sample(q, S, seed)
        if not cfg.get('drop_jockey'):
            out['za'] = pr['a_loc'] + pr['a_sc'] * torch.randn(S, J, device=DEV, dtype=dt, generator=g)
            out['zb'] = pr['b_loc'] + pr['b_sc'] * torch.randn(S, J, NCELL, device=DEV, dtype=dt, generator=g)
    out['zc'] = pr['c_loc'] + pr['c_sc'] * torch.randn(S, K, device=DEV, dtype=dt, generator=g)
    return out


def posterior_summary(fit, S=400, seed=0):
    """Posterior means/sds of the taus, sigma, nu (t) and of the jockey effects alpha_j, beta_{j,c} and horse effects gamma_k."""
    dr = draws(fit, S, seed)
    cfg, P = fit['cfg'], fit['P']
    gp = split_global(dr['glob'], cfg['lik'], P)
    f = lambda x: {'mean': float(x.mean()), 'sd': float(x.std()), 'q025': float(torch.quantile(x, .025)), 'q975': float(torch.quantile(x, .975))}  # noqa: E731
    out = {'tau_alpha': f(gp['tau_a']), 'tau_beta': f(gp['tau_b']), 'tau_gamma': f(gp['tau_g'])}
    if cfg['lik'] == 't':
        out['sigma'], out['nu'] = f(gp['sigma']), f(gp['nu'])
    n_jc = fit['n_jc'].to(DEV, dr['glob'].dtype)
    if not cfg.get('drop_jockey'):
        alpha = gp['tau_a'][:, None] * dr['za']
        beta = beta_of(dr['zb'], gp['tau_b'][:, None, None], n_jc)
        out['alpha'] = {'mean': alpha.mean(0).cpu().numpy(), 'sd': alpha.std(0).cpu().numpy()}
        out['beta'] = {'mean': beta.mean(0).cpu().numpy(), 'sd': beta.std(0).cpu().numpy()}
    out['gamma'] = {'mean': (gp['tau_g'][:, None] * dr['zc']).mean(0).cpu().numpy()}
    return out


def predict(fit, D, S=40, seed=0, parts=False):
    """Posterior-mean linear predictor of rows (design bundle D, numpy ok).  Unseen jockeys/horses (id -1) get effect 0.
    parts=True also returns the f+g+h part alone (no jockey or horse term)."""
    T = D if 'N' in D else to_device(D)
    dr = draws(fit, S, seed)
    cfg, P = fit['cfg'], fit['P']
    gp = split_global(dr['glob'], cfg['lik'], P)
    n_jc = fit['n_jc'].to(DEV, dr['glob'].dtype)
    X = T['X']
    fgh = torch.zeros(X.shape[0], device=DEV, dtype=X.dtype)
    full = torch.zeros_like(fgh)
    for s in range(S):
        mu = X @ gp['w'][s] + (gp['b0'][s] if 'b0' in gp else 0.0)
        fgh += mu
        j, c, h = T['jid'], T['cell'], T['hid']
        eff = torch.where(h >= 0, gp['tau_g'][s] * dr['zc'][s][h.clamp(min=0)], torch.zeros((), device=DEV))
        if not cfg.get('drop_jockey'):
            beta = beta_of(dr['zb'][s], gp['tau_b'][s], n_jc)
            eff = eff + torch.where(j >= 0, gp['tau_a'][s] * dr['za'][s][j.clamp(min=0)], torch.zeros((), device=DEV))
            eff = eff + torch.where((j >= 0) & (c >= 0), beta[j.clamp(min=0), c.clamp(min=0)], torch.zeros((), device=DEV))
        full += mu + eff
    full, fgh = (full / S).cpu().numpy(), (fgh / S).cpu().numpy()
    return (full, fgh) if parts else full


def predictive_loglik(fit, D, S=40, seed=0):
    """Held-out log predictive density per row (t model): the average over S posterior draws of the Student-t density; an unseen jockey /
    horse draws its effect from N(0, tau) inside every draw (so tau enters the predictive variance)."""
    T = D if 'N' in D else to_device(D)
    cfg, P = fit['cfg'], fit['P']
    dr = draws(fit, S, seed)
    gp = split_global(dr['glob'], cfg['lik'], P)
    n_jc = fit['n_jc'].to(DEV, dr['glob'].dtype)
    g = torch.Generator(device=DEV).manual_seed(seed + 99)
    X, y = T['X'], T['y']
    j, c, h = T['jid'], T['cell'], T['hid']
    lls = []
    for s in range(S):
        mu = X @ gp['w'][s] + gp['b0'][s]
        ez = torch.where(h >= 0, dr['zc'][s][h.clamp(min=0)], torch.randn(len(h), device=DEV, generator=g))
        mu = mu + gp['tau_g'][s] * ez
        if not cfg.get('drop_jockey'):
            beta = beta_of(dr['zb'][s], gp['tau_b'][s], n_jc)
            az = torch.where(j >= 0, dr['za'][s][j.clamp(min=0)], torch.randn(len(j), device=DEV, generator=g))
            mu = mu + gp['tau_a'][s] * az
            bz = torch.where((j >= 0) & (c >= 0), beta[j.clamp(min=0), c.clamp(min=0)], torch.zeros((), device=DEV))
            # unseen jockey: beta ~ N(0, tau_b) too
            bz = torch.where((j < 0) & (c >= 0), gp['tau_b'][s] * torch.randn(len(j), device=DEV, generator=g), bz)
            mu = mu + bz
        lls.append(dist.StudentT(gp['nu'][s], mu, gp['sigma'][s]).log_prob(y))
    L = torch.stack(lls)
    return (torch.logsumexp(L, 0) - np.log(S)).cpu().numpy()


def ordinal_loglik(fit, D, S=40, seed=0):
    T = D if 'N' in D else to_device(D)
    cfg, P = fit['cfg'], fit['P']
    dr = draws(fit, S, seed)
    gp = split_global(dr['glob'], cfg['lik'], P)
    n_jc = fit['n_jc'].to(DEV, dr['glob'].dtype)
    g = torch.Generator(device=DEV).manual_seed(seed + 99)
    j, c, h = T['jid'], T['cell'], T['hid']
    lls = []
    for s in range(S):
        mu = T['X'] @ gp['w'][s]
        mu = mu + gp['tau_g'][s] * torch.where(h >= 0, dr['zc'][s][h.clamp(min=0)], torch.randn(len(h), device=DEV, generator=g))
        beta = beta_of(dr['zb'][s], gp['tau_b'][s], n_jc)
        mu = mu + gp['tau_a'][s] * torch.where(j >= 0, dr['za'][s][j.clamp(min=0)], torch.randn(len(j), device=DEV, generator=g))
        mu = mu + torch.where((j >= 0) & (c >= 0), beta[j.clamp(min=0), c.clamp(min=0)], torch.zeros((), device=DEV))
        lls.append(dist.OrderedLogistic(mu, torch.stack([gp['c1'][s], gp['c2'][s]])).log_prob(T['ylab']))
    return (torch.logsumexp(torch.stack(lls), 0) - np.log(S)).cpu().numpy()


def save_fit(fit, scales, path, extra=None):
    torch.save({'fit': fit, 'scales': scales, 'extra': extra or {}}, path)


def load_fit(path):
    return torch.load(path, weights_only=False)


# ------------------------------------------------------------------------------------------------ A1 checks per class
def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return o.tolist() if o.size < 50 else {'n': int(o.size)}
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


def explained_variance(fit, D, S=40, seed=0):
    """Finite-sample variance of the jockey term on the actual design rows, vs var(y) and var(mu_hat) (design 7.3)."""
    T = D if 'N' in D else to_device(D)
    cfg, P = fit['cfg'], fit['P']
    dr = draws(fit, S, seed)
    gp = split_global(dr['glob'], cfg['lik'], P)
    n_jc = fit['n_jc'].to(DEV, dr['glob'].dtype)
    j, c = T['jid'], T['cell']
    ok = (c >= 0) & (j >= 0)
    vj, va, vb, vmu = [], [], [], []
    for s in range(S):
        beta = beta_of(dr['zb'][s], gp['tau_b'][s], n_jc)
        a = gp['tau_a'][s] * dr['za'][s][j.clamp(min=0)]
        b = torch.where(ok, beta[j.clamp(min=0), c.clamp(min=0)], torch.zeros((), device=DEV))
        mu = T['X'] @ gp['w'][s] + gp['b0'][s] + a + b + gp['tau_g'][s] * dr['zc'][s][T['hid'].clamp(min=0)]
        vj.append(float((a + b).var())), va.append(float(a.var())), vb.append(float(b.var())), vmu.append(float(mu.var()))
    vy = float(T['y'].var())
    q = lambda x: {'mean': float(np.mean(x)), 'q05': float(np.quantile(x, .05)), 'q95': float(np.quantile(x, .95))}  # noqa: E731
    return {'var_y': vy, 'var_mu_hat': q(vmu), 'var_jockey_term': q(vj), 'var_alpha': q(va), 'var_beta': q(vb),
            'share_of_var_y': q(np.array(vj) / vy), 'share_of_var_mu_hat': q(np.array(vj) / np.array(vmu))}


def ability_leak(df, alpha_mean, jockeys, min_rides=(1, 200)):
    """Correlation of the jockey effect with the mean ability (rating_pre, figure_pre) of the horses each jockey rode (rows of the fit)."""
    g = df.groupby(df.jockey.astype(str)).agg(rating=('rating_pre', 'mean'), figure=('figure_pre', 'mean'), rides=('ride_id', 'nunique'))
    g = g.reindex(jockeys)
    a = pd.Series(alpha_mean, index=jockeys)
    out = {}
    for m in min_rides:
        k = g.rides >= m
        out[f'rides>={m}'] = {'jockeys': int(k.sum()),
                              'pearson_rating_pre': float(np.corrcoef(a[k], g.rating[k])[0, 1]), 'pearson_figure_pre': float(np.corrcoef(a[k], g.figure[k])[0, 1]),
                              'spearman_rating_pre': _rank_corr(a[k], g.rating[k]), 'spearman_figure_pre': _rank_corr(a[k], g.figure[k])}
    return out


def lightgbm_baseline(df, train_mask, cls, fgh_val_mae=None):
    """Same inputs minus jockey/horse ids, same rows; L1 objective; early stopping on the last 10% of the training rows (not the validation rows)."""
    import lightgbm as lgb
    cols = used_columns(cls)
    X = df[cols].copy()
    for c in CTX_CAT:
        X[c] = X[c].astype('category').cat.codes
    X = X.astype(np.float32)
    y = df.d_gap.to_numpy(np.float32)
    tr = np.flatnonzero(train_mask)
    va = np.flatnonzero(~train_mask)
    tr_ord = tr[np.argsort(df.date.to_numpy()[tr], kind='stable')]
    cut = int(len(tr_ord) * 0.9)
    m = lgb.LGBMRegressor(objective='l1', n_estimators=3000, learning_rate=0.05, num_leaves=63, min_child_samples=100, subsample=0.8, subsample_freq=1,
                          colsample_bytree=0.8, verbose=-1, random_state=0)
    t0 = time.time()
    m.fit(X.iloc[tr_ord[:cut]], y[tr_ord[:cut]], eval_set=[(X.iloc[tr_ord[cut:]], y[tr_ord[cut:]])], eval_metric='l1',
          callbacks=[lgb.early_stopping(100, verbose=False)])
    p = m.predict(X.iloc[va])
    return {'val_mae': float(np.abs(p - y[va]).mean()), 'best_iteration': int(m.best_iteration_), 'features': cols, 'seconds': round(time.time() - t0, 1)}


def run_class(cls, inits, cap, batch, out_log, do_full=True, do_ordinal=True, quick=False):
    t, meta = load_table(cls)
    max_src = meta.get('max_source_date')
    train_m, vcut = split_validation(t)
    tr, va = t[train_m], t[~train_m]
    scales = prepare_scales(t, cls, max_src)         # public system: all rows before FIT_END
    ids = build_ids(tr)
    Dtr, Dva = make_design(tr, scales, ids), make_design(va, scales, ids)
    Ttr, Tva = to_device(Dtr), to_device(Dva)
    info = {'class': cls, 'fit_end': FIT_END, 'max_source_date': max_src, 'rows_total_pre_cut': int(len(t)), 'rows_train': int(len(tr)), 'rows_valid': int(len(va)),
            'valid_from_date': str(vcut), 'P': int(Ttr['P']), 'jockeys_train': int(Ttr['J']), 'horses_train': int(Ttr['K']),
            'cell_rows_train': int((Ttr['cell'] >= 0).sum()), 'rows_without_cell_train': int((Ttr['cell'] < 0).sum()),
            'cell_counts_train': np.bincount(Dtr['cell'][Dtr['cell'] >= 0], minlength=9).tolist(),
            'valid_unseen_jockey_rows': int((Dva['jid'] < 0).sum()), 'valid_unseen_horse_rows': int((Dva['hid'] < 0).sum()),
            'scales': {'terciles': scales['terc'], 'miss_columns': scales['miss'], 'nan_share': scales['nan_share'], 'spline_knots': scales['knots']},
            'figure_pre_beyond_5sd': None, 'inits': {}}
    fp = t.figure_pre.to_numpy(np.float64)
    zf = (fp - np.nanmean(fp)) / np.nanstd(fp)
    info['figure_pre_beyond_5sd'] = {'share': float((np.abs(zf) > 5).mean()), 'rows': int((np.abs(zf) > 5).sum()), 'min': float(np.nanmin(fp)), 'sd': float(np.nanstd(fp)),
                                     'note': 'rows before FIT_END of this class; z = (x - mean)/sd of figure_pre; no clipping applied'}
    logf = open(out_log, 'a', encoding='utf-8')

    def log(s):
        logf.write(s + '\n')
        logf.flush()
    fits = {}
    for init in inits:
        cfg = {'lik': 't', 'rank': 10}
        log(f'== {cls} t init {init}')
        f = fit_svi(Ttr, cfg, seed=init, cap=cap, batch=batch, log=log)
        save_fit(f, scales, OUT / f'a1_fit_{cls}_{init}.pt', {'valid_from_date': str(vcut)})
        ps = posterior_summary(f)
        ll = predictive_loglik(f, Tva)
        full, fgh = predict(f, Tva, parts=True)
        yv = Dva['y']
        fits[init] = {'fit': f, 'ps': ps}
        info['inits'][init] = {'steps': f['steps'], 'stop': f['stop'], 'seconds': f['seconds'], 'lr_end': f['lr_end'],
                               'tau_alpha': ps['tau_alpha'], 'tau_beta': ps['tau_beta'], 'tau_gamma': ps['tau_gamma'], 'sigma': ps['sigma'], 'nu': ps['nu'],
                               'heldout_loglik_per_row': float(ll.mean()), 'heldout_mae_full_mu': float(np.abs(yv - full).mean()),
                               'heldout_mae_fgh_part': float(np.abs(yv - fgh).mean()), 'final_checks': f['history'][-1] if f['history'] else None}
        log(json.dumps(jsonable(info['inits'][init]), ensure_ascii=False))
    # init-to-init stability (7.3: Spearman >= 0.95 of jockey effects between the three runs)
    keys = list(fits)
    A = {k: fits[k]['ps']['alpha']['mean'] for k in keys}
    AB = {k: (fits[k]['ps']['alpha']['mean'][:, None] + fits[k]['ps']['beta']['mean']).reshape(-1) for k in keys}
    n200 = tr.groupby('jockey').ride_id.nunique().reindex(Dtr['jockeys']).fillna(0).to_numpy() >= 200
    stab = {}
    for a in range(len(keys)):
        for b in range(a + 1, len(keys)):
            ka, kb = keys[a], keys[b]
            stab[f'{ka}-{kb}'] = {'alpha_all': _rank_corr(A[ka], A[kb]), 'alpha_rides>=200': _rank_corr(A[ka][n200], A[kb][n200]),
                                  'alpha_plus_beta_all': _rank_corr(AB[ka], AB[kb]), 'jockeys_rides>=200': int(n200.sum())}
    info['init_stability'] = stab
    info['init_stability_pass_alpha_all_ge_0.95'] = bool(all(v['alpha_all'] >= 0.95 for v in stab.values())) if stab else None
    f0 = fits[keys[0]]
    ps0 = f0['ps']
    info['explained_variance'] = explained_variance(f0['fit'], Ttr)
    info['ability_leak'] = ability_leak(tr, ps0['alpha']['mean'], Dtr['jockeys'])
    info['ability_leak_alpha_plus_beta_mean'] = None
    # LightGBM baseline vs the f+g+h part
    info['lightgbm'] = lightgbm_baseline(t, train_m, cls)
    info['lightgbm']['pyro_fgh_val_mae_init0'] = info['inits'][keys[0]]['heldout_mae_fgh_part']
    info['lightgbm']['pyro_full_mu_val_mae_init0'] = info['inits'][keys[0]]['heldout_mae_full_mu']
    # ordinal logit (S1-S3), same right-hand side
    if cls != 'S0' and do_ordinal:
        cfg = {'lik': 'ordinal', 'rank': 10}
        log(f'== {cls} ordinal')
        fo = fit_svi(Ttr, cfg, seed=0, cap=cap, batch=batch, log=log)
        save_fit(fo, scales, OUT / f'a1_fit_{cls}_ordinal.pt')
        pso = posterior_summary(fo)
        llo = ordinal_loglik(fo, Tva)
        info['ordinal'] = {'steps': fo['steps'], 'stop': fo['stop'], 'seconds': fo['seconds'], 'tau_alpha': pso['tau_alpha'], 'tau_beta': pso['tau_beta'],
                           'tau_gamma': pso['tau_gamma'], 'heldout_loglik_per_row': float(llo.mean()),
                           'spearman_alpha_vs_student_t_init0': _rank_corr(pso['alpha']['mean'], A[keys[0]]),
                           'pearson_alpha_vs_student_t_init0': float(np.corrcoef(pso['alpha']['mean'], A[keys[0]])[0, 1]),
                           'sign_agreement_alpha': float((np.sign(pso['alpha']['mean']) == np.sign(A[keys[0]])).mean()),
                           'spearman_alpha_vs_student_t_rides>=200': _rank_corr(pso['alpha']['mean'][n200], A[keys[0]][n200]),
                           'spearman_beta_vs_student_t': _rank_corr(pso['beta']['mean'].reshape(-1), ps0['beta']['mean'].reshape(-1)),
                           'final_checks': fo['history'][-1] if fo['history'] else None}
        # the same on the label side: which direction? positive alpha = more retreat (code 2) in both models
    # the fit on all rows before FIT_END (single init, for A2 / the public system)
    if do_full:
        ids_f = build_ids(t)
        Df = make_design(t, scales, ids_f)
        Tf = to_device(Df)
        log(f'== {cls} full-pre-cut fit init 0')
        ff = fit_svi(Tf, {'lik': 't', 'rank': 10}, seed=0, cap=cap, batch=batch, log=log)
        save_fit(ff, scales, OUT / f'a1_fit_{cls}_full.pt')
        psf = posterior_summary(ff)
        info['full_pre_cut_fit'] = {'rows': int(len(t)), 'steps': ff['steps'], 'stop': ff['stop'], 'seconds': ff['seconds'],
                                    'tau_alpha': psf['tau_alpha'], 'tau_beta': psf['tau_beta'], 'tau_gamma': psf['tau_gamma'], 'sigma': psf['sigma'], 'nu': psf['nu'],
                                    'final_checks': ff['history'][-1] if ff['history'] else None}
    path = OUT / f'a1_class_{cls}.json'
    path.write_text(json.dumps(jsonable(info), ensure_ascii=False, indent=1), encoding='utf-8')
    log('done')
    return info


# ------------------------------------------------------------------------------------------------ small model: NUTS, synthetic recovery
def small_design(cls, n_jockeys):
    t, meta = load_table(cls)
    top = t.groupby('jockey').ride_id.nunique().sort_values(ascending=False).head(n_jockeys).index
    q = t[t.jockey.isin(top)].reset_index(drop=True)
    scales = prepare_scales(q, cls, meta.get('max_source_date'))
    ids = build_ids(q)
    return q, scales, make_design(q, scales, ids), meta


def _posterior_stats(samples):
    return {'mean': samples.mean(0), 'sd': samples.std(0), 'lo': np.quantile(samples, .025, axis=0), 'hi': np.quantile(samples, .975, axis=0)}


def run_nuts(cls, n_jockeys, warmup, nsamp, seed, cap, batch, out_log):
    from pyro.infer import MCMC, NUTS
    torch.set_default_dtype(torch.float64)
    q, scales, D, meta = small_design(cls, n_jockeys)
    T = to_device(D, torch.float64)
    cfg = {'lik': 't'}
    logf = open(out_log, 'a', encoding='utf-8')

    def log(s):
        logf.write(s + '\n')
        logf.flush()
    res = {'class': cls, 'rows': int(T['N']), 'jockeys': int(T['J']), 'horses': int(T['K']), 'P': int(T['P']), 'fit_end': FIT_END, 'max_source_date': meta.get('max_source_date')}
    # SVI (same procedure, float64)
    log('== small SVI')
    f = fit_svi(T, cfg, seed=0, cap=cap, batch=batch, log=log)
    res['svi'] = {'steps': f['steps'], 'stop': f['stop'], 'seconds': f['seconds']}
    dt = torch.float64
    dr = draws(f, 4000, 1, dt)
    gp = split_global(dr['glob'], 't', T['P'])
    n_jc = f['n_jc'].to(DEV, dt)
    svi_s = {'tau_alpha': gp['tau_a'], 'tau_beta': gp['tau_b'], 'tau_gamma': gp['tau_g'], 'sigma': gp['sigma'], 'nu': gp['nu']}
    svi_alpha = (gp['tau_a'][:, None] * dr['za']).cpu().numpy()
    svi_beta = beta_of(dr['zb'], gp['tau_b'][:, None, None], n_jc).reshape(4000, -1).cpu().numpy()
    model = make_model(T, cfg)
    kern = NUTS(model, max_tree_depth=8, target_accept_prob=0.85, jit_compile=False)
    mcmc = MCMC(kern, num_samples=nsamp, warmup_steps=warmup, num_chains=1, disable_progbar=True)
    pyro.set_rng_seed(seed)
    t0 = time.time()
    log('== NUTS')
    mcmc.run()
    res['nuts'] = {'seconds': round(time.time() - t0, 1), 'warmup': warmup, 'samples': nsamp, 'seed': seed}
    sm = mcmc.get_samples()
    gpn = split_global(sm['glob'], 't', T['P'])
    nuts_s = {'tau_alpha': gpn['tau_a'], 'tau_beta': gpn['tau_b'], 'tau_gamma': gpn['tau_g'], 'sigma': gpn['sigma'], 'nu': gpn['nu']}
    nuts_alpha = (gpn['tau_a'][:, None] * sm['za']).cpu().numpy()
    nuts_beta = beta_of(sm['zb'], gpn['tau_b'][:, None, None], n_jc).reshape(nsamp, -1).cpu().numpy()
    try:
        from pyro.ops.stats import effective_sample_size, gelman_rubin
        ess = {k: float(effective_sample_size(v.cpu()[None])) for k, v in nuts_s.items()}
        res['nuts']['ess'] = ess
        half = nsamp // 2
        res['nuts']['split_rhat'] = {k: float(gelman_rubin(v.cpu()[:2 * half].reshape(2, half))) for k, v in nuts_s.items()}
        res['nuts']['ess_min_alpha'] = float(min(effective_sample_size(torch.tensor(nuts_alpha[:, j])[None]) for j in range(nuts_alpha.shape[1])))
    except Exception as e:  # pragma: no cover
        res['nuts']['ess_error'] = repr(e)
    try:
        res['nuts']['divergences'] = int(sum(len(v) for v in mcmc.diagnostics().get('divergences', {}).values())) if isinstance(mcmc.diagnostics().get('divergences'), dict) else None
    except Exception:
        pass
    cmp = {}
    for k in svi_s:
        a, b = svi_s[k].cpu().numpy(), nuts_s[k].cpu().numpy()
        cmp[k] = {'svi': {'mean': float(a.mean()), 'sd': float(a.std()), 'ci': [float(np.quantile(a, .025)), float(np.quantile(a, .975))]},
                  'nuts': {'mean': float(b.mean()), 'sd': float(b.std()), 'ci': [float(np.quantile(b, .025)), float(np.quantile(b, .975))]},
                  'sd_ratio_svi_over_nuts': float(a.std() / b.std())}
    res['global_comparison'] = cmp
    res['tau_sd_within_20pct'] = {k: bool(0.8 <= cmp[k]['sd_ratio_svi_over_nuts'] <= 1.2) for k in ('tau_alpha', 'tau_beta', 'tau_gamma')}

    def eff_cmp(sv, nu):
        s, n = _posterior_stats(sv), _posterior_stats(nu)
        ratio = s['sd'] / n['sd']
        overlap = ((np.minimum(s['hi'], n['hi']) - np.maximum(s['lo'], n['lo'])) / np.maximum(n['hi'] - n['lo'], 1e-12)).clip(0, 1)
        return {'n': int(len(s['mean'])), 'corr_means': float(np.corrcoef(s['mean'], n['mean'])[0, 1]), 'spearman_means': _rank_corr(s['mean'], n['mean']),
                'median_sd_ratio': float(np.median(ratio)), 'sd_ratio_q10_q90': [float(np.quantile(ratio, .1)), float(np.quantile(ratio, .9))],
                'mean_ci_overlap_share_of_nuts_ci': float(overlap.mean()),
                'max_abs_mean_diff_in_nuts_sd': float((np.abs(s['mean'] - n['mean']) / n['sd']).max())}
    res['alpha_comparison'] = eff_cmp(svi_alpha, nuts_alpha)
    res['beta_comparison'] = eff_cmp(svi_beta, nuts_beta)
    res['status'] = 'ok'
    if not all(res['tau_sd_within_20pct'].values()):
        res['fallback_needed'] = 'tau posterior sd outside +-20% of NUTS for ' + ', '.join(k for k, v in res['tau_sd_within_20pct'].items() if not v)
    p = OUT / 'a1_nuts.json'
    p.write_text(json.dumps(jsonable(res), ensure_ascii=False, indent=1), encoding='utf-8')
    torch.save({'nuts_alpha': nuts_alpha, 'svi_alpha': svi_alpha, 'nuts_tau': {k: v.cpu().numpy() for k, v in nuts_s.items()},
                'svi_tau': {k: v.cpu().numpy() for k, v in svi_s.items()}}, OUT / 'a1_nuts_samples.pt')
    return res


def run_synth(cls, n_jockeys, seed, cap, batch, out_log, guide='meanfield', tau_a=0.10, tau_b=0.05):
    """Synthetic data on the small design: known jockey effects (alpha ~ N(0, tau_a), beta ~ N(0, tau_b), count-weighted centred), horse
    effects with the tau_gamma of the real small-model fit, f+g+h part = a fixed random linear function, Student-t noise (sigma, nu)."""
    q, scales, D, meta = small_design(cls, n_jockeys)
    T = to_device(D)
    g = torch.Generator(device=DEV).manual_seed(seed)
    P, J, K, N = T['P'], T['J'], T['K'], T['N']
    w = 0.15 * torch.randn(P, device=DEV, generator=g)
    tg, sig, nu = 0.15, float(np.std(D['y'])) * 0.6, 4.0
    a = tau_a * torch.randn(J, device=DEV, generator=g)
    bt = tau_b * torch.randn(J, NCELL, device=DEV, generator=g)
    beta = beta_of(bt / 1.0, 1.0, T['n_jc'])
    hz = tg * torch.randn(K, device=DEV, generator=g)
    ok = T['cell'] >= 0
    mu = T['X'] @ w + 0.5 + a[T['jid']] + torch.where(ok, beta[T['jid'], T['cell'].clamp(min=0)], torch.zeros((), device=DEV)) + hz[T['hid']]
    noise = torch.distributions.StudentT(nu, 0.0, sig).sample((N,)).to(DEV)
    T2 = dict(T)
    T2['y'] = (mu + noise).float()
    logf = open(out_log, 'a', encoding='utf-8')

    def log(s):
        logf.write(s + '\n')
        logf.flush()
    cfg = {'lik': 't', 'guide': guide}
    f = fit_svi(T2, cfg, seed=0, cap=cap, batch=batch, log=log)
    dr = draws(f, 2000, 3)
    gp = split_global(dr['glob'], 't', P)
    al_ = (gp['tau_a'][:, None] * dr['za']).cpu().numpy()
    be_ = beta_of(dr['zb'], gp['tau_b'][:, None, None], T['n_jc'].to(DEV)).reshape(2000, -1).cpu().numpy()
    a_true, b_true = a.cpu().numpy(), beta.reshape(-1).cpu().numpy()
    # alpha is identified only up to the count-weighted mean convention; the data generating alpha/beta already follow it (beta centred)

    def rec(est, true):
        m, s = est.mean(0), est.std(0)
        lo90, hi90 = np.quantile(est, .05, axis=0), np.quantile(est, .95, axis=0)
        lo95, hi95 = np.quantile(est, .025, axis=0), np.quantile(est, .975, axis=0)
        return {'n': int(len(true)), 'pearson': float(np.corrcoef(m, true)[0, 1]), 'spearman': _rank_corr(m, true),
                'slope_est_on_true': float(np.polyfit(true, m, 1)[0]), 'rmse': float(np.sqrt(((m - true) ** 2).mean())), 'sd_true': float(true.std()),
                'coverage_90': float(((true >= lo90) & (true <= hi90)).mean()), 'coverage_95': float(((true >= lo95) & (true <= hi95)).mean()),
                'mean_posterior_sd': float(s.mean())}
    cellok = (T['n_jc'].cpu().numpy().reshape(-1) > 0)
    res = {'class': cls, 'guide': guide, 'rows': int(N), 'jockeys': int(J), 'horses': int(K), 'steps': f['steps'], 'stop': f['stop'], 'seconds': f['seconds'],
           'truth': {'tau_alpha': tau_a, 'tau_beta': tau_b, 'tau_gamma': tg, 'sigma': sig, 'nu': nu},
           'estimate': {k: {'mean': float(v.mean()), 'sd': float(v.std()), 'ci': [float(np.quantile(v.cpu().numpy(), .025)), float(np.quantile(v.cpu().numpy(), .975))]}
                        for k, v in {'tau_alpha': gp['tau_a'], 'tau_beta': gp['tau_b'], 'tau_gamma': gp['tau_g'], 'sigma': gp['sigma'], 'nu': gp['nu']}.items()},
           'alpha_recovery': rec(al_, a_true), 'beta_recovery_cells_with_rows': rec(be_[:, cellok], b_true[cellok])}
    p = OUT / ('a1_synth.json' if guide == 'meanfield' else f'a1_synth_{guide}.json')
    p.write_text(json.dumps(jsonable(res), ensure_ascii=False, indent=1), encoding='utf-8')
    return res


def collect():
    s = {'fit_end': FIT_END, 'classes': {}}
    for c in CLASSES:
        p = OUT / f'a1_class_{c}.json'
        if p.exists():
            s['classes'][c] = json.loads(p.read_text(encoding='utf-8'))
            s['max_source_date'] = s['classes'][c].get('max_source_date')
    for name in ('nuts', 'synth', 'synth_joint', 'nuts_joint'):
        p = OUT / f'a1_{name}.json'
        if p.exists():
            s[name] = json.loads(p.read_text(encoding='utf-8'))
    (OUT / 'a1_summary.json').write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')
    return s


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['class', 'nuts', 'synth', 'collect', 'nutsjoint'])
    ap.add_argument('--cls', default='S3')
    ap.add_argument('--inits', type=int, nargs='+', default=[0, 1, 2])
    ap.add_argument('--cap', type=int, default=20000)
    ap.add_argument('--batch', type=int, default=8192)
    ap.add_argument('--n-jockeys', type=int, default=50)
    ap.add_argument('--warmup', type=int, default=400)
    ap.add_argument('--samples', type=int, default=600)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--guide', default='meanfield')
    ap.add_argument('--no-full', action='store_true')
    ap.add_argument('--no-ordinal', action='store_true')
    a = ap.parse_args()
    (OUT / 'logs').mkdir(exist_ok=True, parents=True)
    if a.cmd == 'class':
        info = run_class(a.cls, a.inits, a.cap, a.batch, OUT / 'logs' / f'a1_{a.cls}.log', not a.no_full, not a.no_ordinal)
        print(json.dumps(jsonable({k: info[k] for k in ('class', 'rows_train', 'init_stability')}), ensure_ascii=False))
    elif a.cmd == 'nuts':
        res = run_nuts(a.cls, a.n_jockeys, a.warmup, a.samples, a.seed, a.cap, a.batch, OUT / 'logs' / 'a1_nuts.log')
        print(json.dumps(jsonable(res['global_comparison']), ensure_ascii=False))
    elif a.cmd == 'synth':
        res = run_synth(a.cls, a.n_jockeys, a.seed, a.cap, a.batch, OUT / 'logs' / 'a1_synth.log', a.guide)
        print(json.dumps(jsonable(res), ensure_ascii=False))
    elif a.cmd == 'nutsjoint':
        print(json.dumps(jsonable(run_joint_vs_nuts(a.cls, a.n_jockeys, a.cap, a.batch, OUT / 'logs' / 'a1_nuts_joint.log'))))
    else:
        collect()



def run_joint_vs_nuts(cls, n_jockeys, cap, batch, out_log):
    """7.3 fallback check: the same small SVI with guide='joint' (low-rank normal over globals + all jockey effects) compared with the saved
    NUTS samples of run_nuts (taus, alpha).  Writes a1_nuts_joint.json."""
    torch.set_default_dtype(torch.float64)
    q, scales, D, meta = small_design(cls, n_jockeys)
    T = to_device(D, torch.float64)
    sv = torch.load(OUT / 'a1_nuts_samples.pt', weights_only=False)
    logf = open(out_log, 'a', encoding='utf-8')
    log = lambda s: (logf.write(s + chr(10)), logf.flush())  # noqa: E731
    f = fit_svi(T, {'lik': 't', 'guide': 'joint', 'rank': 20}, seed=0, cap=cap, batch=batch, log=log)
    dr = draws(f, 4000, 1, torch.float64)
    gp = split_global(dr['glob'], 't', T['P'])
    res = {'guide': 'joint rank 20', 'steps': f['steps'], 'stop': f['stop'], 'seconds': f['seconds'], 'tau': {}}
    for k, v in (('tau_alpha', gp['tau_a']), ('tau_beta', gp['tau_b']), ('tau_gamma', gp['tau_g'])):
        a, b = v.cpu().numpy(), sv['nuts_tau'][k]
        res['tau'][k] = {'svi_mean': float(a.mean()), 'svi_sd': float(a.std()), 'nuts_mean': float(b.mean()), 'nuts_sd': float(b.std()), 'sd_ratio': float(a.std() / b.std())}
    al_ = (gp['tau_a'][:, None] * dr['za']).cpu().numpy()
    res['alpha_sd_ratio_median'] = float(np.median(al_.std(0) / sv['nuts_alpha'].std(0)))
    res['alpha_corr_means'] = float(np.corrcoef(al_.mean(0), sv['nuts_alpha'].mean(0))[0, 1])
    (OUT / 'a1_nuts_joint.json').write_text(json.dumps(jsonable(res), ensure_ascii=False, indent=1), encoding='utf-8')
    return res


if __name__ == '__main__':
    main()
