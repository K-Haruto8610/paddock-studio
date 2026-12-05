"""v4 B3: physics layer (docs/race-simulator-v4-design.md 8.3, 8.4; registration outputs/v4/b_prereg.json B3_physics_operational).

  Part 1  simulate(): 25 m step simulator (torch, batched over races x horses). Holds only what a horse CAN do (vc, W, dv,
          kappa, s, dash, corner cap, slope terms). The policy is an input: a 3-phase solo policy (early effort, cruise, kick)
          or imposed target speeds (oracle path, later steps).
  Part 2  PointData / build_points(): observed point times of runs (6.3 segments of transitions.pkl).
  Part 3  Estimator: per-horse MAP of (u_hs = vc - par speed, log W_h) with Laplace approximation, alternating with the global
          parameters on the summed Laplace marginal likelihood; identification diagnostics; delta_v by the 0.95-quantile rule.

Conventions fixed here (not in the registration; see open points in outputs/v4/b0_recovery.json):
  par speed        median finishing speed (distance / soha) of normal runs before 2025-06-01 of the (venue, track, distance), else
                   (surface, distance). vc of a run = par speed + u_hs + (figure_pre_t - mean figure_pre of the horse on s).
  smoothing        relu_tau (tau = 0.02 m/s) in the cost, smooth min (tau = 0.25 m) for the running cap at W.
  surface          races.surface: 0 = turf (incl. outer, straight), 1 = dirt.
"""
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

DX = 25.0
G = 9.80665
DEV = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
TAU_RELU = 0.02
TAU_MIN = 0.25
KAPPA_FALLBACK = 0.03


def kappa_v3():
    """kappa: v3 learnt recovery of the S2_gwe model (checkpoint outputs/v3/s2_all_gwe_sel_seed42.pt, read only:
    sigmoid(physics.recovery)); else 0.03 (v3 S1 report). Returns (value, source, other seed's value)."""
    root = HERE.parents[1] / 'outputs' / 'v3'
    out = {}
    for seed in (42, 7):
        f = root / f's2_all_gwe_sel_seed{seed}.pt'
        if f.exists():
            sd = torch.load(f, map_location='cpu', weights_only=False)
            out[seed] = float(torch.sigmoid(sd['physics.recovery']))
    if 42 in out:
        return out[42], 'outputs/v3/s2_all_gwe_sel_seed42.pt sigmoid(physics.recovery)', out
    return KAPPA_FALLBACK, 'v3 S1 report (checkpoint not found)', out


# ================================================================================================ part 1: simulator
def default_glob(kappa):
    return dict(a_acc=12.0, v_max=22.0, relax=60.0, a0=3.0, b=0.0, lam=0.0, kappa=float(kappa), s=0.0, shelter_gap=0.3,
                x_early=600.0, rec_cap_frac=1.0)


def course_arrays(venue, track, distance, steps_max):
    """curvature (1/m) and gradient (sin theta) per 25 m step of one race; gradient NaN-free (0 where not acquired)."""
    import courses as cs
    import elevation as el
    rc = cs.race_course(venue, track, float(distance))
    n = int(round(distance / DX))
    k = np.zeros(steps_max)
    if not rc.straight:
        ang = np.r_[0.0, np.cumsum(rc.turn)]
        xs = np.arange(0, len(ang)) * rc.step
        a25 = np.interp(np.arange(n + 1) * DX, xs, ang)
        k[:n] = np.diff(a25) / DX
    sn = np.zeros(steps_max)
    g, avail = el.mean_gradient(venue, track, float(distance), np.arange(n) * DX, np.arange(1, n + 1) * DX)
    if avail:
        sn[:n] = np.nan_to_num(g)
    return k, sn, int(avail)


