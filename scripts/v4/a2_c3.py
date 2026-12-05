"""v4 A2 C3: jockey-change check (design 7.4 item 4, F-17).  Monthly cutoffs; no Pyro refit per pair or per cutoff.

  python -I scripts/v4/a2_c3.py run [--workers N] [--months 202406 ...]   -> outputs/v4/a2_c3_m/<month>.pkl (resumable)
  python -I scripts/v4/a2_c3.py agg                                       -> outputs/v4/a2_c3.json

Per cutoff month m (cut = first day of m; the pairs are those whose run 1 is in m; T = the horses of those pairs, change and control alike):
  E2 widths      transitions.e2_widths on runs without T, races before cut
  mark norms     transitions.mark_norms on races before cut (race-level)
  pace_expected  pace_expect.forward(S, '00000000', cut, tail=True): races before cut by the 8-chunk forward procedure, races from cut by
                 pace_expect.fit_at(cut)  (race-level; T not removable from races)
  figure_pre/sd  figure_index.fit_model on runs without T, [None, cut), variant 'p'; applied (frozen) to every run
  rows           transitions.build_rows / history / assemble with those scales, races before the end of m plus the run-2 races
  state part     per class: prepare_scales + make_design (A1) on rows before cut without T; closed-form ridge (intercept unpenalised, lambda = 1 on
                 standardised columns); residual -> Student-t scale (scipy fit) -> clip at +/- sigma t_nu(0.995) -> horse EB (moments) -> clip again
  jockey effects EB from (jockey, cell) sufficient statistics of the same rows (a2_eb.eb_from_stats); unseen jockey -> 0
  prediction     (i) run-2 rows with the ability columns (policy_signal.ABILITY) of run 1's ride; (ii) run-2 rows as they are
  outcome y      mean over run-2 rows in scope of (d_gap - state part) minus the same for run 1's rows in scope
"""
import argparse
import json
import multiprocessing as mp
import sys
import time
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import a2_eb as eb  # noqa: E402
import transitions as tr  # noqa: E402

OUT = HERE.parents[1] / 'outputs' / 'v4'
PREREG = json.loads((OUT / 'a_prereg.json').read_text(encoding='utf-8'))
CLASSES = PREREG['targets']['classes']
C3 = PREREG['jockey_signal']['C3_jockey_change_7_4_4']
assert '20250901' in C3['pairs'] and '2,000' in C3['threshold']
LAST_RUN2 = '20250901'      # registered: second run before 2025-09-01
DIST_TOL = 200
RIDGE = 1.0
B_BOOT = 2000
Z_GUARD = 1e3
MDIR = OUT / 'a2_c3_m'
_W = {}


def month_after(m):
    y, mo = int(m[:4]), int(m[4:6])
    return f'{y + (mo == 12)}{(mo % 12) + 1:02d}01'


def load_globals():
    if 'runs' in _W:
        return _W
    import pace_expect as pe
    import figure_index as fi
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    _W.update(runs=runs, races=races, S=pe.load_source(runs, races), pe=pe, fi=fi, ageg=fi.load_ageg(), Dfull=fi.get_data())
    _W['pairs'] = make_pairs(runs, races)
    return _W


