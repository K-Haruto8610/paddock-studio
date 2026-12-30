"""v4 フェーズ C：200m 刻みの遷移でレースの流れを走らせ、分布で予想を出すシミュレーター（設計 第 9 章、8.6 判定と訂正 2026-12-06）。

  python -I scripts/v4/simulator.py one  --race <RACE_CODE> --window sel [--seed 42] [--K 400]   -> outputs/v4/c/one_<race>.json（公開形式 1 レース）
  python -I scripts/v4/simulator.py run  --window sel|rep [--seed 42] [--K 400]                    -> outputs/v4/c/sim_<window>_s<seed>.pkl（馬ごと）

1 レースの流れ（9.1）
  1. 当日プラン：帰無モデル（7.7 の分岐）。応答の項は無く、各馬の序盤の行動は S0 の方策（枠・頭数・過去走のスタイル・予想のペース・能力・騎手 α・馬 γ）から出る
  2. ペース：C-p1。v2.0 のペースモデルの事前の値（全レース版 pe_public、pace_expect.py）を先頭の時計に当てる。先頭の 200m 標識ごとの
     累積時刻 = 標識ごとのコース標準 + a(標識の位置) × P。P = c0 + c1 × 予想のペース（+ 残差）、a と c0・c1 は締切より前のレースの回帰
  3. 走り：観測点（発馬、各角、残り 600m、ゴール。50m 以内はまとめる）の間の区間ごとに、各馬の行動（先頭からの秒差の変化 Δ秒差）を
     A1 型の方策 d_gap ~ StudentT(ν, Xw + b0 + α_j + γ_h, σ) から出す。200m 標識ごとに状態（順位・秒差・前との差・前 0.3 秒の頭数・
     残り距離・実測のペース・先行努力）を走らせた値で作り直し、区間の残りの平均の行動のうち、その 200m の分だけを進める
     （区間の雑音は区間の始めに 1 回引き、距離の割合で配る）。S0 は状態が無いので、最初の観測点の秒差を 1 回で引いて距離で比例配分する
  4. 出力：各地点の秒差と先頭の時計から、各馬の 200m ごとの通過時刻・各角の順位と馬身差（B5：秒 → 記号（最も近い幅）→ 馬身）・
     上がり 3F・ゴールを 1 回の走りから読む（R4）
能力：B2 最終形の予測平均 fig_mean（速い流れのバケツは走らせたペースで決める）と発揮度 ρ（サンプルでは学習期間の ρ をレース内で中心化した経験分布から引き、較正の倍率 rho_scale を掛ける、
点では 0）。移動と消耗の (vc, W) モデルは使わない（8.6）。ペースへの応答は方策の pace の項と、M2 の実測関係に合わせる補正（m2_k）で置く。
決定的モードとサンプルモードを分ける（教訓 4）：公開・評価の点予想は K 本のサンプルのうち平均の並びに最も近い 1 本（medoid）で、
1 回の走りとして矛盾が無い。範囲（rankRange・last3Range）と確率はサンプルの分布から作る。
"""
import argparse
from functools import cache
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402
import policy_signal as ps  # noqa: E402
import transitions as tr  # noqa: E402
import obs_model as om  # noqa: E402
import courses as cs  # noqa: E402
import elevation as el  # noqa: E402

ps.ABILITY = list(cc.ABILITY_C)
NEAR_S = tr.NEAR_S
ABREAST_S = 0.1          # 秒：角でこれ未満の差の馬は 1 つの併走群（内外の幾何の参考の規則）
MARK = 200.0
RHO_CLIP = (0.005, 0.995)   # 発揮度の経験分布の両端の打ち切り（極端な止まり方を 1 本の走りの外れ値にしない）
FIG_CLIP = (0.0005, 0.9995) # 能力の予測平均の打ち切り（学習期間の分布の分位点。B2 の figure が異常な 1 走で −6 になる馬が 2 頭いる）
STATIC = ['waku', 'field', 'past_first_rank', 'past_lead_rate', 'past_first_n', 'pace_expected', 'distance', 'going', 'cls', 'weight', 'age',
          'surface', 'blinker', 'venue', 'track', 'kind', 'sex', 'minarai', 'rating_pre', 'bw_prior', 'bw_prior_imputed', 'figure_sd',
          'jockey', 'horse'] + [f'past_{k}{c}' for k in 'rgl' for c in (1, 2, 3, 4)] + ['past_last3']
# 走りの中で動く列（200m ごとに作り直す）と、サンプルごとに変わる能力の列
DYN = {'rank_start', 'gap_start', 'dist_remaining', 'pace_actual_z', 'gap_ahead', 'n_ahead_03', 'gap_behind_prev', 'lane_start', 'seg_len',
       'pace_actual', 'pace_mark', 'effort_proxy', 'fig_mean', 'perf_rho', 'seg_max_curv', 'seg_grad', 'seg_grad_avail'}


def vars_of(name):
    body = name.split(':', 1)[1]
    return [p.split('[')[0].split('=')[0] for p in body.split('*')]


# ------------------------------------------------------------------------------------------------ 方策
class Policy:
    """1 区分の方策（c_policy.py の推定）。点：事後平均。サンプル：γ を事後から、未知の馬は N(0, τ_γ)。"""

    def __init__(self, path):
        o = ps.load_fit(path)
        f, self.scales, self.extra = o['fit'], o['scales'], o['extra']
        self.cls = self.scales['cls']
        P = f['P']
        gl = f['params']['g_loc'].double()
        gp = ps.split_global(gl, 't', P)
        self.w = gp['w'].numpy()
        self.b0, self.sigma, self.nu = float(gp['b0']), float(gp['sigma']), float(gp['nu'])
        s = ps.posterior_summary(f, S=400)
        self.tau_g = s['tau_gamma']['mean']
        self.alpha = {} if f['cfg'].get('drop_jockey') else dict(zip(f['jockeys'], s['alpha']['mean'].astype(float)))
        dr = ps.draws(f, 200, seed=1)
        g = (ps.split_global(dr['glob'], 't', P)['tau_g'][:, None] * dr['zc']).cpu().numpy()
        self.gmean = dict(zip(f['horses'], g.mean(0)))
        self.gsd = dict(zip(f['horses'], g.std(0)))

    def X(self, df):
        raw, _ = ps._raw(df, self.cls, self.scales)
        return ((raw - self.scales['col_mean']) / self.scales['col_sd'])[:, self.scales['keep']]

    def mu(self, df):
        """参照用（遅い）：全列から作る平均。static + dynamic と同じ値になる（check で照合）。"""
        return self.X(df) @ self.w + self.b0

    def static(self, df_n):
        """発走前に決まる列の寄与（n,）と、動く列の名前の対応。動く列（DYN）の値は何でもよい。"""
        raw, names = ps._raw(df_n, self.cls, self.scales)
        if not hasattr(self, 'idx'):
            S = self.scales
            wf = np.zeros(len(names))
            wf[S['keep']] = self.w
            self.wf, self.cm, self.idx = wf / S['col_sd'], S['col_mean'], {nm: j for j, nm in enumerate(names)}
            self.dyn = np.array([any(v in DYN for v in vars_of(nm)) for nm in names])
        st = ~self.dyn
        return ((raw[:, st] - self.cm[st]) * self.wf[st]).sum(1) + self.b0

    def dynamic(self, vals):
        """動く列（vals：変数 → 配列）の寄与。ps._raw と同じ列の作り方（標準化・スプライン・欠損の指示・スプライン同士の積）。"""
        S, k = self.scales, ps.key_of(self.cls)
        out, z = {}, {}
        for c in S['num']:
            if c not in vals:
                continue
            v = np.asarray(vals[c], float)
            m = np.isnan(v)
            zz = np.where(m, 0.0, (v - S['num'][c][0]) / S['num'][c][1])
            z[c] = zz
            if c in ps.SPLINE_VARS[k]:
                for i, b in enumerate(ps.rcs_basis(zz, S['knots'][c])):
                    out[f'f:{c}[{i}]'] = b
            else:
                fam = 'f' if c in ps.LINEAR_STATE[k] else ('h' if c in ps.ABILITY else 'g')
                out[f'{fam}:{c}'] = zz
            if c in S['miss']:
                out[f'miss:{c}'] = m.astype(float)
        sv = ps.SPLINE_VARS[k]
        pairs = [('pace_expected', 'waku')] if k == 'S0' else [(a, b) for i, a in enumerate(sv) for b in sv[i + 1:]]
        for a, b in pairs:
            if a in z and b in z:
                out[f'f:{a}*{b}'] = z[a] * z[b]
        want = {nm for nm, d in zip(self.idx, self.dyn) if d}
        assert want == set(out), (self.cls, sorted(want ^ set(out)))
        mu = 0.0
        for nm, col in out.items():
            j = self.idx[nm]
            mu = mu + (col - self.cm[j]) * self.wf[j]
        return mu

    def effects(self, jockeys, horses, K, rng, sample):
        """(K, n) の α + γ。"""
        a = np.array([self.alpha.get(j, 0.0) for j in jockeys])
        gm = np.array([self.gmean.get(h, 0.0) for h in horses])
        if not sample:
            return np.broadcast_to(a + gm, (K, len(horses))).copy()
        gs = np.array([self.gsd.get(h, self.tau_g) for h in horses])
        return a + gm + gs * rng.standard_normal((K, len(horses)))