@torch.no_grad()
def simulate(dist, steps, curv, sinth, present, vc, W, dv, glob, policy=None, target=None, bw=None, power=None, init=None, j0=None):
    """Runs of B races x H horses in 25 m steps. dist [B], steps [B] (long), curv/sinth [B,S], present [B,H], vc/W/dv [B,H].
    policy: dict fe, fc, U [B,H] (U = 1: spent run) -> early effort / cruise as vc (1 + f), the kick where the reserve (planned
    U W) just lasts at vc + dv to the post. target: [B,H,S] imposed target speed (oracle path) instead of the policy.
    init = dict(v, E, t) [B,H] and j0 [B] (first step to simulate): start from a given state (oracle path: the state at the 600 m mark).
    Energy (8.4): dE = -[(v - vc)+ + lam g sin v] dt (1 - s sheltered) + kappa (vc - v)+ dt, E <= W; a horse with E <= 0 cannot
    exceed vc. Corner cap v^2 k <= a0 - b (bw - 480) (y = 0). Returns t [B,H,S+1] (time at each 25 m mark)."""
    B, H = vc.shape
    S = curv.shape[1]
    dev = vc.device
    g = glob
    v = torch.zeros(B, H, device=dev)
    t = torch.zeros(B, H, device=dev)
    E = W.clone()
    kick = torch.zeros(B, H, dtype=torch.bool, device=dev)
    bwv = torch.full((B, H), 480.0, device=dev) if bw is None else bw
    a_lat = (g['a0'] - g['b'] * (bwv - 480.0)).clamp(min=0.5)
    pw = torch.ones(B, H, device=dev) if power is None else power
    if init is not None:
        v, E, t = init['v'].clone(), init['E'].clone(), init['t'].clone()
    ts = [t]
    vtop = vc + dv
    for j in range(S):
        active = (j < steps)[:, None] & present
        if j0 is not None:
            active = active & (j >= j0)[:, None]
        x = (j + 0.5) * DX
        k = curv[:, j][:, None]
        sn = sinth[:, j][:, None]
        if target is None:
            f_e, f_c, U = policy['fe'], policy['fc'], policy['U']
            in_early = (x < torch.minimum(torch.full_like(dist, g['x_early']), dist / 3))[:, None]
            tgt = torch.where(in_early, vc * (1 + f_e), vc * (1 + f_c)).minimum(vtop)
            plan = E - (1 - U) * W
            need = dv * (dist[:, None] - x).clamp(min=0) / vtop
            kick = kick | (~in_early & (plan <= need) & (plan > 0))
            tgt = torch.where(kick, vtop, tgt)
            tgt = torch.where(plan <= 0, tgt.minimum(vc), tgt)
        else:
            tgt = torch.where(E > 0, target[:, :, j], target[:, :, j].minimum(vc))
        cap = torch.sqrt(a_lat / k.clamp(min=1e-5))
        tgt = tgt.minimum(cap)
        a_max = g['a_acc'] * (1 - v / g['v_max']) - G * sn / pw
        v_acc = torch.sqrt(v * v + 2 * a_max.clamp(min=0.05) * DX)
        up = tgt.minimum(v_acc)
        down = tgt + (v - tgt) * math.exp(-DX / g['relax'])
        v_new = torch.where(tgt > v, up, down).minimum(cap)
        vm = 0.5 * (v + v_new)
        dt = DX / vm.clamp(min=1.0)
        if g['s'] > 0:
            d = t[:, :, None] - t[:, None, :]
            ok = present[:, :, None] & present[:, None, :]
            shelt = ((d > 0) & (d < g['shelter_gap']) & ok).any(2).float()
        else:
            shelt = torch.zeros(B, H, device=dev)
        above = vm - vc
        slope = (g['lam'] * G * sn * vm).clamp(min=-g['rec_cap_frac'] * g['kappa'] * vc)
        drain = (above.clamp(min=0) + slope) * dt * (1 - g['s'] * shelt)
        gain = g['kappa'] * (-above).clamp(min=0) * dt
        E = torch.where(active, (E - drain + gain).minimum(W), E)
        t = t + torch.where(active, dt, torch.zeros_like(dt))
        v = torch.where(active, v_new, v)
        ts.append(t)
    return torch.stack(ts, -1)


def targets_from_points(pos, times, steps_max, floor=5.0):
    """Oracle path (B-2/B-4, later): piecewise-constant target speed per 25 m step from observed point positions/times of one horse.
    pos, times: [K+1] arrays (start 0 first). Returns [steps_max] speeds (m/s)."""
    sp = np.diff(pos) / np.maximum(np.diff(times), 1e-3)
    mid = (np.arange(steps_max) + 0.5) * DX
    j = np.clip(np.searchsorted(pos, mid) - 1, 0, len(sp) - 1)
    return np.maximum(sp[j], floor)


# ================================================================================================ part 2: observed points
KMAX = 6   # segments per run: start, 4 corners, 600 m mark, goal -> 6 segments at most


def course_par_speed(runs, races, fit_end='20250601'):
    """Per race: median distance/soha of normal runs before fit_end of the (venue, track, distance), else (surface, distance)."""
    r = runs[runs.normal & runs.soha.notna() & (runs.date < fit_end)].merge(
        races[['venue', 'track', 'surface', 'distance']], left_on='RACE_CODE', right_index=True)
    r['v'] = r.distance / r.soha
    ex = r.groupby(['venue', 'track', 'distance']).v.agg(['median', 'count'])
    ex = ex[ex['count'] >= 40]['median']
    lo = r.groupby(['surface', 'distance']).v.median()
    t = races[['venue', 'track', 'surface', 'distance']]
    a = ex.reindex(pd_index(t, ['venue', 'track', 'distance'])).to_numpy()
    b = lo.reindex(pd_index(t, ['surface', 'distance'])).to_numpy()
    return pd.Series(np.where(np.isnan(a), b, a), index=races.index, name='par_speed')


def pd_index(t, cols):
    return pd.MultiIndex.from_arrays([t[c] for c in cols])


def lead_at(race_lead, D, pos):
    """Leader's cumulative time at positions pos (m from the start), linear in the 200 m marks, 0 at the start."""
    n = len(race_lead)
    marks = D - 200.0 * (n - 1) + 200.0 * np.arange(n)
    return np.interp(pos, np.r_[0.0, marks], np.r_[0.0, race_lead])


