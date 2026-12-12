"""v4 B-0: recovery test of the physics estimator on synthetic data in the real observation form
(design 8.6 / F-23; registration outputs/v4/b_prereg.json "B-0_recovery", "B3_physics_operational", "B5_observation_model").

  python -I scripts/v4/b0_recovery.py --run [--shares 0,0.1,0.2,0.3,0.553] [--seeds 0,1,2,3,4] [--s 0,0.2] [--tag name]
  python -I scripts/v4/b0_recovery.py --separability       (kappa / s against W, profile + Hessian correlation)
  python -I scripts/v4/b0_recovery.py --summarise          (writes outputs/v4/b0_recovery.json from the per-set files)

Per set: one real 12-month window of races dated < 20250601 (the shells: venue, track, distance, field, the corners and horses with
an observation, t600 missing pattern, leader-mark count). Every real horse that ran >= 8 normal races in the window becomes a
synthetic focus horse running its first 8 (its real schedule); every other slot is a synthetic background horse (simulated, in the
field, not estimated). True parameters and the generator are in `generate`; the reduction to the real form in `observe`.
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
import physics as ph  # noqa: E402
import obs_model as om  # noqa: E402
import transitions as tr  # noqa: E402

ROOT = HERE.parents[1]
OUT = ROOT / 'outputs' / 'v4'
SETS = OUT / 'b0_sets'
FIT_END = '20250601'
NEAREST = 'nearest'     # B5 decision (registered): seconds -> symbols by the nearest E2 width, passed explicitly
# ---- data-free generator constants (registration where stated; "provisional" = not in the registration, open point)
SD_U = 0.3                     # registered: vc = condition par speed + N(0, 0.3^2)
LOGW_MU, LOGW_SD = np.log(120.0), 0.5   # registered (the --w_median option overrides LOGW_MU for a labelled sensitivity only)
DV_SET = [0.6, 0.9, 1.2]       # registered, per group
A0_GEN, B_GEN = 3.0, 0.0       # registered corner cap values in generation (y = 0)
FE_RANGE, FC_RANGE = (0.0, 0.045), (0.0, 0.025)   # provisional: early / cruise effort as fractions over vc (uniform per run)
U_BETA = (3.0, 2.0)            # provisional: U ~ Beta(3, 2) for eased runs
FIG_PERF_SD = 0.35             # provisional: run-to-run sd of the performance the synthetic figure_pre is filtered from (m/s)
N_RUNS = 8
FIG_FLAT = False   # labelled sensitivity (--fig_flat): synthetic figure_pre constant per (horse, surface) = its mean; figdev = 0, meanfig unchanged


def e2_noise_sd(runs, races):
    """E2-size symbol mismatch per corner: 1.4826 x median |residual| of the E2 regression (seconds). Corner 1..4."""
    ok_race = races.complete & (races.date < FIT_END)
    r = runs[runs.RACE_CODE.map(ok_race).fillna(False).astype(bool)]
    size = r.groupby('RACE_CODE').UMABAN.transform('size')
    all_t = r.groupby('RACE_CODE').t600.transform('count') == size
    w = om.widths()
    out = {}
    for c in (1, 2, 3, 4):
        x = r[all_t & (r.groupby('RACE_CODE')[f'c{c}_order'].transform('count') == size)]
        t0 = x[x[f'c{c}_order'] == 0].set_index('RACE_CODE').t600
        t = (x.t600 - x.RACE_CODE.map(t0)).to_numpy()
        A = x[[f'c{c}_{om.SEP_COL[s]}' for s in om.SEPS]].to_numpy(float)
        out[c] = float(1.4826 * np.median(np.abs(t - A @ om.width_vector(c, w))))
    return out


class Shared:
    """Loaded once."""

    def __init__(self):
        self.runs = pd.read_pickle(OUT / 'runs.pkl')
        self.races = pd.read_pickle(OUT / 'races.pkl')
        self.par = ph.course_par_speed(self.runs, self.races)
        self.noise = e2_noise_sd(self.runs, self.races)
        w = om.widths()
        self.widths = {c: {'seconds': w[c]} for c in w}
        self.norms = tr.mark_norms(self.races, FIT_END)
        self.kappa, self.kappa_src, self.kappa_all = ph.kappa_v3()
        self.course_cache = {}

    def course(self, venue, track, distance, smax):
        key = (int(venue), int(track), float(distance))
        if key not in self.course_cache:
            import courses as cs
            rc = cs.race_course(*key)
            k, sn, av = ph.course_arrays(*key, 200)
            self.course_cache[key] = (k, sn, av, rc.corner_x)
        k, sn, av, cx = self.course_cache[key]
        return k[:smax], sn[:smax], cx


def make_shell(sh, seed):
    """Window, slots, focus horses."""
    rng = np.random.default_rng(1000 + seed)
    starts = pd.date_range('2020-01-01', '2024-06-01', freq='MS')
    a = starts[rng.integers(len(starts))]
    lo, hi = a.strftime('%Y%m%d'), (a + pd.DateOffset(years=1)).strftime('%Y%m%d')
    races = sh.races[(sh.races.date >= lo) & (sh.races.date < hi) & sh.races.complete & (sh.races.date < FIT_END)]
    runs = sh.runs[sh.runs.RACE_CODE.isin(races.index)].copy()
    runs = runs.sort_values(['RACE_CODE', 'UMABAN']).reset_index(drop=True)
    nrm = runs[runs.normal & runs.soha.notna()].sort_values(['horse', 'date'])
    nrm['k'] = nrm.groupby('horse').cumcount()
    cnt = nrm.groupby('horse').size()
    focus = set(cnt[cnt >= N_RUNS].index)
    sel = nrm[(nrm.k < N_RUNS) & nrm.horse.isin(focus)]
    fk = pd.MultiIndex.from_arrays([sel.RACE_CODE, sel.UMABAN])
    runs['focus'] = pd.MultiIndex.from_arrays([runs.RACE_CODE, runs.UMABAN]).isin(fk)
    return races, runs, (lo, hi)


def group_key(cls, surf, dist):
    return ph.class_group(cls) * 100 + surf * 10 + ph.dist_band(dist)


def generate(sh, races, runs, share, s_true, seed, device=ph.DEV):
    """Synthetic horses, true parameters, 25 m generation. Returns per-slot arrays + times [B,H,S+1]."""
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    codes = races.index.to_numpy()
    B = len(codes)
    H = int(races.field.max())
    pos_of = {c: i for i, c in enumerate(codes)}
    bi = runs.RACE_CODE.map(pos_of).to_numpy()
    hi = runs.groupby('RACE_CODE').cumcount().to_numpy()
    horses = pd.factorize(runs.horse)[0]
    nh = horses.max() + 1
    u_true = rng.normal(0, SD_U, (nh, 2))
    logW_true = rng.normal(LOGW_MU, LOGW_SD, nh)
    surf_r = races.surface.reindex(runs.RACE_CODE).to_numpy().astype(int)
    dist_r = races.distance.reindex(runs.RACE_CODE).to_numpy(float)
    cls_r = races.cls.reindex(runs.RACE_CODE).fillna(0).to_numpy(float)
    gk = group_key(cls_r, surf_r, dist_r)
    gdv = {int(k): float(rng.choice(DV_SET)) for k in np.unique(gk)}
    dv_r = np.array([gdv[int(k)] for k in gk])
    par_r = sh.par.reindex(runs.RACE_CODE).to_numpy(float)
    vc_r = par_r + u_true[horses, surf_r]
    W_r = np.exp(logW_true[horses])
    eased = rng.random(len(runs)) < share
    U_r = np.where(eased, rng.beta(*U_BETA, len(runs)), 1.0)
    fe = rng.uniform(*FE_RANGE, len(runs))
    fc = rng.uniform(*FC_RANGE, len(runs))
    S = int(races.distance.max() // ph.DX)
    steps = (races.distance.to_numpy() // ph.DX).astype(int)
    curv = np.zeros((B, S))
    cx_all = []
    for i, c in enumerate(codes):
        r = races.loc[c]
        k, sn, cx = sh.course(r.venue, r.track, r.distance, S)
        curv[i, :len(k)] = k
        cx_all.append(cx)

    def grid(a, fill=0.0):
        g = np.full((B, H), fill)
        g[bi, hi] = a
        return torch.as_tensor(g, dtype=torch.float32, device=device)

    present = np.zeros((B, H), bool)
    present[bi, hi] = True
    glob = ph.default_glob(sh.kappa)
    glob['s'] = float(s_true)
    glob['a0'], glob['b'] = A0_GEN, B_GEN
    t = ph.simulate(torch.as_tensor(races.distance.to_numpy(), dtype=torch.float32, device=device),
                    torch.as_tensor(steps, device=device), torch.as_tensor(curv, dtype=torch.float32, device=device),
                    torch.zeros(B, S, device=device), torch.as_tensor(present, device=device), grid(vc_r, 15.0), grid(W_r, 100.0),
                    grid(dv_r, 0.9), glob, policy=dict(fe=grid(fe), fc=grid(fc), U=grid(U_r, 1.0)))
    return dict(t=t.cpu().numpy(), bi=bi, hi=hi, horses=horses, u_true=u_true, logW_true=logW_true, surf=surf_r, gdv=gdv, gk=gk,
                dv_r=dv_r, eased=eased, codes=codes, cx=cx_all, steps=steps, vc_r=vc_r, par=par_r)


def observe(sh, races, runs, gen, seed):
    """Reduce full trajectories to the real observation form. Returns synthetic runs / races frames (real columns)."""
    rng = np.random.default_rng(10 + seed)
    t = gen['t']
    codes = gen['codes']
    B = len(codes)
    runs = runs.copy()
    runs['_b'], runs['_h'] = gen['bi'], gen['hi']
    soha = np.full(len(runs), np.nan)
    t600 = np.full(len(runs), np.nan)
    last3 = np.full(len(runs), np.nan)
    lead_new = {}
    cols = {f'c{c}_{om.SEP_COL[s]}': np.full(len(runs), np.nan) for c in (1, 2, 3, 4) for s in om.SEPS}
    for c in (1, 2, 3, 4):
        cols[f'c{c}_order'] = np.full(len(runs), np.nan)
        cols[f'r{c}'] = np.full(len(runs), np.nan)
    by_race = runs.groupby('RACE_CODE', sort=False).indices
    real_real = {c: runs[f'c{c}_order'].notna().to_numpy() for c in (1, 2, 3, 4)}
    normal_real = runs.normal.to_numpy() & runs.soha.notna().to_numpy()
    t600_real = runs.t600.notna().to_numpy()
    for i, code in enumerate(codes):
        idx = by_race[code]
        D = float(races.loc[code].distance)
        n = int(round(D / ph.DX))
        hh = gen['hi'][idx]
        tt = t[i, hh]                                  # [n_h, S+1]
        fin_t = np.round(tt[:, n], 1)
        l3 = np.round(tt[:, n] - tt[:, n - 24], 1)
        soha[idx] = np.where(normal_real[idx], fin_t, np.nan)
        last3[idx] = np.where(normal_real[idx] & t600_real[idx], l3, np.nan)
        t600[idx] = np.where(normal_real[idx] & t600_real[idx], fin_t - l3, np.nan)
        # leader marks: the minimum over the field at the 200 m marks (rounded laps, cumulative)
        nm = len(races.loc[code].lead)
        mk = (D - 200.0 * (nm - 1) + 200.0 * np.arange(nm)) / ph.DX
        lead_t = tt[:, mk.astype(int)].min(0)
        lead_new[code] = np.cumsum(np.round(np.diff(np.r_[0.0, lead_t]), 1))
        for c, x in gen['cx'][i].items():
            obs = real_real[c][idx]
            if obs.sum() < 2:
                continue
            tc = np.array([np.interp(x / ph.DX, np.arange(tt.shape[1]), row) for row in tt])
            g = tc - tc[obs].min()
            g = g + rng.normal(0, sh.noise[c], len(g))
            gg = np.where(obs, g, np.nan)
            s = om.seconds_to_symbols(gg, c, rule=NEAREST)
            for j, sym in enumerate(om.SEPS):
                cols[f'c{c}_{om.SEP_COL[sym]}'][idx] = s['counts'][:, j]
            cols[f'c{c}_order'][idx] = s['order']
            fld = float(races.loc[code].field)
            cols[f'r{c}'][idx] = s['order'] / max(fld - 1, 1)
    runs['soha'], runs['t600'], runs['last3'] = soha, t600, last3
    for k, v in cols.items():
        runs[k] = v
    for c in (1, 2, 3, 4):
        runs[f'l{c}'] = np.nan
    # finish gap and order from the rounded finishing times
    mn = runs.groupby('RACE_CODE').soha.transform('min')
    runs['finish_gap'] = np.round(runs.soha - mn, 1)
    runs['fin'] = runs.groupby('RACE_CODE').soha.rank(method='first')
    rr = races.copy()
    rr['lead'] = pd.Series(lead_new).reindex(rr.index).to_numpy(object)
    return runs, rr


def synth_fig(runs, gen, seed):
    """Synthetic figure_pre of the focus runs: posterior mean of u (prior N(0, 0.3^2)) from the performances (u + N(0, 0.35^2)) of the
    horse's EARLIER runs on the same surface only (a pre-race value). Provisional design, see the open points."""
    rng = np.random.default_rng(500 + seed)
    f = runs[runs.focus].copy()
    f['h'] = gen['horses'][f.index.to_numpy()]
    f['s'] = gen['surf'][f.index.to_numpy()]
    f = f.sort_values(['h', 'date'])
    perf = gen['u_true'][f.h.to_numpy(), f.s.to_numpy()] + rng.normal(0, FIG_PERF_SD, len(f))
    f['perf'] = perf
    f['n'] = f.groupby(['h', 's']).cumcount()
    cs_ = f.groupby(['h', 's']).perf.cumsum() - f.perf
    prec = 1 / SD_U ** 2 + f.n / FIG_PERF_SD ** 2
    f['fig'] = (cs_ / FIG_PERF_SD ** 2) / prec
    if FIG_FLAT:
        f['fig'] = f.groupby(['h', 's']).fig.transform('mean')
    return f.set_index(['RACE_CODE', 'UMABAN']).fig


