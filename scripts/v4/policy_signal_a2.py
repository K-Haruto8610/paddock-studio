"""v4 A2: jockey / horse policy-signal measurements (design 7.4).  Thresholds, targets and definitions are read from outputs/v4/a_prereg.json.

  python -I scripts/v4/policy_signal_a2.py prep           null-model residuals per (period, class)   -> outputs/v4/a2_resid.pkl
  python -I scripts/v4/policy_signal_a2.py fpr [--reps 200] [--perms 1000] [--workers 12]           -> outputs/v4/a2_fpr.json (timestamped, written before C1)
  python -I scripts/v4/policy_signal_a2.py c1                                                      -> outputs/v4/a2_c1.json
  python -I scripts/v4/policy_signal_a2.py c2                                                      -> outputs/v4/a2_c2.json
  python -I scripts/v4/policy_signal_a2.py c3 [--workers N]                                        -> outputs/v4/a2_c3_*.pkl, a2_c3.json
  python -I scripts/v4/policy_signal_a2.py horse                                                   -> tau_gamma / explained variance (not judged)
  python -I scripts/v4/policy_signal_a2.py collect                                                 -> outputs/v4/a_signal.json
Fits are made by scripts/v4/a2_fits.py; in-period tables by scripts/v4/a2_tables.py; EB / permutation core in scripts/v4/a2_eb.py.
"""
import argparse
import json
import multiprocessing as mp
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import a2_eb as eb  # noqa: E402

OUT = HERE.parents[1] / 'outputs' / 'v4'
PREREG = json.loads((OUT / 'a_prereg.json').read_text(encoding='utf-8'))
CLASSES = PREREG['targets']['classes']
PERIODS = ['P1', 'P2']
CLIP_Q = 0.995           # registered: +/- sigma_hat * t_nu_hat(0.995)
MIN_RIDES = 200          # registered: >= 200 rides (all classes counted) in both periods
RHO_FLOOR = 0.30         # registered C1 floor
N_PERM = 1000
FPR_BAND = (4, 16)
# these three are read from the registration text (they are prose there); asserted so a change of the file is noticed
assert '0.30' in PREREG['jockey_signal']['C1_reproducibility_7_4_2']['threshold']
assert '1,000' in PREREG['jockey_signal']['C1_reproducibility_7_4_2']['permutation']
assert '[4, 16]' in PREREG['jockey_signal']['false_positive_check']['pass']
assert 't_{nu_hat}(0.995)' in PREREG['jockey_signal']['C1_reproducibility_7_4_2']['robustification']


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def jsonable(o):
    if isinstance(o, dict):
        return {str(k) if not isinstance(k, tuple) else '|'.join(map(str, k)): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, float) and not np.isfinite(o):
        return None
    return o


def target_names():
    return [(c, k) for c in CLASSES for k in range(10)]     # k = 0 alpha, 1..9 beta cell k


def tname(c, k):
    return f'{c}:alpha' if k == 0 else f'{c}:beta_cell_{k}'


# ------------------------------------------------------------------------------------------------ rides and residuals
def load_rides():
    """Global ride list of both period tables (jockey, stratum, ride-level ability) and the eligibility of jockeys."""
    parts = []
    for per in PERIODS:
        t = pd.read_pickle(OUT / f'a2_table_{per}.pkl')
        r = t.drop_duplicates('ride_id')[['ride_id', 'jockey', 'date', 'venue', 'cls', 'rating_pre', 'figure_pre']].copy()
        r['period'] = per
        parts.append(r)
    rides = pd.concat(parts, ignore_index=True)
    jc = pd.Categorical(rides.jockey.astype(str))
    rides['j'] = jc.codes.astype(np.int64)
    rides['strat'] = pd.factorize(rides.date + '-' + rides.venue.astype(str) + '-' + rides.cls.astype(str))[0]
    J = len(jc.categories)
    n = {p: np.bincount(rides.j[rides.period == p], minlength=J) for p in PERIODS}
    elig = np.flatnonzero((n['P1'] >= MIN_RIDES) & (n['P2'] >= MIN_RIDES))
    return rides, J, elig, list(jc.categories), n


