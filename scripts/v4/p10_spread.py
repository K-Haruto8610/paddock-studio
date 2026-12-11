"""P10 追加の確認（Issue #12、2026-12-11 オーナー承認）：確認1 春の隊列長、確認2 能力の散らばり（出走馬の rating_pre の SD）で条件付けた移植。
判定は docs/race-simulator-v4-p10-spread-prereg.md（事前登録、4f5310d）のとおり。

  python -I scripts/v4/p10_spread.py      -> <P10_OUTPUTS>/p10/spread_verdict.json・spread_tables.md（git 外）

入力のフォルダは $env:P10_OUTPUTS（既定 outputs/v4/c）、runs.pkl・races.pkl は $env:P10_OUTPUTS4（既定 outputs/v4）。
移植の計算は段階1 の p10_conditions.evaluate() をそのまま使う。simulator.py・較正・公開の手順・public/data には触れない。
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
import p10_conditions as pc  # noqa: E402

IN = Path(os.environ.get('P10_OUTPUTS', cc.OUT))
IN4 = Path(os.environ.get('P10_OUTPUTS4', cc.OUT4))
OUT = IN / 'p10'
SEEDS = (42, 7)
MAIN_POINTS = ('c2', 'c4')
BAND = (0.95, 1.05)
MIN_RATED = 5
SEASON = {**{m: '春 1-5' for m in range(1, 6)}, **{m: '夏 6-8' for m in (6, 7, 8)}, **{m: '秋 9-12' for m in range(9, 13)}}
SEASONS = ['春 1-5', '夏 6-8', '秋 9-12']
POOL_YEARS = range(2021, 2026)          # S のまとめ（2020 は rating の立ち上がり期間）
# 季節の移植検査（docs/race-simulator-v4-p10-season.md）の rep 全体の条件付け後の比（c2 s42, c4 s42, c2 s7, c4 s7）は season_verdict.json から読む
BASE_STAGE1 = {('c2', 42): 1.133, ('c4', 42): 1.210, ('c2', 7): 1.160, ('c4', 7): 1.171}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ------------------------------------------------------------------------------------------------ 確認1
def check1(obs):
    obs = obs.copy()
    obs['season'] = obs.month.map(SEASON)
    by_month = {}
    for c in (2, 4):
        d = obs[obs.corner == c]
        t = d.pivot_table(index='year', columns='month', values='L_obs', aggfunc=['median', 'size'])
        pooled = d.groupby('month').L_obs.agg(['median', 'size'])
        per_year = {}
        for y, g in d.groupby('year'):
            s = g.groupby('season').L_obs.median()
            spring_split = {'1-3': float(g[g.month <= 3].L_obs.median()), '4-5': float(g[g.month.isin((4, 5))].L_obs.median())}
            r_sp, r_au = s['春 1-5'] / s['夏 6-8'], s['秋 9-12'] / s['夏 6-8']
            per_year[int(y)] = {'median': {k: float(v) for k, v in s.items()},
                                'n': {k: int(v) for k, v in g.groupby('season').size().items()},
                                'R_spring': float(r_sp), 'R_autumn': float(r_au),
                                'spring_like': '夏並み' if abs(r_sp - 1) <= abs(r_sp - r_au) else '秋並み',
                                'spring_split': spring_split}
        cnt = pd.Series([v['spring_like'] for v in per_year.values()]).value_counts().to_dict()
        top = max(cnt, key=cnt.get)
        by_month[c] = {'year_month_median': {int(y): {int(m): float(v) for m, v in r.items()} for y, r in t['median'].iterrows()},
                       'year_month_n': {int(y): {int(m): int(v) for m, v in r.items()} for y, r in t['size'].iterrows()},
                       'pooled': {int(m): {'median': float(r['median']), 'n': int(r['size'])} for m, r in pooled.iterrows()},
                       'per_year': per_year, 'spring_like_count': cnt,
                       'reading': '・'.join(f"{k} {cnt.get(k, 0)} 年" for k in ('夏並み', '秋並み')) +
                                  (f'（6 年中。{top}が 5 年以上なので年で安定）' if cnt[top] >= 5 else '（6 年中。どちらも 5 年に届かないので年で揺れる）')}
    return by_month


# ------------------------------------------------------------------------------------------------ 確認2
def spread_by_race(runs):
    r = runs[runs.rating_pre.notna()]
    g = r.groupby('RACE_CODE').rating_pre
    s = g.std(ddof=1).where(g.size() >= MIN_RATED)
    return s


def check2(rows, S):
    rows = rows[rows.point.isin(MAIN_POINTS)].copy()
    rows['spread'] = S.reindex(rows.race).to_numpy()
    res = {}
    for seed in SEEDS:
        for point in MAIN_POINTS:
            d = rows[(rows.seed == seed) & (rows.point == point)]
            res[(seed, point)] = pc.evaluate(d, 'spread', 'q3')
    order = [(s, p) for s in SEEDS for p in MAIN_POINTS]
    adj_rep = [res[k]['adj']['rep'] for k in order]
    adj_sel = [res[k]['adj']['sel'] for k in order]
    agree = [res[k]['agree'] for k in order]
    main = all(BAND[0] <= x <= BAND[1] for x in adj_rep)
    stage1_rule = main and all(BAND[0] <= x <= BAND[1] for x in adj_sel) and all(a >= pc.AGREE for a in agree)
    miss = {w: float(rows[(rows.window == w) & (rows.seed == 42) & (rows.point == 'c4')].spread.isna().mean()) for w in ('sel', 'rep')}
    return res, {'order': [f'{p} s{s}' for s, p in order], 'adj_rep': adj_rep, 'adj_sel': adj_sel, 'agree': agree,
                 'passed': main, 'passed_stage1_rule': stage1_rule, 'disagree': main != stage1_rule, 'missing_share': miss}


def season_after():
    p = OUT / 'season_verdict.json'
    o = json.loads(p.read_text(encoding='utf-8'))
    out = {}
    for r in o['results']:
        if r['window'] == 'rep' and r['month'] == 'all':
            out[(f"c{r['corner']}", r['seed'])] = r['after']['ratio']
    return out, sha(p)


# ------------------------------------------------------------------------------------------------ 散らばりの推移と馬齢構成
def trend(runs, races, S):
    r = runs[(runs.date >= '20200101') & (runs.date <= '20251231')]
    ages = r.groupby('RACE_CODE').age.agg(lambda a: '2 歳戦' if (a == 2).all() else ('3 歳戦' if (a == 3).all() else '混合'))
    share3 = r.assign(a3=(r.age == 3)).groupby('RACE_CODE').a3.mean()
    d = pd.DataFrame({'type': ages, 'share3': share3, 'S': S.reindex(ages.index)})
    d['year'] = d.index.str[:4].astype(int)
    d['month'] = d.index.str[4:6].astype(int)
    d['season'] = d.month.map(SEASON)
    pool = d[d.year.isin(POOL_YEARS)]
    out = {'year_month_S': {int(y): {int(m): float(v) for m, v in row.items()}
                            for y, row in d.pivot_table(index='year', columns='month', values='S', aggfunc='median').iterrows()},
           'pooled_month': {}, 'pooled_season': {}, 'type_season_S': {}, 'year_season_S': {}}
    for m, g in pool.groupby('month'):
        tc = g.type.value_counts(normalize=True)
        out['pooled_month'][int(m)] = {'S_median': float(g.S.median()), 'n': int(len(g)), 'S_missing': float(g.S.isna().mean()),
                                       'share_2yo': float(tc.get('2 歳戦', 0)), 'share_3yo': float(tc.get('3 歳戦', 0)),
                                       'share_mixed': float(tc.get('混合', 0)),
                                       'share3_in_mixed': float(g[g.type == '混合'].share3.mean())}
    for s, g in pool.groupby('season'):
        out['pooled_season'][s] = {'S_median': float(g.S.median()), 'n': int(len(g))}
    for (t, s), g in pool.groupby(['type', 'season']):
        out['type_season_S'][f'{t}|{s}'] = {'S_median': float(g.S.median()), 'n': int(len(g))}
    for (y, s), g in d.groupby(['year', 'season']):
        out['year_season_S'][f'{y}|{s}'] = {'S_median': float(g.S.median()), 'n': int(len(g))}
    return out


# ------------------------------------------------------------------------------------------------ 表
def f3(x, d=3):
    return '—' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.{d}f}'


def tables(o, res):
    L = ['# P10 追加の確認：表（`scripts/v4/p10_spread.py` の出力の写し）\n', f"事前登録 {o['prereg']}。\n",
         '## 確認1：実測の隊列長の月別（2020〜2025、sim を使わない）\n',
         'L_obs は診断と同じ（80% 位置、記号の馬身、8 割以上が通過）。中央値（馬身）。\n']
    for c in ('2', '4'):
        b = o['check1'][c]
        L.append(f'### {c} 角\n')
        L.append('| 年 | ' + ' | '.join(f'{m} 月' for m in range(1, 13)) + ' |')
        L.append('|---|' + '---|' * 12)
        for y, r in b['year_month_median'].items():
            n = b['year_month_n'][y]
            L.append(f'| {y} | ' + ' | '.join(f"{r[m]:.2f}<br>({n[m]})" for m in range(1, 13)) + ' |')
        L.append('| 6 年 | ' + ' | '.join(f"**{b['pooled'][m]['median']:.2f}**<br>({b['pooled'][m]['n']})" for m in range(1, 13)) + ' |')
        L.append('\n| 年 | 春 1-5 | 夏 6-8 | 秋 9-12 | R_春 = 春/夏 | R_秋 = 秋/夏 | 春は | 参考 1-3 月 | 参考 4-5 月 |')
        L.append('|---|---|---|---|---|---|---|---|---|')
        for y, v in b['per_year'].items():
            m, n = v['median'], v['n']
            L.append(f"| {y} | {m['春 1-5']:.2f}（{n['春 1-5']}） | {m['夏 6-8']:.2f}（{n['夏 6-8']}） | {m['秋 9-12']:.2f}（{n['秋 9-12']}） | "
                     f"{v['R_spring']:.3f} | {v['R_autumn']:.3f} | {v['spring_like']} | {v['spring_split']['1-3']:.2f} | {v['spring_split']['4-5']:.2f} |")
        L.append(f"\n読み方の規則による結果：**{b['reading']}**\n")
    v = o['check2']['verdict']
    L += ['## 確認2：能力の散らばり S（出走馬の rating_pre の SD）で条件付けた移植\n',
          f"S が欠け（rating_pre のある馬が {MIN_RATED} 頭未満）の行の割合（c4 s42）：sel {v['missing_share']['sel']:.3%}、rep {v['missing_share']['rep']:.3%}。\n",
          '| 地点・シード | 条件なしの基準（段階1） | 月の係数で条件付け（季節の検査） | **S の 3 分位で移植** | 移植後の sel の比 | 向きの一致 |',
          '|---|---|---|---|---|---|']
    sa = o['season_after']
    for i, lab in enumerate(v['order']):
        p, s = lab.split(' s')
        L.append(f"| {lab} | {BASE_STAGE1[(p, int(s))]:.3f} | {f3(sa.get(f'{p}|{s}'))} | **{v['adj_rep'][i]:.3f}** | {v['adj_sel'][i]:.3f} | {v['agree'][i]:.2f} |")
    L.append(f"\n**判定（Issue の文言：rep の比 4 つすべてが 0.95〜1.05）：{'通る' if v['passed'] else '通らない'}**。"
             f"段階1 の規則（向き ≥ 0.75 と sel の比も帯の中）：{'通る' if v['passed_stage1_rule'] else '通らない'}。"
             f"食い違い：{'あり' if v['disagree'] else 'なし'}。\n")
    L.append('### 層の表\n')
    for (seed, point), r in res.items():
        t = r['table']
        c = r['comp']
        L.append(f"**{point} s{seed}**（窓の比 sel {f3(r['total']['sel'])} / rep {f3(r['total']['rep'])}。実測の中央値 sel {f3(c['obs_sel'], 2)} → "
                 f"sel を rep の構成に重み付け {f3(c['obs_sel_reweighted'], 2)} → rep {f3(c['obs_rep'], 2)} 馬身）\n")
        L.append('| 層 | n sel | n rep | 割合 sel | 割合 rep | L_obs sel | L_obs rep | L_sim sel | L_sim rep | 比 sel | 比 rep | 判定に使用 |')
        L.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
        for _, a in t.iterrows():
            L.append(f"| {a.stratum} | {a.n_sel} | {a.n_rep} | {f3(a.share_sel, 2)} | {f3(a.share_rep, 2)} | {f3(a.obs_sel, 2)} | {f3(a.obs_rep, 2)} | "
                     f"{f3(a.sim_sel, 2)} | {f3(a.sim_rep, 2)} | {f3(a.ratio_sel)} | {f3(a.ratio_rep)} | {'○' if a.used else ''} |")
        L.append('')
    t = o['trend']
    L += ['## S の月別推移と馬齢構成（2020〜2025 の全 JRA 平地レース）\n',
          f'まとめは {POOL_YEARS.start}〜{POOL_YEARS.stop - 1}（2020 は rating の立ち上がり期間なので入れない）。型は実際の出走馬の馬齢で決めた。\n',
          '| 月 | S の中央値 | レース | S 欠け | 2 歳戦 | 3 歳戦 | 混合 | 混合の 3 歳馬の割合 |', '|---|---|---|---|---|---|---|---|']
    for m, r in t['pooled_month'].items():
        L.append(f"| {m} | {r['S_median']:.3f} | {r['n']} | {r['S_missing']:.1%} | {r['share_2yo']:.1%} | {r['share_3yo']:.1%} | "
                 f"{r['share_mixed']:.1%} | {r['share3_in_mixed']:.1%} |")
    L += ['\n期間 × 型（S の中央値、括弧はレース数）：\n', '| 型 | ' + ' | '.join(SEASONS) + ' |', '|---|---|---|---|']
    for ty in ('2 歳戦', '3 歳戦', '混合'):
        cells = [t['type_season_S'].get(f'{ty}|{s}') for s in SEASONS]
        L.append(f'| {ty} | ' + ' | '.join(f"{c['S_median']:.3f}（{c['n']}）" if c else '—' for c in cells) + ' |')
    L.append('| 全体 | ' + ' | '.join(f"{t['pooled_season'][s]['S_median']:.3f}（{t['pooled_season'][s]['n']}）" for s in SEASONS) + ' |')
    L += ['\n年 × 期間（S の中央値）：\n', '| 年 | ' + ' | '.join(SEASONS) + ' |', '|---|---|---|---|']
    for y in range(2020, 2026):
        L.append(f'| {y}{"（立ち上がり）" if y == 2020 else ""} | ' +
                 ' | '.join(f"{t['year_season_S'][f'{y}|{s}']['S_median']:.3f}" for s in SEASONS) + ' |')
    L += ['\n年 × 月（S の中央値）：\n', '| 年 | ' + ' | '.join(f'{m}' for m in range(1, 13)) + ' |', '|---|' + '---|' * 12]
    for y, r in t['year_month_S'].items():
        L.append(f'| {y} | ' + ' | '.join(f'{r[m]:.3f}' for m in range(1, 13)) + ' |')
    L += ['', '入力の SHA-256：', ''] + [f'- `{k}` `{h}`' for k, h in o['inputs_sha256'].items()]
    return '\n'.join(L) + '\n'


def run():
    files = {'obs': OUT / 'posthoc_obs_by_month.pkl', 'rows': OUT / 'rows_with_conditions.pkl',
             'runs': IN4 / 'runs.pkl', 'races': IN4 / 'races.pkl'}
    hashes = {k: sha(p) for k, p in files.items()}
    obs = pd.read_pickle(files['obs'])
    runs = pd.read_pickle(files['runs'])[['RACE_CODE', 'date', 'age', 'rating_pre']]
    races = pd.read_pickle(files['races'])
    S = spread_by_race(runs)
    c1 = check1(obs)
    res, verdict = check2(pd.read_pickle(files['rows']), S)
    sa, sa_sha = season_after()
    hashes['season_verdict'] = sa_sha
    out = {'prereg': 'docs/race-simulator-v4-p10-spread-prereg.md (4f5310d)', 'inputs_sha256': hashes,
           'check1': {str(c): v for c, v in c1.items()},
           'check2': {'verdict': verdict},
           'season_after': {f'{p}|{s}': v for (p, s), v in sa.items()},
           'trend': trend(runs, races, S)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'spread_verdict.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    (OUT / 'spread_tables.md').write_text(tables(out, res), encoding='utf-8')
    return out


if __name__ == '__main__':
    o = run()
    print(json.dumps(o['check2']['verdict'], ensure_ascii=False, indent=1))
    for c in ('2', '4'):
        print(c, '角：', o['check1'][c]['reading'])
