"""v4 B4：コース形状の効果の実測（docs/race-simulator-v4-design.md 8.4、登録 outputs/v4/b_prereg.json の B4_course_shape）。

  python -I scripts/v4/course_shape.py     -> outputs/v4/b4_course_shape.json

物理層に入れる前に、8.4 の 2 つの交差が実測されるかを見る。定義は登録のとおり（結果を見て変えない）。
  1. コーナー × 馬体重：transitions.pkl の S1・S2（date < 20250601、bw_prior_imputed 偽、seg_max_curv あり）。残差 e = d_gap − 公開系 A1 の
     full fit（a1_fit_S1_full.pt、a1_fit_S2_full.pt。alpha・beta・gamma を含む）の事後平均の予測。予測は policy_signal.make_design / predict を
     そのまま使う（再学習しない）。モデル (i) プールの OLS e ~ 1 + curv + bw_c + curv×bw_c、(ii) 馬の固定効果 e ~ curv + curv×bw_c。
     curv = seg_max_curv、bw_c = (bw_prior − 480)/50。馬単位のブロックブートストラップ 2,000 回、シード 42 と 7。
  2. 坂 × パワー：date < 20250601 で高低が取得済みの（場・コース）のレース。up600 = 最後の 600m の上りの合計（10m 刻みの正の高さの差の和）/ 600。
     走：通常の完走で last3 と t600 があり bw_prior が補完でないもの（figure_pre が欠損の走は除く）。e = レース固定効果つきの
     last3 ~ gap600 + figure_pre の残差。モデル (i) e ~ 1 + bw_c + up600×bw_c、(ii) 馬の固定効果 e ~ up600×bw_c。
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import policy_signal as ps  # noqa: E402
import elevation as el  # noqa: E402
import courses as cs  # noqa: E402

OUT = ps.OUT
FIT_END = '20250601'
SEEDS = (42, 7)
B = 2000
CHUNK = 200
BW_REF, BW_SCALE = 480.0, 50.0
PRED_DRAWS, PRED_SEED = 400, 0       # 事後平均の予測に使う事後サンプル数（固定。結果を見て変えない）
LOG = OUT / 'logs' / 'b4_course_shape.log'


def log(*a):
    s = ' '.join(str(x) for x in a)
    print(s, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(s + '\n')


# ------------------------------------------------------------------------------------------------ 馬単位のブロックブートストラップ
def horse_stats(X, y, groups, fe):
    """馬ごとの十分統計（XtX、Xty）。fe 真なら馬内の平均を引く（固定効果）。"""
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    codes, uniq = pd.factorize(groups)
    H, p = len(uniq), X.shape[1]
    if fe:
        n = np.bincount(codes, minlength=H).astype(float)
        X = X - np.stack([np.bincount(codes, weights=X[:, j], minlength=H) for j in range(p)], 1)[codes] / n[codes, None]
        y = y - np.bincount(codes, weights=y, minlength=H)[codes] / n[codes]
    xtx = np.zeros((H, p, p))
    xty = np.zeros((H, p))
    for a in range(p):
        xty[:, a] = np.bincount(codes, weights=X[:, a] * y, minlength=H)
        for b in range(a, p):
            xtx[:, a, b] = xtx[:, b, a] = np.bincount(codes, weights=X[:, a] * X[:, b], minlength=H)
    return xtx, xty


def ols_from_stats(xtx, xty, w=None):
    A = xtx.sum(0) if w is None else np.tensordot(w, xtx, axes=(-1, 0))
    b = xty.sum(0) if w is None else w @ xty
    return np.linalg.solve(A, b[..., None])[..., 0]


def block_bootstrap(xtx, xty, seed):
    """horse をブロックとする 2,000 回の復元抽出。各回の係数（B, p）。"""
    H, p = xty.shape
    rng = np.random.default_rng(seed)
    out = np.empty((B, p))
    flat = xtx.reshape(H, p * p)
    for i in range(0, B, CHUNK):
        m = min(CHUNK, B - i)
        w = rng.multinomial(H, np.full(H, 1.0 / H), size=m).astype(float)
        A = (w @ flat).reshape(m, p, p)
        b = w @ xty
        out[i:i + m] = np.linalg.solve(A, b[..., None])[..., 0]
    return out


def fit_model(X, y, groups, fe, names, ref_names=None):
    """点推定と、シードごとの 95% 区間（パーセンタイル）。"""
    xtx, xty = horse_stats(X, y, groups, fe)
    beta = ols_from_stats(xtx, xty)
    res = {'n_rows': int(len(y)), 'n_horses': int(len(xty)), 'coef': dict(zip(names, map(float, beta))), 'seeds': {}}
    if fe:   # 固定効果の自由度：1 走しかない馬は係数に寄与しない
        n = pd.Series(groups).value_counts()
        res['n_horses_with_2plus_rows'] = int((n >= 2).sum())
        res['n_rows_in_horses_with_2plus_rows'] = int(n[n >= 2].sum())
    for s in SEEDS:
        bs = block_bootstrap(xtx, xty, s)
        res['seeds'][str(s)] = {nm: {'lo': float(np.percentile(bs[:, j], 2.5)), 'hi': float(np.percentile(bs[:, j], 97.5)),
                                     'boot_sd': float(bs[:, j].std(ddof=1)), 'boot_mean': float(bs[:, j].mean())} for j, nm in enumerate(names)}
    return res


def rule_outcome(model, name, sign):
    """登録の measured_if：仮説の符号で、95% 区間が両方のシードで 0 を含まない。"""
    c = model['coef'][name]
    ok_sign = (c > 0) if sign > 0 else (c < 0)
    ex = {}
    for s, d in model['seeds'].items():
        i = d[name]
        ex[s] = (i['lo'] > 0) if sign > 0 else (i['hi'] < 0)
    return {'term': name, 'hypothesised_sign': '+' if sign > 0 else '-', 'point_estimate': c, 'sign_matches': bool(ok_sign),
            'interval_excludes_zero_in_hypothesised_direction_by_seed': ex, 'measured': bool(ok_sign and all(ex.values()))}


# ------------------------------------------------------------------------------------------------ 1. コーナー × 馬体重
def corner_residuals(cls):
    t, meta = ps.load_table(cls)
    z = ps.load_fit(OUT / f'a1_fit_{cls}_full.pt')
    f = z['fit']
    ids = (f['jockeys'], f['horses'])
    assert ids == ps.build_ids(t), 'full fit ids differ from the rows before FIT_END'
    D = ps.make_design(t, z['scales'], ids)
    mu = ps.predict(f, D, S=PRED_DRAWS, seed=PRED_SEED)
    t = t.assign(pred=mu, e=t.d_gap.to_numpy(float) - mu)
    n_all = len(t)
    keep = (~t.bw_prior_imputed.astype(bool)) & t.seg_max_curv.notna() & t.bw_prior.notna()
    out = t[keep].copy()
    out['curv'] = out.seg_max_curv.astype(float)
    out['bw_c'] = (out.bw_prior.astype(float) - BW_REF) / BW_SCALE
    return out, {'rows_before_filter': int(n_all), 'rows_used': int(keep.sum()), 'dropped_bw_imputed': int(t.bw_prior_imputed.astype(bool).sum()),
                 'dropped_curv_missing': int(t.seg_max_curv.isna().sum()), 'fit_rows_in_full_fit': int(f['N']),
                 'resid_sd_all_rows': float(t.e.std()), 'resid_mean_all_rows': float(t.e.mean()),
                 'pred_draws': PRED_DRAWS, 'pred_seed': PRED_SEED}


def part1():
    log('== part 1: corner x body weight')
    res = {'definition': 'e = d_gap - posterior mean of the public A1 full fit (alpha, beta, gamma incl.); curv = seg_max_curv (1/m); bw_c = (bw_prior-480)/50'}
    tabs, info = {}, {}
    for cls in ('S1', 'S2'):
        t0 = time.time()
        tabs[cls], info[cls] = corner_residuals(cls)
        log(cls, info[cls], f'{time.time() - t0:.0f}s')
    tabs['S1+S2'] = pd.concat([tabs['S1'], tabs['S2']], ignore_index=True)
    res['residual_info'] = info
    res['sets'] = {}
    for key, d in tabs.items():
        X1 = np.column_stack([np.ones(len(d)), d.curv, d.bw_c, d.curv * d.bw_c])
        X2 = np.column_stack([d.curv, d.curv * d.bw_c])
        g = d.horse.astype(str).to_numpy()
        e = d.e.to_numpy(float)
        r = {'rows': int(len(d)), 'horses': int(d.horse.nunique()), 'races': int(d.RACE_CODE.nunique()),
             'mean_curv': float(d.curv.mean()), 'sd_curv': float(d.curv.std()), 'min_curv': float(d.curv.min()), 'max_curv': float(d.curv.max()),
             'bw_prior_mean': float(d.bw_prior.mean()), 'bw_prior_sd': float(d.bw_prior.std()),
             'bw_prior_quantiles_5_25_50_75_95': np.percentile(d.bw_prior, [5, 25, 50, 75, 95]).tolist(),
             'bw_c_sd': float(d.bw_c.std()), 'e_mean': float(e.mean()), 'e_sd': float(e.std()),
             'corr_curv_bw': float(np.corrcoef(d.curv, d.bw_c)[0, 1]), 'distinct_curv_values': int(d.curv.round(7).nunique())}
        r['model_i_pooled'] = fit_model(X1, e, g, False, ['intercept', 'curv', 'bw_c', 'curv_x_bw_c'])
        r['model_ii_horse_fe'] = fit_model(X2, e, g, True, ['curv', 'curv_x_bw_c'])
        # 参考：交差項の係数 × curv の SD × bw_c の SD（秒、gap の差）
        for m in ('model_i_pooled', 'model_ii_horse_fe'):
            r[m]['effect_of_curv_x_bw_c_per_1sd_each_s'] = r[m]['coef']['curv_x_bw_c'] * r['sd_curv'] * r['bw_c_sd']
        r['rule_model_ii_curv_x_bw_c'] = rule_outcome(r['model_ii_horse_fe'], 'curv_x_bw_c', +1)
        r['rule_model_i_curv_x_bw_c_for_reference'] = rule_outcome(r['model_i_pooled'], 'curv_x_bw_c', +1)
        res['sets'][key] = r
        log(key, json.dumps({k: r[k] for k in ('rows', 'horses', 'model_i_pooled', 'model_ii_horse_fe', 'rule_model_ii_curv_x_bw_c')}, ensure_ascii=False))
    ru = res['sets']['S1+S2']['rule_model_ii_curv_x_bw_c']
    res['decision'] = {'rule': 'model (ii) on S1+S2: positive sign and 95% interval excluding 0 in both seeds', 'measured': ru['measured'],
                       'b': 'calibrated' if ru['measured'] else 'start at 0 (b = 0)', 'outcome': 'calibrate' if ru['measured'] else 'start at 0'}
    return res


# ------------------------------------------------------------------------------------------------ 2. 坂 × パワー
def up600_of(venue, kind, D):
    x = D - 600.0 + 10.0 * np.arange(61)
    h = el.heights(venue, kind, D, x)
    d = np.diff(h)
    return float(np.sum(np.clip(d, 0, None)) / 600.0), float(np.sum(np.clip(d, 0, None))), float(h[-1] - h[0])


def part2():
    log('== part 2: slope x power')
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    fig = pd.read_pickle(OUT / 'figure.pkl')
    fa = {'fit_end': fig.attrs.get('fit_end'), 'max_source_date': str(fig.attrs.get('max_source_date'))}
    assert not fig.duplicated(['RACE_CODE', 'UMABAN']).any()
    pre = races[races.date < FIT_END].copy()
    pre['k'] = [cs.kind_of(v, t) for v, t in zip(pre.venue, pre.track)]
    pre['kind_matches_races_kind'] = (pre.k == pre.kind)
    avail = np.array([(k != 'straight') and el.available(v, k) for v, k in zip(pre.venue, pre.k)])
    pre['avail'] = avail
    pre['straight'] = pre.k == 'straight'
    up = {}
    ups = []
    for code, r in pre[pre.avail].iterrows():
        u, climb, net = up600_of(r.venue, r.k, float(r.distance))
        ups.append((code, u, climb, net))
    ups = pd.DataFrame(ups, columns=['RACE_CODE', 'up600', 'climb_m', 'net_m']).set_index('RACE_CODE')
    pre = pre.join(ups)
    # 走の選別
    r0 = runs[runs.RACE_CODE.isin(pre.index)].copy()
    cnt = {'races_before_fit_end': int(len(pre)), 'races_straight_course': int(pre.straight.sum()),
           'races_not_acquired_nonstraight': int(((~pre.avail) & (~pre.straight)).sum()),
           'races_not_acquired_total_incl_straight': int((~pre.avail).sum()), 'races_with_elevation': int(pre.avail.sum()),
           'runs_before_fit_end': int(len(r0))}
    r0 = r0[r0.RACE_CODE.map(pre.avail).astype(bool)]
    cnt['runs_in_races_with_elevation'] = int(len(r0))
    steps = {}
    m = r0.normal.astype(bool) & r0.fin.notna()
    steps['not_normal_finisher'] = int((~m).sum())
    r1 = r0[m]
    m = r1.last3.notna() & r1.t600.notna()
    steps['missing_last3_or_t600'] = int((~m).sum())
    r1 = r1[m]
    m = ~r1.bw_prior_imputed.astype(bool) & r1.bw_prior.notna()
    steps['bw_prior_imputed_or_missing'] = int((~m).sum())
    r1 = r1[m]
    r1 = r1.merge(fig[['RACE_CODE', 'UMABAN', 'figure_pre_p_public']], on=['RACE_CODE', 'UMABAN'], how='left')
    m = r1.figure_pre_p_public.notna()
    steps['figure_pre_missing'] = int((~m).sum())
    steps['figure_pre_missing_share'] = float((~m).mean())
    r1 = r1[m]
    n_in_race = r1.groupby('RACE_CODE').UMABAN.transform('size')
    steps['races_with_fewer_than_2_runs_dropped_rows'] = int((n_in_race < 2).sum())
    r1 = r1[n_in_race >= 2].copy()
    cnt['run_selection_steps'] = steps
    cnt['runs_used'] = int(len(r1))
    log(json.dumps(cnt, ensure_ascii=False))
    r1['gap600'] = r1.t600 - r1.groupby('RACE_CODE').t600.transform('min')
    r1['fig'] = r1.figure_pre_p_public.astype(float)
    # レース固定効果つき OLS（レース内の平均を引く）
    g = r1.RACE_CODE.to_numpy()
    cd, _ = pd.factorize(g)
    n = np.bincount(cd).astype(float)

    def dm(v):
        v = np.asarray(v, float)
        return v - (np.bincount(cd, weights=v) / n)[cd]
    Xr = np.column_stack([dm(r1.gap600), dm(r1.fig)])
    yr = dm(r1.last3)
    beta, *_ = np.linalg.lstsq(Xr, yr, rcond=None)
    r1['e'] = yr - Xr @ beta
    first = {'last3_on_gap600_figure_pre_race_fe': {'gap600': float(beta[0]), 'figure_pre': float(beta[1])},
             'race_fe_r2_within': float(1 - (r1.e ** 2).sum() / (yr ** 2).sum()), 'e_sd': float(r1.e.std())}
    r1 = r1.join(pre[['up600', 'venue', 'k']], on='RACE_CODE')
    r1['bw_c'] = (r1.bw_prior.astype(float) - BW_REF) / BW_SCALE
    r1['x'] = r1.up600 * r1.bw_c
    hs = r1.horse.astype(str).to_numpy()
    e = r1.e.to_numpy(float)
    res = {'definition': 'e = residual of within-race OLS last3 ~ gap600 + figure_pre_p_public (race fixed effects); up600 = positive height steps over the last 600 m on a 10 m grid / 600',
           'counts': cnt, 'first_stage': first, 'figure_attrs': fa}
    r = {'rows': int(len(r1)), 'horses': int(r1.horse.nunique()), 'races': int(r1.RACE_CODE.nunique()),
         'up600_mean_over_runs': float(r1.up600.mean()), 'up600_sd_over_runs': float(r1.up600.std()),
         'bw_prior_mean': float(r1.bw_prior.mean()), 'bw_prior_sd': float(r1.bw_prior.std()),
         'bw_prior_quantiles_5_25_50_75_95': np.percentile(r1.bw_prior, [5, 25, 50, 75, 95]).tolist(), 'bw_c_sd': float(r1.bw_c.std()),
         'corr_up600_bw_c': float(np.corrcoef(r1.up600, r1.bw_c)[0, 1])}
    X1 = np.column_stack([np.ones(len(r1)), r1.bw_c, r1.x])
    X2 = r1.x.to_numpy(float)[:, None]
    r['model_i_pooled'] = fit_model(X1, e, hs, False, ['intercept', 'bw_c', 'up600_x_bw_c'])
    r['model_ii_horse_fe'] = fit_model(X2, e, hs, True, ['up600_x_bw_c'])
    sd_up = float(r1.up600.std())
    for mm in ('model_i_pooled', 'model_ii_horse_fe'):
        r[mm]['effect_of_up600_x_bw_c_per_1sd_each_s'] = r[mm]['coef']['up600_x_bw_c'] * sd_up * r['bw_c_sd']
    r['rule_model_ii'] = rule_outcome(r['model_ii_horse_fe'], 'up600_x_bw_c', -1)
    r['rule_model_i_for_reference'] = rule_outcome(r['model_i_pooled'], 'up600_x_bw_c', -1)
    res['slope_x_power'] = r
    log(json.dumps({k: r[k] for k in ('rows', 'horses', 'races', 'model_i_pooled', 'model_ii_horse_fe', 'rule_model_ii')}, ensure_ascii=False))
    ru = r['rule_model_ii']
    res['decision'] = {'rule': 'model (ii): negative sign and 95% interval excluding 0 in both seeds', 'measured': ru['measured'],
                       'beta_w': 'calibrated' if ru['measured'] else 'start at 0 (beta_w = 0, log p_i = 0)', 'outcome': 'calibrate' if ru['measured'] else 'start at 0'}
    # (場・コース) の表
    tab = []
    for (v, k), d in pre.groupby(['venue', 'k']):
        a = bool(k != 'straight' and el.available(v, k))
        row = {'venue': f'{int(v):02d}', 'venue_name': cs.SPECS[f'{int(v):02d}']['name'], 'kind': k, 'available': a, 'status': 'available' if a else ('straight (excluded)' if k == 'straight' else 'not acquired'),
               'races_before_fit_end': int(len(d)), 'races_with_runs_in_B4': int(d.index.isin(r1.RACE_CODE).sum()), 'runs_used': int(((r1.venue == v) & (r1.k == k)).sum())}
        if a:
            row.update({'up600_mean': float(d.up600.mean()), 'up600_min': float(d.up600.min()), 'up600_max': float(d.up600.max()),
                        'climb_last600_m': float(d.climb_m.mean()), 'net_height_change_last600_m': float(d.net_m.mean())})
        tab.append(row)
    res['up600_by_venue_kind'] = tab
    res['kind_check'] = {'races_where_cs_kind_of_differs_from_races_kind': int((~pre.kind_matches_races_kind).sum())}
    return res


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    LOG.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tr_meta = ps.load_table('S1')[1]
    p1 = part1()
    p2 = part2()
    doc = {'fit_end': FIT_END, 'max_source_date': tr_meta.get('max_source_date'), 'registration': 'outputs/v4/b_prereg.json B4_course_shape',
           'seeds': list(SEEDS), 'bootstrap_resamples': B, 'bootstrap': 'horse-level block (resample horses with replacement; within-horse demeaning for fixed effects done once, per-horse sufficient statistics); 95% percentile interval',
           'corner_x_bodyweight': p1, 'slope_x_power': p2['slope_x_power'], 'slope_x_power_counts': p2['counts'], 'slope_x_power_first_stage': p2['first_stage'],
           'slope_x_power_decision': p2['decision'], 'up600_by_venue_kind': p2['up600_by_venue_kind'], 'kind_check': p2['kind_check'], 'figure_attrs': p2['figure_attrs'],
           'gi_per_horse_laps': 'reference 3 of 8.4 is not run: the per-horse GI laps are a separate track not yet acquired (recorded, not run)',
           'seconds': round(time.time() - t0, 1)}
    (OUT / 'b4_course_shape.json').write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    log('done', doc['seconds'])


if __name__ == '__main__':
    main()
