"""v4 A2: empirical-Bayes jockey effects from sufficient statistics, ride-level permutations, max statistic (design 7.4 item 2, chapter 11).

NumPy only (bincount over (jockey, cell) keys).  No pandas inside the loops, no Pyro, no refit per permutation.

Estimator (the operational form of the registered "EB, jockey intercept and cell effects jointly, count-weighted sum-to-zero constraint,
tau re-estimated by moments in every permutation"; the formulae below are this implementation's, flagged as TODO choices in the report):
  per jockey j (rows of the period, all cells; cell -1 rows count for alpha only):   n_j, s_j = sum of clipped residuals
  m_j = s_j / n_j,   tau_a^2 = max( sum_j n_j m_j^2 / sum_j n_j  -  s2 * J_+ / sum_j n_j ,  1e-8 )           (moments, weights n_j)
  alpha_j = s_j / (n_j + s2 / tau_a^2)                                                                      (posterior mean given the intercept prior)
  per (jockey, cell) with n_jc > 0 over cell rows:  d_jc = m_jc - mbar_j  (mbar_j = mean over the jockey's cell rows),
  tau_b^2 = max( sum n_jc d_jc^2 / sum n_jc  -  s2 * sum_{jc}(1 - n_jc / ncj) / sum n_jc , 1e-8 )   over jockeys with >= 2 active cells
  beta_jc = n_jc / (n_jc + s2 / tau_b^2) * d_jc,  then  beta_jc -= sum_c n_jc beta_jc / n_j.cell           (count-weighted sum-to-zero)
  s2 = mean of the squared clipped residuals of the (class, period) (constant across permutations).
"""
import numpy as np
from scipy.stats import rankdata

NB = 10    # 9 cells + one bucket (index 9) for rows without a cell


def make_part(r, ride, cell):
    """Aggregate rows to (ride, cell-bucket) entries.  r: clipped residual per row, ride: ride index per row, cell: -1..8 per row."""
    b = np.where(cell >= 0, cell, 9).astype(np.int64)
    key = ride.astype(np.int64) * NB + b
    u, inv = np.unique(key, return_inverse=True)
    n = np.bincount(inv, minlength=len(u)).astype(np.float64)
    s = np.bincount(inv, weights=r, minlength=len(u))
    return {'e_ride': (u // NB).astype(np.int64), 'e_cell': (u % NB).astype(np.int64), 'e_n': n, 'e_s': s, 's2': float(np.mean(r ** 2)), 'rows': int(len(r))}


def eb_from_stats(n, s, s2):
    """n, s: (J, 10) counts and residual sums per (jockey, cell-bucket).  Returns alpha (J,), beta (J, 9), (tau_a, tau_b)."""
    nj, sj = n.sum(1), s.sum(1)
    ok = nj > 0
    mj = np.where(ok, sj / np.maximum(nj, 1), 0.0)
    tot = nj[ok].sum()
    ta2 = max((nj[ok] * mj[ok] ** 2).sum() / tot - s2 * ok.sum() / tot, 1e-8)
    alpha = sj / (nj + s2 / ta2)
    nc, sc = n[:, :9], s[:, :9]
    ncj, scj = nc.sum(1), sc.sum(1)
    mbar = np.where(ncj > 0, scj / np.maximum(ncj, 1), 0.0)
    act = nc > 0
    d = np.where(act, sc / np.maximum(nc, 1) - mbar[:, None], 0.0)
    use = act & (act.sum(1) >= 2)[:, None]
    wsum = nc[use].sum()
    if wsum > 0:
        noise = (s2 * (1.0 - nc / np.maximum(ncj, 1)[:, None]))[use].sum() / wsum     # sum n * s2 (1/n - 1/ncj) / sum n
        tb2 = max((nc[use] * d[use] ** 2).sum() / wsum - noise, 1e-8)
    else:
        tb2 = 1e-8
    beta = nc / (nc + s2 / tb2) * d
    beta = beta - (nc * beta).sum(1, keepdims=True) / np.maximum(ncj, 1)[:, None]
    beta = np.where(act, beta, 0.0)
    return alpha, beta, (float(np.sqrt(ta2)), float(np.sqrt(tb2)))


def eb_part(part, jr, J):
    key = jr[part['e_ride']] * NB + part['e_cell']
    n = np.bincount(key, weights=part['e_n'], minlength=J * NB).reshape(J, NB)
    s = np.bincount(key, weights=part['e_s'], minlength=J * NB).reshape(J, NB)
    return eb_from_stats(n, s, part['s2'])


def colwise_spearman(A, B):
    """Spearman correlation per column (ties: average ranks).  NaN where a column is constant."""
    ra, rb = rankdata(A, axis=0), rankdata(B, axis=0)
    ra, rb = ra - ra.mean(0), rb - rb.mean(0)
    den = np.sqrt((ra ** 2).sum(0) * (rb ** 2).sum(0))
    with np.errstate(invalid='ignore', divide='ignore'):
        return (ra * rb).sum(0) / den


def stats_all(parts, jr, J, elig, classes, periods=('P1', 'P2')):
    """40 Spearman statistics (4 classes x {alpha, beta cell 1..9}), shape (len(classes), 10), plus the taus."""
    rho = np.full((len(classes), 10), np.nan)
    taus = {}
    for ci, c in enumerate(classes):
        est = {}
        for p in periods:
            a, b, tau = eb_part(parts[(c, p)], jr, J)
            est[p] = np.column_stack([a, b])[elig]
            taus[(c, p)] = tau
        rho[ci] = colwise_spearman(est['P1'], est['P2'])
    return rho, taus


def max_stat(rho):
    v = np.where(np.isnan(rho), -np.inf, rho)
    return float(v.max())


class Perm:
    """Ride-level permutation of jockey labels within strata (race day, venue, race class).  jr: jockey code per ride (all rides of both periods)."""

    def __init__(self, strat):
        self.strat = strat.astype(np.float64)
        self.idx_s = np.argsort(strat, kind='stable')
        self.n = len(strat)

    def __call__(self, j, rng):
        order = np.argsort(self.strat + rng.random(self.n))
        out = np.empty_like(j)
        out[self.idx_s] = j[order]
        return out
