"""v4 フェーズ C：共通時刻の判断でレースの流れを走らせ、分布で予想を出すシミュレーター。

  python -I scripts/v4/simulator.py one  --race <RACE_CODE> --window sel [--seed 42] [--K 400]   -> outputs/v4/c/one_<race>.json（公開形式 1 レース）
  python -I scripts/v4/simulator.py run  --window sel|rep [--seed 42] [--K 400]                    -> outputs/v4/c/sim_<window>_s<seed>.pkl（馬ごと）

各馬の意向と近隣への反応を1秒ごとに同時更新し、実際に通過した時計から展開を分類する。
従来の学習済み方策を使う。運動と余力の係数は仮説。docs/interaction.md を参照。
"""
import argparse
from copy import copy
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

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
import crossings  # noqa: E402
import elevation as el  # noqa: E402
import locality as lc  # noqa: E402
import break_tactics as bt  # noqa: E402
from locality import vars_of  # noqa: E402

ps.ABILITY = list(cc.ABILITY_C)
NEAR_S = tr.NEAR_S
MARK = 200.0
RHO_CLIP = (0.005, 0.995)   # 発揮度の経験分布の両端の打ち切り（極端な止まり方を 1 本の走りの外れ値にしない）
FIG_CLIP = (0.0005, 0.9995) # 能力の予測平均の打ち切り（学習期間の分布の分位点。B2 の figure が異常な 1 走で −6 になる馬が 2 頭いる）
STATIC = ['waku', 'field', 'past_first_rank', 'past_lead_rate', 'past_first_n', 'pace_expected', 'distance', 'going', 'cls', 'weight', 'age',
          'surface', 'blinker', 'venue', 'track', 'kind', 'sex', 'minarai', 'rating_pre', 'bw_prior', 'bw_prior_imputed', 'figure_sd',
          'jockey', 'horse'] + [f'past_{k}{c}' for k in 'rgl' for c in (1, 2, 3, 4)] + ['past_last3']
# 走りの中で動く列（200m ごとに作り直す）と、サンプルごとに変わる能力の列
DYN = {'rank_start', 'gap_start', 'dist_remaining', 'pace_actual_z', 'gap_ahead', 'n_ahead_03', 'gap_behind_prev', 'lane_start', 'seg_len',
       'pace_actual', 'pace_mark', 'effort_proxy', 'fig_mean', 'perf_rho', 'seg_max_curv', 'seg_grad', 'seg_grad_avail'}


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

    def dynamic(self, vals, *, passage=False):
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
        if type(passage) is not bool:
            raise ValueError('方策の除外列を任意に指定することはできません')
        excluded = lc.exclusions(self.idx) if passage else set()
        if not excluded <= want or set(out) != want - excluded:
            raise ValueError(f'{self.cls} の動的列が不一致です {sorted((want - excluded) ^ set(out))}')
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


def lead_marks(D):
    n = int(np.floor((D - 1e-6) / MARK)) + 1
    return D - MARK * np.arange(n)[::-1]          # D − 200k（k ≥ 0、> 0）、昇順


def time_at(lead, D, x):
    m = lead_marks(D)
    return float(np.interp(x, np.r_[0.0, m], np.r_[0.0, lead])) if len(lead) == len(m) else np.nan


class PaceModel:
    """コースの基準時計・ペースの事前分布。芝ダ別、標識の位置の割合を 10 の箱に分ける。"""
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

    # v2.0 の上がり（P2）は終盤の希望速度の参考にする。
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


def previous_gap_behind(stamps):
    """過去の地点で次に通った馬との秒差。完走後も記録を保ち、未通過だけを除く。"""
    return relations(np.where(np.isfinite(stamps), stamps, np.nan))[2]


def norm_rank(gap):
    n = gap.shape[1]
    r = pd.DataFrame(gap.T).rank(method='average').to_numpy().T
    return (r - 1) / max(n - 1, 1)


# ------------------------------------------------------------------------------------------------ 共通時刻の運動
# 係数は機能を確かめるための仮説。速度は各 1 秒間の平均 m/s、横は仮想の通り道。
CLEARANCE = 2.2   # 同じ進路を走る前後の最小間隔 (m)
SLOT_M = 1.05
ABREAST_S = .1    # 従来の同一併走群の判定。隣との秒差がこの値未満ならつなげる。


def moving_field(x, speed, lane, active):
    """走行中の馬だけの秒差・正規化順位・併走群内の横順位を同じ時刻で作る。"""
    head = np.where(active, x, 0.).max(1, keepdims=True)
    scale = np.maximum(np.where(active, speed, 0.).max(1, keepdims=True), 1.)
    gap = np.where(active, (head - x) / scale, np.nan)
    rank = pd.DataFrame(gap.T).rank(method='average').to_numpy().T
    rank = (rank - 1) / np.maximum(active.sum(1, keepdims=True) - 1, 1)
    order = np.argsort(gap, axis=1, kind='stable')
    step = np.diff(_at(gap, order), axis=1)
    group = np.cumsum(np.c_[np.ones(len(x), bool), ~(step < ABREAST_S)], axis=1)
    group = _at(group, np.argsort(order, axis=1))
    together = (group[:, :, None] == group[:, None, :])
    # 長い併走群で同じ通り道を2頭が使う場合は、前の馬から数える。
    inside = (lane[:, None, :] < lane[:, :, None]) | (
        (lane[:, None, :] == lane[:, :, None]) & (gap[:, None, :] < gap[:, :, None]))
    relative = np.where(active, (together & inside).sum(2), np.nan)
    return gap, rank, relative


def policy_lanes(kind, relative):
    """遷移表の lane_start は始点が角のときだけ併走群内の内外を持つ。"""
    if any(part.startswith('c') for part in kind.split('+')):
        return relative
    return np.full_like(relative, np.nan, dtype=float)


def _nearest(cost, mask, nums):
    """(試行, 自馬, 相手) から相手の列を返す。該当なしは -1。"""
    distance = np.where(mask, cost, np.inf)
    if np.all(nums[1:] > nums[:-1]):
        choice = distance.argmin(2)
    else:
        order = np.argsort(nums)
        choice = order[distance[:, :, order].argmin(2)]
    return np.where(mask.any(2), choice, -1)


def _at(values, index):
    return np.take_along_axis(values, index, axis=1)


def resolve_lanes(x, lane, wanted, active, priority, nums):
    """今の占有を優先。近くの同じ空き枠への競合は切迫度、同値なら馬番順。交換やすり抜けを許さない。"""
    delta = x[:, None, :] - x[:, :, None]
    near = (abs(delta) < 5.) & active[:, None, :] & active[:, :, None]
    changing = (wanted != lane) & active
    occupied = _nearest(abs(delta), near & changing[:, :, None] & (wanted[:, :, None] == lane[:, None, :]), nums)
    moving = changing & (occupied < 0)
    better = ((priority[:, None, :] > priority[:, :, None])
              | ((priority[:, None, :] == priority[:, :, None]) & (nums[None, :] < nums[:, None])))
    contest = (near & moving[:, :, None] & moving[:, None, :] & better
               & (wanted[:, :, None] == wanted[:, None, :]))
    winner = _nearest(-priority[:, None, :], contest, nums)
    denied = np.where(occupied >= 0, occupied, winner)
    return np.where(moving & (winner < 0), wanted, lane), denied


