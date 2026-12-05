"""v4 B3 on real data, and the gates B-2 / B-3 / B-4 (registration outputs/v4/b_prereg.json: B3_physics_operational, B-2_mechanism,
B-3_early_spread, B-4_closing, B4_course_shape, and the amendment after B-0 (a95b016)).

  python -I scripts/v4/b3_real.py --smoke         plumbing check on a small subset (prints shapes, NaN counts, timings only; writes nothing)
  python -I scripts/v4/b3_real.py --real          real-data estimation (public rows < 20250601) -> outputs/v4/physics_params.pkl, b3_real.json,
                                                  then B-2 / B-3 / B-4 on the selection window 20250601-20250831 -> outputs/v4/b_gates.json
Nothing after 20250831 is read (report window).

Values USED (amendment): vc_h,s,t = par speed + b0_s + b1_s * mean figure_pre_h,s + (figure_pre_t - mean figure_pre_h,s) (EB fit),
W_h = exp(mu_W[distance band x class group]); the per-horse MAP values are estimated and recorded, not used. delta_v at group level by
the 0.95-quantile rule (with the used vc), kappa = v3 S2_gwe seed 42 value, s = 0, lateral y = 0, slope power p = 1 (beta_w = 0).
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
import figure_index as fi  # noqa: E402

ROOT = HERE.parents[1]
OUT = ROOT / 'outputs' / 'v4'
FIT_END = '20250601'
SEL_LO, SEL_HI = '20250601', '20250831'
READ_HI = '20250901'          # exclusive: nothing from the report window is read
FIG_FILE = OUT / 'figure_b2.pkl'
FIG_COL = 'figure_pre_p_public'   # B2 final model, variant p, public system
NEAREST = 'nearest'
# ---- points the registration does not decide: most literal reading behind a named constant (listed in the report)
POP_EFFORT_FALLBACK = 'population mean over the estimation-window runs'   # B-3: horses without an earlier run
UNSEEN_MEANFIG = 'figure_pre_t itself'    # selection-window horse without estimation-window runs on the surface: meanfig := fig_t (figdev 0)
DV_FALLBACK = 'median of the estimated groups'  # race group without an estimated delta_v
M2_SEED = 812                  # check_m2.py bootstrap seed
BASELINE_NO_HISTORY = 'row dropped'   # B-4: no earlier last3 -> row not used (in both oracle and baseline MAE)
A_ACC_CALIBRATION_SPEED = 17.0
BOOTSTRAP_SEEDS = (42, 7)

PROVISIONAL = dict(
    population_effort=POP_EFFORT_FALLBACK, unseen_surface_mean_figure=UNSEEN_MEANFIG,
    delta_v_fallback=DV_FALLBACK, delta_v_min_group_runs=30,
    closing_without_history=BASELINE_NO_HISTORY,
    v3_closing_reference='last five earlier starts, as in v3 pace_model past5_last3, applied to the v4 run history for comparison',
    dash_calibration='match initial-acceleration loss over 400 m at 17 m/s, a_acc bounded to [2,60]',
    solo_valid_effort_range=[0.5, 1.5], solo_min_observed_horses=5,
    solo_s0_length='observed S0 segment geometry; race median for missing S0, then 600 m fallback',
    corner_cap_b='negative of the fitted q99 slope per kg, as implemented in c217ccb; registration says slope and needs clarification',
    identification_profile='log posterior drop with log W profiled, as implemented in c217ccb',
)


# ================================================================================================ data
class World:
    def __init__(self, fig_file=FIG_FILE, fig_col=FIG_COL, races_limit=None):
        t0 = time.time()
        runs = pd.read_pickle(OUT / 'runs.pkl')
        races = pd.read_pickle(OUT / 'races.pkl')
        runs = runs[runs.date < READ_HI].reset_index(drop=True)
        races = races[races.date < READ_HI]
        trans = pd.read_pickle(OUT / 'transitions.pkl')
        trans = trans[trans.date < READ_HI]
        fig = pd.read_pickle(fig_file).set_index(['RACE_CODE', 'UMABAN'])[fig_col]
        self.fig_file, self.fig_col = str(fig_file), fig_col
        D = fi.Data(runs, races, fi.load_ageg())
        sc = fi.Scales(D.t, None, fi.PUBLIC_CUT)
        par_cls = sc.par_cls(D.t)
        cf = sc.clock_full(D.t, par_cls)
        rp = D.rpos
        corr = np.where(np.isnan(cf.to_numpy()[rp]) | np.isnan(par_cls.to_numpy()[rp]), 0.0, cf.to_numpy()[rp] / 100 * par_cls.to_numpy()[rp])
        self.scale = pd.Series((D.soha - corr) / D.soha, index=pd.MultiIndex.from_arrays([D.runs.RACE_CODE, D.runs.UMABAN]))
        self.scale = self.scale.where(np.isfinite(self.scale), 1.0)
        self.runs, self.races, self.trans, self.fig = runs, races, trans, fig
        self.par = ph.course_par_speed(runs, races)
        self.kappa, self.kappa_src, self.kappa_all = ph.kappa_v3()
        self.t_load = time.time() - t0
        self.course_cache = {}

    def course(self, venue, track, distance, smax=200):
        key = (int(venue), int(track), float(distance))
        if key not in self.course_cache:
            k, sn, av = ph.course_arrays(*key, smax)
            import courses as cs
            self.course_cache[key] = (k, sn, av, cs.race_course(*key).corner_x)
        return self.course_cache[key]


def points_all(w, run_mask):
    """Observed points for the runs in run_mask (bool over w.runs) with soha; returns (o, pts)."""
    rr = w.runs[run_mask & w.runs.soha.notna()]
    k = pd.MultiIndex.from_arrays([w.trans.RACE_CODE, w.trans.UMABAN]).isin(pd.MultiIndex.from_arrays([rr.RACE_CODE, rr.UMABAN]))
    return ph.build_points(w.trans[k], rr, w.races, scale=w.scale, fig=w.fig, return_pts=True)


# ================================================================================================ corner cap (registered rule)
def seg_curvature(w, o):
    """max curvature (1/m) over each point-to-point segment [R,K]: max |turn| per 10 m step between the segment ends (as transitions.py)."""
    import courses as cs
    R, K = o['seg_len'].shape
    out = np.zeros((R, K))
    keys = {}
    for i in range(R):
        keys.setdefault((int(o['venue'][i]), int(o['track'][i]), float(o['distance'][i])), []).append(i)
    for key, ii in keys.items():
        rc = cs.race_course(*key)
        ii = np.array(ii)
        x0 = o['P'][ii][:, :-1]
        x1 = o['P'][ii][:, 1:]
        ok = np.isfinite(x0) & np.isfinite(x1)
        pair = np.unique(np.c_[x0[ok], x1[ok]], axis=0)
        cm = {}
        for a, b in pair:
            st = rc.turn[int(a // rc.step):int(np.ceil(b / rc.step))]
            cm[(a, b)] = float(np.abs(st).max() / rc.step) if len(st) else 0.0
        for j in range(K):
            m = ok[:, j]
            out[ii[m], j] = [cm[(a, b)] for a, b in zip(x0[m, j], x1[m, j])]
    return out


def corner_cap(w, pts):
    """Registration B3_physics_operational.corner_cap, literally. Rows: transitions.pkl segments with seg_cat in {S1, S2} and
    seg_max_curv > 0 of runs dated < 20250601 (the B4 row definition). Segment speed v_seg = seg_len / (time at the segment end - time
    at its start), the point times of the registration (leader's mark time + gap seconds; t600 and soha exact; day-scaled by T_adj/T);
    rows whose two points have no time, or a non-positive duration, are dropped (no other filter). Value = v_seg^2 x seg_max_curv
    (y = 0). a0 = the plain 0.99 quantile. b = minus the slope of the 0.99 quantile regression of the same value on (bw_prior - 480),
    rows with non-imputed body weight; the regression intercept is recorded as well. a_lat = a0 - b (bw - 480)."""
    import statsmodels.api as sm
    t = w.trans[(w.trans.date < FIT_END) & w.trans.seg_cat.isin(['S1', 'S2']) & (w.trans.seg_max_curv > 0)]
    D = w.races.distance.reindex(t.RACE_CODE).to_numpy(float)
    q = pd.DataFrame({'k': t.RACE_CODE.to_numpy() + '|' + t.UMABAN.astype(int).astype(str).to_numpy(), 'cat': t.seg_cat.to_numpy(),
                      'curv': t.seg_max_curv.to_numpy(float), 'len': t.seg_len.to_numpy(float), 'bw': t.bw_prior.to_numpy(float),
                      'imputed': t.bw_prior_imputed.to_numpy(bool)})
    q['ps'] = (D - t.dist_remaining.to_numpy(float)).round(1)
    q['pe'] = (q.ps + q.len).round(1)
    pt = pts[['k', 'posr', 't']]
    q = q.merge(pt.rename(columns={'posr': 'ps', 't': 'ts'}), on=['k', 'ps'], how='left').merge(pt.rename(columns={'posr': 'pe', 't': 'te'}),
                                                                                                   on=['k', 'pe'], how='left')
    n_rows = int(len(q))
    dt = q.te - q.ts
    q = q[np.isfinite(dt) & (dt > 0)]
    q['val'] = (q.len / (q.te - q.ts)) ** 2 * q.curv
    res = dict(rows_in_transitions=n_rows, rows_used=int(len(q)), rows_S1=int((q.cat == 'S1').sum()), rows_S2=int((q.cat == 'S2').sum()),
               a0_plain_q99=float(q.val.quantile(0.99)))
    m = q[~q.imputed & q.bw.notna()]
    X = sm.add_constant(m.bw.to_numpy() - 480.0)
    r = sm.QuantReg(m.val.to_numpy(), X).fit(q=0.99)
    res.update(rows_bw_used=int(len(m)), rows_bw_S1=int((m.cat == 'S1').sum()), rows_bw_S2=int((m.cat == 'S2').sum()),
               qr_intercept=float(r.params[0]), qr_slope_per_kg=float(r.params[1]))
    res['a0'], res['b'] = res['a0_plain_q99'], float(-r.params[1])
    return res


# ================================================================================================ B3 estimation
def estimation_set(w, subset_races=None):
    rm = (w.runs.date < FIT_END) & w.runs.normal & w.runs.soha.notna() & w.runs.t600.notna()
    if subset_races is not None:
        rm &= w.runs.RACE_CODE.isin(subset_races)
    return rm


def fit_real(w, o, pts, est_mask_rows, outer=14, log=None, smoke=False):
    """B3: prepare the estimation rows, fit, return (est, P, used-value tables)."""
    key = pd.MultiIndex.from_arrays([o['RACE_CODE'], o['UMABAN']])
    em = pd.MultiIndex.from_arrays([w.runs.RACE_CODE[est_mask_rows], w.runs.UMABAN[est_mask_rows]])
    sel = key.isin(em)
    oe = {k: (v[sel] if isinstance(v, np.ndarray) and v.shape[:1] == sel.shape else v) for k, v in o.items()}
    P = ph.prepare(oe, w.par)
    est = ph.Estimator(P, w.kappa, s=0.0, lam=0.0, free=set(ph.Estimator.NAMES))
    est.fit(outer=outer, log=log)
    return est, P, oe


def used_tables(est, P):
    """Hierarchical prior means (amendment): per horse/surface u_used = b0_s + b1_s meanfig, per horse W_used = exp(mu_W[grp])."""
    phi = {k: v.detach().cpu().numpy() for k, v in est.phi.items()}
    mf = P.meanfig.cpu().numpy()
    return dict(horses=P.meta['horse'], meanfig=mf, cnt=P.nrun.cpu().numpy(), grp=P.grp.cpu().numpy(), b0=phi['b0'], b1=phi['b1'],
                muW=phi['muW'], phi=phi)


def used_vc_W(tab, horse, surf, distance, cls, par, fig):
    """vc_used and W_used for arbitrary runs (any date)."""
    idx = pd.Index(tab['horses']).get_indexer(horse)
    surf = surf.astype(int)
    has = (idx >= 0)
    ii = np.where(has, idx, 0)
    mf = np.where(has & (tab['cnt'][ii, surf] > 0), tab['meanfig'][ii, surf], fig)   # UNSEEN_MEANFIG
    vc = par + tab['b0'][surf] + tab['b1'][surf] * mf + (fig - mf)
    grp = np.where(has, tab['grp'][ii], ph.dist_band(distance) * 3 + ph.class_group(cls))
    return vc, np.exp(tab['muW'][grp]), grp


def separability_real(est, th, w):
    """kappa and s against W on real data (grid on the Laplace marginal with the W-prior shift; as b0_recovery.sep_grid)."""
    import b0_recovery as b0
    out = {}
    dms = [-0.6, -0.3, 0.0, 0.3, 0.6]
    for name, grid in (('s', [0.0, 0.1, 0.2, 0.3, 0.4]), ('kappa', [0.0, 0.04, w.kappa, 0.12, 0.2])):
        Z = np.zeros((len(grid), len(dms)))
        for i, x in enumerate(grid):
            for j, dm in enumerate(dms):
                Z[i, j] = b0.marg_at(est, th, x if name == 'kappa' else w.kappa, x if name == 's' else 0.0, dm)
        out[name] = dict(grid=grid, shifts=dms, marginal=(Z - Z.max()).tolist(), profile_over_shift=(Z.max(1) - Z.max()).tolist(),
                         argmax_grid=grid[int(np.argmax(Z.max(1)))])
    return out


def identify(est):
    e = est.estimates()
    prof = est.profile_u(est.th)
    pr = prof.cpu().numpy()
    act = (est.P.nrun > 0).cpu().numpy()
    cond = e['cond'].cpu().numpy()
    summary = dict(share_not_separable_vc=float(e['flag_s'].cpu().numpy()[act].mean()), share_not_separable_W=float(e['flag_w'].cpu().numpy().mean()),
                abs_corr_vc_W_quantiles=np.quantile(np.abs(e['corr'].cpu().numpy()[act]), [.1, .25, .5, .75, .9]).tolist(),
                fisher_cond_quantiles=np.quantile(cond, [.1, .25, .5, .75, .9, .99]).tolist(), share_cond_gt_1e3=float((cond > 1e3).mean()),
                profile_offsets=[-0.3, -0.15, 0.15, 0.3], profile_median_drop=np.nanmedian(pr[act], axis=0).tolist(),
                share_flat_profile=float(np.mean((pr[act][:, [0, 3]] < 2.0).all(1))))
    per_horse = {key: e[key].detach().cpu().numpy() for key in ('corr', 'cond', 'flag_s', 'flag_w', 'sd_u', 'sd_w')}
    per_horse.update(profile_drop=pr, profile_offsets=summary['profile_offsets'], active_surface=act)
    return summary, per_horse


def b3_real(w, smoke_races=None, log=None):
    t0 = time.time()
    rm = estimation_set(w, smoke_races)
    allm = (w.runs.date < READ_HI)
    o, pts = points_all(w, allm if smoke_races is None else (w.runs.date < READ_HI))
    t_pts = time.time() - t0
    est, P, oe = fit_real(w, o, pts, rm, outer=(1 if smoke_races is not None else 14), log=log)
    t_fit = time.time() - t0 - t_pts
    tab = used_tables(est, P)
    cap = corner_cap(w, pts)
    # delta_v groups with the USED vc
    u_used = torch.as_tensor(tab['b0'][None, :] + tab['b1'][None, :] * tab['meanfig'], device=ph.DEV)
    dvg = ph.delta_v_groups(P, est, u_used)
    return dict(o=o, pts=pts, est=est, P=P, tab=tab, cap=cap, dvg=dvg, timings=dict(points=t_pts, fit=t_fit, total=time.time() - t0))


# ================================================================================================ gates
def calibrate_a_acc(loss0, smooth=False):
    """a_acc such that a standing start to a constant 17 m/s target loses loss0 seconds over 400 m (the estimated start loss)."""
    lo, hi = 2.0, 60.0
    S = 40
    dist = torch.full((1,), 1000.0, device=ph.DEV)
    steps = torch.full((1,), S, device=ph.DEV, dtype=torch.long)
    z = torch.zeros(1, S, device=ph.DEV)
    pres = torch.ones(1, 1, dtype=torch.bool, device=ph.DEV)
    vcv = torch.full((1, 1), A_ACC_CALIBRATION_SPEED, device=ph.DEV)
    tgt = torch.full((1, 1, S), A_ACC_CALIBRATION_SPEED, device=ph.DEV)
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        g = ph.default_glob(0.0)
        g['a_acc'] = mid
        t = ph.simulate(dist, steps, z, z, pres, vcv, torch.full((1, 1), 1e4, device=ph.DEV), torch.full((1, 1), 1.0, device=ph.DEV), g, target=tgt)
        loss = float(t[0, 0, 16] - 400.0 / A_ACC_CALIBRATION_SPEED)
        if loss > loss0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi), loss


def time_at(lead, dist, x):
    if not isinstance(lead, np.ndarray):
        return np.nan
    n = len(lead)
    pos = np.array([dist - 200 * (n - 1 - i) for i in range(n)], float)
    return float(np.interp(x, np.r_[0, pos], np.r_[0, lead]))


def front_back(pos, l3):
    ok = ~(np.isnan(pos) | np.isnan(l3))
    pos, l3 = pos[ok], l3[ok]
    if len(pos) < 6:
        return np.nan
    share = (np.argsort(np.argsort(pos)) / (len(pos) - 1))
    rel = l3 - np.median(l3)
    f, b = rel[share <= 1 / 3], rel[share >= 2 / 3]
    return float(f.mean() - b.mean()) if len(f) and len(b) else np.nan


def slope_ci(p, f, reps=2000, seed=M2_SEED):
    ok = ~(np.isnan(p) | np.isnan(f))
    p, f = p[ok], f[ok]
    point = float(np.polyfit(p, f, 1)[0])
    rng = np.random.default_rng(seed)
    boot = [np.polyfit(p[i], f[i], 1)[0] for i in (rng.integers(len(p), size=len(p)) for _ in range(reps))]
    lo, hi = np.quantile(boot, [.025, .975])
    return dict(slope=point, lo=float(lo), hi=float(hi), races=int(ok.sum()))


def run_batches(w, rows, fn_batch):
    """Race-wise batching helper: rows is a DataFrame with RACE_CODE; yields frames of races."""
    return fn_batch


def oracle_b2(w, B, ctx, sel_mask_runs):
    """B-2 oracle path on the selection window. Returns a per-run DataFrame with predicted soha and closing."""
    o = B['o']
    est = B['est']
    key = pd.MultiIndex.from_arrays([o['RACE_CODE'], o['UMABAN']])
    r = w.runs.set_index(['RACE_CODE', 'UMABAN'])
    m = key.isin(pd.MultiIndex.from_arrays([w.runs.RACE_CODE[sel_mask_runs], w.runs.UMABAN[sel_mask_runs]]))
    sub = lambda a: a[m]
    rr = r.reindex(key[m])
    D = sub(o['distance'])
    P_ = sub(o['P'])
    ok_in = torch.as_tensor(sub(o['seg_ok']), device=ph.DEV)
    seg_len = torch.as_tensor(sub(o['seg_len']), dtype=torch.float64, device=ph.DEV)
    seg_dt = torch.as_tensor(sub(o['seg_dt']), dtype=torch.float64, device=ph.DEV)
    grad = torch.as_tensor(sub(o['grad']), dtype=torch.float64, device=ph.DEV)
    shel = torch.as_tensor(sub(o['shel']), dtype=torch.float64, device=ph.DEV)
    waku_c = torch.as_tensor((np.nan_to_num(sub(o['waku']), nan=4.5) - 4.5) / 3.5, dtype=torch.float64, device=ph.DEV)
    surf = sub(o['surface']).astype(int)
    fig = sub(o['fig'])
    par = w.par.reindex(sub(o['RACE_CODE'])).to_numpy(float)
    vc, W, _ = used_vc_W(B['tab'], sub(o['horse']), surf, D, sub(o['cls']), par, fig)
    # the 600 m mark index per run
    d600 = D - 600.0
    hit = np.abs(P_ - d600[:, None]) < 1.0
    k600 = np.where(hit.any(1), hit.argmax(1), -1)
    seg_mask = np.arange(seg_len.shape[1])[None, :] < k600[:, None]       # segments ending at or before the 600 m mark
    phi = est.phi
    ph_ = {k: v.detach() for k, v in phi.items()}
    vct = torch.as_tensor(vc, dtype=torch.float64, device=ph.DEV)
    Wt = torch.as_tensor(W, dtype=torch.float64, device=ph.DEV)
    C, v, okm = ph.consume(seg_len, seg_dt, ok_in, vct, Wt, grad, shel, waku_c, ph_['loss0'][0], ph_['loss1'][0], ph_['lam'][0], w.kappa, 0.0,
                           torch.as_tensor(seg_mask, device=ph.DEV))
    E600 = (Wt - C).cpu().numpy()
    v_last = v.cpu().numpy()[np.arange(len(k600)), np.maximum(k600 - 1, 0)]
    valid = (k600 > 0) & np.isfinite(vc) & np.isfinite(v_last)
    # delta_v per run
    dv = np.array([ctx['dv'].get(int(k), np.nan) for k in ph.class_group(sub(o['cls'])) * 100 + surf * 10 + ph.dist_band(D)])
    dv = np.where(np.isnan(dv), ctx['dv_fallback'], dv)
    scale = w.scale.reindex(key[m]).to_numpy(float)
    t600 = np.where(valid, sub(o['T'])[np.arange(len(k600)), np.maximum(k600, 0)], np.nan)     # scaled actual t600
    df = pd.DataFrame(dict(RACE_CODE=sub(o['RACE_CODE']), UMABAN=sub(o['UMABAN']), D=D, vc=vc, W=W, E600=E600, v0=v_last, dv=dv, t600s=t600,
                           scale=scale, valid=valid, venue=sub(o['venue']), track=sub(o['track']), surface=surf, bw=rr.bw_prior.to_numpy(float)))
    df = df[df.valid].reset_index(drop=True)
    codes, inv = np.unique(df.RACE_CODE.to_numpy(), return_inverse=True)
    Bn = len(codes)
    H = int(np.bincount(inv).max())
    hi = df.groupby('RACE_CODE', sort=True).cumcount().to_numpy()
    S = 200
    Dr = np.array([df.D[inv == i].iloc[0] for i in range(Bn)])
    steps = (Dr // ph.DX).astype(int)
    curv = np.zeros((Bn, S))
    sinth = np.zeros((Bn, S))
    first = df.groupby('RACE_CODE', sort=True).head(1)
    for i, (_, rw) in enumerate(first.iterrows()):
        k, sn, av, _cx = w.course(rw.venue, rw.track, rw.D)
        curv[i, :len(k)] = k
        sinth[i, :len(sn)] = sn
    f32 = lambda a: torch.as_tensor(a, dtype=torch.float32, device=ph.DEV)

    def grid(col, fill):
        g = np.full((Bn, H), fill)
        g[inv, hi] = df[col].to_numpy()
        return f32(g)
    present = np.zeros((Bn, H), bool)
    present[inv, hi] = True
    glob = ph.default_glob(w.kappa)
    glob.update(a0=ctx['cap']['a0'], b=ctx['cap']['b'], lam=float(ph_['lam'][0]), a_acc=ctx['a_acc'])
    vtop = grid('vc', 15.0) + grid('dv', 0.9)
    j0 = torch.as_tensor(((Dr - 600.0) // ph.DX).astype(int), device=ph.DEV)
    t = ph.simulate(f32(Dr), torch.as_tensor(steps, device=ph.DEV), f32(curv), f32(sinth), torch.as_tensor(present, device=ph.DEV), grid('vc', 15.0),
                    grid('W', 100.0), grid('dv', 0.9), glob, target=vtop[:, :, None].expand(Bn, H, S).contiguous(), bw=grid('bw', 480.0),
                    init=dict(v=grid('v0', 16.0), E=grid('E600', 10.0), t=grid('t600s', 60.0)), j0=j0)
    tf = t.cpu().numpy()[np.arange(Bn)[:, None], np.arange(H)[None, :], steps[:, None]]
    df['T_pred_scaled'] = tf[inv, hi]
    df['soha_pred'] = df.T_pred_scaled / df.scale
    return df


def gates(w, B, log=print, quiet=False):
    """B-2 (M2, M4), B-3, B-4. quiet: compute everything, return only shapes / NaN counts (smoke)."""
    est, tab = B['est'], B['tab']
    phi = {k: v.detach().cpu().numpy() for k, v in est.phi.items()}
    a_acc, loss_check = calibrate_a_acc(float(phi['loss0'][0]))
    dvals = [d['est'] for d in B['dvg'].values()]
    ctx = dict(dv={k: d['est'] for k, d in B['dvg'].items()}, dv_fallback=float(np.median(dvals)) if dvals else 0.9, cap=B['cap'], a_acc=a_acc)
    runs, races = w.runs, w.races
    inwin = (runs.date >= SEL_LO) & (runs.date <= SEL_HI)
    selm = inwin & runs.normal & runs.soha.notna() & runs.t600.notna() & runs.RACE_CODE.map(races.lead.notna()).fillna(False).astype(bool)
    t0 = time.time()
    df = oracle_b2(w, B, ctx, selm)
    t_oracle = time.time() - t0
    res = dict(a_acc=a_acc, a_acc_start_loss_check=loss_check, start_loss_est=float(phi['loss0'][0]), dv_groups=len(ctx['dv']), runs_oracle=int(len(df)),
               races_oracle=int(df.RACE_CODE.nunique()), seconds_oracle=t_oracle)
    R = runs.set_index(['RACE_CODE', 'UMABAN'])
    df = df.join(R[['normal', 'last3', 'soha', 't600', 'r3', 'r4', 'horse', 'date']], on=['RACE_CODE', 'UMABAN'])
    df['close_pred'] = df.soha_pred - df.t600
    # ------------------------------------------------------------------------------ M2 / M4
    hist = races[(races.date < FIT_END) & races.complete & (races.kind != 'straight')].copy()
    hist['t600lead'] = [time_at(l, d, 600.0) for l, d in zip(hist.lead, hist.distance)]
    norm = hist.groupby(['venue', 'kind', 'distance']).t600lead.median()
    rows = []
    for code, g in df.groupby('RACE_CODE'):
        rc = races.loc[code]
        key = (rc.venue, rc.kind, rc.distance)
        if key not in norm.index or not isinstance(rc.lead, np.ndarray):
            continue
        apos = g.r4.fillna(g.r3).to_numpy()
        okc = (g.normal & g.last3.notna()).to_numpy()
        msk = lambda x: np.where(okc, x, np.nan)
        pace = time_at(rc.lead, rc.distance, 600.0) - norm[key]
        T1 = time_at(rc.lead, rc.distance, rc.distance / 2)
        T_first = float(g.soha_pred.min())
        rows.append(dict(race=code, pace=pace, fb_actual=front_back(msk(apos), msk(g.last3.to_numpy())),
                         fb_pred=front_back(msk(apos), msk(g.close_pred.to_numpy())), ratio=T1 / (T_first - T1), surface=int(rc.surface),
                         distance=float(rc.distance), kind=rc.kind, ratio_actual=T1 / (float(g.soha.min()) - T1)))
    t2 = pd.DataFrame(rows)
    res['M2_races'] = int(len(t2))
    if quiet:
        res['M2_nan'] = int(t2[['pace', 'fb_actual', 'fb_pred', 'ratio']].isna().sum().sum())
    else:
        pace = t2.pace.to_numpy()
        res['M2'] = dict(pred=slope_ci(pace, t2.fb_pred.to_numpy()), actual=slope_ci(pace, t2.fb_actual.to_numpy()),
                         target=0.22, tol=0.05, v3_reference_bootstrap_seed=M2_SEED,
                         registered_intervals={seed: {key: slope_ci(pace, t2[col].to_numpy(), seed=seed)
                                                       for key, col in [('pred', 'fb_pred'), ('actual', 'fb_actual')]}
                                               for seed in BOOTSTRAP_SEEDS})
        res['M2']['pass'] = bool(0.17 <= res['M2']['pred']['slope'] <= 0.27)
        turf = t2[(t2.surface == 0) & (t2.distance > 1400) & (t2.kind != 'straight')]
        dirt = t2[t2.surface == 1]
        res['M4'] = dict(turf_gt1400=dict(n=int(len(turf)), mean_ratio=float(turf.ratio.mean()), actual_mean_ratio=float(turf.ratio_actual.mean()),
                                        pass_gt1=bool(turf.ratio.mean() > 1)),
                         dirt=dict(n=int(len(dirt)), mean_ratio=float(dirt.ratio.mean()), actual_mean_ratio=float(dirt.ratio_actual.mean()),
                                   pass_lt1=bool(dirt.ratio.mean() < 1)))
        res['M4']['pass'] = bool(res['M4']['turf_gt1400']['pass_gt1'] and res['M4']['dirt']['pass_lt1'])
    # ------------------------------------------------------------------------------ B-4
    h = runs[runs.last3.notna()][['horse', 'date', 'last3', 'RACE_CODE']].copy()
    h['base'] = previous_day_mean(h, 'last3')
    df = df.merge(h[['RACE_CODE', 'horse', 'base']], on=['RACE_CODE', 'horse'], how='left')
    rows4 = df[df.normal & df.last3.notna() & df.base.notna() & df.close_pred.notna()].copy()
    rows4['e_or'] = (rows4.close_pred - rows4.last3).abs()
    rows4['e_bl'] = (rows4.base - rows4.last3).abs()
    res['B4_rows'] = int(len(rows4))
    if quiet:
        res['B4_nan'] = int(rows4[['e_or', 'e_bl']].isna().sum().sum())
    else:
        rg = rows4.groupby('RACE_CODE')[['e_or', 'e_bl']].agg(['sum', 'count'])
        sa, ca = rg[('e_or', 'sum')].to_numpy(), rg[('e_or', 'count')].to_numpy()
        sb = rg[('e_bl', 'sum')].to_numpy()
        intervals = {}
        for seed in BOOTSTRAP_SEEDS:
            rng = np.random.default_rng(seed)
            diff = []
            for _ in range(2000):
                i = rng.integers(len(sa), size=len(sa))
                diff.append((sa[i] - sb[i]).sum() / ca[i].sum())
            intervals[seed] = np.quantile(diff, [.025, .975]).tolist()
        res['B4'] = dict(mae_oracle=float(rows4.e_or.mean()), mae_past_runs_mean=float(rows4.e_bl.mean()),
                         diff=float(rows4.e_or.mean() - rows4.e_bl.mean()), diff_ci95_by_seed=intervals,
                         reference_v3_past_mean=1.168, reference_v20=0.786, pass_=bool(rows4.e_or.mean() < rows4.e_bl.mean()))
        h5 = runs[['horse', 'date', 'last3', 'RACE_CODE']].sort_values(['horse', 'date'])
        h5['base5'] = h5.groupby('horse').last3.transform(lambda s: s.shift().rolling(5, min_periods=1).mean())
        same5 = rows4.merge(h5[['RACE_CODE', 'horse', 'base5']], on=['RACE_CODE', 'horse'], validate='one_to_one').dropna(subset=['base5'])
        res['B4']['v3_last_five_reference'] = dict(rows=len(same5), mae_oracle=float(same5.e_or.mean()),
                                                mae_past_runs_mean=float(same5.e_bl.mean()),
                                                mae_past_five=float((same5.base5 - same5.last3).abs().mean()))
    # ------------------------------------------------------------------------------ B-3
    res['B3'] = b3_solo(w, B, ctx, a_acc, quiet)
    return res


def previous_day_mean(rows, column):
    """Use only nonmissing observations from dates strictly before each row."""
    daily = rows.groupby(['horse', 'date'], sort=True)[column].agg(['sum', 'count'])
    past = daily.groupby(level='horse').cumsum() - daily
    mean = past['sum'] / past['count'].where(past['count'] > 0)
    return mean.reindex(pd.MultiIndex.from_frame(rows[['horse', 'date']])).to_numpy()


def effort_ratios(w, B):
    """Per run (all dates < 20250901): S0 effort = mean speed of the first segment (start loss removed) / vc_used; S1 effort = length-weighted
    mean speed of the transitions rows with seg_cat == 'S1' / vc_used. Columns used from transitions.pkl: seg_cat, seg_from, seg_to,
    dist_remaining, seg_len (positions), point times from build_points (leader time at the position + gap_start/d_gap, t600, soha, day scale)."""
    o, pts, tab = B['o'], B['pts'], B['tab']
    t = w.trans[w.trans.seg_cat.isin(['S0', 'S1'])][['RACE_CODE', 'UMABAN', 'seg_cat', 'dist_remaining', 'seg_len']].copy()
    D = w.races.distance.reindex(t.RACE_CODE).to_numpy(float)
    t['k'] = t.RACE_CODE.to_numpy() + '|' + t.UMABAN.astype(int).astype(str).to_numpy()
    t['ps'] = (D - t.dist_remaining.to_numpy(float)).round(1)
    t['pe'] = (t.ps + t.seg_len.to_numpy(float)).round(1)
    pt = pts[['k', 'posr', 't']].rename(columns={'posr': 'ps', 't': 'ts'})
    t = t.merge(pt, on=['k', 'ps'], how='left').merge(pts[['k', 'posr', 't']].rename(columns={'posr': 'pe', 't': 'te'}), on=['k', 'pe'], how='left')
    phi = {k: v.detach().cpu().numpy() for k, v in B['est'].phi.items()}
    dt = t.te - t.ts
    wk = w.runs.set_index(['RACE_CODE', 'UMABAN']).waku.reindex(pd.MultiIndex.from_arrays([t.RACE_CODE, t.UMABAN])).to_numpy(float)
    loss = phi['loss0'][0] + phi['loss1'][0] * (np.nan_to_num(wk, nan=4.5) - 4.5) / 3.5
    dt = np.where(t.seg_cat == 'S0', np.maximum(dt - loss, 0.5 * dt), dt)
    t['len'] = t.seg_len.to_numpy(float)
    t['dt'] = dt
    s0 = t[t.seg_cat == 'S0'].groupby('k').agg(l0=('len', 'sum'), d0=('dt', 'sum'))
    s1 = t[t.seg_cat == 'S1'].groupby('k').agg(l1=('len', 'sum'), d1=('dt', 'sum'))
    ro = pd.DataFrame({'k': o['RACE_CODE'] + '|' + pd.Series(o['UMABAN']).astype(str).to_numpy(), 'RACE_CODE': o['RACE_CODE'], 'UMABAN': o['UMABAN'],
                       'horse': o['horse'], 'date': o['date'], 'surface': o['surface'], 'distance': o['distance'], 'cls': o['cls'], 'fig': o['fig']})
    ro['par'] = w.par.reindex(ro.RACE_CODE).to_numpy(float)
    ro['vc'], _, _ = used_vc_W(tab, ro.horse.to_numpy(), ro.surface.to_numpy(), ro.distance.to_numpy(), ro.cls.to_numpy(), ro.par.to_numpy(), ro.fig.to_numpy())
    ro = ro.join(s0, on='k').join(s1, on='k')
    ro['e0'] = (ro.l0 / ro.d0) / ro.vc
    ro['e1'] = (ro.l1 / ro.d1) / ro.vc
    ro.loc[~np.isfinite(ro.e0) | (ro.e0 < 0.5) | (ro.e0 > 1.5), 'e0'] = np.nan
    ro.loc[~np.isfinite(ro.e1) | (ro.e1 < 0.5) | (ro.e1 > 1.5), 'e1'] = np.nan
    for c in ('e0', 'e1'):
        ro[c + '_prev'] = previous_day_mean(ro, c)
    return ro


def b3_solo(w, B, ctx, a_acc, quiet):
    runs, races = w.runs, w.races
    ro = effort_ratios(w, B)
    pop0 = float(ro[ro.date < FIT_END].e0.mean())
    pop1 = float(ro[ro.date < FIT_END].e1.mean())
    sel = ro[(ro.date >= SEL_LO) & (ro.date <= SEL_HI)].copy()
    sel['e0u'] = sel.e0_prev.fillna(pop0)
    sel['e1u'] = sel.e1_prev.fillna(pop1)
    R = runs.set_index(['RACE_CODE', 'UMABAN'])
    key = pd.MultiIndex.from_arrays([sel.RACE_CODE, sel.UMABAN])
    sel['normal'] = R.normal.reindex(key).to_numpy()
    sel['waku'] = R.waku.reindex(key).to_numpy(float)
    sel['bw'] = R.bw_prior.reindex(key).to_numpy(float)
    for c in (1, 2):
        sel[f'o{c}'] = R[f'c{c}_order'].reindex(key).to_numpy(float)
        for sname in om.SEPS:
            sel[f'n{c}_{om.SEP_COL[sname]}'] = R[f'c{c}_{om.SEP_COL[sname]}'].reindex(key).to_numpy(float)
    # races with corner 1 and 2 observed
    ok_race = races.index[(races.date >= SEL_LO) & (races.date <= SEL_HI)]
    sel = sel[sel.RACE_CODE.isin(ok_race) & sel.normal.fillna(False) & np.isfinite(sel.vc)]
    cx = {}
    keep = []
    for code, g in sel.groupby('RACE_CODE'):
        r = races.loc[code]
        k, sn, av, c = w.course(r.venue, r.track, r.distance)
        if 1 in c and 2 in c and g.o1.notna().sum() >= 5 and g.o2.notna().sum() >= 5:
            cx[code] = (c[1], c[2])
            keep.append(code)
    sel = sel[sel.RACE_CODE.isin(keep)]
    codes = np.array(keep)
    Bn = len(codes)
    if Bn == 0:
        return dict(races=0)
    inv = pd.Series(np.arange(Bn), index=codes).reindex(sel.RACE_CODE).to_numpy()
    hi = sel.groupby('RACE_CODE', sort=False).cumcount().to_numpy()
    H = int(hi.max()) + 1
    S = 200
    Dr = np.array([races.distance[c] for c in codes])
    steps = (Dr // ph.DX).astype(int)
    curv = np.zeros((Bn, S))
    sinth = np.zeros((Bn, S))
    for i, c in enumerate(codes):
        r = races.loc[c]
        k, sn, av, _ = w.course(r.venue, r.track, r.distance)
        curv[i, :len(k)] = k
        sinth[i, :len(sn)] = sn
    phi = {k: v.detach().cpu().numpy() for k, v in B['est'].phi.items()}
    # S0 length per run of the target race: first observed point (position) of the horse = transitions S0 row seg_len
    s0len = w.trans[(w.trans.seg_cat == 'S0')].set_index(['RACE_CODE', 'UMABAN']).seg_len
    sel['s0len'] = s0len.reindex(pd.MultiIndex.from_arrays([sel.RACE_CODE, sel.UMABAN])).to_numpy(float)
    sel['s0len'] = sel.s0len.fillna(sel.groupby('RACE_CODE').s0len.transform('median')).fillna(600.0)
    dvals = ctx['dv']
    dvr = np.array([dvals.get(int(k), ctx['dv_fallback']) for k in ph.class_group(sel.cls.to_numpy()) * 100 + sel.surface.to_numpy().astype(int) * 10 +
                    ph.dist_band(sel.distance.to_numpy())])
    xs = (np.arange(S) + 0.5) * ph.DX
    tgt = np.zeros((Bn, H, S), np.float32)
    vc = np.full((Bn, H), 15.0)
    vc[inv, hi] = sel.vc.to_numpy()
    tgt_h = np.where(xs[None, :] < sel.s0len.to_numpy()[:, None], (sel.e0u.to_numpy() * sel.vc.to_numpy())[:, None],
                     (sel.e1u.to_numpy() * sel.vc.to_numpy())[:, None])
    tgt[inv, hi] = tgt_h
    f32 = lambda a: torch.as_tensor(a, dtype=torch.float32, device=ph.DEV)

    def grid(a, fill):
        g = np.full((Bn, H), fill)
        g[inv, hi] = a
        return f32(g)
    present = np.zeros((Bn, H), bool)
    present[inv, hi] = True
    _, W, _ = used_vc_W(B['tab'], w.runs.set_index(['RACE_CODE', 'UMABAN']).horse.reindex(pd.MultiIndex.from_arrays([sel.RACE_CODE, sel.UMABAN])).to_numpy(),
                        sel.surface.to_numpy(), sel.distance.to_numpy(), sel.cls.to_numpy(), sel.par.to_numpy(), sel.fig.to_numpy())
    glob = ph.default_glob(w.kappa)
    glob.update(a0=ctx['cap']['a0'], b=ctx['cap']['b'], lam=float(phi['lam'][0]), a_acc=a_acc)
    dvg_t = grid(dvr, 0.9)
    tgt_t = torch.minimum(f32(tgt), (grid(sel.vc.to_numpy(), 15.0) + dvg_t)[:, :, None])
    t = ph.simulate(f32(Dr), torch.as_tensor(steps, device=ph.DEV), f32(curv), f32(sinth), torch.as_tensor(present, device=ph.DEV), grid(sel.vc.to_numpy(), 15.0),
                    grid(W, 100.0), dvg_t, glob, target=tgt_t, bw=grid(sel.bw.fillna(480.0).to_numpy(), 480.0))
    t = t.cpu().numpy()
    # waku slope of the dash: time offset loss1 * waku_c (the intercept loss0 is the a_acc calibration)
    wk_off = phi['loss1'][0] * (np.nan_to_num(sel.waku.to_numpy(), nan=4.5) - 4.5) / 3.5
    out = {}
    for c in (1, 2):
        sim80, act80 = [], []
        for i, code in enumerate(codes):
            m = (inv == i)
            g = sel[m]
            hh = hi[m]
            xc = cx[code][c - 1]
            tc = np.array([np.interp(xc / ph.DX, np.arange(t.shape[2]), t[i, h]) for h in hh]) + wk_off[m]
            ob = g[f'o{c}'].notna().to_numpy()
            if ob.sum() < 5:
                continue
            gap = np.where(ob, tc - tc[ob].min(), np.nan)
            L = om.seconds_to_lengths(gap, c, rule=NEAREST)
            Ls = np.sort(L[ob])
            j = int(np.ceil(0.8 * len(Ls))) - 1
            sim80.append(Ls[j] - Ls[0])
            cnt = g.loc[ob, [f'n{c}_{om.SEP_COL[s]}' for s in om.SEPS]].to_numpy(float)
            order = g.loc[ob, f'o{c}'].to_numpy()
            La = np.sort(om.symbols_to_lengths(cnt)[np.argsort(order)])
            act80.append(La[j] - La[0])
        sim80, act80 = np.array(sim80), np.array(act80)
        if quiet:
            out[f'corner{c}'] = dict(races=int(len(sim80)), nan=int(np.isnan(sim80).sum() + np.isnan(act80).sum()))
        else:
            ms, ma = float(np.median(sim80)), float(np.median(act80))
            out[f'corner{c}'] = dict(races=int(len(sim80)), median_sim_lengths=ms, median_actual_lengths=ma, ratio=ms / ma, pass_=bool(abs(ms / ma - 1) <= 0.20),
                                     v3_s4_reference=8.2 if c == 1 else 8.0)
    if not quiet:
        out['pass'] = bool(out['corner1']['pass_'] and out['corner2']['pass_'])
    out['effort_population'] = dict(S0=pop0, S1=pop1, runs_without_earlier_S0=int(sel.e0_prev.isna().sum()), runs_without_earlier_S1=int(sel.e1_prev.isna().sum()),
                                    runs=int(len(sel)))
    return out


# ================================================================================================ entry points
def smoke():
    t0 = time.time()
    w = World(fig_file=OUT / 'figure.pkl', fig_col='figure_pre_p_public')
    print('world loaded', round(time.time() - t0, 1), 's; runs', len(w.runs), 'trans', len(w.trans), 'scale NaN', int(w.scale.isna().sum()))
    # small estimation subset: races of 2025-03..2025-05 (plumbing only)
    r = w.races
    sub = r.index[(r.date >= '20250301') & (r.date < FIT_END)]
    B = b3_real(w, smoke_races=set(sub))
    P = B['P']
    print('smoke estimation: horses', P.n_horses, 'runs', P.n_runs, 'NaN seg_dt', int(torch.isnan(P.seg_dt).sum()), 'timings', {k: round(v, 1) for k, v in B['timings'].items()})
    print('corner cap rows', B['cap']['rows_in_transitions'], B['cap']['rows_used'], B['cap']['rows_S1'], B['cap']['rows_S2'], B['cap']['rows_bw_used'], 'delta_v groups', len(B['dvg']))
    # restrict the gate pipeline to ~50 selection-window races
    selc = w.races.index[(w.races.date >= SEL_LO) & (w.races.date <= SEL_HI)][:50]
    w.runs = w.runs[(w.runs.date < FIT_END) | w.runs.RACE_CODE.isin(selc)].reset_index(drop=True)
    t1 = time.time()
    B2 = dict(B)
    res = gates(w, B2, quiet=True)
    print('gates smoke (shapes/NaN only):', {k: v for k, v in res.items() if k in ('runs_oracle', 'races_oracle', 'M2_races', 'M2_nan', 'B4_rows', 'B4_nan', 'seconds_oracle')},
          'B3 solo', res['B3'], 'a_acc', round(res['a_acc'], 2), 'loss check', round(res['a_acc_start_loss_check'], 2), 'time', round(time.time() - t1, 1))


def real():
    w = World()
    log = open(OUT / 'logs' / 'b3_real.log', 'a', encoding='utf-8')
    B = b3_real(w, log=log)
    est, P = B['est'], B['P']
    ident, per_horse = identify(est)
    sep = separability_real(est, est.th, w)
    phi = est.phi_summary()
    tab = B['tab']
    max_fit_date = str(w.runs.loc[estimation_set(w), 'date'].max())
    res = dict(fit_end=FIT_END, max_source_date=max_fit_date, figure_file=Path(w.fig_file).name, figure_column=w.fig_col, kappa=dict(value=w.kappa, source=w.kappa_src),
               s=0.0, rows=dict(horses=P.n_horses, runs=P.n_runs), timings=B['timings'], phi=phi, identification=ident, kappa_s_profiles=sep, corner_cap=B['cap'],
               delta_v_groups={str(k): v for k, v in B['dvg'].items()}, elevation_runs=int(P.meta['grad_avail'].sum()),
               used=dict(b0=tab['b0'].tolist(), b1=tab['b1'].tolist(), muW=tab['muW'].tolist()), fit_hist=est.hist,
               provisional_operational_choices=PROVISIONAL)
    pd.to_pickle(dict(phi=est.phi_summary(), tab={k: v for k, v in tab.items() if k != 'phi'}, dvg=B['dvg'], cap=B['cap'], kappa=w.kappa,
                      th=est.th.cpu().numpy(), horses=P.meta['horse'], identification=per_horse,
                      fit_end=FIT_END, max_source_date=max_fit_date), OUT / 'physics_params.pkl')
    (OUT / 'b3_real.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    g = gates(w, B)
    (OUT / 'b_gates.json').write_text(json.dumps(dict(fit_end=FIT_END, max_source_date=SEL_HI, B2_B3_B4=g,
                                                      provisional_operational_choices=PROVISIONAL,
                                                      B0='registered result: vc and W fail -> group level (see b0_recovery.json)'), ensure_ascii=False,
                                                 indent=1, default=float), encoding='utf-8')
    return res, g


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--smoke', action='store_true')
    ap.add_argument('--real', action='store_true')
    a = ap.parse_args()
    if a.smoke:
        smoke()
    if a.real:
        real()
