"""研究指定 passage の方策。運動と通過補間は対照と同じ実装を使う。"""
from types import SimpleNamespace

import numpy as np

import c_common as cc
import policy_signal as ps


# 設計第1.2版 4.1。出走馬間でたまたま同値かどうかでは分類しない。
COMMON = frozenset('venue track kind distance surface going cls field pace_expected '
                   'dist_remaining seg_len seg_max_curv seg_grad seg_grad_avail'.split())
INDIVIDUAL = frozenset('waku weight age blinker sex minarai past_first_rank past_lead_rate past_first_n '
                       'rating_pre past_r1 past_r2 past_r3 past_r4 past_g1 past_g2 past_g3 past_g4 '
                       'past_l1 past_l2 past_l3 past_l4 past_last3 bw_prior bw_prior_imputed perf_rho figure_sd'.split())
PASSAGE = frozenset('rank_start gap_start pace_actual pace_actual_z pace_mark effort_proxy fig_mean'.split())
EXCLUDED = frozenset('gap_ahead n_ahead_03 gap_behind_prev lane_start'.split())
LINEAR_EXCLUSIONS = frozenset(f'{family}:{variable}' for variable in EXCLUDED for family in ('f', 'miss'))


def vars_of(name):
    body = name.split(':', 1)[1]
    return [p.split('[')[0].split('=')[0] for p in body.split('*')]


def exclusions(names):
    """列が学習表で全欠測なら変換列そのものがない。除くのは実在する線形項と指示だけ。"""
    removed = set()
    for name in names:
        if not EXCLUDED.isdisjoint(vars_of(name)):
            if name not in LINEAR_EXCLUSIONS:
                raise ValueError(f'除外列を含む未対応の変換 {name}')
            removed.add(name)
    return removed


def validate(policy, cls, frame):
    """標準化の前後、切片・係数、方策のキャッシュが同じ列を指すことを確かめる。"""
    s = policy.scales
    expected = COMMON | INDIVIDUAL | PASSAGE | EXCLUDED
    if sum(map(len, (COMMON, INDIVIDUAL, PASSAGE, EXCLUDED))) != len(expected):
        raise ValueError('方策の入力分類が重複しています')
    if cls == 'S0':
        expected -= (PASSAGE - {'fig_mean'}) | EXCLUDED | {'seg_len', 'dist_remaining'}
    source = [*s['num'], *s['cats'], *s['dropped_all_nan']]
    used = ps.used_columns(cls)
    if (s['cls'] != cls or policy.cls != cls or ps.ABILITY != list(cc.ABILITY_C)
            or list(policy.extra['ability']) != list(cc.ABILITY_C)
            or len(used) != len(expected) or set(used) != expected or set(source) != expected
            or len(source) != len(expected) or set(s['cats']) != set(ps.CTX_CAT)
            or set(s['knots']) != set(ps.SPLINE_VARS[ps.key_of(cls)])
            or not set(s['miss']) <= s['num'].keys() or len(set(s['miss'])) != len(s['miss'])):
        raise ValueError(f'{cls} の入力分類・学習列が設計と異なります')
    _, names = ps._raw(frame, cls, s)
    keep = np.asarray(s['keep'])
    if (len(set(names)) != len(names) or keep.dtype != bool or keep.shape != (len(names),)
            or s['names'] != [nm for nm, use in zip(names, keep) if use]
            or policy.idx != {nm: i for i, nm in enumerate(names)}
            or policy.w.shape != (len(s['names']),) or not np.isfinite(policy.w).all()
            or not np.isfinite(policy.b0) or not np.isfinite(s['col_mean']).all()
            or not np.isfinite(s['col_sd']).all() or not (s['col_sd'] > 0).all()
            or not np.array_equal(policy.cm, s['col_mean'])
            or not np.array_equal(policy.wf[keep], policy.w / s['col_sd'][keep]) or policy.wf[~keep].any()):
        raise ValueError(f'{cls} の変換、標準化、係数の対応が不正です')
    if any(not set(vars_of(nm)) <= expected for nm in names):
        raise ValueError(f'{cls} に未分類の変換があります')
    removed = exclusions(names)
    if not removed <= {nm for nm, dyn in zip(names, policy.dyn) if dyn}:
        raise ValueError(f'{cls} の除外対象が動的列に含まれていません')
    # 600mで更新する能力の寄与は線形の1項。未対応の積を黙って残さない。
    if ('h:fig_mean' not in names or any('fig_mean' in vars_of(nm) and
                                        nm not in ('h:fig_mean', 'miss:fig_mean') for nm in names)):
        raise ValueError(f'{cls} の fig_mean の変換が不正です')