def make_pairs(runs, races):
    r = runs[['RACE_CODE', 'UMABAN', 'horse', 'date', 'jockey']].copy()
    r['jockey'] = r.jockey.astype(str)
    r['surface'] = races.surface.reindex(r.RACE_CODE).to_numpy()
    r['distance'] = races.distance.reindex(r.RACE_CODE).to_numpy()
    r = r.sort_values(['horse', 'date', 'RACE_CODE', 'UMABAN']).reset_index(drop=True)
    n = r.groupby('horse', sort=False).shift(-1)
    ok = n.date.notna() & (n.surface == r.surface) & ((n.distance - r.distance).abs() <= DIST_TOL) & (n.date < LAST_RUN2)
    p = pd.DataFrame({'horse': r.horse[ok], 'race1': r.RACE_CODE[ok], 'uma1': r.UMABAN[ok].astype(int), 'date1': r.date[ok], 'jockey1': r.jockey[ok],
                      'race2': n.RACE_CODE[ok], 'uma2': n.UMABAN[ok].astype(int), 'date2': n.date[ok], 'jockey2': n.jockey[ok]}).reset_index(drop=True)
    p['change'] = p.jockey1 != p.jockey2
    p['month'] = p.date1.str[:6]
    p['ride1'] = p.race1 + '-' + p.uma1.map('{:02d}'.format)
    p['ride2'] = p.race2 + '-' + p.uma2.map('{:02d}'.format)
    return p[p.date1 >= '20200201']


# ------------------------------------------------------------------------------------------------ one cutoff
def e2_widths_excl(runs, races, fit_end, exclude):
    """transitions.e2_widths with the rows of the horses in `exclude` left out of the least squares only (the race stays: its leader's
    t600 is the reference of the others, so removing the runs themselves would drop the race)."""
    ok_race = races.complete & (races.date < fit_end)
    r = runs[runs.RACE_CODE.map(ok_race).fillna(False).astype(bool)]
    size = r.groupby('RACE_CODE').UMABAN.transform('size')
    all_t = r.groupby('RACE_CODE').t600.transform('count') == size
    out = {}
    for c in (1, 2, 3, 4):
        x = r[all_t & (r.groupby('RACE_CODE')[f'c{c}_order'].transform('count') == size)]
        t0 = x[x[f'c{c}_order'] == 0].set_index('RACE_CODE').t600
        time_ = x.t600 - x.RACE_CODE.map(t0)
        keep = ~x.horse.isin(exclude).to_numpy()
        x, time_ = x[keep], time_[keep]
        A = x[[f'c{c}_{tr.SEP_COL[s]}' for s in tr.SEPS]].to_numpy(float)
        w, *_ = np.linalg.lstsq(A, time_.to_numpy(), rcond=None)
        out[c] = {'seconds': dict(zip(tr.SEPS, map(float, w))), 'rows': int(len(x)), 'races': int(x.RACE_CODE.nunique())}
    return out


def tfit_clip(r, seed=0, n=100000):
    """Student-t (nu, scale) of the residuals (location fixed at the median) and the clip bound scale * t_nu(0.995)."""
    rng = np.random.default_rng(seed)
    x = r if len(r) <= n else r[rng.choice(len(r), n, replace=False)]
    nu, loc, sc = stats.t.fit(x, floc=float(np.median(x)))
    nu = float(np.clip(nu, 2.01, 200.0))
    return nu, float(sc), float(sc * stats.t.ppf(0.995, nu))


def ridge_fit(X, y, lam=RIDGE):
    P = X.shape[1]
    A = np.zeros((P + 1, P + 1))
    b = np.zeros(P + 1)
    for i in range(0, len(X), 100000):
        xc = np.column_stack([X[i:i + 100000].astype(np.float64), np.ones(min(100000, len(X) - i))])
        A += xc.T @ xc
        b += xc.T @ y[i:i + 100000].astype(np.float64)
    R = lam * np.eye(P + 1)
    R[-1, -1] = 0.0
    w = np.linalg.solve(A + R, b)
    return w


def state_pred(X, w):
    return X.astype(np.float64) @ w[:-1] + w[-1]


def horse_eb(hid, r, K):
    n = np.bincount(hid, minlength=K).astype(float)
    s = np.bincount(hid, r, minlength=K)
    ok = n > 0
    s2 = float(np.mean(r ** 2))
    m = np.where(ok, s / np.maximum(n, 1), 0.0)
    tot = n[ok].sum()
    t2 = max((n[ok] * m[ok] ** 2).sum() / tot - s2 * ok.sum() / tot, 1e-8)
    return s / (n + s2 / t2), float(np.sqrt(t2))


