"""v4 A2: C2 predictive gain, horse effects, collection into a_signal.json (called from policy_signal_a2.py)."""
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
import policy_signal as ps  # noqa: E402
import a2_fits as af  # noqa: E402
import policy_signal_a2 as a2  # noqa: E402

OUT, PREREG, CLASSES = a2.OUT, a2.PREREG, a2.CLASSES
SEL = tuple(PREREG['windows']['selection'])
SEEDS = PREREG['windows']['seeds']
assert PREREG['windows']['report_window_used'] is False
C2 = PREREG['jockey_signal']['C2_predictive_gain_7_4_3']
assert '2,000' in C2['bootstrap']
B_BOOT = 2000
S_DRAWS = 40


# ------------------------------------------------------------------------------------------------ C2
def predict_variants(fit, D, S=S_DRAWS, seed=0):
    """Posterior-mean linear predictor of the rows: full (jockey + horse terms), no_jockey (horse term kept), null (both terms 0).
    Unseen jockeys / horses: effect 0 in every variant."""
    T = ps.to_device(D)
    dr = ps.draws(fit, S, seed)
    cfg, P = fit['cfg'], fit['P']
    gp = ps.split_global(dr['glob'], cfg['lik'], P)
    n_jc = fit['n_jc'].to(ps.DEV, dr['glob'].dtype)
    j, c, h = T['jid'], T['cell'], T['hid']
    z = torch.zeros((), device=ps.DEV)
    acc = {k: torch.zeros(T['N'], device=ps.DEV) for k in ('full', 'no_jockey', 'null')}
    for s in range(S):
        base = T['X'] @ gp['w'][s] + (gp['b0'][s] if 'b0' in gp else 0.0)
        hor = torch.where(h >= 0, gp['tau_g'][s] * dr['zc'][s][h.clamp(min=0)], z)
        beta = ps.beta_of(dr['zb'][s], gp['tau_b'][s], n_jc)
        jock = torch.where(j >= 0, gp['tau_a'][s] * dr['za'][s][j.clamp(min=0)], z)
        jock = jock + torch.where((j >= 0) & (c >= 0), beta[j.clamp(min=0), c.clamp(min=0)], z)
        acc['full'] += base + hor + jock
        acc['no_jockey'] += base + hor
        acc['null'] += base
    return {k: (v / S).cpu().numpy() for k, v in acc.items()}


def ordinal_nll_variants(fit, D, S=S_DRAWS, seed=0):
    """Mean over S posterior draws of the label probability (ordinal logit), as -log p, for the three variants."""
    import pyro.distributions as dist
    T = ps.to_device(D)
    dr = ps.draws(fit, S, seed)
    cfg, P = fit['cfg'], fit['P']
    gp = ps.split_global(dr['glob'], cfg['lik'], P)
    n_jc = fit['n_jc'].to(ps.DEV, dr['glob'].dtype)
    j, c, h = T['jid'], T['cell'], T['hid']
    z = torch.zeros((), device=ps.DEV)
    L = {k: [] for k in ('full', 'no_jockey', 'null')}
    for s in range(S):
        base = T['X'] @ gp['w'][s]
        hor = torch.where(h >= 0, gp['tau_g'][s] * dr['zc'][s][h.clamp(min=0)], z)
        beta = ps.beta_of(dr['zb'][s], gp['tau_b'][s], n_jc)
        jock = torch.where(j >= 0, gp['tau_a'][s] * dr['za'][s][j.clamp(min=0)], z)
        jock = jock + torch.where((j >= 0) & (c >= 0), beta[j.clamp(min=0), c.clamp(min=0)], z)
        cp = torch.stack([gp['c1'][s], gp['c2'][s]])
        for k, mu in (('full', base + hor + jock), ('no_jockey', base + hor), ('null', base)):
            L[k].append(dist.OrderedLogistic(mu, cp).log_prob(T['ylab']))
    return {k: -(torch.logsumexp(torch.stack(v), 0) - np.log(S)).cpu().numpy() for k, v in L.items()}


def boot_diff(race_ix, d, mask, B=B_BOOT, seed=0):
    """Race-level paired bootstrap of mean(d) over the rows in `mask`: races (with a row in the scope) are resampled with replacement.
    d = loss(comparison system) - loss(full model): positive = the full model is better."""
    ri, dd = race_ix[mask], d[mask]
    ur, inv = np.unique(ri, return_inverse=True)
    R = len(ur)
    if R < 2:
        return None
    s = np.bincount(inv, dd, minlength=R)
    n = np.bincount(inv, minlength=R).astype(float)
    rng = np.random.default_rng(seed)
    est = []
    for i in range(0, B, 250):
        W = rng.multinomial(R, np.full(R, 1.0 / R), size=min(250, B - i)).astype(np.float64)
        est.append((W @ s) / (W @ n))
    est = np.concatenate(est)
    lo, hi = np.quantile(est, [0.025, 0.975])
    return {'improvement': float(s.sum() / n.sum()), 'ci95': [float(lo), float(hi)], 'rows': int(n.sum()), 'races': int(R),
            'ok': bool(s.sum() > 0 and lo > 0)}


