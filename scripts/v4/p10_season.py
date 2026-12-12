"""P10 次段階（Issue #12、2026-12-11 オーナー承認）：季節（月）の条件付けの移植検査。判定は
docs/race-simulator-v4-p10-season-prereg.md（事前登録、d89efdf）のとおり。

  python -I scripts/v4/p10_season.py      -> outputs/v4/c/p10/season_verdict.json・season_tables.md（git 外）

係数 k[c, m] は 2020〜2024 年の実測だけから作る（2025 年は使わない）：年ごとの「その月の L_obs の中央値 ÷ 6〜8 月の中央値」の
年をまたいだ中央値。rep（2025-09〜12）と sel の各レースの L_sim にその月の係数を掛け、median(L_sim')/median(L_obs) を比べる。
simulator.py・較正・公開の手順・public/data には触れない。入力のフォルダは $env:P10_OUTPUTS（既定 outputs/v4/c）。
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding='utf-8')
import c_common as cc  # noqa: E402

IN = Path(os.environ.get('P10_OUTPUTS', cc.OUT))
OUT = IN / 'p10'
COEF_YEARS = range(2020, 2025)
SUMMER = (6, 7, 8)
MONTHS = range(6, 13)
MERGE_TO = {12: 11, 9: 10, 6: 7, 8: 7}     # 薄い月を束ねる先（同じ季節の内側の隣）
MIN_PER_YEAR = 40
BAND = (0.95, 1.05)
SEEDS = (42, 7)
CORNERS = (2, 4)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def coefficients(obs):
    """k[c][m] と、束ね方・年ごとの比の記録。"""
    out, notes = {}, []
    for c in CORNERS:
        d = obs[(obs.corner == c) & obs.year.isin(COEF_YEARS)]
        groups = {m: [m] for m in MONTHS}
        for m in MONTHS:
            cnt = d[d.month == m].groupby('year').size().reindex(COEF_YEARS, fill_value=0)
            if (cnt < MIN_PER_YEAR).any():
                tgt = MERGE_TO[m]
                groups[m] = sorted({m, tgt})
                notes.append(f'{c} 角 {m} 月：年ごとのレース数 {cnt.to_dict()} → {tgt} 月と束ねる')
        out[c] = {}
        for m in MONTHS:
            per_year, pooled_n = {}, 0
            for y in COEF_YEARS:
                dy = d[d.year == y]
                num = dy[dy.month.isin(groups[m])].L_obs.median()
                den = dy[dy.month.isin(SUMMER)].L_obs.median()
                per_year[y] = float(num / den)
                pooled_n += int(dy.month.isin(groups[m]).sum())
            pooled = float(d[d.month.isin(groups[m])].L_obs.median() / d[d.month.isin(SUMMER)].L_obs.median())
            out[c][m] = {'k': float(np.median(list(per_year.values()))), 'per_year': per_year, 'pooled_ratio_ref': pooled,
                         'months': groups[m], 'n_races_2020_2024': pooled_n}
    return out, notes


def ratios(g, kcol):
    o = g.L_obs.median()
    h = g[g.L_obs > 0]
    rr = (h[kcol] / h.L_obs) if len(h) else pd.Series(dtype=float)
    return {'n': int(len(g)), 'ratio': float(g[kcol].median() / o) if o > 0 else np.nan,
            'race_median': float(rr.median()) if len(rr) else np.nan,
            'race_q1': float(rr.quantile(.25)) if len(rr) else np.nan, 'race_q3': float(rr.quantile(.75)) if len(rr) else np.nan,
            'obs_median': float(o), 'sim_median': float(g[kcol].median())}


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    files = {'obs': OUT / 'posthoc_obs_by_month.pkl', 'cond': OUT / 'rows_with_conditions.pkl'}
    files.update({f'diag_{w}_s{s}': IN / f'diagnose_{w}_s{s}_rows.csv' for w in ('sel', 'rep') for s in SEEDS})
    hashes = {k: sha(p) for k, p in files.items()}
    obs = pd.read_pickle(files['obs'])
    k, notes = coefficients(obs)
    rows = pd.read_pickle(files['cond'])
    rows = rows[rows.corner.isin(CORNERS)].copy()
    rows['month'] = rows.race.str[4:6].astype(int)
    rows['k'] = [k[c][m]['k'] for c, m in zip(rows.corner, rows.month)]
    rows['L_sim_k'] = rows.L_sim * rows.k
    res = []
    for (w, s, c), g in rows.groupby(['window', 'seed', 'corner']):
        for label, gg in [('all', g)] + [(int(m), x) for m, x in g.groupby('month')]:
            res.append({'window': w, 'seed': int(s), 'corner': int(c), 'month': label,
                        'before': ratios(gg, 'L_sim'), 'after': ratios(gg, 'L_sim_k')})
    # 判定：rep 全体の 4 角、両シード
    verdict = {}
    for s in SEEDS:
        r = next(x for x in res if x['window'] == 'rep' and x['seed'] == s and x['corner'] == 4 and x['month'] == 'all')
        b, a = r['before']['ratio'], r['after']['ratio']
        verdict[s] = {'before': b, 'after': a, 'in_band': BAND[0] <= a <= BAND[1], 'closer': abs(a - 1) < abs(b - 1),
                      'race_median_before': r['before']['race_median'], 'race_median_after': r['after']['race_median'],
                      'race_median_in_band': BAND[0] <= r['after']['race_median'] <= BAND[1]}
    passed = all(v['in_band'] and v['closer'] for v in verdict.values())
    race_level_disagrees = any(v['race_median_in_band'] != v['in_band'] for v in verdict.values())
    # 切り分けの記録
    side = []
    for (w, s, c, mn), g in rows[rows.window == 'rep'].groupby(['window', 'seed', 'corner', 'main']):
        side.append({'kind': 'main_local', 'window': w, 'seed': int(s), 'corner': int(c), 'group': mn,
                     'before': ratios(g, 'L_sim'), 'after': ratios(g, 'L_sim_k')})
    s0 = rows[(rows.corner == 2) & rows.first_point]
    s0 = s0.assign(course=s0.venue + s0.surf + s0.distance.astype(int).astype(str))
    for (s, crs), g in s0.groupby(['seed', 'course']):
        side.append({'kind': 'c2_s0_end', 'window': 'sel+rep', 'seed': int(s), 'corner': 2, 'group': crs,
                     'before': ratios(g, 'L_sim'), 'after': ratios(g, 'L_sim_k')})
    for s, g in s0.groupby('seed'):
        side.append({'kind': 'c2_s0_end', 'window': 'sel+rep', 'seed': int(s), 'corner': 2, 'group': '全体',
                     'before': ratios(g, 'L_sim'), 'after': ratios(g, 'L_sim_k')})
    ref = reference_by_month(obs)
    out = {'prereg': 'docs/race-simulator-v4-p10-season-prereg.md (d89efdf)', 'inputs_sha256': hashes, 'grouping_notes': notes,
           'coefficients': {str(c): {str(m): v for m, v in d.items()} for c, d in k.items()},
           'verdict': {'passed': passed, 'per_seed': {str(s): v for s, v in verdict.items()},
                       'race_level_disagrees': race_level_disagrees},
           'results': res, 'side': side, 'reference_by_month': ref}
    (OUT / 'season_verdict.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    (OUT / 'season_tables.md').write_text(tables(out), encoding='utf-8')
    return out


def reference_by_month(obs):
    """係数が何を拾っているかの参考（説明変数の探索はしない）：2020〜2024 の月ごとの気温（発走前の正時）と芝のクッション値の中央値。"""
    root = cc.ROOT / 'data' / 'external'
    w = pd.read_csv(root / 'jma-weather' / 'races.csv', dtype={'RACE_CODE': str, 'date': str}).set_index('RACE_CODE')
    d = obs[obs.year.isin(COEF_YEARS) & (obs.corner == 4)].copy()
    d['temp'] = w.prev_temp_c.reindex(d.race).to_numpy()
    cu = pd.read_csv(root / 'jra-cushion' / 'cushion_moisture.csv', dtype=str)
    cu = cu[cu.cushion.notna()].drop_duplicates(['venue_code', 'date'])
    cmap = {(int(v), dt): float(x) for v, dt, x in zip(cu.venue_code, cu.date, cu.cushion)}
    d['cushion'] = [cmap.get((int(r[8:10]), r[:8]), np.nan) for r in d.race]
    out = {}
    for m, g in d.groupby('month'):
        out[int(m)] = {'temp_median': float(g.temp.median()), 'cushion_median': float(g.cushion.median()),
                       'cushion_n': int(g.cushion.notna().sum())}
    return out


def f3(x):
    return '—' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.3f}'


def tables(o):
    L = ['# P10 季節条件付けの移植検査：表（`scripts/v4/p10_season.py` の出力の写し）\n',
         f"事前登録 {o['prereg']}。比 = median(L_sim)/median(L_obs)（前）と median(L_sim × k)/median(L_obs)（後）。"
         'レース単位 = L_obs > 0 のレースの L_sim/L_obs の中央値［四分位］。\n',
         '## 1. 係数 k（2020〜2024 の実測だけ、分母は同じ年の 6〜8 月）\n']
    if o['grouping_notes']:
        L += ['束ね方：'] + [f'- {n}' for n in o['grouping_notes']] + ['']
    else:
        L.append('束ねた月は無い（どの角・月も各年 40 レース以上）。\n')
    ref = o['reference_by_month']
    L += ['| 角 | 月 | k（年ごとの比の中央値） | 2020 | 2021 | 2022 | 2023 | 2024 | 参考：5 年まとめた比 | レース数 | 参考：気温℃ | 参考：芝クッション値 |',
          '|---|---|---|---|---|---|---|---|---|---|---|---|']
    for c, d in o['coefficients'].items():
        for m, v in d.items():
            py = [f3(v['per_year'][y]) for y in COEF_YEARS]
            r = ref.get(int(m), {})
            L.append(f"| {c} | {m} | **{f3(v['k'])}** | " + ' | '.join(py) +
                     f" | {f3(v['pooled_ratio_ref'])} | {v['n_races_2020_2024']} | {r.get('temp_median', float('nan')):.1f} | "
                     f"{r.get('cushion_median', float('nan')):.1f}（{r.get('cushion_n', 0)}） |")
    v = o['verdict']
    L += ['', '## 2. 判定（rep 全体の 4 角、両シード）\n',
          '| シード | 前 | 後 | 0.95〜1.05 | 1 に近づいた | レース単位 前 | レース単位 後 |', '|---|---|---|---|---|---|---|']
    for s, x in v['per_seed'].items():
        L.append(f"| {s} | {f3(x['before'])} | {f3(x['after'])} | {'○' if x['in_band'] else '×'} | {'○' if x['closer'] else '×'} | "
                 f"{f3(x['race_median_before'])} | {f3(x['race_median_after'])} |")
    L.append(f"\n**判定：{'通る' if v['passed'] else '通らない'}**。レース単位の比との食い違い：{'あり' if v['race_level_disagrees'] else 'なし'}。\n")
    L += ['## 3. 角 × シード × 月\n',
          '| 窓 | 角 | シード | 月 | レース | 前 | 後 | レース単位 前 | レース単位 後［四分位］ | L_obs | L_sim 前 → 後 |',
          '|---|---|---|---|---|---|---|---|---|---|---|']
    order = sorted(o['results'], key=lambda r: (r['window'] != 'rep', r['corner'] != 4, r['seed'] != 42,
                                                 -1 if r['month'] == 'all' else r['month']))
    for r in order:
        b, a = r['before'], r['after']
        L.append(f"| {r['window']} | {r['corner']} | {r['seed']} | {'全体' if r['month'] == 'all' else r['month']} | {b['n']} | "
                 f"{f3(b['ratio'])} | {f3(a['ratio'])} | {f3(b['race_median'])} | {f3(a['race_median'])}［{f3(a['race_q1'])}–{f3(a['race_q3'])}］ | "
                 f"{b['obs_median']:.2f} | {b['sim_median']:.2f} → {a['sim_median']:.2f} |")
    L += ['', '## 4. 切り分けの記録（判定に混ぜない）\n',
          '| 種類 | 窓 | 角 | シード | 層 | レース | 前 | 後 | レース単位 後 |', '|---|---|---|---|---|---|---|---|---|']
    for r in sorted(o['side'], key=lambda r: (r['kind'], r['corner'], r['seed'], r['group'])):
        L.append(f"| {r['kind']} | {r['window']} | {r['corner']} | {r['seed']} | {r['group']} | {r['before']['n']} | "
                 f"{f3(r['before']['ratio'])} | {f3(r['after']['ratio'])} | {f3(r['after']['race_median'])} |")
    L += ['', '入力の SHA-256：', ''] + [f'- `{k}` `{h}`' for k, h in o['inputs_sha256'].items()]
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    o = run()
    print(json.dumps(o['verdict'], ensure_ascii=False, indent=1))
    print(o['grouping_notes'])