def load_policies(window, seed):
    return {c: Policy(cc.OUT / f'policy_{window}_{c}_s{seed}.pt') for c in cc.CLASSES}


# ------------------------------------------------------------------------------------------------ コースの型と先頭の時計
def race_points(t):
    """遷移表の行から、各レースの観測点の並び ((kind, pos), ...) と区間ごとの (seg_max_curv, seg_grad, seg_grad_avail)。"""
    s = t.drop_duplicates(['RACE_CODE', 'seg_no'])[['RACE_CODE', 'seg_no', 'seg_from', 'seg_to', 'dist_remaining', 'seg_len', 'distance',
                                                     'seg_max_curv', 'seg_grad', 'seg_grad_avail']].sort_values(['RACE_CODE', 'seg_no'])
    out = {}
    for code, g in s.groupby('RACE_CODE', sort=False):
        if g.seg_no.iloc[0] != 0 or (np.diff(g.seg_no.to_numpy()) != 1).any():
            continue          # 区間が飛んでいるレース（観測の欠け）は型の候補にしない
        D = float(g.distance.iloc[0])
        pts = [('start', 0.0)] + [(k, round(D - float(r) + float(L), 1)) for k, r, L in zip(g.seg_to, g.dist_remaining, g.seg_len)]
        seg = tuple((float(a), float(b), int(c)) for a, b, c in zip(g.seg_max_curv, np.nan_to_num(g.seg_grad, nan=-999), g.seg_grad_avail))
        out[code] = (tuple(pts), seg)
    return out


def course_templates(t, races, before):
    """（場・コース・距離）ごとの、締切より前のレースで最も多い観測点の並び（予想するレースの型。対象レース自身の観測は使わない）。"""
    pts = race_points(t[t.date < before])
    df = pd.DataFrame({'code': list(pts), 'shape': list(pts.values())})
    rc = races.loc[df.code]
    df['key'] = list(zip(rc.venue.to_numpy(), rc.track.to_numpy(), rc.distance.to_numpy()))
    out = {}
    for key, g in df.groupby('key'):
        vc = g['shape'].map(lambda s: s[0]).value_counts()
        best = vc.index[0]
        seg = g[g['shape'].map(lambda s: s[0]) == best]['shape'].iloc[0][1]
        out[key] = {'points': best, 'seg': seg, 'races': int(len(g)), 'share': float(vc.iloc[0] / len(g))}
    return out


@cache
def load_curve(venue, track, distance):
    """当日馬場を使うときだけ、コースごとに全試行共通の曲率を用意する。"""
    from track_load import LoadCurve
    return LoadCurve(cs.race_course(venue, track, distance))


def lead_marks(D):
    n = int(np.floor((D - 1e-6) / MARK)) + 1
    return D - MARK * np.arange(n)[::-1]          # D − 200k（k ≥ 0、> 0）、昇順


def time_at(lead, D, x):
    m = lead_marks(D)
    return float(np.interp(x, np.r_[0.0, m], np.r_[0.0, lead])) if len(lead) == len(m) else np.nan