def c2(args=None):
    t0 = time.time()
    t = pd.read_pickle(OUT / 'transitions.pkl')
    ps.al.check(t.columns)
    sel = t[(t.date >= SEL[0]) & (t.date <= SEL[1])]
    assert sel.date.max() < '20250901' and sel.date.min() >= '20250601'
    res = {'written': a2.now(), 'registered': C2, 'selection_window': list(SEL), 'seeds': SEEDS, 'rows_by_class': sel.groupby('seg_cat').size().to_dict(),
           'fits': {}, 'targets': {}}
    rows = {}
    for cls in CLASSES:
        selc = sel[sel.seg_cat == cls].reset_index(drop=True)
        race_ix = pd.factorize(selc.RACE_CODE)[0]
        for seed in SEEDS:
            f = ps.load_fit(af.fit_path(f'pubt_{cls}_s{seed}'))
            fit, scales = f['fit'], f['scales']
            D = ps.make_design(selc, scales, (fit['jockeys'], fit['horses']))
            mu = predict_variants(fit, D)
            y = D['y'].astype(np.float64)
            ae = {k: np.abs(y - v.astype(np.float64)) for k, v in mu.items()}
            rec = {'cell': D['cell'], 'race': race_ix, 'ae': ae, 'unseen_jockey_rows': int((D['jid'] < 0).sum()), 'unseen_horse_rows': int((D['hid'] < 0).sum())}
            res['fits'][f'{cls}|t|{seed}'] = {'steps': fit['steps'], 'stop': fit['stop'], 'seconds': fit['seconds'], 'seed': fit['seed'],
                                              'fit_end': f['extra']['fit_end'], 'max_source_date': f['extra']['max_source_date'], 'rows': f['extra']['rows']}
            if cls != 'S0':
                fo = ps.load_fit(af.fit_path(f'pubo_{cls}_s{seed}'))
                Do = ps.make_design(selc, fo['scales'], (fo['fit']['jockeys'], fo['fit']['horses']))
                assert np.array_equal(Do['cell'], D['cell'])
                rec['nll'] = ordinal_nll_variants(fo['fit'], Do)
                res['fits'][f'{cls}|ordinal|{seed}'] = {'steps': fo['fit']['steps'], 'stop': fo['fit']['stop'], 'seconds': fo['fit']['seconds'], 'seed': fo['fit']['seed'],
                                                         'fit_end': fo['extra']['fit_end'], 'max_source_date': fo['extra']['max_source_date'], 'rows': fo['extra']['rows']}
            rows[(cls, seed)] = rec
            print('c2 predicted', cls, seed, flush=True)
    for cls in CLASSES:
        for k in range(10):
            name = a2.tname(cls, k)
            tgt = {}
            for seed in SEEDS:
                rec = rows[(cls, seed)]
                mask = np.ones(len(rec['cell']), bool) if k == 0 else rec['cell'] == k - 1
                out = {'rows_in_scope': int(mask.sum())}
                for cmp_name, key in (('judged_null_both_terms_0', 'null'), ('diagnostic_no_jockey_term', 'no_jockey')):
                    m = {'MAE': boot_diff(rec['race'], rec['ae'][key] - rec['ae']['full'], mask, seed=1000 + seed)}
                    if 'nll' in rec:
                        m['label_logloss'] = boot_diff(rec['race'], rec['nll'][key] - rec['nll']['full'], mask, seed=2000 + seed)
                    out[cmp_name] = m
                    if key == 'null':
                        out['mae_null'] = float(rec['ae']['null'][mask].mean()) if mask.any() else None
                        out['mae_full'] = float(rec['ae']['full'][mask].mean()) if mask.any() else None
                        if 'nll' in rec:
                            out['logloss_null'] = float(rec['nll']['null'][mask].mean()) if mask.any() else None
                            out['logloss_full'] = float(rec['nll']['full'][mask].mean()) if mask.any() else None
                tgt[str(seed)] = out
            judged = [tgt[str(s)]['judged_null_both_terms_0'][m] for s in SEEDS for m in tgt[str(s)]['judged_null_both_terms_0']]
            tgt['C2_pass'] = bool(all(j is not None and j['ok'] for j in judged))
            res['targets'][name] = tgt
    res['seconds'] = round(time.time() - t0, 1)
    (OUT / 'a2_c2.json').write_text(json.dumps(a2.jsonable(res), ensure_ascii=False, indent=1), encoding='utf-8')
    print('C2 pass targets:', [k for k, v in res['targets'].items() if v['C2_pass']])


