"""保留・試作の続き（2026-12-13）。判定は docs/followups-2026-12-13-prereg.md。公開の較正・方策・public/data には書かない。

  python scripts/v4/followups_1213.py nakayama|converge|prob|regime <outputs> [--long <100,000 ステップの方策のフォルダ>]
      -> outputs/followups/<名前>.json・.csv（git 外）
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import kendalltau, t as student

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding='utf-8')
import c_common as cc  # noqa: E402
import c_eval as ev  # noqa: E402
import simulator as sm  # noqa: E402

DST = Path('outputs/followups')
SEEDS = (42, 7)


def roots(root):
    root = Path(root).resolve()
    cc.ROOT, cc.OUT4, cc.OUT = root.parent, root / 'v4', root / 'v4' / 'c'
    sm.om.OUT = root / 'v4'
    ev.OUT3 = root / 'v3'
    return root


def save(name, value, rows=None):
    DST.mkdir(parents=True, exist_ok=True)
    (DST / f'{name}.json').write_text(json.dumps(value, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    if rows is not None:
        rows.to_csv(DST / f'{name}.csv', index=False)


def measure(res, runs):
    """1 レース：角ごとの隊列長（実測・sim の中央値）と、平均順位の τ・50% 順位区間の被覆。"""
    nums, n = res['nums'], len(res['nums'])
    k = int(np.ceil(.8 * n)) - 1
    y = runs.set_index('UMABAN').reindex(nums)
    tau = lambda a, b: kendalltau(a, b, nan_policy='omit').statistic  # noqa: E731
    out = {'tau_fin': tau(y.fin.where(y.normal.astype('boolean').fillna(False).to_numpy(bool)), res['T'].argsort(1).argsort(1).mean(0))}
    cs = sm.corner_of(res)
    for c, key in cs.items():
        g = res['gap'][key]
        assert np.isfinite(g).all() and g.min() >= 0
        obs = ev.actual_lengths(runs, res['code'], c).reindex(nums).dropna()
        if len(obs) < .8 * n:
            continue
        r = g.argsort(1, kind='stable').argsort(1, kind='stable')
        a = y[f'r{c}'].to_numpy(float) * (n - 1)
        lo, hi = np.quantile(r, [.25, .75], axis=0)
        ok = ~np.isnan(a)
        for name in {f'c{c}'} | ({'first'} if c == min(cs) else set()):
            out |= {f'obs_{name}': float(np.sort(obs)[min(k, len(obs) - 1)]), f'sim_{name}': float(np.median(ev.l80_lengths(g, c, k))),
                    f'tau_{name}': tau(a, r.mean(0)), f'cov_{name}': float(((a >= lo) & (a <= hi))[ok].mean())}
    return out


def summary(d, corners):
    out = {'races': int(d.race.nunique()), 'tau_fin': d.tau_fin.mean()}
    for c in corners:
        g = d.dropna(subset=[f'obs_{c}'])
        out |= {f'ratio_{c}': g[f'sim_{c}'].median() / g[f'obs_{c}'].median(), f'tau_{c}': g[f'tau_{c}'].mean(), f'cov_{c}': g[f'cov_{c}'].mean(), f'n_{c}': len(g)}
    return out


def boot(df, base, corners, unit, n=2000):
    """版ごとの要約と base との差の 95% 区間（unit 単位の対応付き再標本化）。"""
    rng = np.random.default_rng(0)
    parts = {v: g.set_index('race') for v, g in df.groupby('variant')}
    keys = parts[base].index
    groups = pd.Series(range(len(keys)), index=keys).groupby(unit(keys)).apply(list).tolist()
    S = {v: summary(g.reset_index(), corners) for v, g in parts.items()}
    draws = {v: [] for v in parts}
    for _ in range(n):
        ix = np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))]).astype(int)
        for v, g in parts.items():
            draws[v].append(summary(g.loc[keys].iloc[ix].reset_index(), corners))
    for v in parts:
        a, b = pd.DataFrame(draws[v]), pd.DataFrame(draws[base])
        S[v]['ci'] = {k: np.nanquantile(a[k], [.025, .975]).tolist() for k in a if k[:3] in ('rat', 'tau')}
        if v != base:
            S[v]['diff_ci'] = {k: [S[v][k] - S[base][k], *np.nanquantile(a[k] - b[k], [.025, .975])] for k in a if k[:3] in ('tau', 'cov')}
            S[v]['logratio_improvement_ci'] = {k: np.nanquantile(np.abs(np.log(b[k])) - np.abs(np.log(a[k])), [.025, .975]).tolist() for k in a if k.startswith('ratio')}
    return S


# ---------------------------------------------------------------------------------------------------- A
def nakayama(root, _):
    runs = {c: g for c, g in ev.v4_runs().groupby('RACE_CODE')}
    out, rows = {}, []
    for seed in SEEDS:
        fit = sm.Sim('sel', seed)
        pick = lambda sim, lo, hi: [c for c in sim.races[(sim.races.venue == 6) & (sim.races.surface == 0) & (sim.races.distance == 1600)  # noqa: E731
                                                         & sim.races.date.between(lo, hi) & sim.races.complete].index if c in set(sim.t.RACE_CODE)]
        codes = pick(fit, '20230601', '20250531')
        base = dict(fit.noise)
        curve = {}
        for q in np.round(np.arange(.1, 1.01, .1), 1):
            fit.noise = {**base, 'S0': base['S0'] * q}
            d = pd.DataFrame([{'race': c, **measure(r, runs[c])} for j, c in enumerate(codes)
                              if (r := fit.simulate(c, K=200, rng=np.random.default_rng([seed, j]))) is not None])
            curve[float(q)] = summary(d, ['first'])['ratio_first']
        q = min(curve, key=lambda x: abs(curve[x] - 1))
        print(seed, 'fit races', len(codes), {k: round(v, 3) for k, v in curve.items()}, '->', q, flush=True)
        rep = sm.Sim('rep', seed)
        base = dict(rep.noise)
        part = []
        for j, c in enumerate(pick(rep, '20250901', '20251231')):
            for name, m in (('now', 1.0), ('q', q)):
                rep.noise = {**base, 'S0': base['S0'] * m}
                r = rep.simulate(c, K=400, rng=np.random.default_rng([seed, j]))
                part.append({'race': c, 'seed': seed, 'variant': name, **measure(r, runs[c])})
        part = pd.DataFrame(part)
        rows.append(part)
        out[seed] = {'curve': curve, 'q': q, 'fit_races': len(codes), 'report': boot(part, 'now', ['first', 'c4'], lambda k: k)}
        print(seed, {v: {k: round(x, 3) for k, x in s.items() if not isinstance(x, dict)} for v, s in out[seed]['report'].items()}, flush=True)
    save('nakayama', out, pd.concat(rows))


# ---------------------------------------------------------------------------------------------------- B
def converge(root, long):
    tab = cc.policy_table()
    tab = tab[(tab.date >= '20250601') & (tab.date <= '20250831')]
    out, rng = {}, np.random.default_rng(0)
    for cls in cc.CLASSES:
        q = tab[tab.seg_cat == cls].reset_index(drop=True)
        pred = {}
        for seed in SEEDS:
            for steps, folder in (('20k', cc.OUT), ('100k', Path(long))):
                p = sm.Policy(folder / f'policy_sel_{cls}_s{seed}.pt')
                mu = p.mu(q) + q.jockey.astype(str).map(p.alpha).fillna(0).to_numpy() + q.horse.astype(str).map(p.gmean).fillna(0).to_numpy()
                pred[steps, seed] = (mu, p.sigma, student.logpdf(q.d_gap.to_numpy(float), p.nu, mu, p.sigma))
        ok = np.all([np.isfinite(v[2]) for v in pred.values()], axis=0)
        day = pd.factorize(q.date[ok])[0]
        cnt = np.bincount(day)

        def cmp(a, b):
            d = (pred[a][2] - pred[b][2])[ok]
            s = np.bincount(day, weights=d)
            ix = rng.integers(len(cnt), size=(1000, len(cnt)))
            ci = np.quantile(s[ix].sum(1) / cnt[ix].sum(1), [.025, .975])
            return {'dlogp': d.mean(), 'ci': ci.tolist(), 'rms_mean_over_sigma': float(np.sqrt(np.mean((pred[a][0] - pred[b][0])[ok] ** 2)) / pred[b][1])}
        out[cls] = {'rows': int(ok.sum()), 'logp': {f'{a}_s{s}': v[2][ok].mean() for (a, s), v in pred.items()},
                    **{f'steps_s{s}': cmp(('100k', s), ('20k', s)) for s in SEEDS},
                    'seed_20k': cmp(('20k', 42), ('20k', 7)), 'seed_100k': cmp(('100k', 42), ('100k', 7))}
        print(cls, json.dumps(out[cls], default=float), flush=True)
    save('converge', out)


# ---------------------------------------------------------------------------------------------------- C1
def prob(root, _):
    import regime as rg
    model = json.loads(Path('outputs/regime-model.json').read_text())
    d = rg.sample_table(root / 'v4')
    d = d[d.date.astype(int) >= 20250901]
    rows, lead = [], []
    for code, r, l, p, y in rg.tables(d, (np.array(model['leader']), np.array(model['pace']))):
        j = rg.predict(l, p, model['temperature'])
        ind = j.sum(1)[:, None] * j.sum(0)[None]
        rows.append({'race': code, 'date': code[:8], 'top': j.sum(1).max(), **{f'{m}_{k}': f(q) for m, q in (('joint', j), ('ind', ind))
                     for k, f in (('loss', lambda q: -(y * np.log(q.clip(1e-12))).sum()), ('brier', lambda q: ((y - q) ** 2).sum()))},
                     'uniform_loss': -(y * np.log(1 / y.size)).sum()})
        lead += [{'p': a, 'y': b} for a, b in zip(j.sum(1), y.sum(1))]
    e, rng, out = pd.DataFrame(rows), np.random.default_rng(0), {'races': len(rows)}
    groups = [g.index.to_numpy() for _, g in e.groupby('date')]
    for k in ('loss', 'brier'):
        diff = (e[f'joint_{k}'] - e[f'ind_{k}']).to_numpy()
        b = [diff[np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])].mean() for _ in range(2000)]
        out[k] = {'joint': e[f'joint_{k}'].mean(), 'independent': e[f'ind_{k}'].mean(), 'diff': diff.mean(), 'ci': np.quantile(b, [.025, .975]).tolist()}
    out['uniform_loss'] = e.uniform_loss.mean()
    z = pd.DataFrame(lead)
    out['deciles'] = [[g.p.mean(), g.y.mean(), len(g)] for _, g in z.groupby(pd.qcut(z.p, 10, duplicates='drop'), observed=True)]
    out['by_top'] = [[g.top.mean(), g.joint_loss.mean(), g.joint_brier.mean(), len(g)] for _, g in e.groupby(pd.qcut(e.top, 3), observed=True)]
    save('prob', out, e)
    print(json.dumps(out, default=float, indent=1))


# ---------------------------------------------------------------------------------------------------- C2
def regime(root, _):
    import regime as rg
    from regime_replay import Draw
    model = json.loads(Path('outputs/regime-model.json').read_text())
    d = rg.sample_table(root / 'v4')
    fields = {c: g for c, g in d.groupby('RACE_CODE')}
    runs = {c: g for c, g in ev.v4_runs().groupby('RACE_CODE')}

    class Cond(Draw):
        conditional_s0 = True
        scales = np.ones(3)

        def s0_scale(self, K):
            return self.scales[self.ids % 3]

    class Oracle(Cond):
        """較正だけに使う：実測の先頭・ペース区分を与える。"""
        def __call__(self, pace, race, pe, k, rng, late, nums):
            f = self.field.set_index('UMABAN').loc[nums]
            y = np.zeros((len(nums), 3))
            y[:, int(f.bin.iloc[0])] = f.y
            real, rg_predict = y, sys.modules['regime_replay'].predict
            sys.modules['regime_replay'].predict = lambda *a: real
            try:
                return super().__call__(pace, race, pe, k, rng, late, nums)
            finally:
                sys.modules['regime_replay'].predict = rg_predict

    def go(sim, code, seed, j, K, draw):
        try:
            return sim.simulate(code, K=K, rng=np.random.default_rng([seed, j]), regime=draw)
        except (ValueError, RuntimeError) as e:
            skipped[type(e).__name__ + ':' + str(e)[:40]] = skipped.get(type(e).__name__ + ':' + str(e)[:40], 0) + 1
            return None

    keep = set(pd.read_pickle(root / 'v3' / 'v20_rep_seed42.pkl').RACE_CODE)
    out, rows = {}, []
    for seed in SEEDS:
        skipped = {}
        sim = sm.Sim('sel', seed)
        codes = [c for c in sm.window_codes(sim, 'sel') if c in fields]
        cal = []
        for j, c in enumerate(codes):
            draw = Oracle(fields[c], model)
            r = go(sim, c, seed, j, 100, draw)
            if r is None:
                continue
            m = measure(r, runs[c])
            if 'obs_first' in m:
                cal.append({'bin': int(fields[c].bin.iloc[0]), 'obs': m['obs_first'], 'sim': m['sim_first'], 'forced': draw.forced_share})
        cal = pd.DataFrame(cal)
        g = cal.groupby('bin')
        scales = (g.obs.median() / g.sim.median()).reindex(range(3)).clip(.5, 1.5).to_numpy()
        print(seed, 'sel', len(cal), 'scales', scales.round(3), 'forced', round(cal.forced.mean(), 3), skipped, flush=True)
        skipped = {}
        sim = sm.Sim('rep', seed)
        part = []
        for j, c in enumerate(sm.window_codes(sim, 'rep')):
            if c not in keep or c not in fields:
                continue
            a, b, s = Draw(fields[c], model), Cond(fields[c], model), Cond(fields[c], model)
            s.scales = scales
            res = [go(sim, c, seed, j, 200, x) for x in (None, a, b, s)]
            if any(r is None for r in res):
                continue
            for v, r in zip(('V0', 'V1', 'V2', 'V3'), res):
                part.append({'race': c, 'seed': seed, 'variant': v, 'bin': int(fields[c].bin.iloc[0]), 'forced': getattr(b, 'forced_share', np.nan) if v in ('V2', 'V3') else np.nan, **measure(r, runs[c])})
        part = pd.DataFrame(part)
        rows.append(part)
        out[seed] = {'scales': scales.tolist(), 'sel_races': len(cal), 'forced_rep': part.forced.mean(), 'skipped': skipped,
                     'vs_V1': boot(part, 'V1', ['first', 'c4'], lambda k: k.str[:8], 1000), 'vs_V0': boot(part, 'V0', ['first', 'c4'], lambda k: k.str[:8], 1000)}
        print(seed, 'forced', round(part.forced.mean(), 3), skipped, {v: {k: round(x, 4) for k, x in s.items() if not isinstance(x, dict)} for v, s in out[seed]['vs_V1'].items()}, flush=True)
    save('regime', out, pd.concat(rows))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('what', choices=['nakayama', 'converge', 'prob', 'regime'])
    ap.add_argument('outputs')
    ap.add_argument('--long')
    a = ap.parse_args()
    {'nakayama': nakayama, 'converge': converge, 'prob': prob, 'regime': regime}[a.what](roots(a.outputs), a.long)
