"""v4 B step 4（登録 outputs/v4/b_prereg.json "tau_gamma"）：馬の効果の標準偏差 tau_gamma の積率（経験ベイズ）推定。

  python -I scripts/v4/tau_gamma.py     -> outputs/v4/tau_gamma.json

A2 が tau_alpha に使った積率推定（scripts/v4/a2_eb.py の eb_from_stats の切片の部分）を、騎手の代わりに馬で行う。
残差 r = y − 状態部分（f+g+h）− 騎手の項（alpha + beta）、公開系の A1 full フィット（outputs/v4/a1_fit_S*_full.pt）の事後平均、日付 < 20250601 の行。
単位 = 騎乗（ride_id）ごとの残差の平均（1 騎乗 = 1 単位、n = 1）、グループ = 馬。
主の値（primary）は登録の文面どおり：クリップなし、s2 = 単位の残差の二乗の平均（a2_eb.py の s2 の定義と同じ形）。
参考に、クリップあり（A2 の sigma_hat * t_nu_hat(0.995)）、馬内の分散から作る s2（s2_within）も記録する（どちらも判定には使わない）。
Phase C は区分ごとに min(A1 の平均場 SVI の tau_gamma, この積率推定) を取る。両方と min を保存する。
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import a2_eb as eb  # noqa: E402
import policy_signal as ps  # noqa: E402

OUT = ps.OUT
CLIP_Q = 0.995


def residuals(cls):
    """公開系の A1 full フィットの行ごとの残差（騎手の項と状態部分を引いたもの）。"""
    t, meta = ps.load_table(cls)
    f = ps.load_fit(OUT / f'a1_fit_{cls}_full.pt')
    fit, scales = f['fit'], f['scales']
    D = ps.make_design(t, scales, (fit['jockeys'], fit['horses']))
    assert D['X'].shape[1] == fit['P']
    _, fgh = ps.predict(fit, D, S=40, seed=0, parts=True)
    summ = ps.posterior_summary(fit, S=400, seed=0)
    alpha, beta = summ['alpha']['mean'], summ['beta']['mean']
    j, c = D['jid'], D['cell']
    jt = np.where(j >= 0, alpha[np.clip(j, 0, None)], 0.0) + np.where((j >= 0) & (c >= 0), beta[np.clip(j, 0, None), np.clip(c, 0, None)], 0.0)
    y = D['y'].astype(np.float64)
    r = y - fgh.astype(np.float64) - jt
    return t, r, summ, meta, fit


def moment_tau(t, r, s2_kind='literal'):
    """騎乗平均を単位、馬をグループとして eb_from_stats の tau_a（切片の部分）を計算する。"""
    d = t[['ride_id', 'horse']].copy()
    d['r'] = r
    u = d.groupby('ride_id', sort=True).agg(horse=('horse', 'first'), r=('r', 'mean'))
    hc = pd_codes(u.horse)
    J = int(hc.max()) + 1
    n = np.zeros((J, eb.NB))
    s = np.zeros((J, eb.NB))
    n[:, 9] = np.bincount(hc, minlength=J)
    s[:, 9] = np.bincount(hc, weights=u.r.to_numpy(), minlength=J)
    s2_lit = float(np.mean(u.r.to_numpy() ** 2))
    # 馬内の分散（2 騎乗以上の馬）：sum (u - m_j)^2 / sum (n_j - 1)
    m = s[:, 9] / np.maximum(n[:, 9], 1)
    ss = np.bincount(hc, weights=(u.r.to_numpy() - m[hc]) ** 2, minlength=J).sum()
    dof = float((n[:, 9] - 1).clip(min=0).sum())
    s2_w = float(ss / dof)
    s2 = s2_lit if s2_kind == 'literal' else s2_w
    _, _, (tau_a, _) = eb.eb_from_stats(n, s, s2)
    return {'tau_gamma': tau_a, 's2': s2, 's2_literal': s2_lit, 's2_within_horse': s2_w, 'units_rides': int(len(u)), 'groups_horses': J,
            'horses_ge2_rides': int((n[:, 9] >= 2).sum()), 'mean_rides_per_horse': float(len(u) / J)}


def pd_codes(sr):
    import pandas as pd
    return pd.factorize(sr.astype(str))[0]


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    t0 = time.time()
    a1 = json.loads((OUT / 'a1_summary.json').read_text(encoding='utf-8'))
    res = {'registered': 'outputs/v4/b_prereg.json "tau_gamma" (with the amendment of 2026-12-06 00:45 JST: public A1 full fit, state part and jockey terms removed)',
           'fit_end': ps.FIT_END, 'rows': 'date < 20250601 (public system)', 'segments': {}}
    for cls in ps.CLASSES:
        t, r, summ, meta, fit = residuals(cls)
        sig, nu = summ['sigma']['mean'], summ['nu']['mean']
        clip = sig * float(stats.t.ppf(CLIP_Q, nu))
        rc = np.clip(r, -clip, clip)
        prim = moment_tau(t, r, 'literal')
        ref = {'clipped_literal_s2': moment_tau(t, rc, 'literal'), 'unclipped_within_horse_s2': moment_tau(t, r, 'within'), 'clipped_within_horse_s2': moment_tau(t, rc, 'within')}
        mf_full = a1['classes'][cls]['full_pre_cut_fit']['tau_gamma']['mean']
        mf_recomputed = summ['tau_gamma']['mean']
        res['segments'][cls] = {
            'rows': int(len(t)), 'max_source_date': meta.get('max_source_date'),
            'residual_sd': float(r.std()), 'clip_bound': clip, 'clipped_share': float((np.abs(r) > clip).mean()), 'sigma_hat': sig, 'nu_hat': nu,
            'moment_tau_gamma_primary': prim['tau_gamma'], 'primary_detail': prim,
            'moment_tau_gamma_reference_variants': {k: v['tau_gamma'] for k, v in ref.items()}, 'reference_detail': ref,
            'meanfield_tau_gamma_a1_full_fit': mf_full, 'meanfield_tau_gamma_recomputed_from_saved_fit': mf_recomputed,
            'meanfield_tau_gamma_a1_train_fit_init0': a1['classes'][cls]['inits']['0']['tau_gamma']['mean'],
            'phase_c_min_primary': min(mf_full, prim['tau_gamma'])}
        print(cls, 'rows', len(t), 'moment', round(prim['tau_gamma'], 5), 'meanfield', round(mf_full, 5), 'min', round(res['segments'][cls]['phase_c_min_primary'], 5),
              'refs', {k: round(v, 5) for k, v in res['segments'][cls]['moment_tau_gamma_reference_variants'].items()}, f'{time.time() - t0:.0f}s', flush=True)
    res['seconds'] = round(time.time() - t0, 1)
    (OUT / 'tau_gamma.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print('tau_gamma.json written', flush=True)


if __name__ == '__main__':
    main()