class PaceModel:
    """先頭の時計（C-p1）。dev_j = a_b(j)·P + s_b(j)·Z、P = c0 + c1·pe + e。芝ダ別、標識の位置の割合を 10 の箱に分ける。"""
    BINS = 10

    def __init__(self, races, t, before):
        self.norms = tr.mark_norms(races, '20250601')        # 公開系の尺度（遷移表・方策と同じ）
        pe = t[t.seg_cat == 'S0'].drop_duplicates('RACE_CODE').set_index('RACE_CODE').pace_expected
        tb = races[(races.date < before) & races.lead.notna()].copy()
        rows = []
        for code, r in tb.iterrows():
            std = self._std(r)
            if std is None or len(std) != len(r.lead):
                continue
            D = float(r.distance)
            dev = np.asarray(r.lead, float) - std
            P = time_at(np.asarray(r.lead, float), D, 600.0) - time_at(std, D, 600.0)
            m = lead_marks(D)
            for x, d in zip(m, dev):
                rows.append((code, int(r.surface), min(int(x / D * self.BINS), self.BINS - 1), P, d, pe.get(code, np.nan)))
        d = pd.DataFrame(rows, columns=['code', 'surface', 'bin', 'P', 'dev', 'pe'])
        self.a, self.s, self.c = {}, {}, {}
        for (sf, b), g in d.groupby(['surface', 'bin']):
            ok = g.P.notna() & g.dev.notna()
            a = float((g.P[ok] * g.dev[ok]).sum() / (g.P[ok] ** 2).sum())
            self.a[(sf, b)] = a
            self.s[(sf, b)] = float(np.std(g.dev[ok] - a * g.P[ok]))
        rr = d.drop_duplicates('code').dropna(subset=['P', 'pe'])
        for sf, g in rr.groupby('surface'):
            c1, c0 = np.polyfit(g.pe, g.P, 1)
            res = g.P - (c0 + c1 * g.pe)
            self.c[sf] = {'c0': float(c0), 'c1': float(c1), 'sd': float(res.std()), 'races': int(len(g)),
                          'corr': float(np.corrcoef(g.pe, g.P)[0, 1])}
        self.info = {'c': self.c, 'a': {f'{k[0]}_{k[1]}': v for k, v in self.a.items()}, 's': {f'{k[0]}_{k[1]}': v for k, v in self.s.items()},
                     'before': before, 'races': int(d.code.nunique())}
        self.late = None

    def _std(self, r):
        exact, loose, _, _ = self.norms
        std = exact.get((r.venue, r.track, r.distance))
        if std is None:
            std = loose.get((r.surface, r.distance))
        return std

    def lead(self, race, pe, K, rng, sample, le=np.nan):
        """(K, marks) の先頭の累積時刻と (K,) の P。"""
        std = self._std(race)
        D = float(race.distance)
        m = lead_marks(D)
        sf = int(race.surface)
        c = self.c[sf]
        if not np.isfinite(pe):
            raise ValueError(f'予想のペースが無い：{race.name}')
        P = np.full(K, c['c0'] + c['c1'] * pe)
        Z = np.zeros(K)
        if sample:
            P = P + c['sd'] * rng.standard_normal(K)
            Z = rng.standard_normal(K)
        bins = np.minimum((m / D * self.BINS).astype(int), self.BINS - 1)
        a = np.array([self.a[(sf, b)] for b in bins])
        s = np.array([self.s[(sf, b)] for b in bins])
        lead = std[None, :] + P[:, None] * a[None, :] + Z[:, None] * s[None, :]
        lead = np.maximum.accumulate(lead, axis=1)
        return self.late_adjust(race, lead, P, le, rng, sample), P

    # 論点 P2（オーナーの回答「P2 を採る」2026-12-06）：先頭の終盤の時計に v2.0 の上がりの予想（レース平均）を事前として入れる（C-p1 の後半版）。
    # L = 先頭の最後の 600m の時計 − コース標準の最後の 600m、x = v2.0 の上がりの予想のレース平均 − 同じ標準。L = d0 + d1·x + d2·P + sd·e。
    # 係数は選定期間（2025-06〜08）の v2.0 の予想（outputs/v3/v20_sel_seed<seed>.pkl、締切前で学習した v2.0）のあるレースで 1 回だけ当てる。
    # 本ごとに、600m の標識より後ろの先頭の時刻を、残りの距離の割合で比例してずらし、最後の 600m を L に合わせる（600m までの時計は C-p1 のまま）。
    # v2.0 の予想の無いレース（le が NaN）は P2 なしの元の時計
    def late_point(self, race, lead_row):
        D = float(race.distance)
        m = lead_marks(D)
        std = self._std(race)
        if std is None or len(std) != len(m) or D <= 600 or len(lead_row) != len(m):
            return None
        j = int(np.flatnonzero(np.isclose(m, D - 600.0))[0])
        std_late = float(std[-1] - std[j])
        return j, std_late, float(lead_row[-1] - lead_row[j]) - std_late

    def fit_late(self, races, le):
        rows = []
        for code, v in le.items():
            if code not in races.index or np.isnan(v):
                continue
            r = races.loc[code]
            if not isinstance(r.lead, np.ndarray) and not isinstance(r.lead, list):
                continue
            lp = self.late_point(r, np.asarray(r.lead, float))
            std = self._std(r)
            if lp is None:
                continue
            j, std_late, L = lp
            P = time_at(np.asarray(r.lead, float), float(r.distance), 600.0) - time_at(std, float(r.distance), 600.0)
            rows.append((code, int(r.surface), v - std_late, P, L))
        d = pd.DataFrame(rows, columns=['code', 'surface', 'x', 'P', 'L']).dropna()
        X = np.c_[np.ones(len(d)), d.x, d.P]
        coef, *_ = np.linalg.lstsq(X, d.L.to_numpy(), rcond=None)
        res = d.L.to_numpy() - X @ coef
        # 比べる物：P2 なしの元の時計が持つ L の期待（a_b·P の和の差）。同じレースでの残差の sd
        base = []
        for code, sf, P in zip(d.code, d.surface, d.P):
            r = races.loc[code]
            D = float(r.distance)
            m = lead_marks(D)
            bins = np.minimum((m / D * self.BINS).astype(int), self.BINS - 1)
            a = np.array([self.a[(sf, b)] for b in bins])
            j = int(np.flatnonzero(np.isclose(m, D - 600.0))[0])
            base.append(P * (a[-1] - a[j]))
        base_res = d.L.to_numpy() - np.array(base)
        self.late = {'d0': float(coef[0]), 'd1': float(coef[1]), 'd2': float(coef[2]), 'sd': float(res.std(ddof=3)), 'races': int(len(d)),
                     'corr_x': float(np.corrcoef(d.x, d.L)[0, 1]), 'sd_L': float(d.L.std()), 'sd_without_p2': float(base_res.std()),
                     'bias_without_p2': float(base_res.mean()), 'mae_without_p2': float(np.abs(base_res).mean()), 'mae_with_p2': float(np.abs(res).mean())}
        self.info['late'] = self.late
        return self.late

    def late_adjust(self, race, lead, P, le, rng, sample):
        if self.late is None or le is None or np.isnan(le):
            return lead
        lp = self.late_point(race, lead[0])
        if lp is None:
            return lead
        j, std_late, _ = lp
        L = self.late['d0'] + self.late['d1'] * (le - std_late) + self.late['d2'] * P
        if sample:
            L = L + self.late['sd'] * rng.standard_normal(len(P))
        cur = lead[:, -1] - lead[:, j] - std_late
        m = lead_marks(float(race.distance))
        w = (m[j:] - m[j]) / 600.0
        lead = lead.copy()
        lead[:, j:] += (L - cur)[:, None] * w[None, :]
        return np.maximum.accumulate(lead, axis=1)

    def actual(self, race, lead, x):
        """leader_pace と同じ：x 以前の最後の標識での (累積時刻 − 標準、標識の位置、z)。lead は (K, marks)。"""
        D = float(race.distance)
        m = lead_marks(D)
        j = int(np.searchsorted(m, x + 1e-6)) - 1
        K = lead.shape[0]
        if j < 0:
            return np.full(K, np.nan), np.nan, np.full(K, np.nan)
        exact, loose, z_exact, z_loose = self.norms
        std = self._std(race)
        zs = z_exact.get((race.venue, race.track, race.distance))
        if zs is None or zs[2] < tr.Z_MIN_RACES:
            zs = z_loose.get((race.surface, race.distance))
        z = np.full(K, np.nan)
        if zs is not None and len(zs[0]) == len(m) and np.isfinite(zs[1][j]) and zs[1][j] > 0:
            z = (lead[:, j] - zs[0][j]) / zs[1][j]
        pa = lead[:, j] - std[j] if std is not None and len(std) == len(m) else np.full(K, np.nan)
        return pa, float(m[j]), z


# ------------------------------------------------------------------------------------------------ 出走馬の発走前の列
def past_gap_means(t):
    """(horse, seg_cat) ごとの、走ごとの始点の秒差の平均の累積（effort_proxy の「過去走の同区分の平均」を任意の日付で引くため）。"""
    q = t[t.seg_cat != 'S0'].groupby(['ride_id', 'seg_cat'], sort=False).agg(m=('gap_start', 'mean'), horse=('horse', 'first'),
                                                                               date=('date', 'first')).reset_index()
    q = q.sort_values(['horse', 'seg_cat', 'date'])
    g = q.groupby(['horse', 'seg_cat'], sort=False).m
    q['csum'], q['cnt'] = g.cumsum(), g.cumcount() + 1
    return q[['horse', 'seg_cat', 'date', 'csum', 'cnt']]


def lookup_past_mean(pgm, horses, date):
    """各馬・S1〜S3 の、date より厳密に前の走の平均。無ければ NaN。"""
    out = {c: np.full(len(horses), np.nan) for c in ('S1', 'S2', 'S3')}
    sub = pgm[pgm.horse.isin(set(horses)) & (pgm.date < date)]
    last = sub.groupby(['horse', 'seg_cat']).tail(1).set_index(['horse', 'seg_cat'])
    for c in out:
        for i, h in enumerate(horses):
            if (h, c) in last.index:
                r = last.loc[(h, c)]
                out[c][i] = float(r.csum / r.cnt)
    return out


def field_rows(t, code):
    """そのレースの出走馬の発走前の列（S0 の行、無ければその馬のどれかの行）。"""
    q = t[t.RACE_CODE == code].sort_values(['UMABAN', 'seg_no'])
    return q.drop_duplicates('UMABAN').reset_index(drop=True)


# ------------------------------------------------------------------------------------------------ 状態
def relations(gap):
    """(K, n) の秒差から、前の馬との差・前 0.3 秒以内の頭数・後ろの馬との差（transitions.relations を K 本に）。"""
    g = gap[:, :, None]
    o = gap[:, None, :]
    ahead, behind = o < g, o > g
    am = np.where(ahead, o, -np.inf).max(2)
    ga = np.where(np.isfinite(am), gap - am, np.nan)
    nn = (ahead & (o >= g - NEAR_S)).sum(2).astype(float)
    bm = np.where(behind, o, np.inf).min(2)
    gb = np.where(np.isfinite(bm), bm - gap, np.nan)
    return ga, nn, gb


def norm_rank(gap):
    n = gap.shape[1]
    r = pd.DataFrame(gap.T).rank(method='average').to_numpy().T
    return (r - 1) / max(n - 1, 1)