def prep():
    """Per (period, class): residuals of the null model (y minus the posterior-mean linear predictor, horse effect included), clip bound."""
    import a2_fits as af
    import policy_signal as ps
    rides, J, elig, jnames, n = load_rides()
    ride_of = pd.Series(np.arange(len(rides)), index=rides.ride_id)
    out = {'rides': rides, 'J': J, 'elig': elig, 'jnames': jnames, 'ride_counts': n, 'cells': {}, 'info': {}}
    for per in PERIODS:
        for cls in CLASSES:
            f = ps.load_fit(af.fit_path(f'null_{per}_{cls}'))
            fit, scales = f['fit'], f['scales']
            df, meta = af.period_rows(per, cls)
            D = ps.make_design(df, scales, (fit['jockeys'], fit['horses']))
            assert D['X'].shape[1] == fit['P']
            mu = ps.predict(fit, D, S=40, seed=0)
            summ = ps.posterior_summary(fit)
            sig, nu = summ['sigma']['mean'], summ['nu']['mean']
            c = sig * float(stats.t.ppf(CLIP_Q, nu))
            r = D['y'].astype(np.float64) - mu.astype(np.float64)
            out['cells'][(per, cls)] = {'r': r, 'cell': D['cell'], 'ride': ride_of.reindex(df.ride_id).to_numpy().astype(np.int64),
                                        'sigma': sig, 'nu': nu, 'clip': c}
            out['info'][(per, cls)] = {'rows': int(len(df)), 'steps': fit['steps'], 'stop': fit['stop'], 'seconds': fit['seconds'], 'sigma': sig, 'nu': nu,
                                       'clip': c, 'tau_gamma': summ['tau_gamma'], 'clipped_share': float((np.abs(r) > c).mean()),
                                       'resid_sd': float(r.std()), 'resid_mad_sd': float(1.4826 * np.median(np.abs(r - np.median(r)))),
                                       'rows_without_cell': int((D['cell'] < 0).sum()), 'cell_counts': np.bincount(D['cell'][D['cell'] >= 0], minlength=9).tolist(),
                                       'tercile_boundaries': scales['terc'], 'max_source_date': meta['max_source_date']}
            print('prep', per, cls, out['info'][(per, cls)]['clipped_share'], flush=True)
    pd.to_pickle(out, OUT / 'a2_resid.pkl')
    return out


def build_parts(cells, noise=None, rng=None, center=False):
    """Sufficient-statistic parts per (class, period).  noise=None: the real residuals; else synthetic Student-t noise from the null model."""
    parts = {}
    for (per, cls), d in cells.items():
        if noise is None:
            r = d['r']
        else:
            r = d['sigma'] * rng.standard_t(d['nu'], len(d['r']))
        r = np.clip(r, -d['clip'], d['clip'])
        if center:      # post-hoc variant: remove the grand mean of the clipped residuals of the (class, period) before the EB
            r = r - r.mean()
        parts[(cls, per)] = eb.make_part(r, d['ride'], d['cell'])
    return parts


class Ctx:
    """Everything the permutation loops need (built once per process)."""

    def __init__(self, R):
        self.cells = R['cells']
        self.rides = R['rides']
        self.J, self.elig = R['J'], R['elig']
        self.j = self.rides.j.to_numpy()
        self.perm = eb.Perm(self.rides.strat.to_numpy())
        self.per = self.rides.period.to_numpy()
        self.ab = {k: self.rides[k].to_numpy(np.float64) for k in ('rating_pre', 'figure_pre')}


def run_one(ctx, parts, n_perm, rng, with_ability=False):
    """Real statistics and n_perm permutation maxima for one residual set.  Returns rho_real (4,10), perm maxima (n,), perm rho (n,4,10)."""
    rho_real, taus = eb.stats_all(parts, ctx.j, ctx.J, ctx.elig, CLASSES)
    mx = np.empty(n_perm)
    allrho = np.empty((n_perm, len(CLASSES), 10), np.float32)
    ab = {}
    if with_ability:
        ab = {(k, p): np.empty(n_perm) for k in ctx.ab for p in PERIODS}
    for i in range(n_perm):
        jp = ctx.perm(ctx.j, rng)
        rho, _ = eb.stats_all(parts, jp, ctx.J, ctx.elig, CLASSES)
        mx[i] = eb.max_stat(rho)
        allrho[i] = rho
        if with_ability:
            for k, v in ctx.ab.items():
                for p in PERIODS:
                    ab[(k, p)][i] = ability_spread(ctx, jp, v, p)
    return rho_real, mx, allrho, taus, ab


def ability_spread(ctx, jr, v, per):
    """SD across the eligible jockeys of the mean ability of the horses they rode (one number per period)."""
    m = (ctx.per == per) & ~np.isnan(v)
    cnt = np.bincount(jr[m], minlength=ctx.J)
    s = np.bincount(jr[m], v[m], minlength=ctx.J)
    e = ctx.elig
    return float(np.std(s[e] / np.maximum(cnt[e], 1)))


# ------------------------------------------------------------------------------------------------ false-positive check
_G = {}


