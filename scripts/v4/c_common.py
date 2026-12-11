"""v4 フェーズ C（シミュレーター）の共通部品：窓、能力の列（B2 最終形）、方策の学習表。

設計は docs/race-simulator-v4-design.md 第 9 章、部品の選定は PR #2 の 8.6 判定とその訂正（2026-12-06）。

能力の列（8.6 判定：「フェーズ C へ渡す能力の列は予測平均の形」）
  fig_mean  = figure_pre + x_t θ + z_t b_pre（B2 最終形・変種 p・公開系。figure_b2.pkl の figure_pre + nofeat_ctx）
              学習ではその走の実際の文脈（速い流れのバケツは実際のペース）で作る。シミュレーターでは速い流れのバケツだけを
              走らせたペースから作り直す（fig_pre_ctx + fast_sim × b_fast）。
  perf_rho  = ρ（発揮度：F_adj − figure_pre − x θ − z b_pre）。学習では過去走の実測値。予想では対象レースの値は使わず、
              学習期間の ρ の経験分布から引く（点予想は 0）。対象レースの結果は学習にも予想にも入らない。
  figure_sd = B2 最終形の観測前の標準偏差。
A1 の figure_pre（B1 の変種 p）はこの 3 列に置き換える。

窓（実験の規律）：sel = 2025-06-01 より前で学習・2025-06〜08 で選定、rep = 2025-09-01 より前で学習・2025-09〜12（v1.6 の
273 レース）で記録、pub = 2026-01-01 より前で学習（公開用。v2.0 の inferenceTrainingEnd と同じ）。尺度（記号の秒、標識ごとの
コース標準、予想のペース、figure）は A・B と同じ公開系（締切 2025-06-01）のまま。
"""
import os
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import allowlist as al  # noqa: E402

ROOT = HERE.parents[1]
OUT4 = ROOT / 'outputs' / 'v4'
OUT = Path(os.environ['V4_C_OUT']) if os.environ.get('V4_C_OUT') else OUT4 / 'c'   # P7：公開の較正・方策を上書きしない別の置き場
WINDOWS = {'sel': {'fit_end': '20250601', 'start': '20250601', 'end': '20250831'},
           'rep': {'fit_end': '20250901', 'start': '20250901', 'end': '20251231'},
           'pub': {'fit_end': '20260101', 'start': '20260101', 'end': '20261231'}}
SEEDS = (42, 7)
CLASSES = ['S0', 'S1', 'S2', 'S3']
JOCKEY_CLASSES = ('S0', 'S2', 'S3')      # 7.7 / 8.6：C1〜C3 を満たした α（S1 は騎手の項を持たない）
ABILITY_C = (['rating_pre'] + [f'past_{k}{c}' for k in 'rgl' for c in (1, 2, 3, 4)]
             + ['past_last3', 'bw_prior', 'bw_prior_imputed', 'fig_mean', 'perf_rho', 'figure_sd'])
EXTRA_ALLOWED = {'fig_mean': 'ability（B2 最終形の予測平均）', 'perf_rho': 'ability（発揮度。学習では過去走の実測、予想では分布から引く）'}


def _main_pickle(path):
    """b2_models.pkl は figure_b2.py を __main__ として保存したもの。"""
    import __main__
    import figure_b2 as fb
    import figure_index as fi
    __main__.ModelB2, __main__.Scales = fb.ModelB2, fi.Scales
    with open(path, 'rb') as f:
        return pickle.load(f)


def ability_table(rebuild=False):
    """走ごと（RACE_CODE, UMABAN）の能力の部品（B2 最終形、変種 p、公開系）。

    fig_pre_ctx = figure_pre + nofeat_ctx − fast_actual × b_fast（速い流れのバケツを除いた、発走前に分かる予測平均）
    fig_mean    = figure_pre + nofeat_ctx（その走の実際の文脈での予測平均。方策の学習用）
    b_fast      = b_pre_fast_pace（速い流れのときの上乗せ。0 なら効かない）
    fast_actual = その走のレースが速い流れのバケツに当たったか（結果。学習の列を作るときと、予想で外すときにだけ使う）
    rho         = 発揮度 ρ（結果。過去走の学習と、経験分布にだけ使う）"""
    path = OUT / 'ability.pkl'
    if path.exists() and not rebuild:
        return pd.read_pickle(path)
    import figure_b2 as fb
    import figure_index as fi
    fig = pd.read_pickle(OUT4 / 'figure_b2.pkl')
    mdl = _main_pickle(OUT4 / 'b2_models.pkl')['models']['public']
    D = fi.get_data()
    q = mdl.scales.quantities(D)
    _, Z = fb.covariates(D, mdl.thr, q['pace'])
    fast = np.empty(len(Z))
    fast[D.orig] = Z[:, 1]                       # runs.pkl の元の行の順（figure_b2.pkl と同じ順）
    runs = pd.read_pickle(OUT4 / 'runs.pkl')
    assert (runs.RACE_CODE.to_numpy() == fig.RACE_CODE.to_numpy()).all() and (runs.UMABAN.to_numpy() == fig.UMABAN.to_numpy()).all()
    s = '_p_public'
    a = pd.DataFrame({'RACE_CODE': fig.RACE_CODE, 'UMABAN': fig.UMABAN.astype(int), 'date': fig.date,
                      'figure_pre': fig['figure_pre' + s], 'figure_sd': fig['figure_sd' + s], 'ctx': fig['nofeat_ctx' + s],
                      'b_fast': fig['b_pre_fast_pace' + s], 'fast_actual': fast, 'rho': fig['rho' + s]})
    a['fig_mean'] = a.figure_pre + a.ctx
    a['fig_pre_ctx'] = a.fig_mean - a.fast_actual * a.b_fast
    a.attrs.update({'source': 'figure_b2.pkl (a965b1e final, variant p, public system) + b2_models.pkl', 'fit_end': mdl.cut,
                    'fast_threshold': {'turf': mdl.thr[0], 'dirt': mdl.thr[1]}, 'r': mdl.prms['p']['r'],
                    'max_source_date': fig.attrs.get('max_source_date')})
    OUT.mkdir(parents=True, exist_ok=True)
    a.to_pickle(path)
    return a


def load_transitions():
    t = pd.read_pickle(OUT4 / 'transitions.pkl')
    al.check(t.columns)
    return t


def policy_table(t=None, ab=None, before=None):
    """方策の学習表：遷移表の figure_pre・figure_sd を B2 最終形の fig_mean・perf_rho・figure_sd に置き換えたもの。before で日付を切る。"""
    t = load_transitions() if t is None else t
    if before is not None:
        t = t[t.date < before]
    ab = ability_table() if ab is None else ab
    key = pd.MultiIndex.from_arrays([t.RACE_CODE, t.UMABAN.astype(int)])
    f = ab.set_index(['RACE_CODE', 'UMABAN'])
    assert f.index.is_unique
    t = t.drop(columns=['figure_pre', 'figure_sd'])
    t['fig_mean'] = f.fig_mean.reindex(key).to_numpy(np.float32)
    t['perf_rho'] = f.rho.reindex(key).to_numpy(np.float32)
    t['figure_sd'] = f.figure_sd.reindex(key).to_numpy(np.float32)
    al.check([c for c in t.columns if c not in EXTRA_ALLOWED])
    return t.reset_index(drop=True)