def build_points(trans, runs, races, scale=None, fig=None, return_pts=False):
    """Observed point times per run from the transitions rows (6.3), registration point_times:
    start 0; corner = leader's cumulative time at the corner position + the horse's gap seconds; 600 m mark = t600; finish = soha;
    all times x scale (T_adj / T of the run). trans needs RACE_CODE, UMABAN, seg_from, seg_to, dist_remaining, seg_len, gap_start,
    d_gap, n_ahead_03, seg_grad, seg_grad_avail; runs needs RACE_CODE, UMABAN, soha, t600, last3, finish_gap, waku, horse, fin,
    r1..r4, bw_prior; races: distance, venue, track, surface, cls, field, lead. scale/fig: Series indexed by (RACE_CODE, UMABAN) or None.
    Returns a dict of numpy arrays (one row per run that has >= 2 usable segments)."""
    import pandas as pd
    t = trans
    D = races.distance.reindex(t.RACE_CODE).to_numpy(float)
    ps = D - t.dist_remaining.to_numpy(float)
    pe = ps + t.seg_len.to_numpy(float)
    gs = t.gap_start.to_numpy(float)
    ge = gs + t.d_gap.to_numpy(float)
    near = np.nan_to_num(t.n_ahead_03.to_numpy(float)) > 0
    key = pd.Series(t.RACE_CODE.to_numpy() + '|' + t.UMABAN.astype(int).astype(str).to_numpy())
    pts = pd.concat([
        pd.DataFrame({'k': key, 'pos': ps, 'gap': gs, 'kind': t.seg_from.to_numpy(), 'near': near}),
        pd.DataFrame({'k': key, 'pos': pe, 'gap': ge, 'kind': t.seg_to.to_numpy(), 'near': near})], ignore_index=True)
    pts['posr'] = pts.pos.round(1)
    pts = pts.drop_duplicates(['k', 'posr']).sort_values(['k', 'posr']).reset_index(drop=True)
    pts[['RACE_CODE', 'UMABAN']] = pts.k.str.split('|', expand=True)
    pts['UMABAN'] = pts.UMABAN.astype(int)
    rr = runs.set_index(['RACE_CODE', 'UMABAN'])
    mi = pd.MultiIndex.from_arrays([pts.RACE_CODE, pts.UMABAN])
    soha = rr.soha.reindex(mi).to_numpy(float)
    t600 = rr.t600.reindex(mi).to_numpy(float)
    kind = pts.kind.to_numpy(object)
    is_goal = np.array(['goal' in k for k in kind])
    is_600 = np.array(['f600' in k for k in kind])
    is_start = pts.posr.to_numpy() < 0.5
    # leader time at the point (corner points)
    lead_t = np.zeros(len(pts))
    codes = pts.RACE_CODE.to_numpy()
    uniq, first = np.unique(codes, return_index=True)
    bounds = np.r_[first, len(codes)]
    leads = races.lead.reindex(uniq).to_numpy(object)
    Ds = races.distance.reindex(uniq).to_numpy(float)
    posv = pts.pos.to_numpy(float)
    for i in range(len(uniq)):
        a, b = bounds[i], bounds[i + 1]
        lead_t[a:b] = lead_at(np.asarray(leads[i], float), Ds[i], posv[a:b])
    tt = np.where(is_goal, soha, np.where(is_600, t600, lead_t + pts.gap.to_numpy(float)))
    tt = np.where(is_start, 0.0, tt)
    sc = np.ones(len(pts)) if scale is None else scale.reindex(mi).fillna(1.0).to_numpy(float)
    tt = tt * sc
    pts['t'] = tt
    pts = pts[np.isfinite(pts.t)]
    # per run arrays
    run_key = pts.k.to_numpy()
    uq, st = np.unique(run_key, return_index=True)
    cnt = np.diff(np.r_[st, len(pts)])
    R = len(uq)
    P = np.full((R, KMAX + 1), np.nan)
    T = np.full((R, KMAX + 1), np.nan)
    NR = np.zeros((R, KMAX + 1), bool)
    idx_in = np.arange(len(pts)) - np.repeat(st, cnt)
    keep = idx_in <= KMAX
    rows = np.repeat(np.arange(R), cnt)
    P[rows[keep], idx_in[keep]] = pts.pos.to_numpy()[keep]
    T[rows[keep], idx_in[keep]] = pts.t.to_numpy()[keep]
    NR[rows[keep], idx_in[keep]] = pts.near.to_numpy()[keep]
    seg_len = np.diff(P, axis=1)
    seg_dt = np.diff(T, axis=1)
    ok = np.isfinite(seg_len) & np.isfinite(seg_dt)
    sh = 0.5 * (NR[:, :-1].astype(float) + NR[:, 1:].astype(float))
    rc = pd.Series(uq).str.split('|', expand=True)
    rcode, umaban = rc[0].to_numpy(), rc[1].astype(int).to_numpy()
    mir = pd.MultiIndex.from_arrays([rcode, umaban])
    out = dict(RACE_CODE=rcode, UMABAN=umaban, P=P, T=T, seg_len=np.nan_to_num(seg_len), seg_dt=np.nan_to_num(seg_dt), seg_ok=ok,
               shel=sh * ok)
    out['horse'] = rr.horse.reindex(mir).to_numpy()
    out['waku'] = rr.waku.reindex(mir).to_numpy(float)
    out['last3'] = rr.last3.reindex(mir).to_numpy(float)
    out['soha'] = rr.soha.reindex(mir).to_numpy(float)
    out['finish_gap'] = rr.finish_gap.reindex(mir).to_numpy(float)
    out['fin'] = rr.fin.reindex(mir).to_numpy(float)
    out['date'] = rr.date.reindex(mir).to_numpy()
    for c in (1, 2, 3, 4):
        out[f'r{c}'] = rr[f'r{c}'].reindex(mir).to_numpy(float)
    rd = races.reindex(rcode)
    for c in ('distance', 'venue', 'track', 'surface', 'cls', 'field'):
        out[c] = rd[c].to_numpy(float)
    if fig is not None:
        out['fig'] = fig.reindex(mir).to_numpy(float)
    # gradient per segment (0 where not acquired, flag kept)
    out['grad'], out['grad_avail'] = segment_gradients(out)
    if return_pts:
        return out, pts
    return out