# ------------------------------------------------------------------------------------------------ horse effects (not judged)
def horse(args=None):
    out = {'written': a2.now(), 'note': 'tau_gamma and explained variance of the horse term only; not judged (design 7.4 closing paragraph)', 'fits': {}}
    jobs = [f'null_{p}_{c}' for p in a2.PERIODS for c in CLASSES] + [f'full_{p}_{c}' for p in a2.PERIODS for c in CLASSES] + [f'pubt_{c}_s42' for c in CLASSES]
    for job in jobs:
        path = af.fit_path(job)
        if not path.exists():
            continue
        f = ps.load_fit(path)
        fit, scales, extra = f['fit'], f['scales'], f['extra']
        cls = job.split('_')[1] if job.startswith('pubt') else job.split('_')[-1]
        if job.startswith('pubt'):
            df, _ = ps.load_table(cls)
        else:
            df, _ = af.period_rows(job.split('_')[1], cls)
        D = ps.make_design(df, scales, (fit['jockeys'], fit['horses']))
        T = ps.to_device(D)
        summ = ps.posterior_summary(fit)
        dr = ps.draws(fit, 40, 0)
        gp = ps.split_global(dr['glob'], fit['cfg']['lik'], fit['P'])
        vh, vmu = [], []
        for s in range(40):
            g = gp['tau_g'][s] * dr['zc'][s][T['hid'].clamp(min=0)]
            vh.append(float(g.var()))
            vmu.append(float((T['X'] @ gp['w'][s] + gp['b0'][s] + g).var()))
        vy = float(T['y'].var())
        rec = {'tau_gamma': summ['tau_gamma'], 'var_y': vy, 'horse_term_var_share_of_var_y': {'mean': float(np.mean(vh) / vy), 'q05': float(np.quantile(vh, .05) / vy), 'q95': float(np.quantile(vh, .95) / vy)},
               'horse_term_var_share_of_var_mu_hat': float(np.mean(np.array(vh) / np.array(vmu))), 'horses': int(T['K']), 'rows': int(T['N']),
               'steps': fit['steps'], 'stop': fit['stop'], 'fit_end': extra.get('fit_end'), 'max_source_date': extra.get('max_source_date')}
        if not fit['cfg'].get('drop_jockey'):
            rec['explained_variance_jockey_term'] = ps.explained_variance(fit, T)
            rec['tau_alpha'], rec['tau_beta'] = summ['tau_alpha'], summ['tau_beta']
        out['fits'][job] = rec
        print('horse', job, flush=True)
    (OUT / 'a2_horse.json').write_text(json.dumps(a2.jsonable(out), ensure_ascii=False, indent=1), encoding='utf-8')


# ------------------------------------------------------------------------------------------------ collect
def collect(args=None):
    def rd(name):
        p = OUT / name
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None
    fpr, c1, c2_, c3, hz, sc = rd('a2_fpr.json'), rd('a2_c1.json'), rd('a2_c2.json'), rd('a2_c3.json'), rd('a2_horse.json'), rd('a2_scales_check.json')
    fprc, c1c = rd('a2_fpr_centered.json'), rd('a2_c1_centered.json')
    fpr_small = None if fpr is None else {k: v for k, v in fpr.items() if k != 'replicates_detail'}
    sig = {'written': a2.now(), 'prereg': 'outputs/v4/a_prereg.json', 'fit_end': {'public': PREREG['windows']['public_fit_end'], 'P1': '20240101 (exclusive)', 'P2': '20250601 (exclusive)'},
           'systems': {'public': {'fit_end': '20250601', 'max_source_date': '20250531'}, 'P1': {'fit_end': '20240101', 'max_source_date': None},
                       'P2': {'fit_end': '20250601', 'max_source_date': None}},
           'in_period_scale_checks': sc, 'fpr': fpr_small, 'fpr_centered_posthoc': None if fprc is None else {k: v for k, v in fprc.items() if k != 'replicates_detail'}, 'c1': c1, 'c1_centered_posthoc': c1c, 'c2': c2_, 'c3': c3, 'horse': hz}
    if sc:
        for p in ('P1', 'P2'):
            sig['systems'][p]['max_source_date'] = sc['meta'][p]['max_source_date']
    tg = {}
    if c1 and c2_ and c3:
        for name in c1['targets']:
            a = c1['targets'][name]['C1_pass']
            b = c2_['targets'][name]['C2_pass']
            cc = c3['primary']['targets'][name]['i_judged']
            c = bool(cc and cc['pass'])
            cs = c3['sensitivity']['targets'][name]['i_judged']
            a2c = bool(c1c['targets'][name]['C1_pass']) if c1c else None
            tg[name] = {'C1': a, 'C2': b, 'C3': c, 'all_three': bool(a and b and c), 'C1_centered_posthoc': a2c,
                        'all_three_with_C1_centered_posthoc': bool(a2c and b and c) if c1c else None,
                        'C3_sensitivity_cut_ge_20210101': bool(cs and cs['pass']), 'all_three_with_C3_sensitivity': bool(a and b and cs and cs['pass'])}
        sig['per_target'] = tg
        sig['any_target_meets_all_three'] = bool(any(v['all_three'] for v in tg.values()))
        sig['targets_meeting_all_three'] = [k for k, v in tg.items() if v['all_three']]
        sig['any_target_meets_all_three_centered_posthoc'] = bool(any(v['all_three_with_C1_centered_posthoc'] for v in tg.values()))
    (OUT / 'a_signal.json').write_text(json.dumps(a2.jsonable(sig), ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote a_signal.json; any target all three:', sig.get('any_target_meets_all_three'))
