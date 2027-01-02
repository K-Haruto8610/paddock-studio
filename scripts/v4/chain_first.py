"""K2 最初の角の並び。列の定義・順序は 2027-01-02-first-corner-prereg.md に固定。"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

if __package__:
    from .courses import race_course
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from courses import race_course


# K1 base の 20 列。列サンプリングの再現に順序も必要。
A = ['fig_pre_ctx_dev', 'rating_pre_dev', 'weight_dev', 'age', 'figure_sd',
     'field', 'distance', 'surface', 'cls', 'going']
PLUS = ['past_first_rank_dev', 'prior_rank', 'past_first_rank', 'past_r4_dev', 'past_last3_dev',
        'past_lead_rate', 'past_first_n', 'pressure', 'gate', 'pace_expected']
_APPRENTICE = (1, 2, 3, 4, 9)
GROUPS = {
    1: ['rider_front', 'rider_switch', 'rider_declared_change', *[f'minarai_{k}' for k in _APPRENTICE]],
    2: ['front_in_n', 'front_out_n', 'front_in_sum', 'front_out_sum', 'gap_first', 'gap_second', 'front_crowd'],
    3: ['dist_delta', 'surface_delta', 'class_delta', 'rest_days', 'blink_on', 'blink_off'],
    4: ['corner_ew', 'corner_lag1', 'corner_lag2', 'corner_lag3', 'corner_best', 'corner_sd', 'speed_600'],
    5: ['corner_m', 'turf_to_dirt', 'frame', 'frame_m', 'frame_turf'],
}
INTERACTIONS = ['class_p', 'class_prior', 'class_lead', 'class_gate']
_TURF_START = {(3, 1150), (4, 1200), (5, 1600), (6, 1200),
               (7, 1400), (8, 1400), (9, 1400), (9, 2000)}
_KEY = ['RACE_CODE', 'UMABAN']
_CORNERS = ['c1_order', 'c2_order', 'c3_order']


def columns(groups, mode):
    """指定した G の集合と M 番号を学習列に展開する。空集合・M0 が F0。"""
    if mode not in range(5) or len(set(groups)) != len(groups) or not set(groups) <= GROUPS.keys():
        raise ValueError(f'未登録または重複する指定 G={groups}, M={mode}')
    extra = [c for g in sorted(groups) for c in GROUPS[g]]
    return A + PLUS + extra + (INTERACTIONS if mode in (2, 3, 4) else [])


def start_mask(ijo):
    """G1・G3・G4 用の実出走。取消・発走除外・競走除外だけを除き、中止等は残す。"""
    code = ijo.fillna('').astype(str).str.strip()
    bad = ~code.isin(['', '0', '1', '2', '3', '4', '5', '6', '7'])
    if bad.any():
        raise ValueError(f'異常区分が範囲外 {code[bad].unique().tolist()}')
    return ~code.isin(['1', '2', '3'])


def _first_corner_fraction(h):
    """角番号は競走全体で決める。その角で未観測の馬を後続の角で埋めない。"""
    present = h[_CORNERS].notna().groupby(h.RACE_CODE, sort=False).transform('any')
    first = present & (present.cumsum(axis=1) == 1)
    order = h[_CORNERS].where(first).sum(axis=1, min_count=1)
    bad = order.notna() & ((order < 0) | (order >= h.field) | (order % 1 != 0))
    if (h.field < 2).any() or bad.any():
        raise ValueError('過去の角順は 0 始まりで頭数未満の整数に限る')
    return order / (h.field - 1)


def _prior_days(card, history, by):
    """出走日の厳密な前日までの最新状態を引き、元の出馬表の順に戻す。"""
    left = card[[by, 'date']].copy()
    left['_row'] = card.index
    left['_day'] = pd.to_datetime(left.pop('date'), format='%Y%m%d')
    state = pd.merge_asof(left.sort_values('_day'), history.sort_values('_day'),
                          on='_day', by=by, direction='backward', allow_exact_matches=False)
    return state.set_index('_row').reindex(card.index)


def _history_features(q, starts):
    """G1・G3・G4。走ごとの更新後の状態と、騎手の日末の状態を分けて保持する。"""
    q['rider_declared_change'] = q.jockey_changed.astype(float)
    for k in _APPRENTICE:
        q[f'minarai_{k}'] = (q.minarai == k).astype(float)
    h = starts.loc[starts.date < q.date.max()].sort_values(['horse', 'date', 'RACE_CODE']).reset_index(drop=True)
    if h.empty:
        q['rider_front'] = 0.0
        for col in ['rider_switch', *GROUPS[3], *GROUPS[4]]:
            q[col] = np.nan
        return
    if (h.duplicated(_KEY).any() or h.duplicated(['horse', 'date']).any()
            or h[_KEY + ['horse', 'date', 'jockey', 'field', 'distance', 'surface', 'cls', 'blinker']].isna().any().any()
            or not h.blinker.isin([0, 1]).all()):
        raise ValueError('実出走のキー重複、必須列の欠測またはブリンカー区分の異常')

    h['_day'] = pd.to_datetime(h.date, format='%Y%m%d')
    h['corner_lag1'] = _first_corner_fraction(h)
    ok = (h.distance == 1200) & np.isfinite(h.t600) & (h.t600 > 0)
    h['speed_600'] = 600.0 / h.t600.where(ok)
    by = h.groupby('horse', sort=False)
    # 直近 3 走は実出走の穴を残す。加重平均は未観測を飛ばして重みを 0.8 倍にする。
    for lag in (2, 3):
        h[f'corner_lag{lag}'] = by.corner_lag1.shift(lag - 1)
    ew = by[['corner_lag1', 'speed_600']].ewm(alpha=.2, adjust=True, ignore_na=True).mean().droplevel(0)
    h['corner_ew'] = ew.corner_lag1
    h['speed_600'] = ew.speed_600
    h['corner_best'] = by.corner_lag1.cummin().groupby(h.horse, sort=False).ffill()
    h['corner_sd'] = by.corner_lag1.expanding(min_periods=2).std(ddof=0).droplevel(0)

    # その騎乗より前の見込みと実測が両方ある行だけ N に入れる。
    h['_residual'] = by.corner_ew.shift() - h.corner_lag1
    daily = h.groupby(['jockey', '_day'], sort=True)['_residual'].agg(['sum', 'count'])
    prior = daily.groupby(level='jockey').cumsum()
    rider = (prior['sum'] / (prior['count'] + 50)).rename('rider_front').reset_index()
    q['rider_front'] = _prior_days(q, rider, 'jockey').rider_front.fillna(0.0)

    state = h[['horse', '_day', 'jockey', 'distance', 'surface', 'cls', 'blinker', *GROUPS[4]]].copy()
    state['prev_day'] = h['_day']
    last = _prior_days(q, state, 'horse')
    seen = last.prev_day.notna()
    q['rider_switch'] = (q.jockey != last.jockey).astype(float).where(seen)
    q['dist_delta'] = q.distance.astype(float) - last.distance
    q['surface_delta'] = q.surface.astype(float) - last.surface
    q['class_delta'] = q.cls.astype(float) - last.cls
    q['rest_days'] = (last['_day'] - last.prev_day).dt.days.astype(float)
    q['blink_on'] = ((last.blinker == 0) & (q.blinker == 1)).astype(float).where(seen)
    q['blink_off'] = ((last.blinker == 1) & (q.blinker == 0)).astype(float).where(seen)
    q[GROUPS[4]] = last[GROUPS[4]]


def _opponent_features(q):
    """G2。頭数ごとに競走×自馬×相手を作り、対角を除く。馬番昇順が前提。"""
    values = np.empty((len(q), len(GROUPS[2])), dtype=float)
    for size, group in q.groupby('field', sort=False):
        n = int(size)
        p = group.past_first_rank.to_numpy(float).reshape(-1, n)
        pos = np.arange(n)
        other = np.where(pos[:, None] == pos, np.nan, p[:, None, :])
        front = other < .25
        inner = front & (pos[:, None] > pos)
        outer = front & (pos[:, None] < pos)
        strength = 1 - 4 * other
        # 同値は馬番順のまま 1 頭ずつ数え、既知の相手が足りない箇所は NaN。
        order = np.sort(other, axis=-1, kind='stable')
        first, second = order[:, :, 0], order[:, :, 1]
        crowd = front & (other <= first[:, :, None] + .05)
        block = np.stack([inner.sum(-1), outer.sum(-1), np.where(inner, strength, 0).sum(-1),
                          np.where(outer, strength, 0).sum(-1), p - first, p - second, crowd.sum(-1)], axis=-1)
        values[group.index] = block.reshape(-1, len(GROUPS[2]))
    q[GROUPS[2]] = values


def _course_features(q):
    """G5。通過表を参照せず競馬場・トラック・距離の既知の組ごとに算出する。"""
    keys = ['venue', 'track', 'distance']
    metres = {}
    for v, t, d in q[keys].drop_duplicates().itertuples(index=False, name=None):
        rc = race_course(v, t, float(d), step=10.0)
        if rc.straight or not rc.reported or rc.reported[0] not in (1, 2, 3):
            raise ValueError(f'最初の角が決まらない {(v, t, d)}')
        x = rc.corner_x[rc.reported[0]]
        if not 0 < x < d:
            raise ValueError(f'最初の角が距離の範囲外 {(v, t, d)} {x}')
        metres[v, t, d] = x
    q['corner_m'] = pd.MultiIndex.from_frame(q[keys]).map(metres).to_numpy(float)
    turf = pd.MultiIndex.from_frame(q[['venue', 'distance']]).isin(_TURF_START)
    q['turf_to_dirt'] = ((q.surface == 1) & turf).astype(float)
    q['frame'] = (q.waku.astype(float) - 1) / 7
    q['frame_m'] = q.frame * q.corner_m
    q['frame_turf'] = q.frame * q.turf_to_dirt


def build_features(card, starts):
    """出馬表と、取消・除外を除いた実出走の履歴を別々に受け取り、出馬表の順に返す。

    card は発走前の列と照合済みの保存列だけを含む。starts は過去の対象外競走も含める。
    複数日の一括処理でも、その日より前の履歴だけを各行に結合する。
    """
    needed = _KEY + ['date', 'horse', 'jockey', 'jockey_changed', 'minarai', 'blinker', 'waku',
                     'weight', 'age', 'field', 'venue', 'track', 'distance', 'surface', 'cls', 'going',
                     'rating_pre', 'fig_pre_ctx', 'figure_sd', 'past_first_n', 'pace_expected']
    if (card.empty or card[needed].isna().any().any() or card.duplicated(_KEY).any()
            or card.duplicated(['horse', 'date']).any() or not card.minarai.isin([0, *_APPRENTICE]).all()
            or not card.blinker.isin([0, 1]).all() or not card.waku.between(1, 8).all()):
        raise ValueError('出馬表が空、キー重複、必須値欠測または区分の異常')
    order = card.reset_index(drop=True).sort_values(_KEY).index.to_numpy()
    q = card.iloc[order].reset_index(drop=True)
    by = q.groupby('RACE_CODE', sort=False)
    if (not q.field.between(2, 18).all() or not by.UMABAN.transform('size').eq(q.field).all()
            or not (by.cumcount() + 1).eq(q.UMABAN).all() or not by.date.nunique().eq(1).all()):
        raise ValueError('競走ごとの頭数・馬番・日付が一致しない')
    for f in ('fig_pre_ctx', 'rating_pre', 'weight', 'past_first_rank', 'past_r4', 'past_last3'):
        q[f + '_dev'] = q[f] - by[f].transform('mean')
    q['prior_rank'] = by.past_first_rank.rank(method='average') / q.field
    q['pressure'] = (q.past_first_rank < .25).groupby(q.RACE_CODE).transform('mean')
    q['gate'] = q.UMABAN / q.field
    _history_features(q, starts)
    _opponent_features(q)
    _course_features(q)
    for src, out in zip(['past_first_rank_dev', 'prior_rank', 'past_lead_rate', 'gate'], INTERACTIONS):
        q[out] = (q.cls.astype(float) / 7) * q[src].astype(float)
    result = q.iloc[np.argsort(order)]
    result.index = card.index
    return result


# K2 の対象。6〜8 月を含む過去走の抽出にはこの区分を使わない。
SEEDS = (42, 43, 44, 45, 46)
FOLDS = (('20230101', '20240101'), ('20240101', '20250101'), ('20250101', '20250601'))


def cv_fold(dates):
    """日付列に対応する評価期 1..3。学習専用・評価外は 0。"""
    out = pd.Series(0, index=dates.index, dtype=int)
    for i, (lo, hi) in enumerate(FOLDS, 1):
        out.loc[(dates >= lo) & (dates < hi)] = i
    return out


def _layout(frame):
    """競走コード・馬番の昇順を検査し、頭数の違いを無効位置で埋める。"""
    size = frame.groupby('RACE_CODE', sort=False).size().to_numpy()
    if (not len(size) or not frame.RACE_CODE.is_monotonic_increasing or
            not np.array_equal(frame.field.to_numpy(), np.repeat(size, size)) or
            not np.all((2 <= size) & (size <= 18))):
        raise ValueError('競走の順序・頭数が不正')
    j = np.arange(size.max())[None, :]
    mask = j < size[:, None]
    pos = np.where(mask, (size.cumsum() - size)[:, None] + j, len(frame))
    if not np.array_equal(frame.UMABAN.to_numpy(), np.broadcast_to(j + 1, mask.shape)[mask]):
        raise ValueError('馬番の並びが不正')
    return size, mask, pos


def pl_objective(frame, mode):
    """全頭 PL の負の対数尤度の競走和。K1 と同じ演算順で対角ヘシアンを返す。"""
    if mode not in range(5):
        raise ValueError('未登録の M')
    _, mask, pos = _layout(frame)
    y = np.r_[frame['first'].to_numpy(), np.inf][pos]
    order = np.argsort(y, axis=1, kind='stable')
    idx = np.take_along_axis(pos, order, axis=1)
    if not np.array_equal(np.take_along_axis(y, order, axis=1)[mask],
                          np.broadcast_to(np.arange(mask.shape[1]), mask.shape)[mask]):
        raise ValueError('最初の角の並びが 0 始まりの置換でない')
    if (not frame.cls.isin(range(8)).all() or
            not frame.groupby('RACE_CODE', sort=False).cls.nunique().eq(1).all()):
        raise ValueError('競走クラスが不正')
    undo = np.argsort(idx[mask])
    weight = np.where(frame.cls.to_numpy() >= 4, 2., 1.) if mode in (1, 3, 4) else 1.

    def objective(score, dataset):
        # j 番目の選択肢は観測順 j 以降の全馬。順位方向の累積和で O(頭数)。
        e = np.r_[np.exp(score), 0.][idx]
        den = e[:, ::-1].cumsum(axis=1)[:, ::-1]
        inv = np.divide(mask, den, out=np.zeros_like(den), where=den > 0)
        p = e * inv.cumsum(axis=1)
        grad = p - mask
        hess = p - e * e * (inv * inv).cumsum(axis=1)
        return grad[mask][undo] * weight, hess[mask][undo] * weight

    return objective


def fit_first(frame, groups, mode, seed):
    """登録した組の角モデルを 1 系列学習する。正解の列名は first。"""
    import lightgbm as lgb
    if seed not in SEEDS or lgb.__version__ != '4.6.0':
        raise ValueError('未登録の乱数系列または LightGBM の版')
    cols = columns(groups, mode)
    x = frame[cols]
    if np.isinf(x.to_numpy(float)).any():
        raise ValueError('学習列に無限大')
    params = dict(objective=pl_objective(frame, mode), metric='None', learning_rate=.05,
                  num_leaves=15 if mode == 4 else 31, min_data_in_leaf=400 if mode == 4 else 200,
                  feature_fraction=.8, bagging_fraction=.8, bagging_freq=1,
                  seed=seed, num_threads=10, verbosity=-1, force_col_wise=True, deterministic=True)
    model = lgb.train(params, lgb.Dataset(x, label=frame['first']), num_boost_round=200)
    if model.num_trees() != 200 or model.feature_name() != cols:
        raise ValueError('木の本数または列順が不一致')
    return model


def draw_first(scores, rng):
    """競走×頭数のスコアから競走×32試行×頭数の 0 始まり順位を返す。"""
    scores = np.asarray(scores, dtype=float)
    if scores.ndim != 2 or not scores.size or not np.isfinite(scores).all():
        raise ValueError('角のスコアが不正')
    r, n = scores.shape
    noise = rng.gumbel(size=(r, 32, n))
    order = np.argsort(-scores[:, None, :] - noise, axis=2, kind='stable')
    rank = np.argsort(order, axis=2)
    if not (np.take_along_axis(rank, order, axis=2) == np.arange(n)).all():
        raise ValueError('抽選の並びが不正')
    return rank.astype(np.int8)


def race_metrics(scores, first, past, rng):
    """同じ頭数の競走。馬番順で渡す。返り値は各競走の L、τ、過去だけの τ。"""
    r, n = scores.shape
    order = np.argsort(first, axis=1)
    if not (np.take_along_axis(first, order, axis=1) == np.arange(n)).all():
        raise ValueError('正解が置換でない')
    s = np.take_along_axis(scores, order, axis=1)
    log_den = np.logaddexp.accumulate(s[:, ::-1], axis=1)[:, ::-1]
    loss = (log_den - s).mean(axis=1)
    if not np.isfinite(loss).all():
        raise ValueError('尤度が不正')
    a, b = np.triu_indices(n, 1)
    sign = np.sign(first[:, a].astype(float) - first[:, b])

    def tau(values):
        return (np.sign(values[:, a] - values[:, b]) * sign).mean(axis=1)

    rank = draw_first(scores, rng).mean(axis=1)
    return loss, tau(rank), tau(np.where(np.isnan(past), .5, past))


def evaluate_first(model, frame, seed):
    """期間ごとに乱数を初期化。頭数、競走コード、馬番の順に共通乱数を割り当てる。"""
    if seed not in SEEDS:
        raise ValueError('未登録の乱数系列')
    _layout(frame)
    frame = frame.reset_index(drop=True)
    scores = model.predict(frame[model.feature_name()], num_threads=10, raw_score=True)
    rng = np.random.default_rng(seed)
    blocks = []
    for size, sub in frame.groupby('field', sort=True):
        n = int(size)
        ix = sub.index.to_numpy().reshape(-1, n)
        first = sub['first'].to_numpy(float).reshape(-1, n)
        past = sub.past_first_rank.to_numpy(float).reshape(-1, n)
        loss, tau, reference = race_metrics(scores[ix], first, past, rng)
        block = frame.loc[ix[:, 0], ['RACE_CODE', 'date', 'field', 'cls']].copy()
        block['L'], block['tau'], block['past'] = loss, tau, reference
        blocks.append(block)
    return pd.concat(blocks).sort_index().reset_index(drop=True)