def segment_gradients(o):
    import elevation as el
    R = len(o['RACE_CODE'])
    gr = np.zeros((R, KMAX))
    av = np.zeros(R, bool)
    key = {}
    for i in range(R):
        k = (int(o['venue'][i]), int(o['track'][i]), float(o['distance'][i]))
        key.setdefault(k, []).append(i)
    for (v, tr, d), ii in key.items():
        ii = np.array(ii)
        P = o['P'][ii]
        ok = np.isfinite(P[:, :-1]) & np.isfinite(P[:, 1:])
        x0 = np.where(ok, P[:, :-1], 0.0)
        x1 = np.where(ok, P[:, 1:], 1.0)
        g, avail = el.mean_gradient(v, tr, d, x0, x1)
        if avail:
            gr[ii] = np.where(ok, np.nan_to_num(g), 0.0)
            av[ii] = True
    return gr, av


@dataclass
class Prep:
    """Run-level tensors for the estimator."""
    n_runs: int
    n_horses: int
    hid: torch.Tensor
    surf: torch.Tensor
    seg_len: torch.Tensor
    seg_dt: torch.Tensor
    ok: torch.Tensor
    grad: torch.Tensor
    shel: torch.Tensor
    waku_c: torch.Tensor
    par: torch.Tensor
    figdev: torch.Tensor
    x_fin: torch.Tensor
    x_drop: torch.Tensor
    grp: torch.Tensor
    meanfig: torch.Tensor
    nrun: torch.Tensor
    meta: dict


def class_group(cls):
    return np.where(cls <= 1, 0, np.where(cls <= 3, 1, 2))


def dist_band(d):
    return np.where(d <= 1400, 0, np.where(d <= 1800, 1, np.where(d <= 2200, 2, 3)))


def prepare(o, par_speed, device=DEV, min_segments=2):
    """numpy dict from build_points (+ 'fig', one entry per run) -> Prep. par_speed: Series by RACE_CODE. Runs with fewer than
    min_segments usable segments or without a finish are dropped."""
    import pandas as pd
    n_ok = o['seg_ok'].sum(1)
    keep = (n_ok >= min_segments) & np.isfinite(o['soha'])
    sel = lambda a: a[keep]
    hid_all, huniq = pd.factorize(o['horse'][keep])
    R = int(keep.sum())
    H = len(huniq)
    surf = sel(o['surface']).astype(int)
    fig = sel(o['fig'])
    hs = hid_all * 2 + surf
    cnt = np.bincount(hs, minlength=2 * H).astype(float)
    sm = np.bincount(hs, np.nan_to_num(fig), minlength=2 * H)
    meanfig = np.where(cnt > 0, sm / np.maximum(cnt, 1), 0.0)
    figdev = np.nan_to_num(fig) - meanfig[hs]
    # horse level groups: distance band of the median distance, class group of the highest class
    dfh = pd.DataFrame({'h': hid_all, 'd': sel(o['distance']), 'c': sel(o['cls'])})
    g = dfh.groupby('h').agg(d=('d', 'median'), c=('c', 'max'))
    grp = dist_band(g.d.to_numpy()) * 3 + class_group(g.c.to_numpy())
    # pi covariates
    fin_gap = sel(o['finish_gap'])
    x_fin = (np.nan_to_num(fin_gap) >= 1.0).astype(float)
    last_r = np.full(R, np.nan)
    for c in (1, 2, 3, 4):
        r = sel(o[f'r{c}'])
        last_r = np.where(np.isfinite(r), r, last_r)
    fr = (sel(o['fin']) - 1) / np.maximum(sel(o['field']) - 1, 1)
    drop = np.nan_to_num(fr - last_r, nan=0.0)
    waku_c = (np.nan_to_num(sel(o['waku']), nan=4.5) - 4.5) / 3.5
    par = par_speed.reindex(sel(o['RACE_CODE'])).to_numpy(float)
    T = lambda a, dt=torch.float64: torch.as_tensor(np.ascontiguousarray(a), dtype=dt, device=device)
    meta = dict(RACE_CODE=sel(o['RACE_CODE']), UMABAN=sel(o['UMABAN']), horse=np.asarray(huniq), horse_of_run=hid_all, surf=surf,
                last3=sel(o['last3']), finish_gap=fin_gap, distance=sel(o['distance']), cls=sel(o['cls']), par=par,
                figdev=figdev, grp_np=grp, meanfig=meanfig, cnt=cnt, grad_avail=sel(o['grad_avail']))
    return Prep(R, H, T(hid_all, torch.long), T(surf, torch.long), T(sel(o['seg_len'])), T(sel(o['seg_dt'])),
                T(sel(o['seg_ok']), torch.bool), T(sel(o['grad'])), T(sel(o['shel'])), T(waku_c), T(par), T(figdev),
                T(x_fin), T(drop), T(grp, torch.long), T(meanfig.reshape(H, 2)), T(cnt.reshape(H, 2)), meta)


