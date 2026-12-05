"""v4 フェーズ C の確認：シミュレーションとしての破綻の有無（完了の条件）、選定期間での分布の較正の材料、v2.0 との比較（記録）。

  python -I scripts/v4/c_eval.py sanity  --name sim_sel_s42            -> outputs/v4/c/sanity_<name>.json
  python -I scripts/v4/c_eval.py compare --window rep [--tag ...]      -> outputs/v4/c/compare_<window><tag>.json（両シード）

compare は v3 の scripts/v3/evaluate.py（exp/v3-s4-perrun b8ec400）の table と同じ物差し・同じ対応付き（レースと馬番で対にする
RaceTable、2,000 回のレース単位ブートストラップ）で、v2.0 の基準は v3 が保存した outputs/v3/v20_<window>_seed<seed>.pkl（v2.0 の
公開手順、sel は 2025-06-01 前・rep は 2025-09-01 前の学習。rep は v1.6 の 273 レース）。v4 の点は公開と同じ medoid の 1 本。
角の馬身は両者とも記号の馬身（v4 は B5：秒 → 記号（最も近い幅）→ 馬身）、実測は通過順表記の記号の馬身（outputs/v3/runs.pkl の g<c>）。
D-1 の先頭馬：v4 はサンプルの「最初の観測点で先頭」の割合、v2.0 は最初の角の予想順位の温度つきソフトマックス（温度は選定期間の
v2.0 で 1 つ合わせる、F-25）。両者とも下限 1e-3 で正規化し直す。先頭馬の集合は最初の角で順位 1 の馬（併走の先頭は全員）。
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402
import eval_standard as es  # noqa: E402
import obs_model as om  # noqa: E402

OUT3 = cc.ROOT / 'outputs' / 'v3'
SEPS = om.SEPS
FLOOR = 1e-3


def actual_runs():
    a = pd.read_pickle(OUT3 / 'runs.pkl')
    return a.set_index(['RACE_CODE', 'UMABAN'])


def v4_runs():
    r = pd.read_pickle(cc.OUT4 / 'runs.pkl')
    return r


def actual_lengths(r4, code, c):
    """実測の角の馬身（B5 と同じ記号 → 馬身、JRA の帯の中央）。通過していない馬は NaN。"""
    x = r4[r4.RACE_CODE == code]
    cnt = x[[f'c{c}_{om.SEP_COL[s]}' for s in SEPS]].to_numpy(float)
    return pd.Series(om.symbols_to_lengths(cnt), index=x.UMABAN.astype(int).to_numpy())


# ------------------------------------------------------------------------------------------------ 完了の条件：破綻の確認
def sanity(name):
    v = pd.read_pickle(cc.OUT / f'{name}.pkl')
    dist = pd.read_pickle(cc.OUT / f'{name}_dist.pkl')
    out = sanity_from(v, dist, v4_runs(), pd.read_pickle(cc.OUT4 / 'races.pkl'))
    out['name'] = name
    p = cc.OUT / f'sanity_{name}.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    return out


def sanity_from(v, dist, r4, races, quick=False):
    """走りとしての確認は 1 本の走り（medoid）の値で行う（T・last3 は点予想の中央値なので、走りの形の確認には使わない）。"""
    r4i = r4.set_index(['RACE_CODE', 'UMABAN'])
    if 'T_medoid' in v:
        v = v.assign(T=v.T_medoid, last3=v.last3_medoid)
    out = {'races': int(v.RACE_CODE.nunique()), 'horses': int(len(v))}
    # 1. 値の範囲（NaN・負の秒差・ありえない上がりと 200m の速さ）
    out['nan_rows'] = int(v[['T', 'last3'] + [c for c in v if c.startswith('ct')]].isna().all(axis=1).sum())
    out['negative_gap'] = int((v[[c for c in v if c.startswith('ct')]] < -1e-9).sum().sum())
    q = lambda s: {k: float(x) for k, x in zip(('min', 'p01', 'p50', 'p99', 'max'), np.nanquantile(s, [0, .01, .5, .99, 1]))}  # noqa: E731
    act = r4i.reindex(pd.MultiIndex.from_arrays([v.RACE_CODE, v.UMABAN]))
    ok = act.normal.fillna(False).to_numpy(bool)
    out['last3'] = {'sim': q(v.last3), 'actual_normal': q(act.last3[ok])}
    out['finish_speed_mps'] = {'sim': q(races.distance.reindex(v.RACE_CODE).to_numpy() / v['T'].to_numpy()),
                               'actual_normal': q((races.distance.reindex(v.RACE_CODE).to_numpy() / act.soha.to_numpy())[ok])}
    # 2. 隊列の長さ（R1・B-3 の定義）：80% 位置（順位 ⌈0.8n⌉）の馬の先頭からの馬身、角ごとのレースの中央値。sim は medoid と全サンプルの中央値
    rows = []
    for code, g in v.groupby('RACE_CODE'):
        n = len(g)
        k80 = int(np.ceil(0.8 * n)) - 1
        for c in (1, 2, 3, 4):
            if f'gl{c}' not in g or g[f'gl{c}'].isna().all():
                continue
            al = actual_lengths(r4, code, c)
            al = al[al.index.isin(g.UMABAN)].dropna()
            if len(al) < n * 0.8:
                continue
            rows.append({'race': code, 'corner': c, 'sim_medoid': float(np.sort(g[f'gl{c}'])[k80]), 'sim_samples': float(dist[code]['gl80'].get(c, np.nan)),
                         'actual': float(np.sort(al.to_numpy())[min(k80, len(al) - 1)]), 'sim_last': float(g[f'gl{c}'].max()),
                         'actual_last': float(al.max())})
    f = pd.DataFrame(rows)
    out['formation80'] = {int(c): {'races': int(len(g)), 'actual_median': float(g.actual.median()), 'medoid_median': float(g.sim_medoid.median()),
                                   'samples_median': float(g.sim_samples.median()), 'ratio_medoid': float(g.sim_medoid.median() / g.actual.median()),
                                   'ratio_samples': float(g.sim_samples.median() / g.actual.median()),
                                   'actual_p90': float(g.actual.quantile(.9)), 'medoid_p90': float(g.sim_medoid.quantile(.9)),
                                   'last_actual_median': float(g.actual_last.median()), 'last_medoid_median': float(g.sim_last.median())}
                          for c, g in f.groupby('corner')}
    # 3. ゴールの広がり：勝ち馬から最後の馬・80% 位置の馬までの秒
    fs = []
    for code, g in v.groupby('RACE_CODE'):
        a = act.loc[pd.MultiIndex.from_arrays([g.RACE_CODE, g.UMABAN])]
        okg = a.normal.fillna(False).to_numpy(bool) & a.finish_gap.notna().to_numpy()
        if okg.sum() < 5:
            continue
        T = g['T'].to_numpy()[okg]
        fg = a.finish_gap.to_numpy()[okg]
        k80 = int(np.ceil(0.8 * len(T))) - 1
        fs.append({'sim80': float(np.sort(T - T.min())[k80]), 'act80': float(np.sort(fg)[k80]), 'simlast': float(T.max() - T.min()), 'actlast': float(fg.max())})
    fs = pd.DataFrame(fs)
    out['finish_spread_s'] = {k: float(fs[k].median()) for k in fs}
    # 4. ペース（D-3 の記録）：P（600m 地点の先頭の時計 − 標準）の分布と実測との相関
    import simulator as sm
    pm_ = sm.PaceModel.__new__(sm.PaceModel)
    import transitions as tr
    pm_.norms = tr.mark_norms(races, '20250601')
    pa, ps_ = [], []
    for code in dist:
        r = races.loc[code]
        std = pm_._std(r)
        if std is None or not isinstance(r.lead, np.ndarray) or len(std) != len(r.lead):
            continue
        D = float(r.distance)
        pa.append(sm.time_at(np.asarray(r.lead, float), D, 600.0) - sm.time_at(std, D, 600.0))
        ps_.append(float(np.median(dist[code]['P'])))
    pa, ps_ = np.array(pa), np.array(ps_)
    out['pace'] = {'races': int(len(pa)), 'actual_sd': float(np.nanstd(pa)), 'sim_median_sd': float(np.std(ps_)),
                   'corr': float(np.corrcoef(pa, ps_)[0, 1]), 'mae': float(np.nanmean(np.abs(pa - ps_)))}
    # 5. 範囲の被覆（D-4）：角の順位の 25〜75% 点、上がりの 25〜75% 点
    cov = {}
    for code, dd in dist.items():
        nums = dd['nums']
        a = act.reindex(pd.MultiIndex.from_arrays([[code] * len(nums), nums]))
        for c, rq in dd['summary']['rankQ'].items():
            o = r4i.reindex(pd.MultiIndex.from_arrays([[code] * len(nums), nums]))[f'c{c}_order'].to_numpy() + 1
            m = ~np.isnan(o)
            hit = (o >= np.round(rq[0]) - 1e-9) & (o <= np.round(rq[2]) + 1e-9)
            cov.setdefault(f'r{c}', []).extend(hit[m].tolist())
        l3 = a.last3.to_numpy()
        lq = dd['summary']['last3Q']
        m = a.normal.fillna(False).to_numpy(bool) & ~np.isnan(l3)
        cov.setdefault('last3', []).extend(((l3 >= lq[0]) & (l3 <= lq[2]))[m].tolist())
    out['coverage_raw_q25_q75'] = {k: float(np.mean(x)) for k, x in cov.items()}
    # 6. M2（D-6）：前 3 分の 1 と後ろ 3 分の 1 の上がりの差のペースへの傾き（v3 check_m2 の定義、位置は最後の角）
    out['m2'] = m2(v, dist, act, races)
    return out


def front_back(pos, l3):
    ok = ~(np.isnan(pos) | np.isnan(l3))
    pos, l3 = pos[ok], l3[ok]
    if len(pos) < 6:
        return np.nan
    share = np.argsort(np.argsort(pos)) / (len(pos) - 1)
    rel = l3 - np.median(l3)
    f, b = rel[share <= 1 / 3], rel[share >= 2 / 3]
    return float(f.mean() - b.mean()) if len(f) and len(b) else np.nan


def m2(v, dist, act, races):
    import simulator as sm
    import transitions as tr
    pm_ = sm.PaceModel.__new__(sm.PaceModel)
    pm_.norms = tr.mark_norms(races, '20250601')
    rows = []
    for code, g in v.groupby('RACE_CODE'):
        r = races.loc[code]
        std = pm_._std(r)
        if std is None or not isinstance(r.lead, np.ndarray) or len(std) != len(r.lead) or r.kind == 'straight':
            continue
        D = float(r.distance)
        a = act.loc[pd.MultiIndex.from_arrays([g.RACE_CODE, g.UMABAN])]
        ok = (a.normal.fillna(False) & a.last3.notna()).to_numpy()
        msk = lambda x: np.where(ok, x, np.nan)  # noqa: E731
        cl = [c for c in (4, 3) if f'ct{c}' in g and g[f'ct{c}'].notna().all()]
        if not cl:
            continue
        apos = a.r4.fillna(a.r3).to_numpy()
        rows.append({'pace_actual': sm.time_at(np.asarray(r.lead, float), D, 600.0) - sm.time_at(std, D, 600.0),
                     'fb_actual': front_back(msk(apos), msk(a.last3.to_numpy())),
                     'pace_sim': float(g.lead600.iloc[0]) - sm.time_at(std, D, 600.0),
                     'fb_sim': front_back(msk(g[f'ct{cl[0]}'].to_numpy()), msk(g.last3.to_numpy()))})
    t = pd.DataFrame(rows)
    out = {}
    for k in ('actual', 'sim'):
        ok = t[[f'pace_{k}', f'fb_{k}']].notna().all(axis=1)
        out[k] = {'slope': float(np.polyfit(t[f'pace_{k}'][ok], t[f'fb_{k}'][ok], 1)[0]), 'races': int(ok.sum())}
    return out


def m2_actual(races, r4, start, end):
    """実測の M2（前 3 分の 1 と後ろ 3 分の 1 の上がりの差のペースへの傾き、v3 check_m2 の定義）を [start, end) のレースで。
    位置は最後の角（4 角、無ければ 3 角）、ペースは 600m 地点の先頭の時計 − 標識ごとのコース標準（公開系）。"""
    import simulator as sm
    import transitions as tr
    pm_ = sm.PaceModel.__new__(sm.PaceModel)
    pm_.norms = tr.mark_norms(races, '20250601')
    rr = races[(races.date >= start) & (races.date < end) & races.complete & (races.kind != 'straight') & races.lead.notna()]
    g4 = r4[r4.RACE_CODE.isin(rr.index)].groupby('RACE_CODE')
    P, F = [], []
    for code, a in g4:
        r = rr.loc[code]
        std = pm_._std(r)
        if std is None or len(std) != len(r.lead):
            continue
        D = float(r.distance)
        ok = (a.normal & a.last3.notna()).to_numpy()
        pos = a.r4.fillna(a.r3).to_numpy()
        fb = front_back(np.where(ok, pos, np.nan), np.where(ok, a.last3.to_numpy(), np.nan))
        if np.isnan(fb):
            continue
        P.append(sm.time_at(np.asarray(r.lead, float), D, 600.0) - sm.time_at(std, D, 600.0))
        F.append(fb)
    P, F = np.array(P), np.array(F)
    ok = ~np.isnan(P)
    return {'slope': float(np.polyfit(P[ok], F[ok], 1)[0]), 'races': int(ok.sum()), 'start': start, 'end': end}


# ------------------------------------------------------------------------------------------------ v2.0 との比較（記録）
def lead_sets(r4, code):
    x = r4[r4.RACE_CODE == code]
    for c in (1, 2, 3, 4):
        o = x[f'c{c}_order']
        if o.notna().sum() >= len(x) * 0.8:
            gap = x[[f'c{c}_{om.SEP_COL[s]}' for s in SEPS]].to_numpy(float).sum(1)
            return c, set(x.UMABAN[(gap == 0) & o.notna()].astype(int))
    return None, set()


def renorm(p):
    p = np.maximum(np.asarray(p, float), FLOOR)
    return p / p.sum()


def v20_probs(b, c, T):
    r = b[f'rank{c}'].to_numpy(float)
    z = np.exp(-(r - r.min()) / T)
    return renorm(z / z.sum())


def fit_temperature(window, seed, r4):
    b = pd.read_pickle(OUT3 / f'v20_sel_seed{seed}.pkl')
    data = []
    for code, g in b.groupby('RACE_CODE'):
        c, L = lead_sets(r4, code)
        if c is None or c not in g.corners.iloc[0] or not L:
            continue
        data.append((g, c, np.isin(g.UMABAN.to_numpy(), list(L))))

    def nll(logT):
        return -np.mean([np.log(v20_probs(g, c, np.exp(logT))[m].sum()) for g, c, m in data])
    res = minimize_scalar(nll, bounds=(-4, 4), method='bounded')
    return float(np.exp(res.x)), len(data)


def compare(window, tag=''):
    act = actual_runs()
    r4 = v4_runs()
    out = {}
    for seed in cc.SEEDS:
        name = f'sim_{window}_s{seed}{tag}'
        if not (cc.OUT / f'{name}.pkl').exists():
            continue
        base = pd.read_pickle(OUT3 / f'v20_{window}_seed{seed}.pkl')
        v4 = pd.read_pickle(cc.OUT / f'{name}.pkl')
        dist = pd.read_pickle(cc.OUT / f'{name}_dist.pkl')
        T, ntemp = fit_temperature(window, seed, r4)
        common = sorted(set(base.RACE_CODE) & set(v4.RACE_CODE))
        tab = es.RaceTable()
        for code in common:
            b = base[base.RACE_CODE == code].set_index('UMABAN')
            v = v4[v4.RACE_CODE == code].set_index('UMABAN')
            nums = [n for n in b.index if n in v.index and (code, n) in act.index]
            if len(nums) < 3:
                continue
            a = act.loc[[(code, n) for n in nums]].reset_index(level=0, drop=True)
            normal = a.normal.to_numpy() & a.fin.notna().to_numpy()
            keys = list(nums)
            l3 = a.last3.to_numpy()
            ok3 = normal & ~np.isnan(l3)
            for s, p in (('v20', b.loc[nums, 'last3'].to_numpy()), ('v4', v.loc[nums, 'last3'].to_numpy())):
                tab.add('last3', s, code, np.where(ok3, np.abs(p - l3), np.nan), keys)
            fin = {'v20': b.loc[nums, 'finSeconds'].to_numpy(), 'v4': v.loc[nums, 'T'].to_numpy() - np.nanmin(v.loc[nums, 'T'].to_numpy())}
            gap, place = a.finish_gap.to_numpy(), a.fin.to_numpy()
            for s, p in fin.items():
                tab.add('finGap', s, code, np.where(normal & ~np.isnan(gap), np.abs(p - gap), np.nan), keys)
                if normal.sum() >= 3:
                    tab.add_value('finTau', s, code, es.kendall(p[normal], place[normal]))
                    tab.add_value('winner', s, code, float(place[normal][np.argmin(p[normal])] == 1))
            corners = b.corners.iloc[0]
            for c in corners:
                y = a[f'r{c}'].to_numpy()
                if np.isnan(y).any() or f'ct{c}' not in v or v.loc[nums, f'ct{c}'].isna().any():
                    continue
                tab.add_value(f'r{c}.tau', 'v20', code, es.kendall(b.loc[nums, f'rank{c}'].to_numpy(), y))
                tab.add_value(f'r{c}.tau', 'v4', code, es.kendall(v.loc[nums, f'ct{c}'].to_numpy(), y))
                n = len(nums)
                ya = (np.argsort(np.argsort(y, kind='stable'), kind='stable')) / max(n - 1, 1)
                for s, p in (('v20', b.loc[nums, f'rank{c}'].to_numpy()), ('v4', v.loc[nums, f'ct{c}'].to_numpy())):
                    pr = np.argsort(np.argsort(p, kind='stable'), kind='stable') / max(n - 1, 1)
                    tab.add(f'r{c}.integer', s, code, np.abs(pr - ya), keys)
                g = a[f'g{c}'].to_numpy()
                if not np.isnan(g).any():
                    tab.add(f'g{c}', 'v20', code, np.abs(b.loc[nums, f'gap{c}'].to_numpy() - g), keys)
                    tab.add(f'g{c}', 'v4', code, np.abs(v.loc[nums, f'gl{c}'].to_numpy() - g), keys)
            # D-1：最初の角の先頭馬
            c1, L = lead_sets(r4, code)
            if c1 is not None and L and c1 in corners and code in dist:
                m = np.isin(np.array(nums), list(L))
                dn = list(dist[code]['nums'])
                p4 = renorm([dist[code]['summary']['firstLeadProb'][dn.index(nn)] for nn in nums])
                p2 = v20_probs(b.loc[nums].reset_index(), c1, T)
                for s, p in (('v4', p4), ('v20', p2)):
                    tab.add_value('lead.logloss', s, code, -np.log(p[m].sum()))
                    tab.add_value('lead.hit', s, code, float(m[np.argmax(p)]))
        res = {'races': len(common), 'temperature_v20': T, 'temperature_races_sel': ntemp}
        for mtr in ['last3', 'finTau', 'finGap', 'winner', 'lead.hit', 'lead.logloss'] + [f'r{c}.{k}' for c in (1, 2, 3, 4) for k in ('tau', 'integer')] + [f'g{c}' for c in (1, 2, 3, 4)]:
            if (mtr, 'v4') not in tab.rows:
                continue
            res[mtr] = {'v20': tab.mean(mtr, 'v20'), 'v4': tab.mean(mtr, 'v4'), 'diff': tab.diff(mtr, 'v4', 'v20')}
        out[f'seed{seed}'] = res
        line = [f'{window} seed {seed} races {len(common)}']
        for mtr in ('lead.hit', 'lead.logloss', 'r1.tau', 'g1', 'g2', 'g3', 'g4', 'r4.tau', 'last3', 'finTau', 'finGap'):
            if mtr in res:
                d = res[mtr]['diff']
                line.append(f'{mtr} {res[mtr]["v20"]:.3f}->{res[mtr]["v4"]:.3f} ({d["diff"]:+.3f} [{d["lo"]:+.3f},{d["hi"]:+.3f}])')
        print('\n  '.join(line), flush=True)
    p = cc.OUT / f'compare_{window}{tag}.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['sanity', 'compare'])
    ap.add_argument('--name')
    ap.add_argument('--window', default='rep')
    ap.add_argument('--tag', default='')
    a = ap.parse_args()
    if a.cmd == 'sanity':
        print(json.dumps(sanity(a.name), ensure_ascii=False, indent=1, default=float))
    else:
        compare(a.window, a.tag)


if __name__ == '__main__':
    main()
