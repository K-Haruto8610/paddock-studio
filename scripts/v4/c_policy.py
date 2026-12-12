"""v4 フェーズ C：シミュレーターの方策（行動モデル）の組み立て。測定ではなく、8.6 判定で生き残った形での推定し直し。

  python -I scripts/v4/c_policy.py --window sel|rep|pub --seed 42 [--cls S0 S1 S2 S3] [--cap 20000]
      -> outputs/v4/c/policy_<window>_<cls>_s<seed>.pt、outputs/v4/c/policy_<window>_s<seed>.json

形（A1 の Student-t の階層モデル、scripts/v4/policy_signal.py の模型と guide をそのまま使う）：
  d_gap ~ StudentT(ν, X w + b0 + α_j + γ_h, σ)
  - X：A1 と同じ状態・文脈・能力の列。ただし能力の figure_pre を B2 最終形の fig_mean・perf_rho・figure_sd に置き換える（c_common）
  - α_j：騎手の平均の癖。S0・S2・S3 だけ（S1 は騎手の項なし）。測れたまま使う（オーナー判断 2026-12-05）
  - β（セル効果）：持たない。全行のセルを −1 にして尤度から外す（zb は事前分布のまま残るが、どこにも効かない）
  - γ_h：馬のスタイル。幅 τ_γ はこの平均場の推定値（8.6：τ_γ は平均場の値）
学習は窓の締切より前の行だけ（sel 2025-06-01、rep 2025-09-01、pub 2026-01-01）。止める規則と上限は A1 と同じ（上限 20,000 ステップ）。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402
import policy_signal as ps  # noqa: E402

ps.ABILITY = list(cc.ABILITY_C)   # 能力の列を B2 最終形に置き換える（prepare_scales・_raw が参照する）


def fit_class(t, cls, window, seed, cap, batch, log, lrd=0.9998):
    q = t[t.seg_cat == cls].reset_index(drop=True)
    scales = ps.prepare_scales(q, cls, str(q.date.max()))
    ids = ps.build_ids(q)
    D = ps.make_design(q, scales, ids)
    D['cell'] = np.full(len(q), -1, np.int64)          # β なし
    T = ps.to_device(D)
    cfg = {'lik': 't', 'rank': 10, 'drop_jockey': cls not in cc.JOCKEY_CLASSES, 'no_beta': True}
    f = ps.fit_svi(T, cfg, seed=seed, cap=cap, batch=batch, lrd=lrd, log=log)
    ps.save_fit(f, scales, cc.OUT / f'policy_{window}_{cls}_s{seed}.pt',
                {'window': window, 'fit_end': cc.WINDOWS[window]['fit_end'], 'ability': cc.ABILITY_C, 'rows': int(len(q)),
                 'date_max': str(q.date.max())})
    s = ps.posterior_summary(f)
    out = {'rows': int(len(q)), 'jockeys': len(ids[0]), 'horses': len(ids[1]), 'P': int(T['P']), 'steps': f['steps'], 'stop': f['stop'],
           'seconds': f['seconds'], 'cap': cap, 'lrd': lrd, 'lr_end': f['lr_end'], 'tau_alpha': None if cfg['drop_jockey'] else s['tau_alpha'], 'tau_gamma': s['tau_gamma'],
           'sigma': s['sigma'], 'nu': s['nu'], 'drop_jockey': cfg['drop_jockey']}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--window', choices=list(cc.WINDOWS), required=True)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--cls', nargs='+', default=cc.CLASSES)
    ap.add_argument('--cap', type=int, default=20000)
    ap.add_argument('--batch', type=int, default=8192)
    ap.add_argument('--lrd', type=float, default=0.9998, help='学習率の 1 ステップあたりの減衰（P7：上限を上げるときは同じ終わりの学習率になるよう緩める）')
    a = ap.parse_args()
    cc.OUT.mkdir(parents=True, exist_ok=True)
    (cc.OUT / 'logs').mkdir(exist_ok=True)
    t0 = time.time()
    t = cc.policy_table(before=cc.WINDOWS[a.window]['fit_end'])
    print(f'table {len(t)} rows (< {cc.WINDOWS[a.window]["fit_end"]}) in {time.time() - t0:.0f}s', flush=True)
    path = cc.OUT / f'policy_{a.window}_s{a.seed}.json'
    res = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    logf = open(cc.OUT / 'logs' / f'policy_{a.window}_s{a.seed}.log', 'a', encoding='utf-8')
    for cls in a.cls:
        def log(s, cls=cls):
            logf.write(f'{cls} {s}\n')
            logf.flush()
        r = fit_class(t, cls, a.window, a.seed, a.cap, a.batch, log, lrd=a.lrd)
        res[cls] = ps.jsonable(r)
        path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
        print(cls, json.dumps(res[cls], ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