def run_month(m, G=None):
    import policy_signal as ps
    G = G or load_globals()
    runs, races, S, pe, fi = G['runs'], G['races'], G['S'], G['pe'], G['fi']
    cut, end = m + '01', month_after(m)
    P = G['pairs'][G['pairs'].month == m].reset_index(drop=True)
    targets = set(P.horse)
    t0 = time.time()
    info = {'month': m, 'cut': cut, 'pairs': int(len(P)), 'change_pairs': int(P.change.sum()), 'target_horses': int(len(targets))}
    keep_runs = runs[~runs.horse.isin(targets)]
    widths = e2_widths_excl(runs, races, cut, targets)
    norms = tr.mark_norms(races, cut)
    info['e2'] = {c: {'rows': w['rows'], 'races': w['races']} for c, w in widths.items()}
    pred, _, starts = pe.forward(S, '00000000', cut, tail=True)
    info['pace_chunk_starts'] = starts
    info['t_scales'] = round(time.time() - t0, 1)
    Dest = fi.Data(keep_runs, races, G['ageg'])
    figure_model = G.get('figure_model', fi)
    mdl = figure_model.fit_model(Dest, 'fit_at', None, cut, variants=('p',))
    o = mdl.apply(G['Dfull'], ('p',), smooth=False)
    fdf = fi.to_frame(G['Dfull'], {'at': o}, {'at': mdl})
    fdf = fdf[['RACE_CODE', 'UMABAN', 'figure_pre_p_at', 'figure_sd_p_at']].rename(columns={'figure_pre_p_at': 'figure_pre_p_public', 'figure_sd_p_at': 'figure_sd_p_public'})
    info['figure_frames'] = mdl.frames
    info['t_figure'] = round(time.time() - t0, 1)
    codes = races.index[(races.date < end) | races.index.isin(P.race2)]
    t, rs, _ = tr.build_rows(runs, races, widths, norms, races_subset=codes)
    first = t[t.seg_cat == 'S0'].set_index('run')[['first_rank_end', 'first_gap_end']]
    hist = tr.history(rs, first)
    tab = tr.assemble(t, rs, races, hist, pred, fdf)
    ps.al.check(tab.columns)
    # a standardisation by an IQR that is float noise (< 1e-6; the registered A0 rule makes IQR = 0 missing) gives |z| ~ 1e13: treat as missing
    zbad = (tab.pace_actual_z.abs() > Z_GUARD).to_numpy()
    info['z_guard_rows'] = int(zbad.sum())
    tab.loc[zbad, 'pace_actual_z'] = np.nan
    info['t_rows'] = round(time.time() - t0, 1)
    train = tab[(tab.date < cut) & ~tab.horse.isin(targets)]
    info['max_source_date_train'] = str(train.date.max())
    info['train_rows'] = {c: int((train.seg_cat == c).sum()) for c in CLASSES}
    rides = pd.Index(pd.unique(np.r_[P.ride1.to_numpy(), P.ride2.to_numpy()]))
    pr = tab[tab.ride_id.isin(rides)]
    npair = len(P)
    ride1_ix = pd.Series(np.arange(len(P)), index=P.ride1)   # ride -> pair index (as run 1)
    ride2_ix = pd.Series(np.arange(len(P)), index=P.ride2)
    Yi, Yii, X = [np.full((npair, 10, len(CLASSES)), np.nan) for _ in range(3)]
    N1, N2 = [np.zeros((npair, 10, len(CLASSES))) for _ in range(2)]
    ab_cols = ps.ABILITY
    ab1 = pr.drop_duplicates('ride_id').set_index('ride_id')[ab_cols]
    cls_info = {}
    for ci, cls in enumerate(CLASSES):
        tc = train[train.seg_cat == cls].reset_index(drop=True)
        sc = ps.prepare_scales(tc, cls, info['max_source_date_train'])
        ids = ps.build_ids(tc)
        D = ps.make_design(tc, sc, ids)
        w = ridge_fit(D['X'], D['y'])
        r0 = D['y'].astype(np.float64) - state_pred(D['X'], w)
        nu, sg, clip = tfit_clip(r0)
        rc = np.clip(r0, -clip, clip)
        gam, tg = horse_eb(D['hid'], rc, len(ids[1]))
        r1 = np.clip(r0 - gam[D['hid']], -clip, clip)
        J = len(ids[0])
        n = np.bincount(D['jid'] * eb.NB + np.where(D['cell'] >= 0, D['cell'], 9), minlength=J * eb.NB).reshape(J, eb.NB).astype(float)
        s = np.bincount(D['jid'] * eb.NB + np.where(D['cell'] >= 0, D['cell'], 9), weights=r1, minlength=J * eb.NB).reshape(J, eb.NB)
        alpha, beta, taus = eb.eb_from_stats(n, s, float(np.mean(r1 ** 2)))
        jmap = pd.Series(np.arange(J), index=ids[0])
        cls_info[cls] = {'nu': nu, 'sigma': sg, 'clip': clip, 'tau_gamma': tg, 'tau_alpha': taus[0], 'tau_beta': taus[1], 'jockeys': J, 'rows': int(len(tc))}

        pc = pr[pr.seg_cat == cls].reset_index(drop=True)
        if not len(pc):
            continue
        # (ii) as is; (i) run-2 rows with run 1's ability columns
        Dii = ps.make_design(pc, sc, ids)
        mu_ii = state_pred(Dii['X'], w)
        e_ii = Dii['y'].astype(np.float64) - mu_ii
        is2 = pc.ride_id.isin(P.ride2).to_numpy()
        pc2 = pc[is2].copy()
        src = P.set_index('ride2').reindex(pc2.ride_id).ride1.to_numpy()   # NB: a ride can be run 2 of one pair only
        for c in ab_cols:
            pc2[c] = ab1[c].reindex(src).to_numpy()
        Di = ps.make_design(pc2, sc, ids)
        e_i = Di['y'].astype(np.float64) - state_pred(Di['X'], w)
        jid_of = lambda names: jmap.reindex(names.astype(str)).fillna(-1).to_numpy().astype(int)    # noqa: E731
        # group sums per (pair, scope): key = pair*10 + bucket (bucket 9 = no cell), scopes: alpha = all buckets, beta k = bucket k
        def sums(cell, e, pair_ix):
            ok = ~np.isnan(pair_ix)
            pi = pair_ix[ok].astype(int)
            b = np.where(cell[ok] >= 0, cell[ok], 9)
            key = pi * 10 + b
            nn = np.bincount(key, minlength=npair * 10).reshape(npair, 10).astype(float)
            ss = np.bincount(key, weights=e[ok], minlength=npair * 10).reshape(npair, 10)
            return nn, ss
        is1 = pc.ride_id.isin(P.ride1).to_numpy()
        p1 = ride1_ix.reindex(pc.ride_id).to_numpy().astype(float)
        n1, s1 = sums(Dii['cell'], e_ii, np.where(is1, p1, np.nan))
        p2ii = ride2_ix.reindex(pc.ride_id).to_numpy().astype(float)
        n2ii, s2ii = sums(Dii['cell'], e_ii, np.where(is2, p2ii, np.nan))
        p2i = ride2_ix.reindex(pc2.ride_id).to_numpy().astype(float)
        n2i, s2i = sums(Di['cell'], e_i, p2i)

        def scoped(nn, ss):
            nk, sk = nn[:, :9], ss[:, :9]
            na, sa = nn.sum(1, keepdims=True), ss.sum(1, keepdims=True)
            return np.hstack([na, nk]), np.hstack([sa, sk])
        nA1, sA1 = scoped(n1, s1)
        nA2i, sA2i = scoped(n2i, s2i)
        nA2ii, sA2ii = scoped(n2ii, s2ii)
        v_i = (nA1 > 0) & (nA2i > 0)
        v_ii = (nA1 > 0) & (nA2ii > 0)
        with np.errstate(invalid='ignore', divide='ignore'):
            Yi[:, :, ci] = np.where(v_i, sA2i / nA2i - sA1 / nA1, np.nan)
            Yii[:, :, ci] = np.where(v_ii, sA2ii / nA2ii - sA1 / nA1, np.nan)
        N1[:, :, ci], N2[:, :, ci] = nA1, nA2i
        # predictor: alpha, alpha + beta_cell of the new minus the old jockey (cutoff estimates)
        jo, jn = jid_of(P.jockey1), jid_of(P.jockey2)
        ab_eff = np.hstack([alpha[:, None], alpha[:, None] + beta])     # (J, 10)
        eff = lambda jj: np.where((jj >= 0)[:, None], ab_eff[jj.clip(0)], 0.0)  # noqa: E731
        X[:, :, ci] = eff(jn) - eff(jo)
    info['classes'] = cls_info
    info['seconds'] = round(time.time() - t0, 1)
    res = {'info': info, 'pairs': P[['horse', 'ride1', 'ride2', 'date1', 'date2', 'jockey1', 'jockey2', 'change']], 'Yi': Yi, 'Yii': Yii, 'X': X, 'N1': N1, 'N2': N2}
    return res