def lanes(gap, habit, prev=None):
    """角の進路スロット（0 = 内、幾何の参考の規則。v2.0 と同じく列ごとにリセットしない）。
    併走群（隣との差 ABREAST_S 未満でつながる馬）の中の位置（群の中は過去走の内外の癖 habit の小さい順）を基本に、
    前の角のスロット prev から内へは 1 つまでしか戻らない（外を回った馬が次の角で急にラチ沿いに戻らない）。
    戻り値は（群の中の位置 ＝ 方策の状態 lane_start と同じ定義（遷移表の l<c>）、表示するスロット）。"""
    K, n = gap.shape
    out = np.zeros((K, n))
    for k in range(K):
        o = np.argsort(gap[k], kind='stable')
        grp = [o[0]]
        for a, b in zip(o[:-1], o[1:]):
            if gap[k, b] - gap[k, a] < ABREAST_S:
                grp.append(b)
                continue
            out[k, grp] = np.argsort(np.argsort(habit[grp], kind='stable'), kind='stable')
            grp = [b]
        out[k, grp] = np.argsort(np.argsort(habit[grp], kind='stable'), kind='stable')
    shown = out if prev is None else np.maximum(out, prev - 1)
    return out, shown


# ------------------------------------------------------------------------------------------------ 1 レース
def v20_late3(window, seed):
    """v2.0 の上がりの予想のレース平均（秒）。v3 が保存した v2.0 の窓の予想（締切前で学習）。その seed の版が無ければ止まる。"""
    b = pd.read_pickle(cc.ROOT / 'outputs' / 'v3' / f'v20_{window}_seed{seed}.pkl')
    return b.groupby('RACE_CODE').last3.mean()


def late_prior_from(path):
    """v2.0 の公開形式のファイルから、上がりの予想のレース平均（P2 の事前）。"""
    v2 = json.loads(Path(path).read_text(encoding='utf-8'))['races']
    return pd.Series({k: float(np.mean([h['last3'] for h in r['horses'].values()])) for k, r in v2.items()})