def common_reference(policy, frame):
    """区間の先頭で評価する共通列のみ。切片と同じ単位（秒）を返す。"""
    if not frame.field.eq(len(frame)).all() or frame.field.isna().any():
        raise ValueError('方策の頭数と出走頭数が異なります')
    if any(frame[col].nunique(dropna=False) != 1 for col in COMMON):
        raise ValueError('方策の共通列に馬ごとの差があります')
    raw, names = ps._raw(frame.iloc[:1], policy.cls, policy.scales)
    take = np.array([set(vars_of(nm)) <= COMMON for nm in names]) & policy.scales['keep']
    result = policy.b0 + ((raw[0, take] - policy.cm[take]) * policy.wf[take]).sum()
    if not np.isfinite(result):
        raise ValueError('方策の共通基準が不正です')
    return result


def opening_intent(opening, reference, intent):
    u = -.65 * (opening - reference) + .13 * intent
    return np.clip(.5 + u, 0., 1.), .9 * np.tanh(2. * u)


def passage_state(stamps, k, h):
    """区間に入った本人までの通過だけを使う。同秒の後着馬も順位の分子に入れない。"""
    own = stamps[k, h, None]
    if not np.isfinite(own).all() or stamps.shape[1] < 2:
        raise ValueError('区間始点の通過時刻または出走頭数が不正です')
    times = stamps[k]
    first = np.where(times <= own, times, np.inf).min(axis=1)
    before = (times < own).sum(axis=1)
    tied = (times == own).sum(axis=1) - 1
    return own[:, 0] - first, (before + .5 * tied) / (stamps.shape[1] - 1)


def pace_at(pace, race, marks, lead, start):
    """actual 内の丸め許容幅に頼らず、始点以下の標識を先に確定する。"""
    index = np.searchsorted(marks, start, side='right') - 1
    if index < 0:
        return np.full(len(lead), np.nan), np.nan, np.full(len(lead), np.nan)
    if not np.isfinite(lead[:, index]).all():
        raise ValueError('区間始点より前の先頭通過がありません')
    return pace.actual(race, lead, marks[index])


def signed_turn(course, x):
    """[x,x+100) の両端の部分セルと中間9セル。ゴール以後は曲がらない。"""
    if course.step != 10. or not np.isfinite(x).all() or (x < 0.).any() or (x > course.distance).any():
        raise ValueError('内寄せの観測位置・刻みが不正です')
    values = np.r_[course.turn, np.zeros(11)]
    cell = np.floor(x / 10.).astype(int)
    part = (x - 10. * cell) / 10.
    middle = np.convolve(values[1:], np.ones(9), mode='valid')
    return values[cell] * (1. - part) + middle[cell] + values[cell + 10] * part


def inward_target(lane, theta):
    """ここでは内寄せ候補だけを作る。外抜け・追随・早仕掛けの優先は Motion.step が解く。"""
    return lane - ((lane > 0) & (theta > .010))


def rate(mu, reference, noise, length):
    return (mu - reference + noise) / length