def subset_points(o, mask):
    out = {}
    for k, v in o.items():
        out[k] = v[mask] if isinstance(v, np.ndarray) and v.shape[:1] == mask.shape else v
    return out


def build_set(sh, share, s_true, seed, log=None):
    t0 = time.time()
    races, runs, win = make_shell(sh, seed)
    gen = generate(sh, races, runs, share, s_true, seed)
    t_gen = time.time() - t0
    t1 = time.time()
    sruns, sraces = observe(sh, races, runs, gen, seed)
    t_obs = time.time() - t1
    t2 = time.time()
    trans, srs, info = tr.build_rows(sruns, sraces, sh.widths, sh.norms)
    fig = synth_fig(sruns, gen, seed)
    o = ph.build_points(trans, srs, sraces, scale=None, fig=fig)
    foc = srs.set_index(['RACE_CODE', 'UMABAN']).focus
    mask = foc.reindex(pd.MultiIndex.from_arrays([o['RACE_CODE'], o['UMABAN']])).fillna(False).to_numpy(bool)
    o = subset_points(o, mask)
    P = ph.prepare(o, sh.par)
    t_pts = time.time() - t2
    # truth per prepared run / horse
    key = pd.MultiIndex.from_arrays([P.meta['RACE_CODE'], P.meta['UMABAN']])
    sidx = sruns.reset_index(drop=True)
    ri = pd.Series(np.arange(len(sruns)), index=pd.MultiIndex.from_arrays([sruns.RACE_CODE, sruns.UMABAN])).reindex(key).to_numpy()
    hz = gen['horses'][ri]
    # horse ids in P are factorised from real horse ids; map to synthetic horse index
    hmap = pd.Series(hz, index=P.meta['horse_of_run']).groupby(level=0).first()
    truth = dict(h_syn=hmap.sort_index().to_numpy(), run_gen_idx=ri, eased=gen['eased'][ri], dv_run=gen['dv_r'][ri], gk=gen['gk'][ri])
    return dict(P=P, gen=gen, truth=truth, timing=dict(gen=t_gen, observe=t_obs, points=t_pts), window=win, n_races=len(races),
                n_runs=len(runs), n_focus_horses=int(P.n_horses), n_focus_runs=int(P.n_runs), info=info)