class Sim:
    def __init__(self, window, seed, t=None, races=None, pol=None, noise=None, m2_k=None, calib=True, rho_scale=None, p2=True):
        """noise・m2_k を省くと、選定期間の較正（outputs/v4/c/calib_s<seed>.json、c_calibrate.py）を使う。較正が無ければ止まる。
        calib=False は較正そのものを作るときだけ：noise・m2_k・rho_scale を全部渡し、範囲の半幅は UNCALIBRATED_H。"""
        self.window, self.seed = window, seed
        if calib:
            cal = json.loads((cc.OUT / f'calib_s{seed}.json').read_text(encoding='utf-8'))
            noise = cal['noise'] if noise is None else noise
            m2_k = cal['m2_k'] if m2_k is None else m2_k
            rho_scale = cal['rho_scale'] if rho_scale is None else rho_scale
            self.h = cal['h']
        else:
            if noise is None or m2_k is None or rho_scale is None:
                raise ValueError('calib=False では noise・m2_k・rho_scale を渡す')
            cal, self.h = {}, UNCALIBRATED_H
        self.calib = cal
        self.fit_end = cc.WINDOWS[window]['fit_end']
        self.t = cc.policy_table() if t is None else t
        self.races = pd.read_pickle(cc.OUT4 / 'races.pkl') if races is None else races
        self.pol = load_policies(window, seed) if pol is None else pol
        self.tmpl = course_templates(self.t, self.races, self.fit_end)
        self.pace = PaceModel(self.races, self.t, self.fit_end)
        # 論点 P2：v2.0 の上がりの予想のレース平均（RACE_CODE → 秒）。係数は選定期間の v2.0 の予想で当てる（どの窓でも同じ）。
        # 予想する窓の v2.0 の予想は outputs/v3/v20_<window>_seed<seed>.pkl（sel・rep）。公開の出馬表のレースは呼ぶ側が late_prior に足す
        self.late_prior = pd.Series(dtype=float)
        if p2:
            self.pace.fit_late(self.races, v20_late3('sel', seed))
            if window in ('sel', 'rep'):
                self.late_prior = v20_late3(window, seed)
        self.pgm = past_gap_means(self.t)
        ab = cc.ability_table()
        self.ab = ab.set_index(['RACE_CODE', 'UMABAN'])
        # 発揮度の分布はレース内で中心化した値から引く：ρ にはレース共通の部分（馬場・流れ）があり、各馬に独立に全体の分布から
        # 引くとレース内のばらつきが大きくなりすぎる。秒差はレース内の差しか見ないので、共通の部分は隊列に効かない
        ar = ab[(ab.date < self.fit_end) & ab.rho.notna()]
        rho = (ar.rho - ar.groupby('RACE_CODE').rho.transform('mean')).to_numpy()
        lo, hi = np.quantile(rho, RHO_CLIP)
        self.rho_pool = rho[(rho >= lo) & (rho <= hi)]
        self.rho_scale = rho_scale
        self.fig_clip = tuple(np.quantile(ab[ab.date < self.fit_end].fig_mean.dropna(), FIG_CLIP))
        # 海外の走のある、JRA の出走が無い馬（論点 P11、オーナーの回答「そのレースの平均」2026-12-06）：B2 の状態の初期値は JRA の初出走の
        # 水準なので、そのレースの JRA の出走がある馬の fig_pre_ctx の平均で置く。必要な表：B2 の観測前の走の数（figure_b2.pkl）と、
        # 馬ごとの最初の海外の走の日（c_card.py が DB から作る overseas_first.pkl。無ければ止まる）
        fb2 = pd.read_pickle(cc.OUT4 / 'figure_b2.pkl')
        self.n_obs = pd.Series(fb2.n_obs_before_p_public.to_numpy(), index=pd.MultiIndex.from_arrays([fb2.RACE_CODE, fb2.UMABAN.astype(int)]))
        op = cc.OUT / 'overseas_first.pkl'
        if not op.exists():
            raise FileNotFoundError(f'{op} が無い：c_card.overseas_first(<today>) で作るか、outputs/v4/c から複写する（論点 P11 の規則に要る）')
        self.overseas_first = pd.read_pickle(op)
        self.thr = ab.attrs['fast_threshold']
        self.noise, self.m2_k = noise, m2_k
        self.substeps = True          # 200m 標識ごとに状態を作り直す（False は観測点の区間を 1 歩で進める。確認用）

    def gi_bands(self):
        """GⅠ の表示のペースの帯（v2.0 と同じ決め方：締切より前の GⅠ の予想のペースの 3 分位点）。予想のペースは P の中央値 = c0 + c1 × pe。"""
        s0 = self.t[(self.t.seg_cat == 'S0') & (self.t.date < self.fit_end)].drop_duplicates('RACE_CODE').set_index('RACE_CODE')
        gi = self.races[(self.races.cls == 7) & (self.races.date < self.fit_end)]
        pe = s0.pace_expected.reindex(gi.index)
        pred = [self.pace.c[int(sf)]['c0'] + self.pace.c[int(sf)]['c1'] * v for sf, v in zip(gi.surface, pe) if not np.isnan(v)]
        return tuple(float(v) for v in np.quantile(pred, [1 / 3, 2 / 3])), len(pred)

    def pace_scale(self, race):
        """表示のペースの H/M/S の物差し（どの基準か basis と境界 bands）。GⅠ は GⅠ どうしの帯、ほかは全レース共通の固定の帯。
        画面の「GⅠ比」は basis を見て出す。基準と境界は必ずこの 1 か所で決める。"""
        if int(race.cls) == 7:
            return {'basis': 'gi', 'bands': self.gi_bands()[0]}
        return {'basis': 'all', 'bands': PACE_BANDS}

    def simulate(self, code, K=400, sample=True, rng=None, pe_override=None, field=None, condition=None, regime=None):
        """1 レースを K 本走らせる。sample=False は決定的モード（雑音・発揮度・γ の幅・ペースの残差なし）。
        field：発走前の列の表（既定は遷移表のそのレースの行。公開する将来のレースは出馬表から作ったもの）。"""
        rng = rng or np.random.default_rng(self.seed)
        race = self.races.loc[code] if field is None else field.attrs['race']
        D = float(race.distance)
        key = (race.venue, race.track, race.distance)
        if key not in self.tmpl:
            return None
        tm = self.tmpl[key]
        pts, segs = list(tm['points']), tm['seg']
        f = field_rows(self.t, code) if field is None else field
        n = len(f)
        if n < 3:
            return None
        nums = f.UMABAN.astype(int).to_numpy()
        horses, jockeys = f.horse.astype(str).tolist(), f.jockey.astype(str).tolist()
        if field is None:
            abk = self.ab.reindex(pd.MultiIndex.from_arrays([[code] * n, nums]))
            fig_pre, b_fast, fsd = abk.fig_pre_ctx.to_numpy(), abk.b_fast.fillna(0).to_numpy(), abk.figure_sd.to_numpy()
            n_obs = self.n_obs.reindex(pd.MultiIndex.from_arrays([[code] * n, nums])).to_numpy(float)
        else:
            fig_pre, b_fast, fsd = f.fig_pre_ctx.to_numpy(), f.b_fast.fillna(0).to_numpy(), f.figure_sd.to_numpy()
            n_obs = f.n_obs.to_numpy(float)
        pe = float(f.pace_expected.iloc[0]) if pe_override is None else pe_override
        late = float(self.late_prior.get(code, np.nan))
        if self.window == 'pub' and self.pace.late is not None and np.isnan(late):
            raise ValueError(f'{code}：v2.0 の上がりの事前（P2）が無い。sim.late_prior に足す')     # sel・rep は v2.0 の対象外のレースがあるので P2 なしで走る
        if regime is None:
            lead, P = self.pace.lead(race, pe, K, rng, sample, le=late)
        else:
            if condition is not None or not sample or not any(p.startswith("c") for p in pts[1][0].split("+")):
                raise ValueError("Regime pilot requires an initial corner without a second intervention")
            lead, P, leaders = regime(self.pace, race, pe, K, rng, late, nums)
        fast = (P <= (self.thr['dirt'] if race.surface == 1 else self.thr['turf'])).astype(float)
        fig_pre = np.clip(fig_pre, *self.fig_clip)
        ov = np.array([h in self.overseas_first.index and self.overseas_first[h] < race.date for h in horses])
        field_avg = (n_obs == 0) & ov
        known = n_obs > 0
        if field_avg.any() and known.any():
            fig_pre = fig_pre.copy()
            fig_pre[field_avg] = fig_pre[known].mean()
        else:
            field_avg = np.zeros(n, bool)
        fig = fig_pre[None, :] + fast[:, None] * b_fast[None, :]
        rho = self.rho_scale * rng.choice(self.rho_pool, size=(K, n)) if sample else np.zeros((K, n))
        pmean = lookup_past_mean(self.pgm, horses, race.date)
        base = f[STATIC].copy()
        if field_avg.any():      # 論点 P11：レーティング（能力の列のもう 1 つ。見たことの無い馬は 0 ＝ 初出走の水準）も同じ馬の平均で置く
            base.loc[field_avg, 'rating_pre'] = float(np.nanmean(base.rating_pre.to_numpy(float)[known]))
        base['pace_expected'] = pe
        base['figure_sd'] = fsd
        for c in DYN:
            base[c] = 0.0
        stat = {c: self.pol[c].static(base) for c in cc.CLASSES}
        habit = {c: f[f'past_l{c}'].fillna(f[f'past_l{c}'].median() if f[f'past_l{c}'].notna().any() else 0).to_numpy() + 1e-3 * nums
                 for c in (1, 2, 3, 4)}
        eff = {c: self.pol[c].effects(jockeys, horses, K, rng, sample) + stat[c][None, :] for c in cc.CLASSES}
        abil = {'fig_mean': fig.reshape(-1), 'perf_rho': rho.reshape(-1)}
        marks = lead_marks(D)
        at_point, at_mark, lane_at = {}, {}, {}
        # S0：最初の観測点の秒差を 1 回で引き、距離で比例配分する（S0 に走りの状態は無い）
        p1 = pts[1][1]
        ground = None
        if field is not None and 'track' in field.attrs:
            from track_load import LoadState
            ground = LoadState(code, nums, field.attrs['track'], lead, marks, p1, P)
            curve = load_curve(*key)
            lead = ground.lead
        vals = {**abil, **self._seg_vals(segs[0], D, 0.0, p1, K * n)}
        eps0 = self._noise('S0', K, n, rng, sample)
        y0_raw = self.pol['S0'].dynamic(vals).reshape(K, n) + eff['S0'] + eps0
        y0 = np.maximum(y0_raw, 0.0)
        gap = y0 - y0.min(1, keepdims=True)
        if regime is not None:
            if getattr(regime, 'conditional_s0', False):
                # 先頭馬が実際に最小になる雑音だけを採る（最大 40 回の引き直し。残りは下の固定で扱う）
                mu0, todo = y0_raw - eps0, np.flatnonzero(y0_raw.argmin(1) != leaders)
                for _ in range(40):
                    if not len(todo):
                        break
                    trial = mu0[todo] + self._noise('S0', len(todo), n, rng, sample)
                    ok = trial.argmin(1) == leaders[todo]
                    y0_raw[todo[ok]] = trial[ok]
                    todo = todo[~ok]
                regime.forced_share = len(todo) / K
                y0 = np.maximum(y0_raw, 0.0)
                gap = y0 - y0.min(1, keepdims=True)
                gap = gap * regime.s0_scale(K)[:, None]
            gap += 1e-5
            gap[np.arange(K), leaders] = 0.0
        for x in marks[marks < p1 + 1e-6]:
            at_mark[float(x)] = gap * min(x / p1, 1.0)
        at_point[0] = gap.copy()
        last_lane = None
        if condition is not None:
            from whatif_condition import place, reserve
            if not any(f"c{condition['corner']}" in k.split("+") for k, _ in pts[1:-1]):
                raise ValueError("Unavailable corner")
        for i in range(1, len(pts) - 1):
            s_kind, s_pos = pts[i]
            e_kind, e_pos = pts[i + 1]
            cls = 'S3' if e_kind.endswith('goal') else ('S2' if D - e_pos <= tr.LATE_M else 'S1')
            corner = [int(k[1]) for k in s_kind.split('+') if k.startswith('c')]
            if corner:
                fixed = condition is not None and condition["corner"] in corner
                if fixed:
                    gap, fixed_horse = place(gap, nums, condition["corner"], condition)
                    at_point[i-1] = gap.copy()
                    if s_pos in at_mark:
                        at_mark[s_pos] = gap.copy()
                ln, last_lane = lanes(gap, habit[corner[0]], last_lane)
                if fixed:
                    last_lane = reserve(gap, last_lane, fixed_horse, condition.get("lane"), ABREAST_S)
                    ln = last_lane.copy()
                lane_at[i] = last_lane
            else:
                ln = np.full((K, n), np.nan)
            gb_prev = relations(at_point[i - 2])[2] if i >= 2 else np.full((K, n), np.nan)   # ひとつ前の観測点（発馬なら無し）
            eps = self._noise(cls, K, n, rng, sample)
            grid = ([float(x) for x in marks if s_pos + 1e-6 < x < e_pos - 1e-6] if self.substeps else []) + [e_pos]
            x = s_pos
            for x_next in grid:
                ga, nn, _ = relations(gap)
                pa, pmk, pz = self.pace.actual(race, lead, x)
                vals = {**abil, **self._seg_vals(segs[i], D, x, e_pos, K * n),
                        'rank_start': norm_rank(gap).reshape(-1), 'gap_start': gap.reshape(-1), 'gap_ahead': ga.reshape(-1),
                        'n_ahead_03': nn.reshape(-1), 'gap_behind_prev': gb_prev.reshape(-1), 'lane_start': ln.reshape(-1),
                        'pace_actual': np.repeat(pa, n), 'pace_actual_z': np.repeat(pz, n), 'pace_mark': np.full(K * n, pmk),
                        'effort_proxy': (gap - pmean[cls][None, :]).reshape(-1)}
                mu = self.pol[cls].dynamic(vals).reshape(K, n) + eff[cls]
                if cls == 'S3' and self.m2_k:
                    mu = mu + self.m2_k * P[:, None] * (norm_rank(gap) - 0.5)
                proposal = gap + mu * (x_next - x) / (e_pos - x) + eps * (x_next - x) / (e_pos - s_pos)
                gap = (proposal if ground is None else
                       ground.advance(gap, proposal, last_lane, curve.mean(x, x_next), x, x_next))
                gap = gap - gap.min(1, keepdims=True)
                x = x_next
                hit = marks[np.isclose(marks, x_next)]
                if len(hit):
                    if ground is not None:
                        lead[:, marks == hit[0]] += ground.shift[:, None]
                    at_mark[float(hit[0])] = gap.copy()
            at_point[i] = gap.copy()
        res = {'code': code, 'race': race, 'D': D, 'K': K, 'nums': nums, 'horses': horses, 'jockeys': jockeys, 'points': pts,
               'gap': {pts[i + 1][0]: at_point[i] for i in at_point}, 'lane': {pts[i][0]: lane_at[i] for i in lane_at},
               'lead': lead, 'P': P, 'marks': marks, 'mark_gap': at_mark, 'pe': pe, 'template': {k: tm[k] for k in ('races', 'share')},
               'field_avg': nums[field_avg].tolist()}
        if ground is not None:
            if not np.isfinite(lead).all() or (np.diff(lead, axis=1) <= 0).any():
                raise ValueError(f'{code}：馬場反映後の先頭時計が不正です')
            res['trackSummary'] = ground.summary()
        return self._finish(res)

    def _noise(self, cls, K, n, rng, sample):
        if not sample:
            return np.zeros((K, n))
        p = self.pol[cls]
        sc = self.noise[cls] if isinstance(self.noise, dict) else self.noise
        return sc * p.sigma * rng.standard_t(p.nu, size=(K, n))

    @staticmethod
    def _seg_vals(seg, D, x, e_pos, N):
        return {'dist_remaining': np.full(N, D - x), 'seg_len': np.full(N, e_pos - x), 'seg_max_curv': np.full(N, seg[0]),
                'seg_grad': np.full(N, np.nan if seg[1] == -999 else seg[1]), 'seg_grad_avail': np.full(N, float(seg[2]))}

    def _finish(self, res):
        """時刻・上がり・ゴールを読む。"""
        D, lead, marks = res['D'], res['lead'], res['marks']
        K = lead.shape[0]
        kinds = [k for k, _ in res['points']]
        g600 = None
        for k, p in res['points']:
            if 'f600' in k:
                g600 = res['gap'][k]
        if g600 is None:
            g600 = res['mark_gap'].get(D - 600.0)
        ggoal = res['gap'][kinds[-1]]
        t_goal = lead[:, -1][:, None] + ggoal
        t600 = np.array([time_at(lead[k], D, D - 600.0) for k in range(K)])[:, None] + g600
        res['T'] = t_goal
        res['last3'] = t_goal - t600
        res['t600'] = t600
        return res


