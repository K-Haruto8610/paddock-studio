"""P10 段階1（Issue #12）：報告期間で実測の隊列が締まる条件の切り分け。判定は docs/race-simulator-v4-p10-prereg.md（事前登録）のとおり。

  python -I scripts/v4/p10_conditions.py            -> outputs/v4/c/p10/（表・json、git 外）と docs 用の表 p10_tables.md

入力は Issue #10 段階1の診断出力 outputs/v4/c/diagnose_<window>_s<seed>_rows.csv（作り直さない）。simulator.py には触れない
（テンプレートの最初の観測点の位置だけ、simulator の course_templates を読み出しに使う）。
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402

OUT = cc.OUT / 'p10'
WINDOWS = ('sel', 'rep')
SEEDS = (42, 7)
POINTS = ('c2', 'c4', 'c3')
MAIN_POINTS = ('c2', 'c4')
MIN_N = 40
BAND = (0.95, 1.05)
AGREE = 0.75
MAIN_VENUES = {5, 6, 8, 9}
VENUE_NAME = {1: '札幌', 2: '函館', 3: '福島', 4: '新潟', 5: '東京', 6: '中山', 7: '中京', 8: '京都', 9: '阪神', 10: '小倉'}
LEFT = set(range(11, 17)) | {23, 25, 27}
RIGHT = set(range(17, 23)) | {24, 26, 28}

COND = [  # (key, 表示名, 種類) 種類 q3 = 合算 3 分位、cat = そのまま
    ('pace_sim', '1 sim のペース P', 'q3'),
    ('early_z', '2 実測の序盤の速さ（early3 の標準化）', 'q3'),
    ('mid_z', '3 先頭の中盤のペース（標準化）', 'q3'),
    ('venue', '4 場', 'cat'),
    ('main', '5 主場／ローカル', 'cat'),
    ('surf', '6 芝／ダート', 'cat'),
    ('dband', '7 距離帯', 'cat'),
    ('turn', '8 周回方向', 'cat'),
    ('s0_len', '9 S0 の長さ（m）', 'q3'),
    ('c2_s0', '10 2 角が S0 の終わり', 'cat'),
    ('nband', '11 頭数', 'cat'),
    ('going', '12 馬場', 'cat'),
    ('cushion', '13 クッション値（芝のみ）', 'q3'),
    ('front', '14 先行勢の多さ（事前）', 'q3'),
    ('cls', '15 クラス', 'cat'),
    ('two', '16 2 歳戦', 'cat'),
]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def wmedian(x, w):
    x, w = np.asarray(x, float), np.asarray(w, float)
    o = np.argsort(x)
    x, w = x[o], w[o]
    c = np.cumsum(w)
    return float(x[np.searchsorted(c, 0.5 * c[-1])])


# ------------------------------------------------------------------------------------------------ レースの条件
def mad_z(races, col):
    g = races.groupby(['venue', 'track', 'distance'])[col]
    med = g.transform('median')
    mad = g.transform(lambda s: (s - s.median()).abs().median() * 1.4826)
    cnt = g.transform('count')
    z = (races[col] - med) / mad
    return z.where((mad > 0) & (cnt >= 20))


def race_conditions(codes):
    import simulator as sm
    races = pd.read_pickle(cc.OUT4 / 'races.pkl')
    base = races[(races.date >= '20200101') & (races.date <= '20251231')].copy()
    base['early_z'] = mad_z(base, 'early3')

    def mid(r):
        D = float(r.distance)
        if not isinstance(r.lead, (list, tuple, np.ndarray)) or D - 1200 < 400:
            return np.nan
        lead = np.asarray(r.lead, float)
        if len(lead) != len(sm.lead_marks(D)):
            return np.nan
        return (sm.time_at(lead, D, D - 600.0) - sm.time_at(lead, D, 600.0)) / ((D - 1200) / 200)
    base['mid'] = [mid(r) for _, r in base.iterrows()]
    base['mid_z'] = mad_z(base, 'mid')
    c = base.loc[[x for x in codes if x in base.index]].copy()

    c['venue_name'] = c.venue.map(VENUE_NAME)
    c['main'] = np.where(c.venue.isin(MAIN_VENUES), '主場', 'ローカル')
    c['surface_name'] = c.surface.map({0: '芝', 1: 'ダート'})
    c['dband'] = pd.cut(c.distance, [0, 1400, 1800, 2200, 9999], labels=['≤1400', '1401-1800', '1801-2200', '2201+']).astype(str)
    c['turn'] = np.where(c.track.isin(LEFT), '左', np.where(c.track.isin(RIGHT), '右', '直線'))
    c['going_name'] = c.going.map({1.0: '良', 2.0: '稍重', 3.0: '重・不良', 4.0: '重・不良'})
    c['cls_name'] = np.where(c.cls <= 0, '新馬・未勝利', np.where(c.cls == 1, '1勝', '2勝以上'))

    # テンプレート（窓ごと、fit_end より前）の最初の観測点までの距離
    t = cc.policy_table()
    s0 = {}
    for w in WINDOWS:
        tm = sm.course_templates(t, races, cc.WINDOWS[w]['fit_end'])
        for code, r in c.iterrows():
            k = (r.venue, r.track, r.distance)
            if k in tm and cc.WINDOWS[w]['start'] <= r.date <= cc.WINDOWS[w]['end']:
                s0[code] = float(tm[k]['points'][1][1])
    c['s0_len'] = pd.Series(s0)

    # クッション値（同じ場・同じ日、芝のみ）
    cu = pd.read_csv(cc.ROOT / 'data' / 'external' / 'jra-cushion' / 'cushion_moisture.csv', dtype=str)
    cu = cu[cu.cushion.notna()].drop_duplicates(['venue_code', 'date'])
    cmap = {(int(v), d): float(x) for v, d, x in zip(cu.venue_code, cu.date, cu.cushion)}
    c['cushion'] = [cmap.get((int(v), d), np.nan) if s == 0 else np.nan for v, d, s in zip(c.venue, c.date, c.surface)]

    # 先行勢の多さ（事前）と 2 歳戦
    u = pd.read_pickle(cc.OUT4 / 'runs.pkl')[['RACE_CODE', 'date', 'horse', 'age', 'r1', 'r2', 'r3', 'r4']].copy()
    first = u[['r1', 'r2', 'r3', 'r4']].bfill(axis=1).iloc[:, 0]
    u['rel'] = first          # r1〜r4 は既に (順位−1)/(頭数−1) の相対位置
    u = u.sort_values(['horse', 'date', 'RACE_CODE'])
    u['prior5'] = u.groupby('horse').rel.transform(lambda s: s.shift(1).rolling(5, min_periods=1).mean())
    uc = u[u.RACE_CODE.isin(c.index)]
    g = uc.groupby('RACE_CODE')
    c['front'] = g.prior5.apply(lambda s: float((s <= 0.25).sum())) / c.field
    c['two'] = np.where(g.age.apply(lambda s: bool((s == 2).all())).reindex(c.index).fillna(False), '2歳', '3歳以上')
    return c


# ------------------------------------------------------------------------------------------------ 集計
def load_rows():
    rows, hashes = [], {}
    for w in WINDOWS:
        for s in SEEDS:
            p = cc.OUT / f'diagnose_{w}_s{s}_rows.csv'
            hashes[p.name] = sha(p)
            d = pd.read_csv(p, dtype={'race': str})
            d['window'], d['seed'] = w, s
            rows.append(d)
    return pd.concat(rows, ignore_index=True), hashes


def ratio(g):
    o = g.L_obs.median()
    return float(g.L_sim.median() / o) if o > 0 else np.nan


def race_ratio(g):
    h = g[g.L_obs > 0]
    return float((h.L_sim / h.L_obs).median()) if len(h) else np.nan


def strata(d, key, kind):
    """行（1 シード・1 地点・両窓）に層のラベルを付ける。q3 は両窓を合わせたレースの 3 分位。"""
    v = d[key]
    if kind == 'q3':
        x = v.astype(float)
        ok = x.notna()
        if ok.sum() < 3 * MIN_N:
            return pd.Series('NA', index=d.index)
        q = x[ok].quantile([1 / 3, 2 / 3]).to_numpy()
        lab = np.where(x <= q[0], f'T1 ≤{q[0]:.3g}', np.where(x <= q[1], f'T2 ≤{q[1]:.3g}', f'T3 >{q[1]:.3g}'))
        return pd.Series(np.where(ok, lab, 'NA'), index=d.index)
    lab = v.astype(str)
    if key == 'venue':
        cnt = d.groupby(['window', lab]).size().unstack(0).fillna(0)
        small = cnt[(cnt.min(axis=1) < MIN_N)].index
        lab = lab.where(~lab.isin(small), 'その他')
    return lab


def evaluate(d, key, kind):
    """1 シード・1 地点：層ごとの比、(A) 向きの一致、(B) 移植の検査、(C) 構成の記録。"""
    d = d.copy()
    d['s'] = strata(d, key, kind)
    win = {w: d[d.window == w] for w in WINDOWS}
    tot = {w: ratio(win[w]) for w in WINDOWS}
    tab = []
    for s, g in d.groupby('s'):
        r = {'stratum': s}
        for w in WINDOWS:
            gw = g[g.window == w]
            r[f'n_{w}'] = int(len(gw))
            r[f'share_{w}'] = len(gw) / max(len(win[w]), 1)
            r[f'obs_{w}'] = float(gw.L_obs.median()) if len(gw) else np.nan
            r[f'sim_{w}'] = float(gw.L_sim.median()) if len(gw) else np.nan
            r[f'ratio_{w}'] = ratio(gw) if len(gw) else np.nan
            r[f'rr_{w}'] = race_ratio(gw) if len(gw) else np.nan
        r['used'] = r['n_sel'] >= MIN_N and r['n_rep'] >= MIN_N and s != 'NA'
        tab.append(r)
    tab = pd.DataFrame(tab)
    u = tab[tab.used]
    # (A)
    if len(u) >= 2:
        ds, dr = u.ratio_sel - tot['sel'], u.ratio_rep - tot['rep']
        wt = u.n_sel + u.n_rep
        agree = float(wt[np.sign(ds) == np.sign(dr)].sum() / wt.sum())
    else:
        agree = np.nan
    # (B)
    sel = win['sel']
    f_all = sel.L_obs.median() / sel.L_sim.median()
    f = {s: (g.L_obs.median() / g.L_sim.median() if (s in set(u.stratum) and g.L_sim.median() > 0) else f_all)
         for s, g in sel.groupby('s')}
    adj = {}
    for w in WINDOWS:
        gw = win[w]
        fs = gw.s.map(f).fillna(f_all).to_numpy(float)
        adj[w] = float(np.median(gw.L_sim.to_numpy() * fs) / gw.L_obs.median())
    # (C)
    sh = tab.set_index('stratum')
    wts = sel.s.map(lambda s: sh.share_rep.get(s, 0) / sh.share_sel.get(s, np.nan)).fillna(0).to_numpy(float)
    rew = wmedian(sel.L_obs, wts) if wts.sum() > 0 else np.nan
    comp = {'obs_sel': float(sel.L_obs.median()), 'obs_sel_reweighted': rew, 'obs_rep': float(win['rep'].L_obs.median())}
    return {'table': tab, 'total': tot, 'agree': agree, 'f_all': float(f_all), 'adj': adj, 'comp': comp,
            'base_adj_rep': float(tot['rep'] / tot['sel'])}


def subset(rows, key, seed, point):
    d = rows[(rows.seed == seed) & (rows.point == point)]
    if key == 'cushion':
        d = d[d.surface == 0]
    if key == 'c2_s0' and point != 'c2':
        return None
    return d


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, hashes = load_rows()
    cond = race_conditions(sorted(rows.race.unique()))
    cols = {'pace_sim': None, 'early_z': 'early_z', 'mid_z': 'mid_z', 'venue': 'venue_name', 'main': 'main', 'surf': 'surface_name',
            'dband': 'dband', 'turn': 'turn', 's0_len': 's0_len', 'nband': None, 'going': 'going_name', 'cushion': 'cushion',
            'front': 'front', 'cls': 'cls_name', 'two': 'two'}
    for k, c in cols.items():
        if c is not None:
            rows[k] = cond[c].reindex(rows.race).to_numpy()
    rows['pace_sim'] = rows.P_med
    rows['nband'] = pd.cut(rows.n, [0, 12, 15, 99], labels=['≤12', '13-15', '16-18']).astype(str)
    rows['c2_s0'] = np.where(rows.first_point, 'S0 の終わり', 'S1 の終わり')
    rows.to_pickle(OUT / 'rows_with_conditions.pkl')
    cover = {'cushion_turf_rows': {w: float(rows[(rows.window == w) & (rows.surface == 0) & (rows.point == 'c4') & (rows.seed == 42)]
                                          .cushion.notna().mean()) for w in WINDOWS}}

    res = {}
    for key, name, kind in COND:
        for seed in SEEDS:
            for point in POINTS:
                d = subset(rows, key, seed, point)
                if d is None or not len(d):
                    continue
                res[(key, seed, point)] = evaluate(d, key, kind)
    # 判定
    verdict = []
    for key, name, kind in COND:
        rr = [res.get((key, s, p)) for s in SEEDS for p in MAIN_POINTS]
        usable = all(r is not None for r in rr)
        if key == 'cushion':
            usable = usable and min(cover['cushion_turf_rows'].values()) >= 0.70
        adj_rep = [r['adj']['rep'] for r in rr if r is not None]
        adj_sel = [r['adj']['sel'] for r in rr if r is not None]
        agree = [r['agree'] for r in rr if r is not None]
        ok_b = usable and all(BAND[0] <= x <= BAND[1] for x in adj_rep + adj_sel)
        ok_a = usable and all(a >= AGREE for a in agree)
        verdict.append({'key': key, 'name': name, 'usable': usable, 'adj_rep': adj_rep, 'adj_sel': adj_sel, 'agree': agree,
                        'B': ok_b, 'A': ok_a, 'found': bool(ok_a and ok_b),
                        'max_dev': float(max(abs(x - 1) for x in adj_rep)) if adj_rep else np.nan})
    out = {'hashes': hashes, 'cover': cover, 'verdict': verdict,
           'sets': {w: int(rows[(rows.window == w)].race.nunique()) for w in WINDOWS}}
    (OUT / 'verdict.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    pd.to_pickle(res, OUT / 'results.pkl')
    (OUT / 'p10_tables.md').write_text(tables(res, verdict, rows) + '\n\n' + posthoc_block(), encoding='utf-8')
    for v in verdict:
        print(f"{v['name']:<34} A={v['A']!s:<5} B={v['B']!s:<5} adj_rep={[round(x, 3) for x in v['adj_rep']]} "
              f"agree={[round(x, 2) for x in v['agree']]}")
    return out


def fmt(x, d=3):
    return '—' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.{d}f}'


def tables(res, verdict, rows):
    L = ['# P10 段階1：条件別の表（自動生成、scripts/v4/p10_conditions.py）\n',
         '比 = median(L_sim)/median(L_obs)。移植 = sel の層ごとの補正 f_s を rep に掛けた後の rep の比（基準：全体 1 つの f）。'
         '向き = sel・rep で窓全体からのずれの符号が同じ層の割合（層の大きさで重み）。\n',
         '## 判定の一覧（c2・c4 × シード 42・7 の 4 つ）\n',
         '| 条件 | 使用 | 移植後の rep 比（c2 s42, c4 s42, c2 s7, c4 s7） | 移植後の sel 比 | 向きの一致 | (A) | (B) | 見つかった |',
         '|---|---|---|---|---|---|---|---|']
    order = [(s, p) for s in SEEDS for p in MAIN_POINTS]
    for v in verdict:
        k = v['key']
        ar = [res[(k, s, p)]['adj']['rep'] if (k, s, p) in res else np.nan for s, p in order]
        asel = [res[(k, s, p)]['adj']['sel'] if (k, s, p) in res else np.nan for s, p in order]
        ag = [res[(k, s, p)]['agree'] if (k, s, p) in res else np.nan for s, p in order]
        L.append(f"| {v['name']} | {'○' if v['usable'] else '×'} | {', '.join(fmt(x) for x in ar)} | {', '.join(fmt(x) for x in asel)} | "
                 f"{', '.join(fmt(x, 2) for x in ag)} | {'○' if v['A'] else '×'} | {'○' if v['B'] else '×'} | {'**○**' if v['found'] else '×'} |")
    b = res[('main', 42, 'c2')]
    L.append(f"\n基準（条件なし、全体で 1 つの f）：rep の比 = rep/sel = c2 s42 {fmt(b['base_adj_rep'])}, "
             f"c4 s42 {fmt(res[('main', 42, 'c4')]['base_adj_rep'])}, c2 s7 {fmt(res[('main', 7, 'c2')]['base_adj_rep'])}, "
             f"c4 s7 {fmt(res[('main', 7, 'c4')]['base_adj_rep'])}\n")
    L.append('## 条件ごとの層の表\n')
    for key, name, kind in COND:
        L.append(f'### {name}\n')
        for point in POINTS:
            if (key, 42, point) not in res:
                continue
            r42, r7 = res[(key, 42, point)], res[(key, 7, point)]
            t42, t7 = r42['table'].set_index('stratum'), r7['table'].set_index('stratum')
            c = r42['comp']
            L.append(f"**{point}**（窓の比 s42：sel {fmt(r42['total']['sel'])} / rep {fmt(r42['total']['rep'])}、s7：sel "
                     f"{fmt(r7['total']['sel'])} / rep {fmt(r7['total']['rep'])}。実測の中央値 sel {fmt(c['obs_sel'], 2)} → "
                     f"sel を rep の構成に重み付け {fmt(c['obs_sel_reweighted'], 2)} → rep {fmt(c['obs_rep'], 2)} 馬身）\n")
            L.append('| 層 | n sel | n rep | 割合 sel | 割合 rep | L_obs sel | L_obs rep | L_sim sel | L_sim rep | 比 sel s42 | 比 rep s42 | 比 sel s7 | 比 rep s7 | レース比 rep s42 | 判定に使用 |')
            L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
            for s in t42.index:
                a, z = t42.loc[s], t7.loc[s] if s in t7.index else None
                L.append(f"| {s} | {a.n_sel} | {a.n_rep} | {fmt(a.share_sel, 2)} | {fmt(a.share_rep, 2)} | {fmt(a.obs_sel, 2)} | {fmt(a.obs_rep, 2)} | "
                         f"{fmt(a.sim_sel, 2)} | {fmt(a.sim_rep, 2)} | {fmt(a.ratio_sel)} | {fmt(a.ratio_rep)} | "
                         f"{fmt(z.ratio_sel) if z is not None else '—'} | {fmt(z.ratio_rep) if z is not None else '—'} | {fmt(a.rr_rep)} | "
                         f"{'○' if a.used else ''} |")
            L.append('')
    L.append(s0_block(rows))
    return '\n'.join(L)


def s0_block(rows):
    """事前登録 5：2 角が S0 の終わりになるレース（別枠）。"""
    L = ['## 別枠：2 角が S0 の終わりになるレース\n']
    d = rows[rows.point == 'c2'].copy()
    d['course'] = d.venue.astype(str) + ' ' + d.surface.map({0: '芝', 1: 'ダ'}) + ' ' + d.distance.astype(int).astype(str) + 'm'
    L.append('| コース | 2 角 = | n sel | n rep | L_obs sel | L_obs rep | 比 sel s42 | 比 rep s42 | 比 sel s7 | 比 rep s7 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|')
    s0c = set(d[d.first_point].course)
    for course in sorted(s0c):
        for fp in (True, False):
            g = d[(d.course == course) & (d.first_point == fp)]
            if not len(g):
                continue
            cells = []
            for w in WINDOWS:
                cells.append(str(int(len(g[(g.window == w) & (g.seed == 42)]))))
            obs = [fmt(g[(g.window == w) & (g.seed == 42)].L_obs.median(), 2) if len(g[g.window == w]) else '—' for w in WINDOWS]
            rr = [fmt(ratio(g[(g.window == w) & (g.seed == s)])) if len(g[(g.window == w) & (g.seed == s)]) else '—'
                  for s in SEEDS for w in WINDOWS]
            L.append(f"| {course} | {'S0' if fp else 'S1'} | {' | '.join(cells)} | {' | '.join(obs)} | {' | '.join(rr)} |")
    # 距離帯・場で揃えた比較
    L.append('\n同じ（場・距離帯）で揃えた比較（S0 の終わり vs S1 の終わり、両窓を合わせた比、層の重みは S0 側のレース数）：\n')
    L.append('| シード | S0 の終わりの比 | 同じ（場・距離帯）の S1 の終わりの比（S0 側の構成に重み付け） |')
    L.append('|---|---|---|')
    for s in SEEDS:
        g = d[d.seed == s]
        g = g.assign(key=g.venue.astype(str) + '_' + g.dband.astype(str))
        a, b = g[g.first_point], g[~g.first_point]
        w = a.key.value_counts(normalize=True)
        bw = b[b.key.isin(w.index)]
        if len(bw):
            share_b = bw.key.value_counts(normalize=True)
            wt = bw.key.map(lambda k: w[k] / share_b[k]).to_numpy(float)
            rb = wmedian(bw.L_sim, wt) / wmedian(bw.L_obs, wt)
        else:
            rb = np.nan
        L.append(f'| {s} | {fmt(ratio(a))}（{len(a)}） | {fmt(rb)}（{len(bw)}） |')
    return '\n'.join(L)



# ------------------------------------------------------------------------------------------------ 事後の確認（事前登録の外）
def posthoc_obs_by_month():
    """実測の L_obs（c2・c4、診断と同じ 80% 位置・記号の馬身・8 割以上通過）を 2020〜2025 の全レースで月別に出す。
    sim を使わないので、窓の差が季節の繰り返しか、2025 年秋だけの段差（記録の変化など）かを切り分けられる。"""
    import obs_model as om
    r4 = pd.read_pickle(cc.OUT4 / 'runs.pkl')
    r4 = r4[(r4.date >= '20200101') & (r4.date <= '20251231')]
    races = pd.read_pickle(cc.OUT4 / 'races.pkl')
    out = []
    for c in (2, 4):
        cols = [f'c{c}_{om.SEP_COL[s]}' for s in om.SEPS]
        x = r4[['RACE_CODE', 'date'] + cols].copy()
        cnt = x[cols].to_numpy(float)
        ok = ~np.isnan(cnt).any(1)
        x['len'] = np.nan
        x.loc[ok, 'len'] = om.symbols_to_lengths(cnt[ok])
        n = r4.groupby('RACE_CODE').size()
        for code, g in x.groupby('RACE_CODE'):
            N = int(n[code])
            v = np.sort(g.len.dropna().to_numpy())
            if len(v) < 0.8 * N:
                continue
            k80 = int(np.ceil(0.8 * N)) - 1
            out.append({'race': code, 'corner': c, 'n': N, 'L_obs': float(v[min(k80, len(v) - 1)])})
    d = pd.DataFrame(out)
    d['year'] = d.race.str[:4].astype(int)
    d['month'] = d.race.str[4:6].astype(int)
    d['venue'] = races.venue.reindex(d.race).to_numpy()
    d.to_pickle(OUT / 'posthoc_obs_by_month.pkl')
    return d


def posthoc_block():
    """事後の表：実測の L_obs の年 × 期間（sim を使わない）と、気温（JMA、発走前の正時）の帯。"""
    d = posthoc_obs_by_month()
    d['win'] = pd.cut(d.month, [0, 5, 8, 12], labels=['1-5 月', '6-8 月（sel と同じ月）', '9-12 月（rep と同じ月）'])
    L = ['## 事後の確認（事前登録の外）\n',
         '### 実測の隊列長の季節（2020〜2025 の全レース、sim を使わない）\n',
         'L_obs は診断と同じ（80% 位置、記号の馬身、8 割以上が通過したレース）。値は中央値（馬身）、括弧はレース数。\n',
         '| 年 | 2 角 1-5 月 | 2 角 6-8 月 | 2 角 9-12 月 | 2 角 9-12/6-8 | 4 角 1-5 月 | 4 角 6-8 月 | 4 角 9-12 月 | 4 角 9-12/6-8 |',
         '|---|---|---|---|---|---|---|---|---|']
    for y, g in d.groupby('year'):
        cells = []
        for c in (2, 4):
            m = {w: gg.L_obs for w, gg in g[g.corner == c].groupby('win', observed=True)}
            vals = [m[w].median() for w in d.win.cat.categories]
            cells += [f'{v:.2f}（{len(m[w])}）' for v, w in zip(vals, d.win.cat.categories)] + [f'{vals[2] / vals[1]:.3f}']
        L.append(f'| {y} | ' + ' | '.join(cells) + ' |')
    L.append('\n月別（中央値、馬身）：\n')
    for c in (2, 4):
        t = d[d.corner == c].pivot_table(index='year', columns='month', values='L_obs', aggfunc='median')
        L.append(f'**{c} 角**\n')
        L.append('| 年 | ' + ' | '.join(f'{m} 月' for m in t.columns) + ' |')
        L.append('|---|' + '---|' * len(t.columns))
        for y, r in t.iterrows():
            L.append(f'| {y} | ' + ' | '.join(f'{v:.2f}' for v in r) + ' |')
        L.append('')
    w = pd.read_csv(cc.ROOT / 'data' / 'external' / 'jma-weather' / 'races.csv', dtype={'RACE_CODE': str}).set_index('RACE_CODE')
    d['temp'] = w.prev_temp_c.reindex(d.race).to_numpy()
    d['tb'] = pd.cut(d.temp, [-50, 10, 20, 25, 28, 50], labels=['≤10℃', '10-20', '20-25', '25-28', '>28℃'])
    L.append('### 気温の帯（JMA、発走前の正時 prev_temp_c、2020〜2025）\n')
    L.append('| 角 | ' + ' | '.join(d.tb.cat.categories) + ' |')
    L.append('|---|' + '---|' * len(d.tb.cat.categories))
    for c in (2, 4):
        g = d[d.corner == c].groupby('tb', observed=True).L_obs
        L.append(f'| {c} 角 | ' + ' | '.join(f'{m:.2f}（{n}）' for m, n in zip(g.median(), g.size())) + ' |')
    L.append('\n同じ月の中で気温を 3 分位に分けた平均（4 角、馬身）：\n')
    x = d[d.corner == 4].copy()
    x['tq'] = x.groupby('month').temp.transform(lambda s: pd.qcut(s, 3, labels=False, duplicates='drop'))
    t = x.pivot_table(index='month', columns='tq', values='L_obs', aggfunc='mean')
    L.append('| 月 | 低 | 中 | 高 |')
    L.append('|---|---|---|---|')
    for m, r in t.iterrows():
        L.append(f'| {m} | ' + ' | '.join(f'{v:.2f}' for v in r) + ' |')
    return '\n'.join(L)


if __name__ == '__main__':
    print(json.dumps(run()['cover'], ensure_ascii=False))