def worker(months):
    G = load_globals()
    MDIR.mkdir(exist_ok=True)
    for m in months:
        path = MDIR / f'{m}.pkl'
        if path.exists():
            continue
        try:
            res = run_month(m, G)
            pd.to_pickle(res, path)
            print('month', m, res['info']['pairs'], res['info']['seconds'], 's', flush=True)
        except Exception as e:     # month cannot be built (too little data before the cutoff etc.): recorded, not hidden
            msg = {'month': m, 'error': repr(e), 'trace': traceback.format_exc()[-1500:]}
            pd.to_pickle({'error': msg}, MDIR / f'{m}.err.pkl')
            print('month', m, 'FAILED', repr(e), flush=True)


def all_months():
    G = load_globals()
    return sorted(G['pairs'].month.unique())


# ------------------------------------------------------------------------------------------------ aggregation
def slope_boot(y, x, h, B=B_BOOT, seed=0):
    """OLS slope of y on x with intercept; horse-block bootstrap (resample horses with replacement).  y, x, h: valid pairs only."""
    n = len(y)
    if n < 10 or np.std(x) == 0:
        return None
    hu, hi = np.unique(h, return_inverse=True)
    H = len(hu)
    agg = np.column_stack([np.bincount(hi), np.bincount(hi, x), np.bincount(hi, y), np.bincount(hi, x * y), np.bincount(hi, x * x)]).astype(float)
    tot = agg.sum(0)

    def sl(a):
        nn, sx, sy, sxy, sxx = a
        v = sxx - sx * sx / nn
        return (sxy - sx * sy / nn) / v if v > 0 else np.nan
    est = sl(tot)
    icpt = (tot[2] - est * tot[1]) / tot[0]
    rng = np.random.default_rng(seed)
    sls = []
    for i in range(0, B, 250):
        k = min(250, B - i)
        W = rng.multinomial(H, np.full(H, 1.0 / H), size=k).astype(np.float64)
        a = W @ agg
        v = a[:, 4] - a[:, 1] ** 2 / a[:, 0]
        with np.errstate(invalid='ignore', divide='ignore'):
            sls.append((a[:, 3] - a[:, 1] * a[:, 2] / a[:, 0]) / v)
    sls = np.concatenate(sls)
    lo, hi_ = np.nanquantile(sls, [0.025, 0.975])
    return {'slope': float(est), 'intercept': float(icpt), 'ci95': [float(lo), float(hi_)], 'n_pairs': int(n), 'n_horses': int(H),
            'pass': bool(est > 0 and lo > 0), 'sd_x': float(np.std(x)), 'sd_y': float(np.std(y))}