# ------------------------------------------------------------------------------------------------ 読み出し
def corner_of(res):
    out = {}
    for k, _ in res['points']:
        for part in k.split('+'):
            if part.startswith('c'):
                out[int(part[1])] = k
    return out


def medoid(res):
    """平均の並びに最も近い 1 本（全観測点の正規化順位の二乗誤差の和が最小）。"""
    R = np.stack([norm_rank(res['gap'][k]) for k in res['gap']], 0)      # (P, K, n)
    m = R.mean(1, keepdims=True)
    return int(np.argmin(((R - m) ** 2).sum((0, 2))))


def point_finish(res):
    """上がりとゴールの点：馬ごとのサンプルの中央値（上がり、先頭からのゴールの秒差）。範囲（分位点）の中心と同じ値になる。
    隊列（各角の順位・馬身・200m の通過）は 1 本の走り（medoid）のまま。上がりとゴールは 1 頭ずつの量で、1 本の走りの値は
    発揮度の 1 回の引きに引きずられる（選定期間：medoid の上がりは中央値より MAE が 0.18 秒悪い）。"""
    return np.median(res['last3'], 0), np.median(res['T'] - res['T'].min(1, keepdims=True), 0)


def per_horse(res, k=None):
    """馬ごとの表（v3 の evaluate と同じ列：ct<c> 角の秒差、gl<c> 馬身は 1 本の走り k（既定は medoid）、T・last3 は point_finish）。"""
    k = medoid(res) if k is None else k
    l3m, tm = point_finish(res)
    cmap = corner_of(res)
    rows = []
    gl = {c: om.seconds_to_lengths(res['gap'][kind][k], c, rule='nearest') for c, kind in cmap.items()}
    for i, num in enumerate(res['nums']):
        r = {'RACE_CODE': res['code'], 'UMABAN': int(num), 'T': float(tm[i]), 'last3': float(l3m[i]),
             'T_medoid': float(res['T'][k, i]), 'last3_medoid': float(res['last3'][k, i]),
             'lead600': float(time_at(res['lead'][k], res['D'], 600.0)), 'P': float(res['P'][k]), 'medoid': k}
        for c, kind in cmap.items():
            r[f'ct{c}'] = float(res['gap'][kind][k, i])
            r[f'gl{c}'] = float(gl[c][i])
        rows.append(r)
    return pd.DataFrame(rows)


UNCALIBRATED_H = {'rank': 0.25, 'last3': 0.25}     # 較正を作るときだけ（Sim(calib=False)）


def dist_summary(res, h):
    """サンプルの分布：最初の観測点で先頭の確率、勝つ確率、各角の順位と上がりの (0.5 − h, 0.5, 0.5 + h) 点。
    h は選定期間で表示上の被覆率が 50% になるよう合わせた半幅（Sim.h）。"""
    hr, hl = h['rank'], h['last3']
    K, n = res['T'].shape
    first = res['gap'][res['points'][1][0]]
    lead_p = (first <= first.min(1, keepdims=True) + 1e-9).mean(0)
    win_p = (res['T'] <= res['T'].min(1, keepdims=True) + 1e-9).mean(0)
    out = {'firstLeadProb': lead_p, 'winProb': win_p, 'rankQ': {}, 'last3Q': np.quantile(res['last3'], [.5 - hl, .5, .5 + hl], axis=0)}
    for c, kind in corner_of(res).items():
        rk = np.argsort(np.argsort(res['gap'][kind], 1, kind='stable'), 1, kind='stable') + 1
        out['rankQ'][c] = np.quantile(rk, [.5 - hr, .5, .5 + hr], axis=0)
    fr = np.argsort(np.argsort(res['T'], 1, kind='stable'), 1, kind='stable') + 1
    out['finishQ'] = np.quantile(fr, [.25, .5, .75], axis=0)
    return out


PACE_BANDS = (-0.35, 0.2)       # GⅠ 以外の表示のペースの帯（v2.0 の pace_model.PACE_BANDS と同じ固定値）