# ================================================================================================ part 3: estimator
def relu_t(x):
    return TAU_RELU * F.softplus(x / TAU_RELU)


def smin(a, b):
    return -TAU_MIN * torch.logsumexp(torch.stack([-a / TAU_MIN, -b / TAU_MIN]), 0)


GL_X, GL_W = np.polynomial.legendre.leggauss(16)
GL_U = torch.as_tensor((GL_X + 1) / 2, dtype=torch.float64, device=DEV)
GL_LW = torch.as_tensor(np.log(GL_W / 2), dtype=torch.float64, device=DEV)
LOG2PI = math.log(2 * math.pi)


def eigvalsh_chunked(A, n=2048):
    """Batched eigvalsh in chunks (the batched cusolver workspace grows with the batch: 16 GB at 32k horses)."""
    return torch.cat([torch.linalg.eigvalsh(A[i:i + n]) for i in range(0, A.shape[0], n)])


def lognorm(x, m, sd):
    return -0.5 * ((x - m) / sd) ** 2 - torch.log(sd) - 0.5 * LOG2PI


def consume(seg_len, seg_dt, ok_in, vc, W, grad, shel, waku_c, loss0, loss1, lam, kappa, s, seg_mask=None):
    """Consumption C of a run from its segment speeds (8.3): per segment [(v - vc)+ - kappa (vc - v)+ + lam g sin v] dt (1 - s shelter),
    the running reserve capped at W (E_0 = W, E_k = min(W, E_k-1 - cost_k)), C = W - E_end. The first segment's time is reduced by the
    start loss loss0 + loss1 * waku_c. vc, W [R]. Returns (C, v [R,K] segment speeds, ok [R,K] used segments)."""
    vc2 = vc[:, None]
    loss = loss0 + loss1 * waku_c
    dt0 = torch.maximum(seg_dt[:, 0] - loss, 0.5 * seg_dt[:, 0])
    dt = torch.cat([dt0[:, None], seg_dt[:, 1:]], 1)
    dt = torch.where(ok_in, dt, torch.ones_like(dt))
    v = seg_len / dt
    ok = ok_in & (v > 8) & (v < 25)
    if seg_mask is not None:
        ok = ok & seg_mask
    slope = lam * G * grad * v
    cost = (relu_t(v - vc2) - kappa * relu_t(vc2 - v) + slope) * dt * (1 - s * shel)
    cost = torch.where(ok, cost, torch.zeros_like(cost))
    E = W
    for k in range(KMAX):
        E = smin(W, E - cost[:, k])
    return W - E, v, ok


