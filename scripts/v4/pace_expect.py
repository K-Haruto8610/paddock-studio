"""v4 A0：全レース版のペース期待（docs/race-simulator-v4-design.md 6.2・6.3。PR #2 判断 1・4 の実装）。

  python -I scripts/v4/pace_expect.py [--check]   -> outputs/v4/pace_expect.pkl、outputs/v4/pace_expect_check.json

v2.0 の forward_pace（名前のきれいなレースだけ）は使わない。全レース（outputs/v4/runs.pkl・races.pkl）を対象に、
v2.0 と同じ入力（pace_model.PACE_FEATURES：過去走の指数加重特徴量から作るレース単位の特徴量）で、そのレースの前半ペースの
実測（pace ＝ 先頭の前半 3F − コース標準、秒、負が速い）を予想する。モデルは pace_model.pace_lgbm()（v2.0 と同じ超パラメーター）。

特徴量の定義（pace_model の add_history_features / add_race_relative と同じ。v4 の全レースの走から作り直す）
  past_r1..r4   各馬の日付が厳密に前の走の r{c}（通過していない走は欠け）の指数加重平均（α = HISTORY_ALPHA、欠けは飛ばす）
  past_led      厳密に前の 5 走の led の平均（led ＝ 最初に観測された角の正規化順位 <= 0.15）。5 走の窓は欠けた走も 1 走に数える
  past_pace     厳密に前の 5 走の pace の平均（同じ窓の規則）。過去走の pace は予想するレースと同じ尺度（コース標準）で作る
  early_wish    past_r1 → past_r3 → past_r4 の順に最初の有効値。front_pressure ＝ past_r4 < 0.3 の割合、
  n_front ＝ early_wish <= 0.2 の頭数、n_leaders ＝ past_led >= 0.4 の頭数、front3_wish ＝ early_wish の小さい 3 頭の平均、
  front_pace_hist ＝ レース内の past_pace の平均
  レース単位の行（pace_model.race_level 相当）。学習の行は行数 == 出走頭数のレース（complete）で pace が分かるものだけ。
  予想は complete でないレースにも出す（取消馬の行が入る分だけ特徴量が v2.0 の定義からずれるので、出力に complete の列を持つ）

尺度の系統（6.2）。各系統とも、予想するレースの属する区画より前のレースだけでコース標準を作る
  pe_public  公開系：2025-06-01 より前の走を締切とする。その前の開催日（complete のレースがある日）を 8 つの連続した区画
             （pace_model.PACE_OOF_CHUNKS）に分ける（1 日が 2 つの区画にまたがらない）。区画 k >= 1 は、区画の初日より前の
             レースでコース標準を作り直し（過去走の pace・front_pace_hist も作り直す）、前の区画のレースで学習して、区画の
             全レースを予想する。区画 0 は NaN。2025-06-01 以降のレースは、2025-06-01 より前の全レース（標準も同じ）で学習して予想
  pe_P1      P1 = 2020-01-01〜2023-12-31 の中だけで同じ区画の手順（期間内推定）
  pe_P2      P2 = 2024-01-01〜2025-05-31 の中だけで同じ区画の手順
  期間内推定では、コース標準・pace のラベル・過去走の pace（窓の 5 走も）・学習の行をその期間の中のデータだけで作る
  （期間より前の走は、尺度を持たない過去走の特徴量 past_r*・past_led にだけ使う。これらは各馬の過去走の順位で、
  尺度を持たないので期間をまたいでも情報は共有されない）。各期間の区画 0 は NaN

後の作業（乗り替わりの確認の月ごとの締切など）のための関数：
  load_source(runs, races)             入力を作る（馬ごとに並べた走、過去走の尺度を持たない特徴量の事前計算）
  fit_at(S, cut, lo=None, end=None)    締切 cut より前（lo 以降）のレースだけでコース標準・ラベル・学習の行を作り、モデルを学習する。
                                       返り値は Fit（model、feats、cut、lo）。feats は lo <= 日付 < end のレースの特徴量と pace
  predict(fit, codes=None)             Fit でレース（RACE_CODE の列、既定は cut 以降のすべて）の予想を出す。cut より前のレースは、
                                       学習に使われているので予想の対象にしない（codes に入れると例外）
予想の対象のレースの特徴量は、そのレースより厳密に前の走だけで決まる（過去走の特徴量の shift）。そのレース自身の early3 は、
コース標準（cut より前のレースだけ）にも過去走の pace にも入らない。--check がこれを確かめる。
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
import pace_model as pm  # noqa: E402

OUT = pm.ROOT / 'outputs' / 'v4'
PUBLIC_CUT = '20250601'   # 6.2 公開系の締切
PERIODS = {'P1': ('20200101', '20240101'), 'P2': ('20240101', '20250601')}   # [始め, 終わり)。終わりは含めない
LED_RANK = 0.15
LAG = 5


# ------------------------------------------------------------------------------------------------ 入力
class Source:
    """走を（馬、日付、RACE_CODE）の順に並べた配列と、レース単位の表。"""


def lag_mean(v, grp, k=LAG):
    """各行の、厳密に前の k 行（同じ馬の中）の平均。欠けは飛ばして平均し、窓の k 行は欠けた行も数える
    （pace_model の shift().rolling(5, min_periods=1).mean() と同じ窓）。grp は馬ごとに連続した整数。"""
    n = len(v)
    tot, cnt = np.zeros(n), np.zeros(n)
    for j in range(1, k + 1):
        s = np.full(n, np.nan)
        if n > j:
            s[j:] = np.where(grp[j:] == grp[:-j], v[:-j], np.nan)
        ok = ~np.isnan(s)
        tot += np.where(ok, s, 0.0)
        cnt += ok
    return np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)


def load_source(runs, races):
    """runs.pkl・races.pkl から。過去走の尺度を持たない特徴量（past_r1..r4・past_led）はここで 1 度だけ作る。"""
    S = Source()
    rf = races[['date', 'venue', 'track', 'distance', 'field', 'surface', 'going', 'early3', 'complete']].copy()
    rf = rf.rename_axis('RACE_CODE').reset_index().sort_values(['date', 'RACE_CODE']).reset_index(drop=True)
    rf['complete'] = rf.complete.astype(bool)
    S.rf = rf
    S.rdate = rf.date.astype(int).to_numpy()
    r = runs[['RACE_CODE', 'UMABAN', 'horse', 'date', 'r1', 'r2', 'r3', 'r4']].sort_values(['horse', 'date', 'RACE_CODE', 'UMABAN']).reset_index(drop=True)
    assert not r.duplicated(['horse', 'date']).any(), '同じ馬が 1 日に 2 走'
    horse = r.horse
    prev = r[['r1', 'r2', 'r3', 'r4']].groupby(horse).shift()
    ew = prev.groupby(horse).ewm(alpha=pm.HISTORY_ALPHA, ignore_na=True).mean().reset_index(level=0, drop=True)
    first = r[['r1', 'r2', 'r3', 'r4']].bfill(axis=1).iloc[:, 0]
    led = (first <= LED_RANK).astype(float).where(first.notna())
    S.hcode = pd.factorize(horse)[0]
    S.race = r.RACE_CODE.to_numpy()
    S.date = r.date.astype(int).to_numpy()
    for c in (1, 3, 4):
        setattr(S, f'pr{c}', ew[f'r{c}'].to_numpy(float))
    S.past_led = lag_mean(led.to_numpy(float), S.hcode)
    S.max_source_date = str(runs.date.max())
    return S


# ------------------------------------------------------------------------------------------------ 特徴量
def build_features(S, norm_before, lo=None, end=None):
    """日付が lo 以上 end 未満のレース（既定は全部）の特徴量（PACE_FEATURES）と pace（ラベル）。
    コース標準は、そのうち日付が norm_before より前のレースだけ（pace_model.course_norm）。過去走の pace・front_pace_hist は
    lo 以降・end より前の走だけから同じ標準で作る。index = RACE_CODE。"""
    lo_i = int(lo) if lo else 0
    end_i = int(end) if end else 99999999
    rm = (S.rdate >= lo_i) & (S.rdate < end_i)
    rf = S.rf[rm]
    norm = pm.course_norm(rf, norm_before)
    pace = pd.Series((rf.early3 - norm).to_numpy(float), index=rf.RACE_CODE.to_numpy())
    idx = np.flatnonzero((S.date >= lo_i) & (S.date < end_i))
    race = S.race[idx]
    pp = np.full(len(S.race), np.nan)
    pace_run = pace.reindex(race).to_numpy(float)
    pp[idx] = lag_mean(pace_run, S.hcode[idx])
    df = pd.DataFrame({'race': race, 'pr1': S.pr1[idx], 'pr3': S.pr3[idx], 'pr4': S.pr4[idx], 'led': S.past_led[idx], 'pp': pp[idx]})
    wish = df.pr1.fillna(df.pr3).fillna(df.pr4)
    key = df.race
    out = rf.set_index('RACE_CODE')[['date', 'complete', 'distance', 'surface', 'venue', 'track', 'field', 'going']].copy()
    out['front_pressure'] = (df.pr4 < .3).groupby(key, sort=False).mean()
    out['n_front'] = (wish <= .2).groupby(key, sort=False).sum().astype(float)
    out['n_leaders'] = (df.led >= .4).groupby(key, sort=False).sum().astype(float)
    rank = wish.groupby(key, sort=False).rank(method='first')
    out['front3_wish'] = wish.where(rank <= 3).groupby(key, sort=False).mean()
    out['front_pace_hist'] = df.pp.groupby(key, sort=False).mean()
    out['pace'] = pace
    return out


class Fit:
    def __init__(self, model, feats, cut, lo, train_races):
        self.model, self.feats, self.cut, self.lo, self.train_races = model, feats, cut, lo, train_races


def fit_at(S, cut, lo=None, end=None):
    """締切 cut より前（lo 以降）の complete で pace が分かるレースだけで学習する。コース標準・pace のラベル・過去走の pace は
    その範囲（lo 以降、cut より前のレースの標準）で作る。end は特徴量を作る範囲の終わり（日付 < end）。"""
    feats = build_features(S, cut, lo, end)
    tr = feats[(feats.date < cut) & feats.complete & feats.pace.notna()]
    assert len(tr) > 50, f'学習のレースが少なすぎる（{len(tr)}）'
    model = pm.pace_lgbm().fit(tr[pm.PACE_FEATURES], tr['pace'])
    return Fit(model, feats, cut, lo, len(tr))


def predict(fit, codes=None):
    f = fit.feats
    if codes is None:
        codes = f.index[f.date >= fit.cut]
    codes = pd.Index(codes)
    x = f.loc[codes]
    if (x.date < fit.cut).any():
        raise ValueError('cut より前のレースは学習に使われている（予想の対象にしない）')
    return pd.Series(fit.model.predict(x[pm.PACE_FEATURES]), index=codes)


# ------------------------------------------------------------------------------------------------ 系統ごとの手順
def forward(S, lo, hi, tail=False):
    """期間 [lo, hi) の中の区画の手順（pace_model.forward_pace と同じ）。区画 k >= 1 を、その区画の初日より前の
    （lo 以降の）レースだけで予想する。tail=True（公開系）は、hi 以降のレースを hi より前の全レースで学習して予想する。
    返り値は（予想の Series、その尺度での pace の Series、区画の初日の列）。"""
    rf = S.rf
    days = np.sort(rf.date[(rf.date >= lo) & (rf.date < hi) & rf.complete].unique())
    parts = np.array_split(days, pm.PACE_OOF_CHUNKS)
    starts = [str(p[0]) for p in parts]
    pred, actual = [], []
    for k in range(1, len(parts)):
        start = starts[k]
        end = starts[k + 1] if k + 1 < len(parts) else hi
        fit = fit_at(S, start, lo, end)
        te = fit.feats.index[(fit.feats.date >= start) & (fit.feats.date < end)]
        assert (fit.feats.loc[te].date >= start).all() and fit.train_races > 0
        pred.append(predict(fit, te))
        actual.append(fit.feats.loc[te, 'pace'])
    if tail:
        fit = fit_at(S, hi, lo)
        te = fit.feats.index[fit.feats.date >= hi]
        pred.append(predict(fit, te))
        actual.append(fit.feats.loc[te, 'pace'])
    return pd.concat(pred), pd.concat(actual), starts


def run_all(S):
    cols, starts = {}, {}
    pred, actual, starts['public'] = forward(S, '00000000', PUBLIC_CUT, tail=True)
    cols['pe_public'], cols['pace_public'] = pred, actual
    for name, (lo, hi) in PERIODS.items():
        pred, actual, starts[name] = forward(S, lo, hi)
        cols[f'pe_{name}'], cols[f'pace_{name}'] = pred, actual
    out = pd.DataFrame(cols).reindex(S.rf.RACE_CODE.to_numpy())
    out.index.name = 'RACE_CODE'
    out.insert(0, 'complete', S.rf.set_index('RACE_CODE').complete.reindex(out.index))
    out.insert(0, 'date', S.rf.set_index('RACE_CODE').date.reindex(out.index))
    out.attrs.update({'fit_end': {'public': PUBLIC_CUT, 'P1': PERIODS['P1'][1], 'P2': PERIODS['P2'][1]},
                      'periods': PERIODS, 'chunk_starts': starts, 'max_source_date': S.max_source_date,
                      'features': pm.PACE_FEATURES, 'chunks': pm.PACE_OOF_CHUNKS})
    return out


# ------------------------------------------------------------------------------------------------ 検査
def perturb(runs, races, cut, seed):
    """cut 以降のレースの early3 と、cut 以降の走の通過順位を乱数に置き換えた複製。"""
    rng = np.random.default_rng(seed)
    r2, k2 = runs.copy(), races.copy()
    late = (k2.date >= cut).to_numpy()
    k2.loc[late, 'early3'] = rng.uniform(30, 42, late.sum())
    lr = (r2.date >= cut).to_numpy()
    for c in (1, 2, 3, 4):
        r2.loc[lr, f'r{c}'] = rng.random(lr.sum())
    return r2, k2


def check_leak(runs, races, S, out, cut='20230101', seed=0, n_own=10):
    """(1) 打ち切り不変性：cut 以降の early3 と通過順位を乱数にして作り直しても、cut より前のレースの pe_public が
    1 ビットも変わらない。(2) そのレース自身の early3 を乱数にしても、そのレースの特徴量の行が変わらない（予想の対象の
    レースの区画ごとに、区画の初日より前のデータで作った行で確かめる）。"""
    r2, k2 = perturb(runs, races, cut, seed)
    S2 = load_source(r2, k2)
    pred, _, _ = forward(S2, '00000000', PUBLIC_CUT, tail=True)
    base = out.pe_public
    before = base.index[(out.date < cut).to_numpy()]
    a, b = base.loc[before].to_numpy(float), pred.reindex(before).to_numpy(float)
    res = {'cut': cut, 'races_before_cut': int(len(before)), 'races_with_value': int(np.isfinite(a).sum()),
           'identical': bool(np.array_equal(a, b, equal_nan=True)), 'n_different': int((~((a == b) | (np.isnan(a) & np.isnan(b)))).sum()),
           'races_after_cut_changed': int((~np.isclose(base.drop(before).to_numpy(float), pred.reindex(base.drop(before).index).to_numpy(float), equal_nan=True)).sum())}
    rng = np.random.default_rng(seed + 1)
    starts = out.attrs['chunk_starts']['public']
    ok_races = out.index[out.pe_public.notna().to_numpy()]
    picked = list(rng.choice(ok_races, n_own, replace=False))
    own = []
    for code in picked:
        d = out.loc[code, 'date']
        k = max(i for i, s in enumerate(starts) if s <= d) if d < PUBLIC_CUT else None
        norm_before = starts[k] if k is not None else PUBLIC_CUT
        end = (starts[k + 1] if k + 1 < len(starts) else PUBLIC_CUT) if k is not None else None
        f0 = build_features(S, norm_before, None, end).loc[code, pm.PACE_FEATURES]
        k3 = races.copy()
        k3.loc[code, 'early3'] = 99.0
        f1 = build_features(load_source(runs, k3), norm_before, None, end).loc[code, pm.PACE_FEATURES]
        own.append(bool(np.array_equal(f0.to_numpy(float), f1.to_numpy(float), equal_nan=True)))
        assert d >= norm_before, '予想するレースが標準の範囲に入っている'
    res['own_early3_not_in_own_features'] = {'races_tested': int(n_own), 'all_unchanged': bool(all(own)), 'unchanged': own}
    return res


# ------------------------------------------------------------------------------------------------ 記録
def summarize(out, old):
    chk = {'attrs': {k: v for k, v in out.attrs.items() if k != 'features'}}
    both = pd.concat([out.pe_public, old.rename('v20'), out.pace_public], axis=1).dropna()
    chk['forward_pace_overlap'] = {
        'races': int(len(both)), 'pearson': float(both.pe_public.corr(both.v20)), 'spearman': float(both.pe_public.corr(both.v20, method='spearman')),
        'mae_vs_actual_pe_public': float((both.pe_public - both.pace_public).abs().mean()),
        'mae_vs_actual_v20_forward_pace': float((both.v20 - both.pace_public).abs().mean()),
        'mae_vs_actual_zero_prediction': float(both.pace_public.abs().mean()),
        'note': '記述のみ。実測は pe_public の尺度（区画の初日より前のコース標準）。v2.0 の値は v2.0 の区画の標準での予想',
    }
    year = out.date.str[:4]
    chk['share_with_value_by_year'] = {c: out[c].notna().groupby(year).mean().round(4).to_dict() for c in ('pe_public', 'pe_P1', 'pe_P2')}
    chk['races_with_value_by_year'] = {c: out[c].notna().groupby(year).sum().astype(int).to_dict() for c in ('pe_public', 'pe_P1', 'pe_P2')}
    chk['races_by_year'] = year.value_counts().sort_index().to_dict()
    chk['complete_share_with_value'] = {c: float(out.loc[out.complete, c].notna().mean()) for c in ('pe_public', 'pe_P1', 'pe_P2')}
    actual = {c: out[c].dropna() for c in ('pace_public', 'pace_P1', 'pace_P2')}
    chk['actual_pace_known'] = {c: int(len(v)) for c, v in actual.items()}
    comp = out[out.complete]
    chk['model_vs_actual_on_complete'] = {s: {'races': int((comp[f'pe_{s}'].notna() & comp[f'pace_{s}'].notna()).sum()),
                                              'mae': float((comp[f'pe_{s}'] - comp[f'pace_{s}']).abs().mean()),
                                              'corr': float(comp[f'pe_{s}'].corr(comp[f'pace_{s}']))} for s in ('public', 'P1', 'P2')}
    return chk


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args()
    t0 = time.time()
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    S = load_source(runs, races)
    out = run_all(S)
    old = pd.read_pickle(OUT / 'pace_expected.pkl')
    chk = summarize(out, old)
    if args.check:
        chk['leak_check'] = check_leak(runs, races, S, out)
    chk['seconds'] = round(time.time() - t0, 1)
    out.to_pickle(OUT / 'pace_expect.pkl')
    (OUT / 'pace_expect_check.json').write_text(json.dumps(chk, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({k: chk[k] for k in chk if k != 'attrs'}, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