# ------------------------------------------------------------------------------------------------ metrics
def ols_slope(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    xc = x - x.mean()
    return float((xc * (y - y.mean())).sum() / (xc ** 2).sum())


def metric_block(est, true, lo, hi, prior_sd, ref, ref_name, alt_sd=None):
    est, true, lo, hi = map(lambda a: np.asarray(a, float), (est, true, lo, hi))
    ok = np.isfinite(est) & np.isfinite(true)
    est, true, lo, hi = est[ok], true[ok], lo[ok], hi[ok]
    q = np.quantile(true, [1 / 3, 2 / 3])
    lower, upper = true <= q[0], true >= q[1]
    d = est - true
    m = dict(n=int(len(true)), slope=ols_slope(true, est), bias_all=float(d.mean() / ref), bias_lower=float(d[lower].mean() / ref),
             bias_upper=float(d[upper].mean() / ref), bias_ref=ref_name, rmse=float(np.sqrt((d ** 2).mean())), prior_sd=float(prior_sd),
             rmse_over_prior_sd=float(np.sqrt((d ** 2).mean()) / prior_sd), coverage90=float(((true >= lo) & (true <= hi)).mean()),
             corr=float(np.corrcoef(est, true)[0, 1]))
    m['pass'] = dict(slope=bool(0.8 <= m['slope'] <= 1.25),
                     bias=bool(abs(m['bias_all']) <= 0.10 and abs(m['bias_lower']) <= 0.10 and abs(m['bias_upper']) <= 0.10),
                     rmse=bool(m['rmse'] <= 0.6 * prior_sd), coverage=bool(0.80 <= m['coverage90'] <= 0.95))
    m['all_pass'] = bool(all(m['pass'].values()))
    if alt_sd is not None:
        m['alt_prior_sd_marginal_truth'] = float(alt_sd)
        m['rmse_over_alt_sd'] = float(m['rmse'] / alt_sd)
        m['pass_alt_rmse'] = bool(m['rmse'] <= 0.6 * alt_sd)
        m['all_pass_alt_rmse'] = bool(m['pass_alt_rmse'] and m['pass']['slope'] and m['pass']['bias'] and m['pass']['coverage'])
    c = m['corr']
    m['branch'] = ('per-horse' if (c >= 0.8 and m['all_pass']) else 'prior-mean-with-wider-spread' if c >= 0.6 else 'group-level')
    if c >= 0.8 and not m['all_pass']:
        m['branch'] = 'corr>=0.8 but a condition fails -> not per-horse (prior-mean-with-wider-spread by the 0.6-0.8 rule, flagged)'
    return m


def set_results(S, est, e, dvg, mu_W_fit):
    """Arrays of (truth, estimate, interval) for one set."""
    P, gen, truth = S['P'], S['gen'], S['truth']
    hs = truth['h_syn']
    act = (P.nrun > 0).cpu().numpy()
    ut = gen['u_true'][hs]                 # [H,2]
    wt = gen['logW_true'][hs]
    z = 1.645
    to = lambda a: a.detach().cpu().numpy()
    res = {}
    for name, (u, sd, lw, sdw) in dict(raw=(e['u'], e['sd_u'], e['logW'], e['sd_w']),
                                       used=(e['u_used'], e['sd_used_u'], e['logW_used'], e['sd_used_w'])).items():
        u, sd, lw, sdw = map(to, (u, sd, lw, sdw))
        res[name] = dict(u_true=ut[act], u_est=u[act], u_lo=(u - z * sd)[act], u_hi=(u + z * sd)[act], u_psd=to(e['prior_sd_u'])[act],
                         w_true=np.exp(wt), w_est=np.exp(lw), w_lo=np.exp(lw - z * sdw), w_hi=np.exp(lw + z * sdw),
                         lw_true=wt, lw_est=lw, lw_sd=sdw, lw_psd=np.full(len(wt), float(np.exp(est.phi['logsdW'].item()))))
    res['flag_frac_u'] = float(to(e['flag_s'])[act].mean())
    res['flag_frac_w'] = float(to(e['flag_w']).mean())
    res['cond'] = to(e['cond'])
    # delta_v groups
    gt = gen['gdv']
    dv = {k: dict(true=gt[k], **v) for k, v in dvg.items() if k in gt}
    res['dv'] = dv
    return res


def run_set(sh, share, s_true, seed, outer=8, log=None):
    t0 = time.time()
    S = build_set(sh, share, s_true, seed)
    P = S['P']
    est = ph.Estimator(P, sh.kappa, s=0.0)
    ts = time.time()
    est.fit(outer=outer, log=log)
    t_fit = time.time() - ts
    e = est.estimates()
    ts = time.time()
    prof = est.profile_u(est.th)
    t_prof = time.time() - ts
    dvg = ph.delta_v_groups(P, est, e['u_used'])
    dvg_raw = ph.delta_v_groups(P, est, e['u'])
    res = set_results(S, est, e, dvg, None)
    res['dv_raw'] = {k: dict(true=S['gen']['gdv'][k], **v) for k, v in dvg_raw.items() if k in S['gen']['gdv']}
    pr = prof.cpu().numpy()
    act = (P.nrun > 0).cpu().numpy()
    flat = np.nanmax(np.abs(pr[act]).reshape(-1, pr.shape[2]) if False else pr[act], axis=1)
    res['profile'] = dict(offsets=[-0.3, -0.15, 0.15, 0.3], median_drop=np.nanmedian(pr[act], axis=0).tolist(),
                          share_flat_pm03_lt2=float(np.mean((pr[act][:, [0, 3]] < 2.0).all(1))))
    res['phi'] = est.phi_summary()
    # generator check: consumption C of the TRUE parameters in the estimator's formula (start loss 1.4 s), C / W by run type
    with torch.no_grad():
        hs = S['truth']['h_syn']
        tht = torch.tensor(np.c_[S['gen']['u_true'][hs], S['gen']['logW_true'][hs]], dtype=torch.float64, device=ph.DEV)
        e0 = ph.Estimator(P, sh.kappa, 0.0)
        e0.phi['loss0'].data[:] = 1.4
        C0, W0 = e0.consumption(tht, {k: v.detach() for k, v in e0.phi.items()})
        r0 = (C0 / W0).cpu().numpy()
        er = S['truth']['eased']
    res['gen_check'] = dict(C_over_W_spent_pct=np.percentile(r0[~er], [5, 25, 50, 75, 95]).tolist() if (~er).any() else None,
                            C_over_W_eased_pct=np.percentile(r0[er], [5, 25, 50, 75, 95]).tolist() if er.any() else None,
                            share_spent_with_C_over_W_ge_0p8=float((r0[~er] >= 0.8).mean()) if (~er).any() else None)
    res['hist'] = est.hist
    res['meta'] = dict(share=share, s_true=s_true, seed=seed, window=S['window'], n_races=S['n_races'], n_runs_sim=S['n_runs'],
                       n_focus_horses=S['n_focus_horses'], n_focus_runs=S['n_focus_runs'], eased_share_focus=float(S['truth']['eased'].mean()),
                       finish_gap_ge1_share_focus=float((P.meta['finish_gap'] >= 1.0).mean()), timing=dict(S['timing'], fit=t_fit, profile=t_prof,
                       total=time.time() - t0), kappa=sh.kappa, e2_noise=sh.noise)
    res['_th'] = None
    return res, S, est


def save_set(res, tag):
    SETS.mkdir(parents=True, exist_ok=True)
    m = res['meta']
    f = SETS / f'{tag}_share{m["share"]}_s{m["s_true"]}_seed{m["seed"]}.pkl'
    pd.to_pickle(res, f)
    return f


def main_run(args):
    sh = Shared()
    (OUT / 'logs').mkdir(exist_ok=True)
    log = open(OUT / 'logs' / f'b0_run_{args.tag}.log', 'a', encoding='utf-8')
    for s_true in args.s:
        for share in args.shares:
            for seed in args.seeds:
                f = SETS / f'{args.tag}_share{share}_s{s_true}_seed{seed}.pkl'
                if f.exists() and not args.force:
                    continue
                msg = f'=== share {share} s_true {s_true} seed {seed}'
                print(msg, flush=True)
                log.write(msg + '\n')
                res, S, est = run_set(sh, share, s_true, seed, log=log)
                save_set(res, args.tag)
                m = res['meta']
                msg = (f'   horses {m["n_focus_horses"]} runs {m["n_focus_runs"]} timing {json.dumps({k: round(v, 1) for k, v in m["timing"].items()})} '
                       f'flag_u {res["flag_frac_u"]:.3f}')
                print(msg, flush=True)
                log.write(msg + '\n')
                log.flush()
                torch.cuda.empty_cache()


def pooled(tag, share, s_true, which='used'):
    fs = sorted(SETS.glob(f'{tag}_share{share}_s{s_true}_seed*.pkl'))
    rs = [pd.read_pickle(f) for f in fs]
    return rs


def summarise(args):
    out = dict(fit_end=FIT_END, max_source_date=str(pd.read_pickle(OUT / 'races.pkl').date.max()) if False else '20250531',
               note='fit_end 20250601: shells are races dated < 20250601 only; max_source_date is the last shell date used')
    table = {}
    for s_true in args.s:
        for share in args.shares:
            rs = pooled(args.tag, share, s_true)
            if not rs:
                continue
            blk = {'n_sets': len(rs)}
            for which in ('used', 'raw'):
                cat = lambda k: np.concatenate([r[which][k] for r in rs])
                ut, ue = cat('u_true').ravel(), cat('u_est').ravel()
                ul, uh = cat('u_lo').ravel(), cat('u_hi').ravel()
                okk = np.isfinite(ut)
                psd = float(np.mean(cat('u_psd').ravel()[okk]))
                sd_true_dev = float(np.std(ut[okk]))
                v = metric_block(ue[okk], ut[okk], ul[okk], uh[okk], psd, sd_true_dev, 'sd(true deviation from par)', alt_sd=SD_U)
                v['prior_sd_marginal_truth'] = SD_U
                v['rmse_over_truth_sd'] = v['rmse'] / SD_U
                wt, we, wl, wh = cat('w_true'), cat('w_est'), cat('w_lo'), cat('w_hi')
                lw_psd = float(np.mean(cat('lw_psd')))
                mu = float(np.mean([np.mean(r['phi']['muW']) for r in rs]))
                psd_w = float(np.sqrt((np.exp(lw_psd ** 2) - 1) * np.exp(2 * mu + lw_psd ** 2)))
                w = metric_block(we, wt, wl, wh, psd_w, float(wt.mean()), 'mean(true W)', alt_sd=float(wt.std()))
                lw = metric_block(cat('lw_est'), cat('lw_true'), np.log(wl), np.log(wh), lw_psd, float(np.log(wt).std()), 'sd(true log W)')
                w['log_scale'] = lw
                blk[f'vc_{which}'] = v
                blk[f'W_{which}'] = w
            dv_pairs = [(g, d) for r in rs for g, d in r['dv'].items()]
            if dv_pairs:
                tt = np.array([d['true'] for _, d in dv_pairs])
                ee = np.array([d['est'] for _, d in dv_pairs])
                lo = np.array([d['lo'] for _, d in dv_pairs])
                hi = np.array([d['hi'] for _, d in dv_pairs])
                blk['delta_v_group'] = metric_block(ee, tt, lo, hi, float(np.std(DV_SET)), float(tt.mean()), 'mean(true dv)')
                blk['delta_v_group']['prior_sd_note'] = 'no prior exists; sd of the data-free group draws {0.6,0.9,1.2} used'
            blk['share_not_separable_u'] = float(np.mean([r['flag_frac_u'] for r in rs]))
            blk['share_not_separable_w'] = float(np.mean([r['flag_frac_w'] for r in rs]))
            blk['phi_mean'] = {k: (np.mean([r['phi'][k] for r in rs], axis=0).tolist() if k in ('eta', 'muW', 'b0', 'b1', 'sd_vc')
                                   else float(np.mean([r['phi'][k] for r in rs]))) for k in
                               ('loss0', 'loss1', 'eta', 'sigma', 'a_u', 'b_u', 'b0', 'b1', 'sd_vc', 'muW', 'sd_logW')}
            blk['eased_share_generated'] = float(np.mean([r['meta']['eased_share_focus'] for r in rs]))
            blk['finish_gap_ge1_share'] = float(np.mean([r['meta']['finish_gap_ge1_share_focus'] for r in rs]))
            blk['profile'] = rs[0]['profile']
            if 'gen_check' in rs[0]:
                blk['gen_check'] = {k: (np.mean([r['gen_check'][k] for r in rs], axis=0).tolist() if rs[0]['gen_check'][k] is not None else None) for k in rs[0]['gen_check']}
            blk['timing_s'] = {k: float(np.mean([r['meta']['timing'][k] for r in rs])) for k in rs[0]['meta']['timing']}
            blk['n_focus_horses_mean'] = float(np.mean([r['meta']['n_focus_horses'] for r in rs]))
            blk['n_focus_runs_mean'] = float(np.mean([r['meta']['n_focus_runs'] for r in rs]))
            table[(f'share{share}_s{s_true}' if args.tag == 'main' else f'{args.tag}:share{share}_s{s_true}')] = blk
    out['table'] = table
    out['kappa'] = dict(value=ph.kappa_v3()[0], source=ph.kappa_v3()[1], other_seed=ph.kappa_v3()[2])
    p = OUT / 'b0_recovery.json'
    old = json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
    if args.tag == 'figflat':
        sens = old.get('sensitivity_fig_flat', {})
        sens.update(out['table'])
        old['sensitivity_fig_flat'] = sens
        p.write_text(json.dumps(old, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
        return out
    tab = old.get('table', {})
    tab.update(out.pop('table'))
    old.update(out)
    old['table'] = tab
    p.write_text(json.dumps(old, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    return out


# ------------------------------------------------------------------------------------------------ separability of kappa / s
def marg_at(est, th, kappa, s, dmu):
    """Laplace marginal (theta re-maximised, phi fixed except the shift dmu of every mu_W) at kappa, s."""
    k0, s0 = est.kappa, est.s
    est.kappa, est.s = kappa, s
    phi = {k: v.detach().clone() for k, v in est.phi.items()}
    phi['muW'] = phi['muW'] + dmu
    t2, _ = est.map_fit(th.clone(), phi, iters=25)
    old = est.phi
    est.phi = {k: v.detach().clone().requires_grad_(True) for k, v in phi.items()}
    m = float(est.marginal(t2, est.phi).detach())
    est.phi = old
    est.kappa, est.s = k0, s0
    return m


def separability(sh, share, s_true, seed, log=None):
    S = build_set(sh, share, s_true, seed)
    P = S['P']
    est = ph.Estimator(P, sh.kappa, s=0.0)
    est.fit(outer=6, log=log)
    th = est.th
    base = marg_at(est, th, sh.kappa, 0.0, 0.0)
    out = dict(share=share, s_true=s_true, seed=seed, base_marginal=base)
    sg = [0.0, 0.1, 0.2, 0.3, 0.4]
    kg = [0.0, 0.04, sh.kappa, 0.12, 0.2]
    # profile: refit with the parameter fixed, other globals re-estimated (warm start), 3 outer rounds
    prof = {}
    for name, grid in (('s', sg), ('kappa', kg)):
        vals = []
        for x in grid:
            e2 = ph.Estimator(P, x if name == 'kappa' else sh.kappa, s=x if name == 's' else 0.0)
            e2.phi = {k: v.detach().clone().requires_grad_(True) for k, v in est.phi.items()}
            e2.fit(outer=3, th=th.clone(), verbose=False)
            vals.append(float(e2.marginal(e2.th, {k: v.detach() for k, v in e2.phi.items()}).detach()))
            if log:
                log.write(f'   profile {name}={x:.3f} marginal {vals[-1]:.3f}\n')
                log.flush()
        prof[name] = dict(grid=grid, marginal=vals, argmax=grid[int(np.argmax(vals))])
    out['profile'] = prof
    # Hessian of the marginal in (parameter, common shift of log W prior means), phi fixed
    for name, step in (('s', 0.05), ('kappa', 0.02)):
        x0 = 0.1 if name == 's' else sh.kappa
        f = lambda dp, dm: marg_at(est, th, (x0 + dp) if name == 'kappa' else sh.kappa, (x0 + dp) if name == 's' else 0.0, dm)
        e = 0.05
        f00, fpp, fpm, fmp, fmm = f(0, 0), f(step, e), f(step, -e), f(-step, e), f(-step, -e)
        fp0, fm0, f0p, f0m = f(step, 0), f(-step, 0), f(0, e), f(0, -e)
        hpp = (fp0 - 2 * f00 + fm0) / step ** 2
        hww = (f0p - 2 * f00 + f0m) / e ** 2
        hpw = (fpp - fpm - fmp + fmm) / (4 * step * e)
        Hh = -np.array([[hpp, hpw], [hpw, hww]])
        try:
            cov = np.linalg.inv(Hh)
            corr = float(cov[0, 1] / np.sqrt(cov[0, 0] * cov[1, 1]))
            sd = float(np.sqrt(cov[0, 0]))
        except Exception:
            corr, sd = float('nan'), float('nan')
        out[f'hessian_{name}'] = dict(H=[[hpp, hpw], [hpw, hww]], corr_with_muW_shift=corr, profile_sd=sd, at=x0)
    return out


def sep_grid(sh, share, s_true, seed, log=None):
    """kappa and s against W: Laplace marginal on a 2-D grid (parameter x common shift of the log W prior means), the other globals fixed
    at the fit, theta re-maximised (warm start). A quadratic surface through the grid gives the profile (max over the shift), the
    curvature sd of the parameter and its correlation with the W-level shift."""
    S = build_set(sh, share, s_true, seed)
    P = S['P']
    est = ph.Estimator(P, sh.kappa, s=0.0)
    est.fit(outer=14, log=log)
    th = est.th
    out = dict(share=share, s_true=s_true, seed=seed, fit_marginal=float(est.hist[-1]), n_horses=P.n_horses)
    dms = [-0.6, -0.3, 0.0, 0.3, 0.6]
    for name, grid in (('s', [0.0, 0.1, 0.2, 0.3, 0.4]), ('kappa', [0.0, 0.04, sh.kappa, 0.12, 0.2])):
        Z = np.zeros((len(grid), len(dms)))
        for i, x in enumerate(grid):
            for j, dm in enumerate(dms):
                Z[i, j] = marg_at(est, th, x if name == 'kappa' else sh.kappa, x if name == 's' else 0.0, dm)
        X, Y = np.meshgrid(np.array(grid), np.array(dms), indexing='ij')
        x0 = grid[2] if name == 'kappa' else 0.2
        A = np.c_[np.ones(Z.size), (X - x0).ravel(), Y.ravel(), ((X - x0) ** 2).ravel(), (X - x0).ravel() * Y.ravel(), (Y ** 2).ravel()]
        c, *_ = np.linalg.lstsq(A, Z.ravel(), rcond=None)
        H = -2 * np.array([[c[3], c[4] / 2], [c[4] / 2, c[5]]])
        res = float(np.sqrt(np.mean((A @ c - Z.ravel()) ** 2)))
        ent = dict(grid=grid, shifts=dms, marginal=(Z - Z.max()).tolist(), profile_over_shift=(Z.max(1) - Z.max()).tolist(),
                   argmax_grid=grid[int(np.argmax(Z.max(1)))], quad_rms_residual=res)
        if np.all(np.linalg.eigvalsh(H) > 0):
            cov = np.linalg.inv(H)
            ent.update(profile_sd=float(np.sqrt(cov[0, 0])), corr_with_muW_shift=float(cov[0, 1] / np.sqrt(cov[0, 0] * cov[1, 1])),
                       argmax_quadratic=float(x0 - (np.linalg.solve(H, [c[1], c[2]]))[0]))
        else:
            ent.update(profile_sd=None, corr_with_muW_shift=None, note='quadratic surface not concave: no curvature-based sd/corr')
        out[name] = ent
        if log:
            log.write(f'   sep {name}: profile {np.round(ent["profile_over_shift"], 1).tolist()} corr {ent["corr_with_muW_shift"]}')
            log.flush()
    return out


def main_sep(args):
    sh = Shared()
    log = open(OUT / 'logs' / 'b0_separability.log', 'a', encoding='utf-8')
    res = []
    for share in args.shares:
        for s_true in args.s:
            t0 = time.time()
            r = sep_grid(sh, share, s_true, 0, log=log)
            r['seconds'] = time.time() - t0
            res.append(r)
            print(json.dumps(r, default=float)[:300], flush=True)
    p = OUT / 'b0_recovery.json'
    old = json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
    if 'separability_kappa_s_vs_W' in old:
        old['separability_refit_profile_NOISY_superseded'] = old.pop('separability_kappa_s_vs_W')
    old['separability_kappa_s_vs_W'] = res
    p.write_text(json.dumps(old, ensure_ascii=False, indent=1, default=float), encoding='utf-8')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--summarise', action='store_true')
    ap.add_argument('--separability', action='store_true')
    ap.add_argument('--shares', default='0,0.1,0.2,0.3,0.553')
    ap.add_argument('--seeds', default='0,1,2,3,4')
    ap.add_argument('--s', default='0,0.2')
    ap.add_argument('--tag', default='main')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--w_median', type=float, default=120.0)
    ap.add_argument('--fig_flat', action='store_true')
    a = ap.parse_args()
    a.shares = [float(x) if float(x) not in (0.0, 0.1, 0.2, 0.3) else float(x) for x in a.shares.split(',')]
    a.seeds = [int(x) for x in a.seeds.split(',')]
    LOGW_MU = float(np.log(a.w_median))
    FIG_FLAT = bool(a.fig_flat)
    a.s = [float(x) for x in a.s.split(',')]
    if a.run:
        main_run(a)
    if a.separability:
        main_sep(a)
    if a.summarise:
        summarise(a)