def race_json(res, k=None, *, h, scale):
    """公開形式（pace_forecasts.json の races[<id>] と同じ形）に、分布と 200m ごとの通過時刻を足したもの。
    scale：ペースの H/M/S の物差し（Sim.pace_scale）。h：予想レンジの半幅（Sim.h）。渡し忘れると別の基準で表示されるので、どちらも既定値を置かない。"""
    k = medoid(res) if k is None else k
    cmap = corner_of(res)
    corners = sorted(cmap)
    n = len(res['nums'])
    ds = dist_summary(res, h)
    l3m, tm = point_finish(res)
    horses = {}
    gl = {c: om.seconds_to_lengths(res['gap'][cmap[c]][k], c, rule='nearest') for c in corners}
    for i, num in enumerate(res['nums']):
        pos = []
        for c in corners:
            g = res['gap'][cmap[c]][k]
            rank = int(np.argsort(np.argsort(g, kind='stable'), kind='stable')[i]) + 1
            lane = res['lane'].get(cmap[c])
            pos.append({'corner': c, 'rank': rank, 'gap': round(float(gl[c][i]), 2),
                        'lane': float(lane[k, i]) if lane is not None else 0.0, 'wantRank': rank, 'held': False, 'boxed': False,
                        'rankRange': [int(round(ds['rankQ'][c][0, i])), int(round(ds['rankQ'][c][2, i]))]})
        splits = [round(float(time_at(res['lead'][k], res['D'], x) + res['mark_gap'][x][k, i]), 2) for x in res['marks'] if x in res['mark_gap']]
        horses[str(num)] = {'positions': pos, 'last3': round(float(l3m[i]), 1), 'last3Free': round(float(l3m[i]), 1),
                            'kickDelay': 0.0, 'paceCost': 0.0,
                            'last3Range': [round(float(ds['last3Q'][0, i]), 1), round(float(ds['last3Q'][2, i]), 1)],
                            'v4': {'firstLeadProb': round(float(ds['firstLeadProb'][i]), 3), 'winProb': round(float(ds['winProb'][i]), 3),
                                   'finishRange': [int(round(ds['finishQ'][0, i])), int(round(ds['finishQ'][2, i]))], 'split200': splits}}
    T = tm
    fin = om.finish_seconds_to_lengths(T - T.min())
    for pos_, i in enumerate(sorted(range(n), key=lambda i: (T[i], res['nums'][i]))):
        horses[str(res['nums'][i])]['finish'] = {'rank': pos_ + 1, 'gap': round(float(fin[i]), 2)}
    bands = scale['bands']
    early = float(np.median(res['P']))          # レース単位の予想（上がりと同じく中央値。表示する 1 本の P は v4.runP）
    front = [int(res['nums'][i]) for i in np.argsort(-ds['firstLeadProb']) if ds['firstLeadProb'][i] >= 0.15]
    pace = {'early': round(early, 2), 'label': 'H' if early <= bands[0] else ('S' if early >= bands[1] else 'M'), 'bands': [round(b, 2) for b in bands],
            'basis': scale['basis'], 'frontRunners': front,
            'v4': {'prior': round(float(res['pe']), 2) if not np.isnan(res['pe']) else None,
                   'q': [round(float(v), 2) for v in np.quantile(res['P'], [.25, .5, .75])]}}
    return {'corners': corners, 'horses': horses, 'pace': pace,
            'v4': {'samples': int(res['K']), 'runShown': int(k), 'runP': round(float(res['P'][k]), 2), 'marks': [float(x) for x in res['marks']],
                   'points': [[kd, float(p)] for kd, p in res['points']], 'template': res['template'],
                   'fieldAverageAbility': [int(x) for x in res.get('field_avg', [])]}}


# ------------------------------------------------------------------------------------------------ 公開形式
VERSION = '4.0'
NOTES = ['v4 シミュレーター：発馬からゴールまで 200m 刻みで全馬を走らせ、1 本の走りから各角の順位・馬身差・200m ごとの通過を読む（隊列は同じ 1 回の走り）。',
         '上がりとゴールは、同じサンプルの馬ごとの中央値（範囲の中心）。',
         '各馬の行動（観測点の間の、先頭からの秒差の変化）は、過去の全 JRA 平地レースの遷移から推定した方策（状態・文脈・能力・騎手の癖 α・馬のスタイル γ）で決め、200m ごとに状態（順位・秒差・前との差・前の馬の数・残り距離・実際のペース）を作り直す。',
         '能力は時計の指数 figure の予測平均（B2 最終形：距離変更・馬場・頭数・クラスと、大頭数・速い流れ・距離延長・重不良・休み明けの馬ごとの得手不得手）。その日の出来（発揮度）は過去の実測の分布から引く。',
         '前半のペースは v2.0 のペースモデルの予想を先頭の時計に当てる。速い流れで前が止まる関係（ペース 1 秒あたり前後の上がり差、学習期間の実測 −0.26 秒）に合うよう、最後の区間に応答を足す。',
         f'サンプル（1 レース 1,000 本）の分布から範囲と確率を作り、表示する馬は平均の並びに最も近い 1 本（それ自体が 1 回の走り）。範囲は 2025 年 6〜8 月で表示上の被覆率が 50% になるよう合わせる。',
         '角の馬身は秒差を通過順の記号（角ごとの実測の幅）に直して JRA の記号の馬身に、ゴールは 1 秒 = 5.7 馬身。内外は併走群の中の位置（過去走の内外の癖による幾何の参考）。',
         'JRA の出走が無く海外の走がある馬は、能力（figure の予測平均とレーティング）をそのレースの JRA の出走がある馬の平均で置く（v4.fieldAverageAbility の馬番）。',
         'オッズ・人気・払戻・馬体重の増減・対象レースの結果は使わない。']


def clip_race(rj):
    """公開形式の範囲（app/paceForecast.ts の zod）に収め、範囲が表示の値を含むようにする。"""
    for h in rj['horses'].values():
        for p in h['positions']:
            p['gap'] = float(min(p['gap'], 60.0))
            p['lane'] = float(min(max(p['lane'], 0.0), 12.0))
            lo, hi = p['rankRange']
            p['rankRange'] = [max(1, min(lo, p['rank'])), max(hi, p['rank'])]
        for k in ('last3', 'last3Free'):
            h[k] = float(min(max(h[k], 28.0), 50.0))
        lo, hi = h['last3Range']
        h['last3Range'] = [float(min(max(min(lo, h['last3']), 28.0), 50.0)), float(min(max(max(hi, h['last3']), 28.0), 50.0))]
        h['finish']['gap'] = float(min(h['finish']['gap'], 80.0))
    rj['pace']['early'] = float(min(max(rj['pace']['early'], -10), 10))
    return rj