def follow_limits(x, lanes, distance, active, nums):
    """同じ進路のすぐ前の馬までの余地を使い、減速が列の後ろまで同じ刻みで届くようにする。"""
    gap = x[:, None, :] - x[:, :, None]
    front = _nearest(gap, active[:, :, None] & active[:, None, :] & (gap > 0)
                     & (lanes[:, :, None] == lanes[:, None, :]), nums)
    room = np.where(front >= 0, _at(x, front) - x - CLEARANCE, np.inf)
    if (room < -1e-8).any():
        raise ValueError('進路確定時に同じ進路の前後間隔が不足しています')
    # 前がその前の影響を受ける場合も、一斉に上限を伝播する。馬番順には依存しない。
    result = distance
    for _ in range(x.shape[1] - 1):
        limited = np.minimum(result, _at(result, front) + np.maximum(room, 0.))
        if np.array_equal(result, limited):
            break
        result = limited
    return result, np.where(result < distance - 1e-9, front, -1)


# docs/dynamics-prereg.md の研究用切替。未指定の予想と既存の保存版は base。
DYNAMICS = {
    'base': '', 'relative': 'R', 'reserve': 'E', 'late': 'RE',
    'pace': 'P', 'pack': 'G', 'curve': 'C', 'early': 'PG',
    'full': 'REPGC', 'sustain': 'REPGC',
}
# slow-prereg.md の順。A の追加秒の倍率、B の競りの下限、C の追走の有無。
SLOW = {
    'intent': (1., None, False), 'mutual': (None, .55, False), 'chase': (None, None, True),
    'pair': (1., .55, False), 'field': (1., None, True), 'track': (None, .55, True),
    'balanced': (1., .55, True), 'mild': (.5, .55, True),
    'firm': (1., .70, True), 'quiet': (.5, .70, True),
}
# spread-prereg.md の順。S0 の短縮、相手への反応の減衰、方策と余力の重複除去。
SPREAD = {
    'speed': (True, False, False),
    'intent': (True, True, False),
    'overlap': (False, False, True),
    'speed_overlap': (True, False, True),
    'intent_overlap': (True, True, True),
}
# docs/r1-split-prereg.md の診断用。実走負荷への変更、P2 の前半連動と M2 の除去。
R1_VARIANTS = {
    'r1_load': (True, False),
    'r1_remove': (False, True),
    'r1': (True, True),
}
# docs/lane-bias-prereg.md の診断用。外回りの距離倍率、外からの捲り検出の有無。
LANE_BIAS = {
    'control': (True, True),
    'no_outside': (False, True),
    'no_sweep': (True, False),
    'neither': (False, False),
}
BASE_EFFORT = .42


def opening_adjustment(seg, x, speed, peak, weight):
    """先頭時計の事前値を使う間だけ、発馬時の最大意向からの差を希望速度に加える。"""
    delta = np.where(x < 600., speed - peak, speed)
    return np.where(seg == 0, weight * delta, 0.)


def local_course(venue, track, distance):
    """学習列とは別に、既存のコースモデルの10mごとの旋回角を使う。"""
    if (f'{int(venue):02d}' not in cs.SPECS or int(track) not in range(10, 30)
            or not np.isfinite(distance) or distance <= 0.):
        raise ValueError('競馬場・平地コース・距離が不正です')
    course = cs.race_course(venue, track, distance)
    if (course.step != 10. or course.distance != distance or course.turn.ndim != 1
            or len(course.turn) * course.step != distance or not np.isfinite(course.turn).all()):
        raise ValueError('コースの位置別曲率が不正です')
    return course


def local_curvature(course, x):
    """刻みの開始位置で参照し、到着済みの馬は表の末尾より先を読まない。"""
    if not np.isfinite(x).all() or (x < 0.).any():
        raise ValueError('曲率の参照位置が不正です')
    active = x < course.distance
    index = np.floor(x[active] / course.step).astype(int)
    if (index >= len(course.turn)).any():
        raise ValueError('曲率の参照位置がコース範囲外です')
    result = np.zeros_like(x, dtype=float)
    result[active] = np.abs(course.turn[index]) / course.step
    return result


def _relative_reference(trial, mu):
    total = np.bincount(trial, weights=mu)
    return total[trial] / np.bincount(trial)[trial]


def relative_rate(trial, mu, noise, length):
    """同じ時刻・区間の走行馬だけが対象。試行ごとに共通する方策の変化を取り除く。"""
    return (mu - _relative_reference(trial, mu) + noise) / length


def chase_adjustment(x, energy, active, turn4):
    """1秒の始点で走行中の前方1/4の最後尾を見て、4角までの追走分を決める。"""
    eligible = active & (x >= 100.) & (x < turn4)
    if not eligible.any():
        return np.zeros_like(x, dtype=float)
    # 完走馬を除く。全馬完走の試行は参照位置も −∞ となり、加算はない。
    order = np.sort(np.where(active, x, -np.inf), axis=1)
    rank = (active.sum(axis=1) + 3) // 4
    front = order[np.arange(len(x)), -rank][:, None]
    lag = np.clip((front - x - 5.) / 15., 0., 1.)
    effort = np.clip((energy - .20) / .50, 0., 1.)
    return np.where(eligible, .85 * lag * effort, 0.)


def limit_speed(v, aim, x, energy):
    """実際の加減速限界。隣馬に応じる前の見積もりにも同じ上限を使う。"""
    return v + np.clip(aim - v, -2., np.where(x < 20., 6., .35 + .85 * energy))


