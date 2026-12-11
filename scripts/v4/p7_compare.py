"""P7（Issue #16）：上限引き上げの前後の比較。事前登録 docs/race-simulator-v4-p7-prereg.md の 2.

  python -I scripts/v4/p7_compare.py      -> outputs/v4/p7_compare.json と docs/race-simulator-v4-p7-tables.md

前 = outputs/v4/c（今の方策・較正の複写）、A = outputs/v4/c_p7a（今の方策で較正だけ回した）、B = outputs/v4/c_p7b（方策の上限 100,000 ＋較正）。
方策の要約（α・τ）は直したコード（policy_signal._seeded_sample）で同じ引きから作るので、前・後の差は引きの揺れを含まない。
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding='utf-8')
import c_common as cc  # noqa: E402
import policy_signal as ps  # noqa: E402

OUT4 = cc.OUT4
DIRS = {'before': OUT4 / 'c', 'A': OUT4 / 'c_p7a', 'B': OUT4 / 'c_p7b'}
SEEDS = (42, 7)
DOC = cc.ROOT / 'docs' / 'race-simulator-v4-p7-tables.md'


def last_log(path, cls):
    rec = None
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.startswith(cls + ' '):
                rec = json.loads(line.split(' ', 1)[1])
    return rec


def policy_side(d, seed, cls):
    o = ps.load_fit(d / f'policy_sel_{cls}_s{seed}.pt')
    f = o['fit']
    s = ps.posterior_summary(f, S=400)
    a = dict(zip(f['jockeys'], s['alpha']['mean'].astype(float))) if 'alpha' in s else {}
    return {'steps': f['steps'], 'stop': f['stop'], 'seconds': f['seconds'], 'alpha': a,
            'tau_alpha': None if f['cfg'].get('drop_jockey') else s['tau_alpha']['mean'], 'tau_gamma': s['tau_gamma']['mean'],
            'sigma': s.get('sigma', {}).get('mean'), 'nu': s.get('nu', {}).get('mean')}


def compare_alpha(a, b):
    from scipy.stats import spearmanr
    keys = sorted(set(a) & set(b))
    if not keys:
        return None
    x, y = np.array([a[k] for k in keys]), np.array([b[k] for k in keys])
    d = np.abs(y - x)
    return {'n': len(keys), 'spearman': float(spearmanr(x, y)[0]), 'pearson': float(np.corrcoef(x, y)[0, 1]),
            'sd_ratio': float(y.std() / x.std()), 'max_abs_diff': float(d.max()), 'p95_abs_diff': float(np.percentile(d, 95)),
            'sd_before': float(x.std())}


def calib_side(d, seed):
    p = d / f'calib_s{seed}.json'
    if not p.exists():
        return None
    c = json.loads(p.read_text(encoding='utf-8'))
    h = c['history']
    last = h[-1]
    n1 = np.log([r['noise']['S1'] for r in h])
    mid = np.log([r['ratio_mid_c34'] for r in h])
    el = float(np.polyfit(n1, mid, 1)[0]) if len(h) >= 3 and np.ptp(n1) > 0 else None
    return {'iters': len(h) - 1, 'stopped': c.get('stopped', 'cap(published)'), 'seconds': last['seconds'],
            'noise_S0': c['noise']['S0'], 'noise_S1': c['noise']['S1'], 'rho_scale': c['rho_scale'], 'm2_k': c['m2_k'], 'h': c['h'],
            'ratio_early': last['ratio_early_c12'], 'ratio_mid': last['ratio_mid_c34'], 'ratio_finish': last['ratio_finish80'],
            'm2_sim': last['m2_sim'], 'm2_target': last['m2_target'], 'elasticity_mid_vs_S1': el,
            'mid_path': [round(r['ratio_mid_c34'], 4) for r in h], 'S1_path': [round(r['noise']['S1'], 4) for r in h]}


def run():
    res = {'policy': {}, 'calib': {}}
    for seed in SEEDS:
        for cls in cc.CLASSES:
            b4 = policy_side(DIRS['before'], seed, cls)
            nb = DIRS['B'] / f'policy_sel_{cls}_s{seed}.pt'
            af = policy_side(DIRS['B'], seed, cls) if nb.exists() else None
            r = {'before': {k: v for k, v in b4.items() if k != 'alpha'},
                 'before_last_check': last_log(DIRS['before'] / 'logs' / f'policy_sel_s{seed}.log', cls)}
            if af:
                r['after'] = {k: v for k, v in af.items() if k != 'alpha'}
                r['after_last_check'] = last_log(DIRS['B'] / 'logs' / f'policy_sel_s{seed}.log', cls)
                r['alpha'] = compare_alpha(b4['alpha'], af['alpha'])
            res['policy'][f'{cls}_s{seed}'] = r
        for k, d in DIRS.items():
            res['calib'][f'{k}_s{seed}'] = calib_side(d, seed)
    (OUT4 / 'p7_compare.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    DOC.write_text(tables(res), encoding='utf-8')
    return res


def f(x, k=3):
    return '—' if x is None or (isinstance(x, float) and np.isnan(x)) else (f'{x:.{k}f}' if isinstance(x, float) else str(x))


def tables(res):
    L = ['# P7：上限引き上げの前後（`scripts/v4/p7_compare.py` の出力の写し）\n',
         '前 = 今の sel の方策（上限 20,000、lrd 0.9998）と今の較正。A = 今の方策のまま較正を回した（40 回まで、1±0.01 で止める）。'
         'B = 方策を上限 100,000・lrd 0.99996 で学習し直して較正を回した。方策の要約は直したコード（引きを seed で固定）で作った。\n',
         '## 1. 方策（sel）\n',
         '| クラス・シード | ステップ 前 → 後 | 止まり方 前 → 後 | 秒 前 → 後 | 最後の確認 後（ELBO 相対・τ 相対・α 順位相関） | τ_α 前 → 後 | τ_γ 前 → 後 | σ 前 → 後 | ν 前 → 後 |',
         '|---|---|---|---|---|---|---|---|---|']
    for k, r in res['policy'].items():
        b, a, lc = r['before'], r.get('after'), r.get('after_last_check') or {}
        if a is None:
            L.append(f"| {k} | {b['steps']} → （実行中） | {b['stop']} | {b['seconds']:.0f} | — | {f(b['tau_alpha'], 4)} | {f(b['tau_gamma'], 4)} | {f(b['sigma'], 4)} | {f(b['nu'], 2)} |")
            continue
        L.append(f"| {k} | {b['steps']} → {a['steps']} | {b['stop']} → {a['stop']} | {b['seconds']:.0f} → {a['seconds']:.0f} | "
                 f"{f(lc.get('elbo_rel'), 4)}・{f(lc.get('tau_rel'), 4)}・{f(lc.get('alpha_rho'), 4)} | "
                 f"{f(b['tau_alpha'], 4)} → {f(a['tau_alpha'], 4)} | {f(b['tau_gamma'], 4)} → {f(a['tau_gamma'], 4)} | "
                 f"{f(b['sigma'], 4)} → {f(a['sigma'], 4)} | {f(b['nu'], 2)} → {f(a['nu'], 2)} |")
    L += ['', '騎手 α（S0・S2・S3。前と後で共通の騎手）：\n',
          '| クラス・シード | 騎手 | Spearman | Pearson | SD の比（後/前） | 前の SD | \\|Δα\\| 最大 | \\|Δα\\| 95% 点 |', '|---|---|---|---|---|---|---|---|']
    for k, r in res['policy'].items():
        a = r.get('alpha')
        if a:
            L.append(f"| {k} | {a['n']} | {f(a['spearman'], 4)} | {f(a['pearson'], 4)} | {f(a['sd_ratio'])} | {f(a['sd_before'], 4)} | "
                     f"{f(a['max_abs_diff'], 4)} | {f(a['p95_abs_diff'], 4)} |")
    L += ['', '## 2. 較正（sel の 300 レース、K = 200）\n',
          '| 版・シード | 回 | 止まり方 | 秒 | S0 の雑音 | S1〜S3 の雑音 | rho_scale | m2_k | h（順位・上がり） | 早い | 中盤 | ゴール | M2（目標 −0.263） | 中盤の弾力 |',
          '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for k, c in res['calib'].items():
        if c is None:
            L.append(f'| {k} | （まだ） |  |  |  |  |  |  |  |  |  |  |  |  |')
            continue
        L.append(f"| {k} | {c['iters']} | {c['stopped']} | {c['seconds']} | {f(c['noise_S0'], 4)} | {f(c['noise_S1'], 4)} | {f(c['rho_scale'], 4)} | "
                 f"{f(c['m2_k'], 4)} | {c['h']['rank']}・{c['h']['last3']} | {f(c['ratio_early'], 4)} | {f(c['ratio_mid'], 4)} | "
                 f"{f(c['ratio_finish'], 4)} | {f(c['m2_sim'], 4)} | {f(c['elasticity_mid_vs_S1'])} |")
    L += ['', '中盤の比の回ごとの動き（A・B）：\n']
    for k, c in res['calib'].items():
        if c and k[0] in 'AB':
            L.append(f"- {k}：中盤 {c['mid_path']}")
            L.append(f"  S1 の雑音 {c['S1_path']}")
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    r = run()
    print(DOC)