class Passage:
    """一走専用。本人が始点を通るまで方策を作らず、その後は600m切替時の依存項だけを更新。"""

    def __init__(self, sim, race, frame, bounds, classes, segs, eff, eps, rho, pmean,
                 opening, intent, fig_pre, b_fast, edge, pace_hint, late_hint, *, opening_mean=None):
        self.sim, self.race = sim, race
        self.bounds, self.classes, self.eff, self.eps = bounds, classes, eff, eps
        self.rho, self.pmean = rho, pmean
        self.fig_pre, self.b_fast, self.edge = fig_pre, b_fast, edge
        self.pace_hint, self.late_hint = pace_hint, late_hint
        if set(sim.pol) != set(cc.CLASSES):
            raise ValueError('区分ごとの方策がそろっていません')
        for cls in cc.CLASSES:
            validate(sim.pol[cls], cls, frame)
        references = []
        self.segments = []
        for j, cls in enumerate(classes):
            vals = sim._seg_vals(segs[j], bounds[-1], bounds[j], bounds[j + 1], len(frame))
            references.append(common_reference(sim.pol[cls], frame.assign(**vals)))
            self.segments.append({name: value[0] for name, value in vals.items()})
        self.reference = np.asarray(references)
        self.urge, self.speed = opening_intent(opening, self.reference[0], intent[None, :])
        self.peak = .9
        self.seg = np.zeros_like(opening, dtype=int)
        self.passed = np.zeros_like(opening, dtype=bool)
        self.separate_opening = opening_mean is not None
        if not self.separate_opening:
            self.noise = eps[0].copy()
            self.base_mu = opening - self.noise
        else:
            # 分離実験。S0 の雑音は発馬専用にし、区間方策も観測記録も参照しない。
            # S1以後は本人が入った区間の誤差を下の update で取り出す。
            self.eps = (None, *eps[1:])
            self.noise = np.zeros_like(opening)
            self.base_mu = opening_mean.copy()
        self.m2 = np.zeros_like(opening)
        self.gap, self.rank, self.pa, self.pmk, self.pz = (np.full_like(opening, np.nan) for _ in range(5))

    def update(self, seg, active, clocks, at, marks, lead, early):
        passed = np.isfinite(clocks[at[600.]])
        current = np.where(passed, early[:, None], self.pace_hint[:, None])
        if not np.isfinite(current[active]).all():
            raise ValueError('通過した馬の前半600m基準が不正です')
        entered = active & (seg != self.seg)
        changed = active & passed & ~self.passed & (seg > 0)
        if (entered | changed).any():
            for j in range(1, len(self.classes)):
                cls = self.classes[j]
                pol = self.sim.pol[cls]
                k, h = np.nonzero(entered & (seg == j))
                if len(k):
                    b = self.bounds[j]
                    g, r = passage_state(clocks[at[b]], k, h)
                    pa, pmk, pz = pace_at(self.sim.pace, self.race, marks, lead[k], b)
                    self.gap[k, h], self.rank[k, h] = g, r
                    self.pa[k, h], self.pmk[k, h], self.pz[k, h] = pa, pmk, pz
                    vals = {name: np.full(len(k), value) for name, value in self.segments[j].items()}
                    vals.update(fig_mean=self.fig_pre[h] + (current[k, h] <= self.edge) * self.b_fast[h],
                                perf_rho=self.rho[k, h], rank_start=r, gap_start=g, pace_actual=pa,
                                pace_actual_z=pz, pace_mark=self.pmk[k, h], effort_proxy=g - self.pmean[cls][h])
                    self.base_mu[k, h] = pol.dynamic(vals, passage=True) + self.eff[cls][k, h]
                    self.noise[k, h] = self.eps[j][k, h]
                # 同じ秒に区間にも入った場合は既に新しい current で計算済み。
                k, h = np.nonzero(changed & ~entered & (seg == j))
                if len(k):
                    old = self.fig_pre[h] + (self.pace_hint[k] <= self.edge) * self.b_fast[h]
                    new = self.fig_pre[h] + (current[k, h] <= self.edge) * self.b_fast[h]
                    center, scale = pol.scales['num']['fig_mean']
                    # 学習時に欠測なら両方とも標準化値0で、欠測指示も変わらない。
                    dz = np.where(np.isnan(old) & np.isnan(new), 0., (new - center) / scale - (old - center) / scale)
                    self.base_mu[k, h] += dz * pol.wf[pol.idx['h:fig_mean']]
                if cls == 'S3':
                    k, h = np.nonzero((entered | changed) & (seg == j))
                    self.m2[k, h] = self.sim.m2_k * current[k, h] * (self.rank[k, h] - .5)
        self.seg, self.passed = seg, passed
        return current

    def choose(self, x, lane, seg, nominal, theta, current, opening_adjustment, *, observe):
        final_hint = self.late_hint[:, None] + self.sim.pace.late['d2'] * current
        shift = np.where(x < 600., self.pace_hint[:, None], np.where(x >= self.bounds[-1] - 600., final_hint, 0.))
        target = 600. / (600. / nominal + np.clip(shift, -4., 4.))
        weight = 1. / (1. + (x / 100.) ** 2)
        addition = opening_adjustment(seg, x, self.speed, self.peak, weight)
        step_urge = .5 + (self.urge - .5) * weight
        mu = self.base_mu + self.m2
        ref = self.reference[seg]
        r = np.where(seg > 0, rate(mu, ref, self.noise, np.diff(self.bounds)[seg]), 0.)
        adjustment = -np.clip(nominal ** 2 * r, -1.8, 1.8)
        policy = None
        if observe:
            unused = np.full_like(x, np.nan)
            policy = dict(gap=self.gap, rank=self.rank, mu=mu, m2=self.m2, rate=r, noise=self.noise,
                          reference=ref, adjustment=adjustment, current=current, final_hint=final_hint,
                          opening_adjustment=addition, theta=theta, pa=self.pa, pmk=self.pmk, pz=self.pz,
                          gb=unused, ga=unused, nn=unused, relative=unused)
            if self.separate_opening:
                policy['cruise'] = target
        return target + addition + adjustment, step_urge, inward_target(lane, theta), policy


def snapshot(value):
    """制作機の照合にだけ渡す。記録を編集しても進行中の計算や次の秒へ戻らない。"""
    if isinstance(value, np.ndarray):
        frozen = value.copy()
        frozen.flags.writeable = False
        return frozen
    if isinstance(value, dict):
        return {k: snapshot(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return tuple(map(snapshot, value))
    if isinstance(value, SimpleNamespace):
        return SimpleNamespace(**snapshot(vars(value)))
    return value