class Motion:
    """全馬のスナップショットから希望を作り、競合を解決した後にだけ次の状態を確定する。"""

    def __init__(self, nums, K, distance, ground):
        self.nums, self.distance, self.ground = nums, distance, ground
        self.excess_only = False
        self.mutual_min = None
        shape = (K, len(nums))
        self.x = np.zeros(shape)
        self.v = np.zeros(shape)
        self.reserve = np.ones(shape)
        self.lane = np.broadcast_to(np.argsort(np.argsort(nums)), shape).copy()
        self.extra = np.zeros(shape)
        self.restart = np.zeros(shape)
        self.load = None
        self.use_outside = self.use_sweep = True
        self.lane_bias = None
        self._observe = False
        self.arm = self.response = self.old_urge = None

    def start_lane_bias(self, variant):
        """馬番の診断だけで、残り600mまでの外回りと、内への移動を拒否された回数を記録する。"""
        if self.ground is not None or self.load is not None or self.lane_bias is not None or self.x.any():
            raise ValueError('馬番の診断は当日馬場補正・R1 のない発走前に一度だけ指定します')
        self.use_outside, self.use_sweep = LANE_BIAS[variant]
        self.lane_bias = dict(outside600=np.zeros_like(self.x),
                              denied600=np.zeros_like(self.lane), denied=np.zeros_like(self.lane))

    def start_r1(self):
        """研究用。発走前に全試行・全馬の実走距離、巡航超過、追加負荷を初期化する。"""
        if self.ground is not None or self.load is not None or self.lane_bias is not None or self.x.any():
            raise ValueError('R1 は当日馬場補正のない発走前に一度だけ指定します')
        self.traveled = np.zeros_like(self.x)
        self.excess = np.zeros_like(self.x)
        self.load = np.zeros_like(self.x)

    def step(self, target, urge, aim_lane, curvature, *, policy_brake=None, cruise=None):
        x, v, lane, energy = self.x, self.v, self.lane, self.reserve
        if self.load is not None:
            if (policy_brake is not None or not isinstance(cruise, np.ndarray) or cruise.shape != x.shape
                    or not np.isfinite(cruise).all() or (cruise <= 0.).any()):
                raise ValueError('R1 には各馬の巡航基準だけを指定します')
        elif cruise is not None:
            raise ValueError('巡航基準による負荷は R1 専用です')
        active = x < self.distance
        dx = x[:, None, :] - x[:, :, None]
        dl = lane[:, None, :] - lane[:, :, None]
        pair = active[:, None, :] & active[:, :, None]
        adjacent = pair & (abs(dl) == 1) & (abs(dx) < 2.5)
        side = _nearest(abs(dx), adjacent, self.nums)
        front = _nearest(dx, pair & (dl == 0) & (dx > 0), self.nums)
        if self.use_sweep:
            sweep = _nearest(abs(dx), pair & (dl > 0) & (dl <= 2) & (dx >= -5.) & (dx <= 2.)
                             & (v[:, None, :] > v[:, :, None] + .55), self.nums)
        else:
            # 捲りの不在から競り・控えと進路選択も決め直す。
            sweep = np.full_like(side, -1)
        challenge = (sweep >= 0) & (energy > .35)
        early = challenge & (urge >= .7)
        follow = challenge & ~early & (urge >= .4)
        wait = (sweep >= 0) & ~(follow | early)

        # 直前の余力と当日の馬場負荷で、踏み直せる量を制限する。
        if self.load is not None:
            # 前秒までの超過と踏み直しだけを使う。旧余力による二乗減速は併用しない。
            penalty = 1.4 * np.minimum(self.load, 1.)
        elif self.excess_only:
            # 標準ラップが含むと仮定した基礎消耗を、速度の減点でだけ除く。
            excess = np.maximum(0., 1 - energy - BASE_EFFORT * x / self.distance)
            penalty = 1.4 * excess ** 2
            if policy_brake is not None:
                # 方策で既に下げた分までを除く。相手への反応と実現した消耗は対象外。
                penalty -= np.minimum(policy_brake, penalty)
        else:
            penalty = None

        rival = side
        if self.response is not None:
            delta, rival, response = self.response.choose(
                x=x, v=v, lane=lane, energy=energy, distance=self.distance, active=active,
                adjacent=adjacent, dx=dx, side=side, front=front, sweep=sweep, aim_lane=aim_lane,
                ratio=1. + abs(curvature) * SLOT_M * lane, base=target - penalty, observe=self._observe)
            duel, ease = delta > 0., delta < 0.
        else:
            # A のみ旧反応に発馬用の値を渡す。捲りと進路の優先度は戦法から決める。
            decision = urge
            if self.arm == 'A':
                decision = .5 + (self.old_urge - .5) * (1. / (1. + (x / 100.) ** 2))
            parallel = (side >= 0) & (sweep < 0) & (x < .5 * self.distance) & (self.arm != 'N')
            duel = parallel & (decision >= .55) & (energy > .4) & (_at(v, side) >= v - .5)
            if self.mutual_min is not None:
                # 横並びだけでは競らない。両馬が競れる状態で、後ろの相手なら迫っている場合に限る。
                ready = ((x >= 20.) & (x < .5 * self.distance) & (energy > .4)
                         & (urge >= self.mutual_min) & (sweep < 0))
                pressing = (_at(x, side) >= x) | (_at(v, side) > v)
                duel &= ready & _at(ready, side) & pressing
            ease = parallel & (decision < .45) & (_at(v, side) >= v - .5)
            delta = .45 * duel - .35 * ease
        aim = target + delta + .85 * early + .5 * follow - .25 * wait
        if penalty is None:
            # 旧余力の係数は recalibration_fit がこの式で切り替える。
            aim = aim - 1.4 * (1 - energy) ** 2
        else:
            aim = aim - penalty
        if self.ground is not None:
            aim = self.ground.adjust(aim, v, lane, curvature, x)
        wanted_v = limit_speed(v, aim, x, energy)
        close = (front >= 0) & (_at(x, front) - x < 6. + np.maximum(wanted_v - _at(v, front), 0.))
        pass_out = close & (wanted_v > _at(v, front)) & (energy > .3) & ~wait
        inward = (lane > aim_lane) & ~pass_out & ~follow & ~early
        wanted = lane + np.where(pass_out, 1, np.where(inward, -1, 0))
        wanted = np.where(active, np.clip(wanted, 0, len(self.nums) - 1), lane)
        priority = pass_out + urge * .5 + .1 * energy
        taken, denied = resolve_lanes(x, lane, wanted, active, priority, self.nums)

        # 曲率×外側への距離だけ弧長が延びる。前後制約は内柵沿いに進んだ距離で解く。
        ratio = 1. + abs(curvature) * SLOT_M * (lane + taken) / 2. if self.use_outside else 1.
        free = np.where(active, wanted_v / ratio, 0.)
        advance, brake = follow_limits(x, taken, free, active, self.nums)
        if not np.isfinite(advance).all() or (advance[active] <= 0).any():
            raise ValueError('各馬の進んだ距離が不正です')
        move = np.minimum(advance, self.distance - x)
        duration = np.divide(move, advance, out=np.zeros_like(x), where=active)
        speed = np.where(active, advance * ratio, v)
        outside = move * (ratio - 1.)
        if self.lane_bias is not None:
            # 境界をまたぐ秒は距離だけを按分する。進路を希望する時点は秒の始め。
            remaining = self.distance - 600. - x
            refused = (wanted < lane) & (denied >= 0)
            self.lane_bias['outside600'] += np.minimum(move, np.maximum(remaining, 0.)) * (ratio - 1.)
            self.lane_bias['denied600'] += refused & (remaining > 0.)
            self.lane_bias['denied'] += refused
        # 発馬の加速は踏み直しに含めない。競り合い・外回り・加速を使った後の余力を保持する。
        restart = np.where(x >= 20., np.maximum(speed - v, 0.) * duration, 0.)
        self.extra += outside
        self.restart += restart
        if self.load is not None:
            # 進路と前方の制約が決まってから、ゴールまで走った分だけを記録する。
            traveled = move + outside
            excess = np.maximum(speed - cruise, 0.) * duration
            self.traveled += traveled
            self.excess += excess
            self.load = .004 * self.excess + .013 * self.restart
            self.reserve = np.maximum(0., 1. - BASE_EFFORT * self.traveled / self.distance - self.load)
        else:
            effort = move * (BASE_EFFORT + .23 * duel + .18 * (follow | early)) / self.distance
            spent = effort + .004 * outside + .013 * restart
            if self.ground is not None:
                spent += self.ground.record(move, restart)
            self.reserve = np.maximum(energy - spent, 0.)
        self.x, self.v, self.lane = np.minimum(x + advance, self.distance), speed, taken
        action = np.select([duel, ease, early, follow, wait], [1, 2, 3, 4, 5], default=0)
        event = dict(advance=advance, action=action, rival=np.where(sweep >= 0, sweep, rival),
                     front=front, denied=denied, brake=brake, wanted=wanted, wantedSpeed=wanted_v,
                     outside=outside, restart=restart)
        if self.load is not None:
            event.update(cruise=cruise, duration=duration, traveled=traveled, excess=excess,
                         load=self.load, penalty=penalty)
        if self._observe:
            event.update(side=side, sweep=sweep, aim=aim, priority=priority, free=free, taken=taken,
                         move=move, ratio=ratio, duration=duration, pass_out=pass_out, inward=inward,
                         penalty=penalty if self.excess_only else 1.4 * (1 - energy) ** 2)
            if self.arm is not None:
                event['delta'] = delta
                if self.response is not None:
                    event['response'] = response
        return event