def _init_worker(path):
    R = pd.read_pickle(path)
    _G['ctx'] = Ctx(R)


def _fpr_rep(args):
    rep, n_perm, center = args
    ctx = _G['ctx']
    t0 = time.time()
    rng_n = np.random.default_rng(10_000 + rep)
    parts = build_parts(ctx.cells, noise=True, rng=rng_n, center=center)
    rng_p = np.random.default_rng(50_000 + rep)
    rho_real, mx, _, _, _ = run_one(ctx, parts, n_perm, rng_p)
    stat = eb.max_stat(rho_real)
    thr = float(np.quantile(mx, 0.95))
    return {'rep': rep, 'stat': stat, 'thr95': thr, 'positive': bool(stat > thr), 'max_over_targets_argmax': int(np.argmax(np.where(np.isnan(rho_real), -np.inf, rho_real))),
            'passes_floor_0.30': bool(stat >= RHO_FLOOR), 'seconds': round(time.time() - t0, 1)}


def fpr(reps=200, n_perm=N_PERM, workers=12, center=False):
    path = OUT / 'a2_resid.pkl'
    if not path.exists():
        prep()
    sfx = '_centered' if center else ''
    res_path = OUT / f'a2_fpr{sfx}_partial.json'
    done = {}
    if res_path.exists():
        done = {r['rep']: r for r in json.loads(res_path.read_text())['reps']}
    todo = [(r, n_perm, center) for r in range(reps) if r not in done]
    t0 = time.time()
    if todo:
        with mp.get_context('spawn').Pool(workers, initializer=_init_worker, initargs=(str(path),)) as pool:
            for i, r in enumerate(pool.imap_unordered(_fpr_rep, todo)):
                done[r['rep']] = r
                if (i + 1) % 5 == 0 or i + 1 == len(todo):
                    res_path.write_text(json.dumps({'reps': list(done.values())}), encoding='utf-8')
                    print(f'fpr {len(done)}/{reps} {time.time() - t0:.0f}s positives so far {sum(x["positive"] for x in done.values())}', flush=True)
    rows = [done[r] for r in range(reps)]
    npos = int(sum(r['positive'] for r in rows))
    out = {'written': now(), 'written_before_real_C1': not center, 'variant': 'grand-mean-centered residuals (post hoc, after the as-run C1 was seen)' if center else 'as run (no centering)',
           'definition': PREREG['jockey_signal']['false_positive_check'], 'replicates': reps, 'permutations_per_replicate': n_perm,
           'positives': npos, 'band': list(FPR_BAND), 'in_band': bool(FPR_BAND[0] <= npos <= FPR_BAND[1]),
           'positives_with_0.30_floor_(not_registered_for_this_check)': int(sum(r['positive'] and r['passes_floor_0.30'] for r in rows)),
           'stat_mean': float(np.mean([r['stat'] for r in rows])), 'thr95_mean': float(np.mean([r['thr95'] for r in rows])),
           'seconds_wall': round(time.time() - t0, 1), 'workers': workers,
           'residual_info': {f'{p}|{c}': {k: v for k, v in jsonable(i).items() if k in ('sigma', 'nu', 'clip', 'rows')} for (p, c), i in pd.read_pickle(path)['info'].items()},
           'replicates_detail': rows}
    (OUT / f'a2_fpr{sfx}.json').write_text(json.dumps(jsonable(out), ensure_ascii=False, indent=1), encoding='utf-8')
    print('FPR', npos, 'in band', out['in_band'], flush=True)
    return out


# ------------------------------------------------------------------------------------------------ C1
def spearman_ties(a, b):
    if np.std(a) == 0 or np.std(b) == 0:
        return float('nan')
    return float(stats.spearmanr(a, b)[0])