def mean_boot(y, h, B=B_BOOT, seed=1):
    hu, hi = np.unique(h, return_inverse=True)
    H = len(hu)
    agg = np.column_stack([np.bincount(hi), np.bincount(hi, y)]).astype(float)
    rng = np.random.default_rng(seed)
    ms = []
    for i in range(0, B, 250):
        W = rng.multinomial(H, np.full(H, 1.0 / H), size=min(250, B - i)).astype(np.float64)
        a = W @ agg
        ms.append(a[:, 1] / a[:, 0])
    ms = np.concatenate(ms)
    return {'mean': float(y.mean()), 'ci95': [float(np.quantile(ms, .025)), float(np.quantile(ms, .975))], 'n_pairs': int(len(y)), 'n_horses': int(H)}


def aggregate(min_cut='20200201', tag='all'):
    files = sorted(MDIR.glob('*.pkl'))
    ok = [pd.read_pickle(f) for f in files if not f.name.endswith('.err.pkl')]
    errs = [pd.read_pickle(f)['error'] for f in files if f.name.endswith('.err.pkl')]
    ok = [r for r in ok if r['info']['cut'] >= min_cut]
    P = pd.concat([r['pairs'].assign(month=r['info']['month']) for r in ok], ignore_index=True)
    Yi = np.concatenate([r['Yi'] for r in ok])
    Yii = np.concatenate([r['Yii'] for r in ok])
    X = np.concatenate([r['X'] for r in ok])
    chg = P.change.to_numpy()
    h = P.horse.to_numpy()
    res = {'tag': tag, 'min_cut': min_cut, 'months_built': [r['info']['month'] for r in ok], 'months_failed': [{'month': e['month'], 'error': e['error']} for e in errs],
           'pairs': int(len(P)), 'change_pairs': int(chg.sum()), 'control_pairs': int((~chg).sum()), 'targets': {}}
    for ci, c in enumerate(CLASSES):
        for k in range(10):
            name = f'{c}:alpha' if k == 0 else f'{c}:beta_cell_{k}'
            out = {}
            for lab, Y in (('i_judged', Yi), ('ii_reference', Yii)):
                y, x = Y[:, k, ci], X[:, k, ci]
                m = chg & ~np.isnan(y)
                out[lab] = slope_boot(y[m], x[m], h[m])
                mc = ~chg & ~np.isnan(y)
                out[lab + '_controls_mean_y'] = mean_boot(y[mc], h[mc]) if mc.sum() > 10 else None
                out[lab + '_change_mean_y'] = mean_boot(y[m], h[m]) if m.sum() > 10 else None
            res['targets'][name] = out
    return res


def agg_main():
    res = aggregate()
    res_21 = aggregate('20210101', 'sensitivity_cut_ge_20210101')
    (OUT / 'a2_c3.json').write_text(json.dumps({'primary': res, 'sensitivity': res_21}, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    for k, v in res['targets'].items():
        a = v['i_judged']
        print(k, None if a is None else (round(a['slope'], 4), [round(x, 4) for x in a['ci95']], a['n_pairs'], a['pass']))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'agg', 'months'])
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--months', nargs='*')
    a = ap.parse_args()
    if a.cmd == 'months':
        print(all_months())
    elif a.cmd == 'agg':
        agg_main()
    else:
        months = a.months or all_months()
        MDIR.mkdir(exist_ok=True)
        chunks = [months[i::a.workers] for i in range(a.workers)]
        if a.workers == 1:
            worker(months)
        else:
            with mp.get_context('spawn').Pool(a.workers) as pool:
                pool.map(worker, chunks)


if __name__ == '__main__':
    main()
