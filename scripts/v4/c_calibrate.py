"""v4 フェーズ C：分布の較正（設計 9.4）。選定期間（2025-06〜08）のレースだけを使い、報告期間は見ない。

  python -I scripts/v4/c_calibrate.py --seed 42 [--races 300] [--K 200] [--iters 6]   -> outputs/v4/c/calib_s<seed>.json

合わせるもの（較正する値）
  - 区間の雑音の倍率（方策の σ に掛ける。学習の σ には記号の秒の観測の誤差が入っているので、そのままでは走りがばらけすぎる）
      S0      ← 1・2 角の 80% 位置の馬身（R1・B-3 の定義、サンプルのレースの中央値）が実測と同じ
      S1・S2・S3 ← 3・4 角の 80% 位置の馬身が実測と同じ（同じ倍率）
  - 発揮度の倍率 rho_scale（レース内で中心化した ρ の経験分布に掛ける）← ゴールの 80% 位置の秒差が実測と同じ。
      ゴールの幅はほとんど ρ で決まり、S3 の雑音ではほぼ動かない（選定期間 80 レースの分解：ρ = 0 で比 1.47 → 0.69、
      γ を平均に固定しても 1.38、S3 の雑音を 1.0 → 0.53 にしても 1.54 → 1.45）ので、ゴールの幅はこの倍率で合わせる
  - m2_k（S3 の Δ秒差に足す m2_k × P × (正規化順位 − 0.5)）← 前と後ろの上がりの差のペースへの傾き（M2）が実測と同じ。
      実測の傾きは学習期間の直近 2 年（2023-06-01〜2025-05-31）の全レースで 1 回だけ測る（選定期間の数百レースでは傾きが揺れすぎる）
  - 表示する範囲の半幅 h（順位・上がり）← 表示上の被覆率 50%（v1.6 からの表示の決まり、40〜60%）
倍率は比の 0.8 乗で更新する（減衰つきの固定点反復）。レースは選定期間から乱数で選ぶ（シードで固定）。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402
import c_eval as ce  # noqa: E402
import simulator as sm  # noqa: E402


def coverage_h(dist, r4i, which, grid=np.round(np.arange(0.05, 0.4501, 0.01), 2)):
    """半幅 h ごとの表示上の被覆率（順位は整数に丸めた分位点、上がりは連続）。"""
    hits = {h: [] for h in grid}
    for code, dd in dist.items():
        nums = dd['nums']
        a = r4i.reindex(pd.MultiIndex.from_arrays([[code] * len(nums), nums]))
        if which == 'rank':
            for c, rk in dd['rank'].items():
                o = a[f'c{c}_order'].to_numpy() + 1
                m = ~np.isnan(o)
                for h in grid:
                    lo, hi = np.round(np.quantile(rk + 1, [.5 - h, .5 + h], axis=0))
                    hits[h].extend(((o >= lo) & (o <= hi))[m].tolist())
        else:
            l3 = a.last3.to_numpy()
            m = a.normal.fillna(False).to_numpy(bool) & ~np.isnan(l3)
            for h in grid:
                lo, hi = np.quantile(dd['last3'], [.5 - h, .5 + h], axis=0)
                hits[h].extend(((l3 >= lo) & (l3 <= hi))[m].tolist())
    cov = {float(h): float(np.mean(v)) for h, v in hits.items()}
    best = min(cov, key=lambda h: abs(cov[h] - 0.5))
    return best, cov


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, required=True)
    ap.add_argument('--races', type=int, default=300)
    ap.add_argument('--K', type=int, default=200)
    ap.add_argument('--iters', type=int, default=6)
    ap.add_argument('--tol', type=float, help='P7：早い・中盤・ゴールの比がすべて 1±tol、かつ M2 の差が m2tol 以内になったら止める')
    ap.add_argument('--m2tol', type=float, default=0.01)
    ap.add_argument('--init', help='start from this calib json (P2: outputs/v4/c/calib_s<seed>_preP2.json) instead of 1.0 / 0')
    a = ap.parse_args()
    t0 = time.time()
    sim = sm.Sim('sel', a.seed, calib=False, noise={c: 1.0 for c in cc.CLASSES}, m2_k=0.0, rho_scale=1.0)
    r4 = ce.v4_runs()
    r4i = r4.set_index(['RACE_CODE', 'UMABAN'])
    races = sim.races
    codes = sm.window_codes(sim, 'sel')
    rng = np.random.default_rng(a.seed)
    codes = sorted(rng.choice(codes, size=min(a.races, len(codes)), replace=False).tolist())
    noise = {c: 1.0 for c in cc.CLASSES}
    m2k = 0.0
    rs = 1.0
    if a.init:
        ini = json.loads(Path(a.init).read_text(encoding='utf-8'))
        noise, m2k, rs = dict(ini['noise']), ini['m2_k'], ini['rho_scale']
    m2t = ce.m2_actual(races, r4, '20230601', cc.WINDOWS['sel']['fit_end'])
    print('M2 target', m2t, flush=True)
    hist = []
    for it in range(a.iters + 1):
        sim.noise, sim.m2_k, sim.rho_scale = dict(noise), m2k, rs
        v, dist = sm.run_codes(sim, codes, a.K, a.seed)
        s = ce.sanity_from(v, dist, r4, races)
        f = s['formation80']
        r_early = float(np.exp(np.mean([np.log(f[c]['ratio_samples']) for c in (1, 2) if c in f])))
        r_mid = float(np.exp(np.mean([np.log(f[c]['ratio_samples']) for c in (3, 4) if c in f])))
        r_fin = s['finish_spread_s']['sim80'] / s['finish_spread_s']['act80']
        m2s, m2a = s['m2']['sim']['slope'], m2t['slope']
        rec = {'iter': it, 'noise': dict(noise), 'm2_k': m2k, 'rho_scale': rs, 'ratio_early_c12': r_early, 'ratio_mid_c34': r_mid, 'ratio_finish80': r_fin,
               'm2_sim': m2s, 'm2_target': m2a, 'm2_actual_these_races': s['m2']['actual']['slope'], 'formation80': f, 'finish_spread_s': s['finish_spread_s'], 'pace': s['pace'],
               'seconds': round(time.time() - t0)}
        hist.append(rec)
        print(json.dumps({k: rec[k] for k in ('iter', 'noise', 'm2_k', 'rho_scale', 'ratio_early_c12', 'ratio_mid_c34', 'ratio_finish80', 'm2_sim', 'm2_target', 'seconds')}), flush=True)
        done = a.tol is not None and all(abs(x - 1) <= a.tol for x in (r_early, r_mid, r_fin)) and abs(m2s - m2a) <= a.m2tol
        rec['within_tol'] = bool(done)
        if it == a.iters or done:
            break
        noise['S0'] *= r_early ** -0.8
        noise['S1'] = max(noise['S1'] * r_mid ** -0.8, 0.02)
        noise['S2'] = noise['S3'] = noise['S1']
        rs = max(rs * r_fin ** -0.8, 0.05)
        m2k += 1.5 * (m2s - m2a)
    hr, cov_r = coverage_h(dist, r4i, 'rank')
    hl, cov_l = coverage_h(dist, r4i, 'last3')
    out = {'seed': a.seed, 'window': 'sel', 'races': len(codes), 'K': a.K, 'm2_target': m2t, 'noise': noise, 'm2_k': m2k, 'rho_scale': rs, 'h': {'rank': hr, 'last3': hl},
           'coverage_at_h': {'rank': cov_r[hr], 'last3': cov_l[hl]}, 'coverage_curve': {'rank': cov_r, 'last3': cov_l}, 'history': hist,
           'note': 'tuned on selection-window races only (2025-06..08); the report window is not read', 'init': a.init, 'p2_late': sim.pace.late,
           'tol': a.tol, 'm2tol': a.m2tol, 'iters_cap': a.iters, 'stopped': 'tol' if hist[-1].get('within_tol') else 'cap'}
    (cc.OUT / f'calib_s{a.seed}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    print('h', out['h'], out['coverage_at_h'], f'{time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