ACTIONS = ('cruise', 'duel', 'ease', 'early', 'follow', 'wait')


def step_trace(motion, event, before, sample, second):
    """識別子には列番号を使わず馬番を使う。診断用の指定した一走だけを保持。"""
    x, v, lane, energy = before
    rows = {}
    for i, number in enumerate(motion.nums):
        idx = (sample, i)
        if x[idx] >= motion.distance:
            continue
        row = dict(startM=float(x[idx]), endM=float(motion.x[idx]), fromLane=int(lane[idx]),
                   toLane=int(motion.lane[idx]), startSpeed=float(v[idx]), speed=float(motion.v[idx]),
                   before=float(energy[idx]), reserve=float(motion.reserve[idx]),
                   action=ACTIONS[event['action'][idx]], wanted=int(event['wanted'][idx]))
        for key in ('rival', 'front', 'denied', 'brake'):
            col = event[key][idx]
            row[key] = int(motion.nums[col]) if col >= 0 else None
        for key in ('wantedSpeed', 'outside', 'restart'):
            row[key] = float(event[key][idx])
        if motion.load is not None:
            for key in ('cruise', 'duration', 'traveled', 'excess', 'load', 'penalty'):
                row[key] = float(event[key][idx])
        rows[str(number)] = row
    return dict(second=second, horses=rows)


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

    def gi_bands(self):
        """GⅠ の表示のペースの帯。締切前の GⅠ の事前予測 c0 + c1 × pe の3分位点。"""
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

    def simulate(self, code, K=400, sample=True, rng=None, pe_override=None, field=None, condition=None, regime=None,
                 *, intervention=None, trace_sample=None):
        """1 レースを K 本走らせる。sample=False は決定的モード（雑音・発揮度・γ の幅・ペースの残差なし）。
        field：発走前の列の表（既定は遷移表のそのレースの行。公開する将来のレースは出馬表から作ったもの）。
        intervention は (発走後の整数秒, 馬番, 希望速度の増減 m/s)。trace_sample は追跡する試行番号。
        研究専用の locality と、記録用の observer・observe_passage・intervention_sample は毎走消費する。
        後者3つは sustain + intent とその passage 条件に限る。公開データには加えない。
        研究専用の break_tactics は同じく毎走消費し、passage の展開別走行に限る。"""
        # 研究用の指定はこの1レースで消費し、同じ個体で次のレースに引き継がない。
        variant = vars(self).pop('dynamics', 'base')
        missing = object()
        slow = vars(self).pop('slow', missing)
        slow_prior = vars(self).pop('slow_prior', missing)
        spread = vars(self).pop('spread', missing)
        load = vars(self).pop('load', missing)
        lane_bias = vars(self).pop('lane_bias', missing)
        locality = vars(self).pop('locality', missing)
        observer = vars(self).pop('observer', missing)
        shadow = vars(self).pop('observe_passage', missing)
        probe = vars(self).pop('intervention_sample', missing)
        arm = vars(self).pop('break_tactics', missing)
        separate = arm is not missing
        passage = locality is not missing
        observe = observer is not missing
        if separate and (not isinstance(arm, str) or arm not in bt.ARMS or not passage or regime is None):
            raise ValueError('発馬と道中の分離は passage の展開別走行と登録済み6条件専用です')
        if passage or observe or shadow is not missing or probe is not missing:
            if (not isinstance(variant, str) or variant != 'sustain'
                    or not isinstance(spread, str) or spread != 'intent'
                    or (passage and (not isinstance(locality, str) or locality != 'passage'))
                    or any(v is not missing for v in (slow, slow_prior, lane_bias, load))
                    or pe_override is not None or 'simulate' in vars(self) or '_rc_original' in vars(self)):
                raise ValueError('部分展開の研究指定は sustain と intent の対照・passage 専用です')
            if field is not None and 'track' in field.attrs:
                raise ValueError('部分展開の研究指定と当日馬場補正は併用できません')
            if (observe and not callable(observer)) or (shadow is not missing and
                    (shadow is not True or passage or not observe or intervention is not None)):
                raise ValueError('候補の同時計測には無介入の対照と記録先が必要です')
            if ((probe is not missing and (type(probe) is not int or not 0 <= probe < K or intervention is None))
                    or (intervention is not None and probe is missing)):
                raise ValueError('部分展開の介入には範囲内の試行番号と介入内容が必要です')
        shadow = shadow is True
        if lane_bias is not missing:
            if not isinstance(lane_bias, str) or lane_bias not in LANE_BIAS:
                raise ValueError(f'未登録の馬番の診断: {lane_bias!r}')
            if (not isinstance(variant, str) or variant != 'sustain'
                    or (spread is not missing and (not isinstance(spread, str) or spread != 'intent'))
                    or load is not missing or slow is not missing or slow_prior is not missing
                    or intervention is not None or pe_override is not None
                    or 'simulate' in vars(self) or '_rc_original' in vars(self)):
                raise ValueError('馬番の診断は sustain または sustain と intent の組合せ専用です')
            if field is not None and 'track' in field.attrs:
                raise ValueError('馬番の診断と当日馬場補正は併用できません')
        realized_load, remove_late = False, False
        if load is not missing:
            if not isinstance(load, str) or load not in R1_VARIANTS:
                raise ValueError(f'未登録の共通負荷式: {load!r}')
            if not isinstance(spread, str) or spread != 'intent':
                raise ValueError('R1 は sustain と intent の組合せ専用です')
            if field is not None and 'track' in field.attrs:
                raise ValueError('R1 と当日馬場補正は併用できません')
            realized_load, remove_late = R1_VARIANTS[load]
        short_opening, fade_urge, overlap = False, False, False
        if spread is not missing:
            if not isinstance(spread, str) or spread not in SPREAD:
                raise ValueError(f'未登録の残り600m候補: {spread!r}')
            if (variant != 'sustain' or slow is not missing or slow_prior is not missing
                    or pe_override is not None or 'simulate' in vars(self) or '_rc_original' in vars(self)):
                raise ValueError('残り600m候補は他の研究指定を伴わない sustain 専用です')
            short_opening, fade_urge, overlap = SPREAD[spread]
        slow_weight, mutual_min, chase = None, None, False
        if slow is not missing:
            if not isinstance(slow, str) or slow not in SLOW:
                raise ValueError(f'未登録の前半・隊列候補: {slow!r}')
            if (variant != 'sustain' or pe_override is not None
                    or 'simulate' in vars(self) or '_rc_original' in vars(self)):
                raise ValueError('前半・隊列候補は他の研究指定を伴わない sustain 専用です')
            slow_weight, mutual_min, chase = SLOW[slow]
        if (slow_weight is None) != (slow_prior is missing):
            raise ValueError('前半の学習係数は A のある走行だけに必要です')
        if not isinstance(variant, str) or variant not in DYNAMICS:
            raise ValueError(f'未登録の走行候補: {variant!r}')
        switches = DYNAMICS[variant]
        rng = rng or np.random.default_rng(self.seed)
        race = self.races.loc[code] if field is None else field.attrs['race']
        D = float(race.distance)
        key = (race.venue, race.track, race.distance)
        if key not in self.tmpl:
            if 'C' in switches:
                raise ValueError(f'{code}：コースの観測点がありません')
            return None
        tm = self.tmpl[key]
        pts, segs = list(tm['points']), tm['seg']
        if chase:
            corners = [pos for name, pos in pts if 'c4' in name.split('+')]
            if len(corners) != 1 or not np.isfinite(corners[0]):
                raise ValueError(f'{code}：追走には4角の位置が1か所必要です')
            turn4 = corners[0]
        f = field_rows(self.t, code) if field is None else field
        # 馬番順に統一してから乱数を割り当てる。出馬表の行順によって発揮度を変えない。
        f = f.sort_values('UMABAN').reset_index(drop=True)
        n = len(f)
        if n < 3 or (field is not None and (not f.field.eq(n).all() or f.field.isna().any())):
            raise ValueError(f'{code}：出走頭数と馬ごとの入力が一致しません')
        if f.UMABAN.isna().any() or not f.UMABAN.eq(f.UMABAN.astype(int)).all():
            raise ValueError(f'{code}：馬番は正の整数で指定します')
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
        if pe_override is None and (f.pace_expected.isna().any() or not f.pace_expected.eq(pe).all()):
            raise ValueError(f'{code}：ペース事前の欠測または不一致があります')
        late = float(self.late_prior.get(code, np.nan))
        if (passage or shadow or observe or probe is not missing) and (self.pace.late is None or not np.isfinite(late)):
            raise ValueError(f'{code}：部分展開の研究には P2 の発走前の上がり予想が必要です')
        if lane_bias is not missing and (self.pace.late is None or not np.isfinite(late)):
            raise ValueError(f'{code}：馬番の診断には P2 の発走前の上がり予想が必要です')
        if load is not missing and (self.pace.late is None or not np.isfinite(late)):
            raise ValueError(f'{code}：R1 には P2 の発走前の上がり予想が必要です')
        if self.window == 'pub' and self.pace.late is not None and np.isnan(late):
            raise ValueError(f'{code}：v2.0 の上がりの事前（P2）が無い。sim.late_prior に足す')     # sel・rep は v2.0 の対象外のレースがあるので P2 なしで走る
        marks = lead_marks(D)
        std = self.pace._std(race)
        if (std is None or len(std) != len(marks) or not np.isfinite(std).all()
                or np.any(np.diff(np.r_[0., std]) <= 0) or not np.isfinite(pe)):
            raise ValueError(f'{code}：コース標準・ペース事前に欠測または逆転があります')
        if (K < 1 or D <= 600. or len(np.unique(nums)) != n or not (nums > 0).all()
                or len(pts) != len(segs) + 1 or pts[-1][1] != D or pts[0][1] != 0.
                or np.any(np.diff([p for _, p in pts]) <= 0)):
            raise ValueError(f'{code}：試行数・出走馬・通過地点が不正です')
        if trace_sample is not None and (type(trace_sample) is not int or not 0 <= trace_sample < K):
            raise ValueError('追跡する試行番号が範囲外です')
        if condition is not None:
            raise ValueError('角での順位・秒差の上書きは非対応です。行動の変更には intervention を指定してください')
        if intervention is not None:
            tick, horse, delta = intervention
            if (type(tick) is not int or tick < 0 or type(horse) is not int or horse not in nums or not np.isfinite(delta)
                    or not 0 < abs(delta) <= 3.):
                raise ValueError('介入は発走後の整数秒・出走馬番・希望速度の増減（絶対値 0 超 3 m/s 以下）を指定')
        intent = np.zeros(n)
        if regime is not None:
            if getattr(regime, 'conditional_s0', False):
                raise ValueError('旧研究用の conditional_s0 による先頭馬の固定は非対応です')
            if not sample or not any(p.startswith('c') for p in pts[1][0].split('+')):
                raise ValueError('展開別予想には標本と最初の観測点の角が必要です')
            rf = regime.field.set_index('UMABAN').loc[nums]
            prior = regime.probabilities(rf)
            if (prior.shape != (n, 3) or not (prior > 0).all()
                    or abs(float(prior.sum()) - 1.) > 1e-9):
                raise ValueError('展開事前確率の全組・確率和が不正です')
            by_horse = prior.sum(1)
            intent = np.clip(np.log(n * by_horse), -2., 2.) + (prior[:, 0] - prior[:, 2]) / by_horse
        # v2 の事前は巡航の希望速度にだけ反映。P 自体は走行後の先頭通過から読む。
        c = self.pace.c[int(race.surface)]
        pace_hint = np.full(K, c['c0'] + c['c1'] * pe, dtype=float)
        if slow_weight is not None:
            # 希望巡航の事前中心だけを変更し、方策に渡す pe と乱数列は保つ。
            from slow_prior import adjustment
            delta = adjustment(slow_prior, code, f)
            if not np.isfinite(delta):
                raise ValueError('前半の推定秒が不正です')
            pace_hint += slow_weight * delta
        if sample:
            pace_hint += c['sd'] * rng.standard_normal(K)
        late_hint = np.zeros(K)
        p2 = self.pace.late
        if p2 is not None and np.isfinite(late):
            late_hint = p2['d0'] + p2['d1'] * (late - (std[-1] - std[-4]))
            late_hint = late_hint + (p2['sd'] * rng.standard_normal(K) if sample else np.zeros(K))
        edge = self.thr['dirt'] if race.surface == 1 else self.thr['turf']
        fast = (pace_hint <= edge).astype(float)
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
        if not passage:
            habit = {c: f[f'past_l{c}'].fillna(f[f'past_l{c}'].median() if f[f'past_l{c}'].notna().any() else 0).to_numpy() + 1e-3 * nums
                     for c in (1, 2, 3, 4)}
        eff = {c: self.pol[c].effects(jockeys, horses, K, rng, sample) + stat[c][None, :] for c in cc.CLASSES}
        # 区間の誤差と発走前の意向は先に引く。時刻やゴール時の差は引かない。
        bounds = np.array([p for _, p in pts])
        classes = ['S0'] + ['S3' if kd.endswith('goal') else ('S2' if D - p <= tr.LATE_M else 'S1')
                            for kd, p in pts[2:]]
        eps = [self._noise(cls, K, n, rng, sample) for cls in classes]
        vals = dict(fig_mean=fig.reshape(-1), perf_rho=rho.reshape(-1),
                    **self._seg_vals(segs[0], D, 0., bounds[1], K * n))
        opening_mean = self.pol['S0'].dynamic(vals).reshape(K, n) + eff['S0']
        opening = opening_mean + eps[0]
        # S0 は予め達成される秒差ではない。併走相手への反応と発馬の速度差に使う。
        if passage or shadow:
            plan = lc.Passage(self, race, base, bounds, classes, segs, eff, eps, rho, pmean,
                              opening, intent, fig_pre, b_fast, edge, pace_hint, late_hint,
                              opening_mean=opening_mean if separate else None)
        race_reference = not passage or arm in bt.RACE_REFERENCE
        if not race_reference:
            urge, opening_speed = plan.urge, plan.speed
        else:
            center = np.median(opening, axis=1, keepdims=True)
            tendency = -.65 * (opening - center)
            intent_shift = .13 * intent[None, :]
            urge = np.clip(.5 + tendency + intent_shift, 0., 1.)
        if race_reference and ('G' in switches or 'P' in switches):
            if 'G' in switches:
                # 発馬時の速度差を滑らかにする。相手への反応は各秒の開始時に決める。
                opening_speed = .9 * np.tanh(2. * (tendency + intent_shift))
                half_distance = 400. if variant == 'sustain' else 200.
                if short_opening:
                    half_distance = 100.
            else:
                opening_speed = (urge - .5) * 1.8
            # S0 を抜けた馬も含む発馬時の基準。実際の先頭馬や通過時刻は固定しない。
            opening_peak = opening_speed.max(axis=1, keepdims=True) if 'P' in switches else 0.
        ground = None
        if field is not None and 'track' in field.attrs:
            from track_load import LoadState
            ground = LoadState(code, nums, field.attrs['track'], D, K)
        motion = Motion(nums, K, D, ground)
        motion._observe = observe
        acceleration = opening_adjustment
        if separate:
            # 発馬誤差を引き戻さず、その加算前の値から全条件共通の戦法を一度だけ決める。
            strategy, _ = lc.opening_intent(opening_mean, plan.reference[0], intent[None, :])
            break_end = min(200., bounds[1])
            motion.arm = arm
            if race_reference:
                plan.urge, plan.speed, plan.peak = urge, opening_speed, opening_peak
            if arm in bt.SHORT:
                # 走行用の速度分だけを本人の終了時に破棄。発走前の照合用控えとは共有しない。
                plan.urge, plan.speed = strategy, opening_speed.copy()
                acceleration = bt.short_adjustment
            if arm == 'A':
                motion.old_urge = urge
            if arm in bt.RESPOND:
                motion.response = bt.Response(strategy, break_end, limit_speed)
        if lane_bias is not missing:
            motion.start_lane_bias(lane_bias)
        if realized_load:
            motion.start_r1()
        motion.excess_only = 'E' in switches and not realized_load
        motion.mutual_min = mutual_min
        # 観測点と標識が近くても統合しない。前半600m、上がりの始点は正確な距離で測る。
        posts = np.unique(np.r_[marks, bounds[1:], 600., D - 600.])
        at = {float(p): i for i, p in enumerate(posts)}
        clocks = np.full((len(posts), K, n), np.inf)
        lateral = np.zeros_like(clocks, dtype=int)
        mark_ix = np.searchsorted(posts, marks)
        lead = np.full((K, len(marks)), np.inf)
        pa, pmk, pz = (np.full(K, np.nan) for _ in range(3))
        early = np.full(K, np.nan)
        lengths, seconds = np.diff(np.r_[0., marks]), np.diff(np.r_[0., std])
        seconds[0] -= 1.   # 発馬からの加速に要する分は1秒刻みの速度の立ち上がりで負担する
        if seconds[0] <= 0:
            raise ValueError('最初の標識の基準秒が不正です')
        cruise = lengths / seconds
        std600 = time_at(std, D, 600.)
        record = crossings.recorder(posts=posts, mark_ix=mark_ix, clocks=clocks, lateral=lateral, lead=lead,
                                    early=early, std600=std600, pa=pa, pmk=pmk, pz=pz, pace=self.pace, race=race)
        curvature = np.array([s[0] for s in segs])
        course = local_course(race.venue, race.track, D) if 'C' in switches else None
        if not passage:
            habits = np.zeros((len(segs), n))
            for j, (kd, _) in enumerate(pts[1:]):
                corner = [int(p[1]) for p in kd.split('+') if p.startswith('c')]
                if corner:
                    habits[j] = np.rint(np.clip(habit[corner[0]], 0., n - 1))
        if observe:
            # 対照と候補専用。乱数器・方策・Sim 本体や書き込み可能な内部状態は渡さない。
            start = (dict(arm=arm, strategy=strategy, break_end=break_end, prior=prior) if separate else
                     dict(opening=opening, opening_speed=opening_speed, urge=urge, eps=eps))
            fixed = lc.snapshot(dict(nums=nums, posts=posts, marks=marks, bounds=bounds, at=at, D=D, K=K,
                                     n=n, classes=classes, pts=pts, pace_hint=pace_hint, late_hint=late_hint,
                                     std600=std600, **start, intent=intent, rho=rho, eff=eff, stat=stat, fig_pre=fig_pre,
                                     b_fast=b_fast, edge=edge, pmean=pmean, code=code, segs=segs,
                                     m2_k=self.m2_k, d2=p2['d2'], habits=None if passage else habits,
                                     course=SimpleNamespace(distance=D, step=course.step, turn=course.turn)))
        trace = []
        intervened = False
        for tick_now in range(int(D) + 1):
            x, v, lane, energy = motion.x, motion.v, motion.lane, motion.reserve
            active = x < D
            if not active.any():
                break
            seg = np.minimum(np.searchsorted(bounds[1:], x, side='right'), len(segs) - 1)
            post = np.minimum(np.searchsorted(marks, x, side='right'), len(marks) - 1)
            nominal = cruise[post]
            bend = local_curvature(course, x) if course is not None else curvature[seg]
            if passage or observe:
                theta = lc.signed_turn(course, x)
            if passage or shadow:
                local_current = plan.update(seg, active, clocks, at, marks, lead, early)
                local_step = plan.choose(x, lane, seg, nominal, theta, local_current, acceleration, observe=observe)
            if passage:
                target, step_urge, aim_lane, policy = local_step
            else:
                current = np.where(np.isfinite(early), early, pace_hint)
                final_hint = late_hint
                # 前半の流れへの反応を外しても、P2 のレース共通の水準と抽選は残す。
                if not remove_late and p2 is not None and np.isfinite(late):
                    final_hint = final_hint + p2['d2'] * current
                shift = np.where(x < 600., pace_hint[:, None], np.where(x >= D - 600., final_hint[:, None], 0.))
                target = 600. / (600. / nominal + np.clip(shift, -4., 4.))
                step_urge = urge
                if 'G' in switches or 'P' in switches:
                    weight = 1. / (1. + (x / half_distance) ** 2) if 'G' in switches else 1.
                    addition = opening_adjustment(seg, x, opening_speed, opening_peak, weight)
                    target += addition
                    if fade_urge:
                        # S0 後も、前の秒からの累積ではなく発馬時の意向と現在地から決める。
                        step_urge = .5 + (urge - .5) * weight
                else:
                    target += (seg == 0) * (urge - .5) * 1.8
                if overlap:
                    # S0 の希望はこの後の区間方策で変わらないので、減速の重なりは常に0。
                    before_policy = target.copy()
                gap, rank, relative = moving_field(x, v, lane, active)
                if observe:
                    ga, nn, _ = relations(gap)
                    policy = dict(gap=gap, rank=rank, mu=opening - eps[0], noise=eps[0].copy(), m2=np.zeros_like(x),
                                  rate=np.zeros_like(x), reference=np.broadcast_to(center, x.shape).copy(),
                                  adjustment=np.zeros_like(x), current=np.broadcast_to(current[:, None], x.shape),
                                  final_hint=np.broadcast_to(final_hint[:, None], x.shape), opening_adjustment=addition,
                                  theta=theta, pa=np.broadcast_to(pa[:, None], x.shape), pmk=np.broadcast_to(pmk[:, None], x.shape),
                                  pz=np.broadcast_to(pz[:, None], x.shape), gb=np.full_like(x, np.nan), ga=ga, nn=nn, relative=relative)
                if ((seg > 0) & active).any():
                    # 同じ時刻の縦位置を速度スケールで秒差に変換する。未通過の未来の値は参照しない。
                    if not observe:
                        ga, nn, _ = relations(gap)
                    for j in range(1, len(segs)):
                        k, h = np.nonzero((seg == j) & active)
                        if not len(k):
                            continue
                        cls = classes[j]
                        # R の距離列は学習と同じ区間始点を使う。順位や前後差は毎秒更新する。
                        start = bounds[j] if 'R' in switches else x[k, h]
                        gb = np.full(len(k), np.nan)
                        if j >= 2:
                            gb = previous_gap_behind(clocks[at[bounds[j - 1]]])[k, h]
                        vals = {**self._seg_vals(segs[j], D, start, bounds[j + 1], len(k)),
                                'fig_mean': fig_pre[h] + (current[k] <= edge) * b_fast[h], 'perf_rho': rho[k, h],
                                'rank_start': rank[k, h], 'gap_start': gap[k, h], 'gap_ahead': ga[k, h],
                                'n_ahead_03': nn[k, h], 'gap_behind_prev': gb, 'lane_start': policy_lanes(pts[j][0], relative[k, h]),
                                'pace_actual': pa[k], 'pace_actual_z': pz[k], 'pace_mark': pmk[k],
                                'effort_proxy': gap[k, h] - pmean[cls][h]}
                        mu = self.pol[cls].dynamic(vals) + eff[cls][k, h]
                        if cls == 'S3' and not remove_late:
                            m2 = self.m2_k * current[k] * (rank[k, h] - .5)
                            mu += m2
                            if observe:
                                policy['m2'][k, h] = m2
                        length = bounds[j + 1] - bounds[j]
                        if 'R' in switches:
                            rate = relative_rate(k, mu, eps[j][k, h], length)
                        else:
                            remain = bounds[j + 1] - x[k, h]
                            rate = mu / np.maximum(remain, 200.) + eps[j][k, h] / length
                        correction = np.clip(nominal[k, h] ** 2 * rate, -1.8, 1.8)
                        target[k, h] -= correction
                        if observe:
                            policy['gb'][k, h] = gb
                            policy['mu'][k, h] = mu
                            policy['noise'][k, h] = eps[j][k, h]
                            policy['reference'][k, h] = _relative_reference(k, mu)
                            policy['rate'][k, h] = rate
                            policy['adjustment'][k, h] = -correction
                if chase:
                    target += chase_adjustment(x, energy, active, turn4)
                # past_l は絶対位置ではない。内を好む馬か、普段より群の外にいる馬が内を試みる仮説。
                usual = habits[seg, np.arange(n)]
                aim_lane = np.where((usual == 0) | (relative > usual), 0, lane)
            if observe:
                target_before = target.copy()
            if intervention is not None and tick_now == tick:
                trial = slice(None) if probe is missing else probe
                if not active[trial, nums == horse].all():
                    raise ValueError('介入時点で対象馬がゴールしています')
                target[trial, nums == horse] += delta
                if overlap:
                    before_policy[:, nums == horse] += delta
                intervened = True
            if shadow:
                # その秒の開始状態を共有し、累積量への加算だけ複製した領域に閉じ込める。
                mirror = copy(motion)
                mirror.extra, mirror.restart = motion.extra.copy(), motion.restart.copy()
                raw, motive, desired, details = local_step
                clipped = np.clip(raw, 10., 22.)
                alternative = dict(target=raw, wish=clipped, step_urge=motive, aim_lane=desired, policy=details,
                                   event=mirror.step(clipped, motive, desired, bend))
            wish = np.clip(target, 10., 22.)
            if realized_load:
                event = motion.step(wish, step_urge, aim_lane, bend, cruise=nominal)
            elif overlap:
                policy_brake = np.maximum(0., np.clip(before_policy, 10., 22.) - wish)
                event = motion.step(wish, step_urge, aim_lane, bend, policy_brake=policy_brake)
            else:
                event = motion.step(wish, step_urge, aim_lane, bend)
            if trace_sample is not None and active[trace_sample].any():
                trace.append(step_trace(motion, event, (x, v, lane, energy), trace_sample, tick_now))
            if observe:
                moved = SimpleNamespace(x=motion.x, v=motion.v, lane=motion.lane, reserve=motion.reserve,
                                        extra=motion.extra, restart=motion.restart,
                                        excess_only=motion.excess_only, mutual_min=motion.mutual_min)
                step = dict(tick_now=tick_now, x=x, v=v, lane=lane, energy=energy, active=active, seg=seg, post=post,
                            nominal=nominal, bend=bend, target_before=target_before, target=target, wish=wish,
                            step_urge=step_urge, aim_lane=aim_lane, motion=moved, event=event, policy=policy,
                            clocks=clocks, lead=lead, early=early)
                if shadow:
                    step['shadow'] = alternative
                observer({**fixed, **lc.snapshot(step)})
            record(tick_now, x, active, motion, event)
        else:
            raise ValueError(f'{code}：全馬のゴールを確認できません')
        if intervention is not None and not intervened:
            raise ValueError('介入指定が競走終了後です')
        if (not np.isfinite(clocks).all() or not np.isfinite(early).all()
                or not (np.diff(clocks, axis=0) > 0).all() or not np.isfinite(motion.reserve).all()):
            raise ValueError(f'{code}：走行の通過秒・余力に不正があります')
        gaps = clocks - clocks.min(2, keepdims=True)
        res = {'code': code, 'race': race, 'D': D, 'K': K, 'nums': nums, 'horses': horses, 'jockeys': jockeys, 'points': pts,
               'gap': {kd: gaps[at[p]] for kd, p in pts[1:]},
               'lane': {kd: lateral[at[p]] for kd, p in pts[1:] if any(s.startswith('c') for s in kd.split('+'))},
               'lead': lead, 'P': early, 'lead600': clocks[at[600.]].min(1), 'marks': marks, 'mark_gap': {p: gaps[at[p]] for p in marks},
               'pe': pe, 'template': {k: tm[k] for k in ('races', 'share')}, 'field_avg': nums[field_avg].tolist(),
               'motion': dict(reserve=motion.reserve, outside=motion.extra, restart=motion.restart)}
        if motion.lane_bias is not None:
            res['lane_bias'] = motion.lane_bias
        if realized_load:
            res['motion'].update(traveled=motion.traveled, excess=motion.excess, load=motion.load)
        if trace_sample is not None:
            res['trace'] = dict(sample=trace_sample, steps=trace)
        if ground is not None:
            res['trackSummary'] = ground.summary()
        if regime is not None:
            # 実現した先頭・時計から分類。対数損失用の確率にだけ事前を1本分残す。
            first = res['gap'][pts[1][0]].argmin(1)
            lo, hi = float(rf.lo.iloc[0]), float(rf.hi.iloc[0])
            regime.ids = 3 * first + np.where(lead[:, 2] < lo, 0, np.where(lead[:, 2] > hi, 2, 1))
            counts = np.bincount(regime.ids, minlength=n * 3).reshape(n, 3)
            regime.prob = (counts + prior) / (K + 1)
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
        return crossings.finish(res)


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
             'lead600': float(res['lead600'][k]), 'P': float(res['P'][k]), 'medoid': k}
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
    lead_p = np.bincount(first.argmin(1), minlength=n) / K
    win_p = np.bincount(res['T'].argmin(1), minlength=n) / K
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
    l3m, tm = res['last3'][k], res['T'][k]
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
    for pos_, i in enumerate(np.argsort(T, kind='stable')):
        horses[str(res['nums'][i])]['finish'] = {'rank': pos_ + 1, 'gap': round(float(fin[i]), 2)}
    bands = scale['bands']
    early = float(np.median(res['P']))          # レース全体の中央値。代表走の P は v4.runP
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
NOTES = ['v4：毎秒、同じ時点の全馬の位置・速度・余力から加減速と希望進路を決める。進路の競合と後続の減速を解決して全馬を進める。',
         '各角の順位・通過秒・上がり・ゴールは表示する1本の走り。確率と範囲は標本分布。展開別の確率は実現本数に事前分布1本分を加えて推定。',
         '発走前の方策は能力・脚質・騎手・枠を使用。v2.0のペース・上がりは速度の判断材料。進路・余力・応答の係数は仮設定で精度は未検証。',
         '角の馬身差は通過順の記号から、ゴールは1秒5.7馬身で換算。横位置は内側を0とする仮想の通り道。',
         '海外の走だけの馬は同じ競走でJRA出走歴のある馬の能力の平均を置く。対象の結果、オッズ・人気・払戻・馬体重の増減は使わない。']