class Estimator:
    """Per-horse MAP of theta_h = (u_h,turf, u_h,dirt, log W_h) + Laplace, alternating with the global parameters phi."""

    NAMES = ['lam', 'loss0', 'loss1', 'eta0', 'eta1', 'eta2', 'logsig', 'au', 'bu', 'b0', 'b1', 'logsd_vc', 'muW', 'logsdW']

    def __init__(self, P, kappa, s=0.0, lam=0.0, free=None, device=DEV):
        self.P, self.kappa, self.s, self.lam = P, float(kappa), float(s), float(lam)
        self.dev = device
        d = dict(lam=[float(lam)], loss0=[1.3], loss1=[0.0], eta0=[0.0], eta1=[1.0], eta2=[0.0], logsig=[math.log(5.0)], au=[1.85], bu=[0.54],
                 b0=[0.0, 0.0], b1=[0.5, 0.5], logsd_vc=[math.log(0.3)] * 2, muW=[math.log(100.0)] * 12, logsdW=[math.log(0.5)])
        self.phi = {k: torch.tensor(v, dtype=torch.float64, device=device, requires_grad=True) for k, v in d.items()}
        self.free = (set(self.NAMES) - {'lam'}) if free is None else set(free)
        self.seg_mask = None   # optional [R,K] bool: segments to use (oracle path: up to the 600 m mark)
        self.act = (P.nrun > 0).to(torch.float64)   # [H,2]
        self.has = torch.cat([self.act, torch.ones(P.n_horses, 1, dtype=torch.float64, device=device)], 1)

    # ---- run level
    def vc_run(self, th):
        P = self.P
        return P.par + th[P.hid, P.surf] + P.figdev

    def consumption(self, th, phi):
        P = self.P
        vc = self.vc_run(th)
        W = torch.exp(th[P.hid, 2])
        C, _, _ = consume(P.seg_len, P.seg_dt, P.ok, vc, W, P.grad, P.shel, P.waku_c, phi['loss0'][0], phi['loss1'][0], phi['lam'][0],
                          self.kappa, self.s, self.seg_mask)
        return C, W

    def logp_runs(self, th, phi):
        P = self.P
        C, W = self.consumption(th, phi)
        sig = torch.exp(phi['logsig'][0])
        pi = torch.sigmoid(phi['eta0'][0] + phi['eta1'][0] * P.x_fin + phi['eta2'][0] * P.x_drop)
        a = 1 + F.softplus(phi['au'][0])
        b = 1 + F.softplus(phi['bu'][0])
        l1 = torch.log1p(-pi + 1e-12) + lognorm(C, W, sig)
        lb = (a - 1) * torch.log(GL_U) + (b - 1) * torch.log1p(-GL_U) - (torch.lgamma(a) + torch.lgamma(b) - torch.lgamma(a + b))
        comp = lognorm(C[:, None], GL_U[None, :] * W[:, None], sig) + lb[None, :] + GL_LW[None, :]
        l2 = torch.log(pi + 1e-12) + torch.logsumexp(comp, 1)
        return torch.logsumexp(torch.stack([l1, l2]), 0)

    def prior_mean_sd(self, phi):
        P = self.P
        m = phi['b0'][None, :] + phi['b1'][None, :] * P.meanfig
        sd = torch.exp(phi['logsd_vc'])[None, :].expand_as(m)
        return m, sd

    def J(self, th, phi):
        """Per-horse log posterior (log lik + log prior) [H]."""
        P = self.P
        lp = self.logp_runs(th, phi)
        J = torch.zeros(P.n_horses, dtype=torch.float64, device=self.dev).index_add(0, P.hid, lp)
        m, sd = self.prior_mean_sd(phi)
        J = J + (lognorm(th[:, :2], m, sd) * self.act).sum(1)
        J = J + lognorm(th[:, 2], phi['muW'][P.grp], torch.exp(phi['logsdW'][0]))
        return J

    def grad_hess(self, th, phi, create_graph=False):
        th = th.detach().requires_grad_(True)
        J = self.J(th, phi)
        g, = torch.autograd.grad(J.sum(), th, create_graph=True)
        rows = []
        for i in range(3):
            h, = torch.autograd.grad(g[:, i].sum(), th, create_graph=create_graph, retain_graph=True)
            rows.append(h)
        Hm = torch.stack(rows, 1)   # [H,3,3]
        return J, g, Hm

    def negH(self, Hm):
        """-H with the inactive slots set to the identity (no information, no prior)."""
        A = -Hm * (self.has[:, :, None] * self.has[:, None, :])
        return A + torch.diag_embed(1 - self.has)

    @torch.no_grad()
    def _J(self, th, phi):
        return self.J(th, phi)

    def init_theta(self, phi):
        m, _ = self.prior_mean_sd(phi)
        th = torch.cat([m.detach(), phi['muW'][self.P.grp].detach()[:, None]], 1)
        return th

    def map_fit(self, th, phi, iters=25, mu0=1e-2):
        phi = {k: v.detach() for k, v in phi.items()}
        mu = torch.full((self.P.n_horses,), mu0, dtype=torch.float64, device=self.dev)
        J0 = self._J(th, phi)
        for it in range(iters):
            _, g, Hm = self.grad_hess(th, phi)
            g, Hm = g.detach(), Hm.detach()
            A = self.negH(Hm)
            lm = mu[:, None, None] * torch.eye(3, dtype=torch.float64, device=self.dev)
            # indefinite curvature: make it positive definite by the Levenberg term
            lam_min = eigvalsh_chunked(A)[:, 0]
            shift = (1e-3 - lam_min).clamp(min=0)[:, None, None] * torch.eye(3, dtype=torch.float64, device=self.dev)
            step = torch.linalg.solve(A + lm + shift, (g * self.has)[:, :, None])[:, :, 0]
            step = step.clamp(-1.0, 1.0)
            new = th.detach() + step
            J1 = self._J(new, phi)
            good = J1 >= J0 - 1e-9
            th = torch.where(good[:, None], new, th.detach())
            J0 = torch.where(good, J1, J0)
            mu = torch.where(good, (mu / 3).clamp(min=1e-6), (mu * 4).clamp(max=1e6))
        return th.detach(), J0

    def marginal(self, th, phi):
        """Summed Laplace marginal log likelihood (differentiable in phi, theta fixed)."""
        J, g, Hm = self.grad_hess(th.detach(), phi, create_graph=True)
        A = self.negH(Hm)
        with torch.no_grad():
            lam_min = eigvalsh_chunked(A.detach())[:, 0]
            shift = (1e-3 - lam_min).clamp(min=0)
        A = A + shift[:, None, None] * torch.eye(3, dtype=torch.float64, device=self.dev)
        L = torch.linalg.cholesky(A)
        logdet = 2 * torch.log(torch.diagonal(L, dim1=1, dim2=2)).sum(1)
        n_act = self.has.sum(1)
        return (J + 0.5 * n_act * LOG2PI - 0.5 * logdet).sum()

    def fit(self, outer=14, phi_steps=20, lr=0.03, map_iters=25, verbose=True, log=None, th=None, tol=1e-3):
        import time
        say = (lambda s: (print(s, flush=True), log.write(s + '\n'), log.flush())) if log else (lambda s: print(s, flush=True))
        th = self.init_theta(self.phi) if th is None else th
        hist, t0 = [], time.time()
        def value(th_, phi_):
            return float(self.marginal(th_, {k: v.detach() for k, v in phi_.items()}).detach())

        th, _ = self.map_fit(th, self.phi, iters=40)
        cur = value(th, self.phi)
        fails = 0
        for o in range(outer):
            old = {k: v.detach().clone() for k, v in self.phi.items()}
            params = [self.phi[k] for k in self.NAMES if k in self.free]
            opt = torch.optim.Adam(params, lr=lr)
            for s_ in range(phi_steps):
                opt.zero_grad()
                obj = -self.marginal(th, self.phi) / self.P.n_horses
                obj.backward()
                opt.step()
            prop = {k: v.detach().clone() for k, v in self.phi.items()}
            acc, frac = False, 1.0
            for _try in range(5):
                for k in self.NAMES:
                    with torch.no_grad():
                        self.phi[k].copy_(old[k] + frac * (prop[k] - old[k]))
                th2, _ = self.map_fit(th, self.phi, iters=map_iters)
                new = value(th2, self.phi)
                if new > cur:
                    acc, th, cur = True, th2, new
                    break
                frac *= 0.5
            if not acc:
                with torch.no_grad():
                    for k in self.NAMES:
                        self.phi[k].copy_(old[k])
            hist.append(cur / self.P.n_horses)
            say(f'  outer {o}: marginal/horse {cur / self.P.n_horses:.4f} accepted {acc} (step frac {frac:.3f}) sigma '
                f'{float(torch.exp(self.phi["logsig"][0])):.2f} loss0 {float(self.phi["loss0"][0]):.2f} a_u '
                f'{1 + float(F.softplus(self.phi["au"][0])):.2f} b_u {1 + float(F.softplus(self.phi["bu"][0])):.2f}  [{time.time() - t0:.0f}s]')
            fails = 0 if acc else fails + 1
            if not acc:
                lr *= 0.5
            if fails >= 3 or (o >= 1 and acc and abs(hist[-1] - hist[-2]) < tol):
                break
        self.th = th
        self.hist = hist
        return th

    # ---- results and diagnostics
    def posterior(self, th=None):
        th = self.th if th is None else th
        phi = {k: v.detach() for k, v in self.phi.items()}
        _, g, Hm = self.grad_hess(th, phi)
        A = self.negH(Hm.detach())
        lam_min = eigvalsh_chunked(A)[:, 0]
        A = A + ((1e-3 - lam_min).clamp(min=0))[:, None, None] * torch.eye(3, dtype=torch.float64, device=self.dev)
        Sig = torch.linalg.inv(A)
        sd = torch.sqrt(torch.diagonal(Sig, dim1=1, dim2=2))
        corr = Sig / (sd[:, :, None] * sd[:, None, :])
        # likelihood-only information scaled by the prior sds
        m, psd = self.prior_mean_sd(phi)
        prior_sd = torch.cat([psd, torch.exp(phi['logsdW'])[None, :].expand(self.P.n_horses, 1)], 1)
        prec = torch.diag_embed(self.has / prior_sd ** 2)
        info = (A - prec) * (prior_sd[:, :, None] * prior_sd[:, None, :])
        info = info * (self.has[:, :, None] * self.has[:, None, :]) + torch.diag_embed(1 - self.has)
        info = 0.5 * (info + info.transpose(1, 2))
        ev = eigvalsh_chunked(info).clamp(min=1e-12)
        return dict(sd=sd, corr=corr, Sig=Sig, cond=ev[:, 2] / ev[:, 0], prior_mean=m, prior_sd=prior_sd, A=A)

    def profile_u(self, th, offsets=(-0.3, -0.15, 0.15, 0.3), iters=12):
        """Profile log posterior of u_s over offsets from the MAP with log W maximised (Newton in 1-D, other surface fixed).
        Returns [H, 2, n_off] drop in log posterior relative to the MAP (>= 0), NaN for inactive surfaces."""
        phi = {k: v.detach() for k, v in self.phi.items()}
        base = self._J(th, phi)
        out = torch.full((self.P.n_horses, 2, len(offsets)), float('nan'), dtype=torch.float64, device=self.dev)
        for s in range(2):
            for j, d in enumerate(offsets):
                t2 = th.clone()
                t2[:, s] += d
                for _ in range(iters):
                    x = t2.detach().requires_grad_(True)
                    Jx = self.J(x, phi)
                    g, = torch.autograd.grad(Jx.sum(), x, create_graph=True)
                    h, = torch.autograd.grad(g[:, 2].sum(), x)
                    step = (g[:, 2] / (-h[:, 2]).clamp(min=1e-2)).detach().clamp(-0.7, 0.7)
                    cand = t2.clone()
                    cand[:, 2] += step
                    ok = self._J(cand, phi) >= self._J(t2, phi)
                    t2 = torch.where(ok[:, None], cand, t2)
                drop = base - self._J(t2, phi)
                out[:, s, j] = torch.where(self.act[:, s] > 0, drop, torch.full_like(drop, float('nan')))
        return out

    def estimates(self, th=None, corr_cut=0.9):
        """Per horse estimates: u [H,2], logW [H], posterior sds, and the 'as used' values (not separable -> prior means)."""
        th = self.th if th is None else th
        post = self.posterior(th)
        phi = {k: v.detach() for k, v in self.phi.items()}
        r = post['corr']
        flag_s = (r[:, :2, 2].abs() > corr_cut) & (self.act > 0)       # [H,2]
        flag_w = flag_s.any(1)
        m = post['prior_mean']
        u_used = torch.where(flag_s, m, th[:, :2])
        sd_used_u = torch.where(flag_s, post['prior_sd'][:, :2], post['sd'][:, :2])
        muW = phi['muW'][self.P.grp]
        lw_used = torch.where(flag_w, muW, th[:, 2])
        sd_used_w = torch.where(flag_w, post['prior_sd'][:, 2], post['sd'][:, 2])
        return dict(u=th[:, :2], logW=th[:, 2], sd_u=post['sd'][:, :2], sd_w=post['sd'][:, 2], corr=r[:, :2, 2], flag_s=flag_s,
                    flag_w=flag_w, u_used=u_used, sd_used_u=sd_used_u, logW_used=lw_used, sd_used_w=sd_used_w,
                    prior_mean_u=m, prior_sd_u=post['prior_sd'][:, :2], muW=muW, cond=post['cond'])

    def vc_hat(self, u):
        P = self.P
        return P.par + u[P.hid, P.surf] + P.figdev

    def phi_summary(self):
        p = {k: v.detach().cpu().numpy() for k, v in self.phi.items()}
        return dict(loss0=float(p['loss0'][0]), loss1=float(p['loss1'][0]), eta=[float(p['eta0'][0]), float(p['eta1'][0]), float(p['eta2'][0])],
                    sigma=float(np.exp(p['logsig'][0])), a_u=float(1 + np.log1p(np.exp(p['au'][0]))), b_u=float(1 + np.log1p(np.exp(p['bu'][0]))),
                    b0=p['b0'].tolist(), b1=p['b1'].tolist(), sd_vc=np.exp(p['logsd_vc']).tolist(), muW=p['muW'].tolist(),
                    sd_logW=float(np.exp(p['logsdW'][0])), kappa=self.kappa, s=self.s, lam=float(p['lam'][0]))