def publish(sim, K, seed, out_dir, *, regime_model, forecasts_path=None, fields=None, what_if=False):
    """公開中の forecasts.json のレースを v4 で走らせ、pace_forecasts.json（paddock.pace-forecast/v1）と forecasts.json（positions・last3 を
    v4 の 1 本の走りで置き換えたもの）を out_dir に書く。1 レースでも出せなければ、何も書かずに止まる。fields：{race_id: 出馬表から作った発走前の列}（遷移表に無い将来のレース）。"""
    forecasts_path = forecasts_path or (cc.ROOT / 'public' / 'data' / 'forecasts.json')
    fc = json.loads(Path(forecasts_path).read_text(encoding='utf-8'))
    have = set(sim.t.RACE_CODE.unique())
    races, skipped, trials = {}, [], {}
    gi_bands, n_gi = sim.gi_bands()
    for j, race in enumerate(fc['races']):
        code = race['id']
        f = (fields or {}).get(code)
        if f is None and code not in have:
            skipped.append([code, race['name'], 'no pre-race rows'])
            continue
        res = sim.simulate(code, K=K, rng=np.random.default_rng([seed, j]), field=f)
        if res is None:
            skipped.append([code, race['name'], 'no course template'])
            continue
        nums = sorted(int(h['number']) for h in race['horses'])
        if sorted(res['nums'].tolist()) != nums:
            skipped.append([code, race['name'], f'field mismatch {sorted(res["nums"].tolist())} vs {nums}'])
            continue
        rj = clip_race(race_json(res, h=sim.h, scale=sim.pace_scale(res['race'])))
        if f is not None:       # 出馬表のレース：何を入力にしたか（馬場、どの日までの結果か）を残す。同じ入力なら同じ予想になる
            import regime_card
            rj['v4']['inputs'] = f.attrs['inputs']
            names = {str(h['number']): h['name'] for h in race['horses']}
            rj['regimes'], trials[code] = regime_card.regimes(sim, code, f, regime_model, K=K, seed=seed, names=names)
            print(code, 'regimes', [(i['horse'], i['pace'], round(i['probability'], 4), i['samples'])
                                    for i in rj['regimes']['top']], 'other', round(rj['regimes']['other'], 4), flush=True)
        if what_if:
            from whatif_index import write_index
            write_index(res, Path(out_dir) / "what-if")
        races[code] = rj
        k = rj['v4']['runShown']
        cmap = corner_of(res)
        n = len(res['nums'])
        rank = {c: np.argsort(np.argsort(res['gap'][cmap[c]][k], kind='stable'), kind='stable') / max(n - 1, 1) for c in cmap}
        for h in race['horses']:
            i = int(np.flatnonzero(res['nums'] == h['number'])[0])
            pos = []
            for c in (1, 2, 3, 4):
                cc_ = c if c in rank else min(rank, key=lambda x: abs(x - c))
                pos.append(round(float(rank[cc_][i]), 4))
            h['positions'] = pos
            h['last3'] = rj['horses'][str(h['number'])]['last3']
        print(race['name'], 'corners', rj['corners'], flush=True)
    if skipped:
        raise ValueError(f'公開できないレースがある（対象から外すなら forecasts の入力から外す）：{skipped}')
    cov = sim.calib['coverage_at_h']
    width = {f'r{c}': [] for c in (1, 2, 3, 4)}
    width['last3'] = []
    for rj in races.values():
        for h in rj['horses'].values():
            width['last3'].append(h['last3Range'][1] - h['last3Range'][0])
            for q in h['positions']:
                width[f'r{q["corner"]}'].append(q['rankRange'][1] - q['rankRange'][0])
    targets = {t: {'coverage': float(cov['last3' if t == 'last3' else 'rank']), 'meanWidth': float(np.mean(w)) if w else 0.0,
                   'shown': bool(0.4 <= cov['last3' if t == 'last3' else 'rank'] <= 0.6), 'window': '2025-06〜08（選定期間）'}
               for t, w in width.items()}
    hr, hl = sim.h['rank'], sim.h['last3']
    intervals = {'alpha': [0.5 - hr, 0.5 + hr], 'alphaLast3': [0.5 - hl, 0.5 + hl], 'band': [0.4, 0.6], 'targets': targets}
    for rj in races.values():     # 被覆が帯に入らなかった対象の範囲は出さない（v2.0 と同じ決まり）
        for h in rj['horses'].values():
            if not targets['last3']['shown']:
                h.pop('last3Range', None)
            for q in h['positions']:
                if not targets[f'r{q["corner"]}']['shown']:
                    q.pop('rankRange', None)
    model = {'name': 'Paddock展開予想モデル', 'version': VERSION, 'trainingEnd': '2025-12-31', 'validation': '2025-09〜12', 'intervals': intervals,
             'kind': 'v4 simulator (docs/race-simulator-v4-c.md)', 'samples': K, 'calibration': sim.calib['noise'], 'm2_k': sim.m2_k, 'rho_scale': sim.rho_scale,
             'rangeHalfWidth': sim.h, 'notes': NOTES, 'skipped': skipped,
             'p2Late': {**(sim.pace.late or {}), 'appliedTo': [c for c in races if not np.isnan(float(sim.late_prior.get(c, np.nan)))]} if sim.pace.late else None,
             'v4Pace': {'giBands': list(gi_bands), 'giRaces': n_gi, 'bands': list(PACE_BANDS), 'rule': 'GⅠ は締切前の GⅠ の予想のペースの 3 分位点（v2.0 と同じ決め方）'}}
    pace = {'schema': 'paddock.pace-forecast/v1', 'revision': '1.1', 'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S'), 'model': model,
            'units': {'gap': '馬身（先頭から）', 'lane': '併走群の中の位置（0=内側、幾何の参考）', 'last3': '秒'}, 'races': races}
    fc['generatedAt'] = pace['generatedAt']
    fc['model'] = {**fc['model'], 'v4': {'version': VERSION, 'note': 'positions は v4 シミュレーターの表示する 1 本の走り、last3 は同じサンプルの馬ごとの中央値'}}
    fc['races'] = [r for r in fc['races'] if r['id'] in races]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'pace_forecasts.json').write_text(json.dumps(pace, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    (out_dir / 'forecasts.json').write_text(json.dumps(fc, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    if trials:
        import regime_trials
        files = {name: (out_dir / name).read_bytes() for name in regime_trials.FILES}
        for data in trials.values():
            regime_trials.write(data, out_dir / 'regime-trials', files)
    return pace, skipped


# ------------------------------------------------------------------------------------------------ CLI
def window_codes(sim, window):
    w = cc.WINDOWS[window]
    r = sim.races
    codes = r[(r.date >= w['start']) & (r.date <= w['end']) & r.complete].index
    have = set(sim.t.RACE_CODE.unique())
    return [c for c in codes if c in have]


def run_codes(sim, codes, K, seed, log=None):
    """レースごとに K 本走らせ、medoid の馬ごとの表と分布の要約を返す。乱数はレースの並びの番号とシードで決まる。"""
    rows, dist = [], {}
    for j, code in enumerate(codes):
        res = sim.simulate(code, K=K, rng=np.random.default_rng([seed, j]))
        if res is None:
            continue
        rows.append(per_horse(res))
        cm = corner_of(res)
        sub = range(0, res['K'], max(res['K'] // 50, 1))
        n80 = int(np.ceil(.8 * len(res['nums']))) - 1
        dist[code] = {'nums': res['nums'], 'summary': dist_summary(res, sim.h), 'P': res['P'], 'pe': res['pe'],
                      'gl80': {c: float(np.median([np.sort(om.seconds_to_lengths(res['gap'][kd][k], c, rule='nearest'))[n80] for k in sub]))
                               for c, kd in cm.items()},
                      'last3': res['last3'].astype(np.float32), 'T': res['T'].astype(np.float32),
                      'rank': {c: np.argsort(np.argsort(res['gap'][kd], 1, kind='stable'), 1, kind='stable').astype(np.int8) for c, kd in cm.items()}}
        if log and j % 100 == 0:
            log(j, len(codes))
    return pd.concat(rows, ignore_index=True), dist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['one', 'run', 'publish'])
    ap.add_argument('--out', default=str(cc.OUT / 'public'))
    ap.add_argument('--race')
    ap.add_argument('--window', default='sel')
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--policy-seed', type=int)
    ap.add_argument('--K', type=int, default=400)
    ap.add_argument('--noise', type=float)
    ap.add_argument('--m2k', type=float)
    ap.add_argument('--codes', help='file of race codes (one per line)')
    ap.add_argument('--tag', default='')
    a = ap.parse_args()
    t0 = time.time()
    sim = Sim(a.window, a.policy_seed or a.seed, noise=a.noise, m2_k=a.m2k)
    print(f'loaded in {time.time() - t0:.0f}s; pace {json.dumps(sim.pace.c)}', flush=True)
    if a.cmd == 'one':
        res = sim.simulate(a.race, K=a.K, rng=np.random.default_rng(a.seed))
        out = race_json(res, h=sim.h, scale=sim.pace_scale(res['race']))
        p = cc.OUT / f'one_{a.race}.json'
        p.write_text(json.dumps(out, ensure_ascii=False, allow_nan=False, indent=1), encoding='utf-8')
        print(per_horse(res).to_string())
        print('wrote', p, f'{time.time() - t0:.0f}s')
        return
    if a.cmd == 'publish':
        pace, skipped = publish(sim, a.K, a.seed, Path(a.out), regime_model=None)
        print('published', len(pace['races']), 'races; skipped', skipped, f'{time.time() - t0:.0f}s')
        return
    codes = Path(a.codes).read_text().split() if a.codes else window_codes(sim, a.window)
    df, dist = run_codes(sim, codes, a.K, a.seed, log=lambda j, n: print(j, n, f'{time.time() - t0:.0f}s', flush=True))
    name = f'sim_{a.window}_s{a.seed}{a.tag}'
    df.to_pickle(cc.OUT / f'{name}.pkl')
    pd.to_pickle(dist, cc.OUT / f'{name}_dist.pkl')
    print('wrote', name, df.RACE_CODE.nunique(), 'races', f'{time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