def clip_race(rj):
    """公開形式の範囲（app/paceForecast.ts の zod）に収め、範囲が表示の値を含むようにする。"""
    for h in rj['horses'].values():
        for p in h['positions']:
            if not 0. <= p['gap'] <= 60.:
                raise ValueError('代表走の角の馬身差が表示範囲外です')
            p['lane'] = float(min(max(p['lane'], 0.0), 12.0))
            lo, hi = p['rankRange']
            p['rankRange'] = [max(1, min(lo, p['rank'])), max(hi, p['rank'])]
        for k in ('last3', 'last3Free'):
            if not 28. <= h[k] <= 50.:
                raise ValueError('代表走の上がりが表示範囲外です')
        lo, hi = h['last3Range']
        h['last3Range'] = [float(min(max(min(lo, h['last3']), 28.0), 50.0)), float(min(max(max(hi, h['last3']), 28.0), 50.0))]
        if not 0. <= h['finish']['gap'] <= 80.:
            raise ValueError('代表走の着差が表示範囲外です')
    if not -10. <= rj['pace']['early'] <= 10.:
        raise ValueError('前半ペースの中央値が表示範囲外です')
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
            'units': {'gap': '馬身（先頭から）', 'lane': '仮想の通り道（0=内側）', 'last3': '秒'}, 'races': races}
    fc['generatedAt'] = pace['generatedAt']
    fc['model'] = {**fc['model'], 'v4': {'version': VERSION, 'note': 'positions と last3 は v4 の同じ代表走'}}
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