def delta_v_groups(P, est, u, finish_gap_lt=1.0, q=0.95, min_runs=30, boot=300, seed=0):
    """Registration delta_v: group (class group of the race x surface x distance band) 0.95 quantile of (speed over the last 600 m -
    vc_h,s,t) over runs with finish_gap < 1.0, after the vc estimation (one pass). 90% interval by bootstrap over runs.
    Returns a dict key -> dict(est, lo, hi, n)."""
    m = P.meta
    vc = est.vc_hat(u).detach().cpu().numpy()
    v600 = 600.0 / m['last3']
    ex = v600 - vc
    ok = np.isfinite(ex) & (m['finish_gap'] < finish_gap_lt) & (m['last3'] > 20)
    key = class_group(m['cls']) * 100 + m['surf'] * 10 + dist_band(m['distance'])
    rng = np.random.default_rng(seed)
    out = {}
    for k in np.unique(key[ok]):
        x = ex[ok & (key == k)]
        if len(x) < min_runs:
            continue
        bs = [np.quantile(rng.choice(x, len(x)), q) for _ in range(boot)]
        out[int(k)] = dict(est=float(np.quantile(x, q)), lo=float(np.quantile(bs, 0.05)), hi=float(np.quantile(bs, 0.95)), n=int(len(x)))
    return out