def c1(center=False):
    sfx = '_centered' if center else ''
    fp = json.loads((OUT / f'a2_fpr{sfx}.json').read_text(encoding='utf-8'))
    assert fp['written'] and (center or fp['written_before_real_C1'])
    R = pd.read_pickle(OUT / 'a2_resid.pkl')
    ctx = Ctx(R)
    t0 = time.time()
    parts = build_parts(ctx.cells, center=center)
    rng = np.random.default_rng(2026)
    rho_real, mx, allrho, taus, ab = run_one(ctx, parts, N_PERM, rng, with_ability=True)
    thr95 = float(np.quantile(mx, 0.95))
    res = {'written': now(), 'variant': 'grand-mean-centered residuals (post hoc)' if center else 'as run (no centering)', 'fpr_in_band': fp['in_band'], 'fpr_positives': fp['positives'], 'eligible_jockeys': int(len(ctx.elig)), 'permutations': N_PERM,
           'max_stat_null_95': thr95, 'max_stat_null_quantiles': {q: float(np.quantile(mx, q)) for q in (0.5, 0.9, 0.95, 0.99)},
           'rule': PREREG['jockey_signal']['C1_reproducibility_7_4_2']['threshold'], 'targets': {}}
    for ci, c in enumerate(CLASSES):
        for k in range(10):
            rho = float(rho_real[ci, k])
            per_t = allrho[:, ci, k]
            res['targets'][tname(c, k)] = {'rho': rho, 'floor_0.30': bool(rho >= RHO_FLOOR), 'above_max_null_95': bool(rho > thr95),
                                           'C1_pass': bool(rho >= RHO_FLOOR and rho > thr95 and fp['in_band']),
                                           'own_null_95_(reference)': float(np.nanquantile(per_t, 0.95)), 'p_perm_max_(reference)': float((1 + (mx >= rho).sum()) / (1 + N_PERM))}
    res['taus_real_eb'] = {f'{c}|{p}': {'tau_alpha': v[0], 'tau_beta': v[1]} for (c, p), v in taus.items()}
    # exchangeability: spread across eligible jockeys of the mean ability of the ridden horses
    exch = {}
    for k in ctx.ab:
        for p in PERIODS:
            real = ability_spread(ctx, ctx.j, ctx.ab[k], p)
            pm = ab[(k, p)]
            exch[f'{k}|{p}'] = {'real_sd_across_jockeys': real, 'permuted_sd_mean': float(pm.mean()), 'permuted_sd_q025': float(np.quantile(pm, .025)),
                                'permuted_sd_q975': float(np.quantile(pm, .975)), 'ratio_permuted_mean_over_real': float(pm.mean() / real)}
    res['exchangeability'] = exch
    res['seconds'] = round(time.time() - t0, 1)
    # Pyro full-model posterior means (reference only)
    res['pyro_full_reference'] = pyro_reference(ctx)
    (OUT / f'a2_c1{sfx}.json').write_text(json.dumps(jsonable(res), ensure_ascii=False, indent=1), encoding='utf-8')
    np.save(OUT / f'a2_c1{sfx}_perm_max.npy', mx)
    print(json.dumps(jsonable({k: res[k] for k in ('max_stat_null_95', 'exchangeability')}), indent=1))
    return res


def pyro_reference(ctx):
    import a2_fits as af
    import policy_signal as ps
    names = ctx.rides.drop_duplicates('j').set_index('j').jockey.astype(str)
    out = {}
    for cls in CLASSES:
        est = {}
        for per in PERIODS:
            path = af.fit_path(f'full_{per}_{cls}')
            if not path.exists():
                out[cls] = 'missing fit'
                break
            f = ps.load_fit(path)
            fit = f['fit']
            s = ps.posterior_summary(fit)
            jm = {j: i for i, j in enumerate(fit['jockeys'])}
            ix = np.array([jm.get(str(names.get(int(e), '')), -1) for e in ctx.elig])
            ok = ix >= 0
            a = np.where(ok, s['alpha']['mean'][ix.clip(0)], np.nan)
            b = np.where(ok[:, None], s['beta']['mean'][ix.clip(0)], np.nan)
            est[per] = (np.column_stack([a, b]), fit['steps'], fit['stop'])
        else:
            both = ~np.isnan(est['P1'][0][:, 0]) & ~np.isnan(est['P2'][0][:, 0])
            rho = [spearman_ties(est['P1'][0][both, k], est['P2'][0][both, k]) for k in range(10)]
            out[cls] = {'rho': {tname(cls, k): rho[k] for k in range(10)}, 'jockeys_in_both_fits': int(both.sum()),
                        'steps_stop': {p: [est[p][1], est[p][2]] for p in PERIODS}}
    return out


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['prep', 'fpr', 'c1', 'c2', 'c3', 'horse', 'collect'])
    ap.add_argument('--reps', type=int, default=200)
    ap.add_argument('--perms', type=int, default=N_PERM)
    ap.add_argument('--workers', type=int, default=12)
    ap.add_argument('--center', action='store_true')
    a = ap.parse_args()
    if a.cmd == 'prep':
        prep()
    elif a.cmd == 'fpr':
        fpr(a.reps, a.perms, a.workers, a.center)
    elif a.cmd == 'c1':
        c1(a.center)
    else:
        import importlib
        mod = importlib.import_module('a2_tail')
        getattr(mod, a.cmd)(a)


if __name__ == '__main__':
    main()
