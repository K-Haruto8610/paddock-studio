"""K4 の発走前 46 列。定義と列順は 2027-01-02-ability-prereg.md §2。"""
import numpy as np
import pandas as pd

if __package__:
    from . import chain_first as first, chain_goal as goal
else:
    import chain_first as first
    import chain_goal as goal


_PERSON = ('res', 'res1y', 'rel', 'win', 'n')
_LINE = ('all', 'surf', 'sd', 'debut', 'n')
GROUPS = {
    1: ['jockey_' + s for s in _PERSON],
    2: ['trainer_' + s for s in _PERSON] + ['trainer_debut', 'trainer_layoff'],
    3: [p + '_' + s for p in ('sire', 'bms') for s in _LINE],
    4: ['F1', 'F2', 'F3', 'Fbest5', 'rel1', 'rel2', 'rel3', 'fn1', 'fn2',
        'l3r1', 'l3r2', 'Ftrend', 'resm3'],
    5: ['fit_surf', 'n_surf', 'fit_dist', 'n_dist', 'fit_venue', 'n_venue'],
    7: ['sexc', 'month', 'bw', 'wt_bw', 'bw_dev'],
}
Z = [col for group in GROUPS.values() for col in group]
_KEY = ['RACE_CODE', 'UMABAN']
_COMMON = _KEY + ['date', 'horse', 'jockey', 'trainer', 'sire', 'bms',
                  'field', 'venue', 'distance', 'surface']
_CARD = _COMMON + ['weight', 'sex', 'bw_prior']
_RESULT = ['normal', 'fin', 'last3', 'finish_gap', 'Fadj_p_public', 'rho_p_public']


def _prepare(frame):
    if (frame[_COMMON].isna().any().any() or frame.duplicated(_KEY).any()
            or frame.duplicated(['horse', 'date']).any() or not frame.field.between(2, 18).all()):
        raise ValueError('必須キーの欠測・重複または頭数の異常')
    # 保存時の object / StringDtype や文字列の格納方式にかかわらず結合型をそろえる。
    for key in ('horse', 'jockey', 'trainer', 'sire', 'bms'):
        frame[key] = frame[key].astype(pd.StringDtype(storage='python'))
    frame['_day'] = pd.to_datetime(frame.date, format='%Y%m%d')
    frame['_band'] = np.searchsorted([1400, 1800, 2200], frame.distance, side='left')
    return frame.sort_values('_day', kind='stable')


def _results(h):
    # ここには正常に完走した履歴しか渡さない。除外した馬がいても分母の頭数は変えない。
    races = h.groupby('RACE_CODE', sort=False)
    h['res'] = h.rho_p_public - races.rho_p_public.transform('mean')
    h['rel'] = (h.finish_gap - races.finish_gap.transform('mean')).clip(-3, 3)
    h['win'] = h.fin.eq(1).astype(float) - 1. / h.field
    h['fn'] = (h.fin - 1) / (h.field - 1)
    h['l3r'] = (races.last3.rank(method='average') - 1) / (h.field - 1)
    days = h.groupby('horse', sort=False)['_day'].diff().dt.days
    h['debut'] = h.rel.where(days.isna())
    h['layoff'] = h.rel.where(days > 70)
    return h


def _lookup(q, states, keys, values, *, year_start=False):
    """各鍵の状態を厳密な前日まで、または 365 日前当日まで引く。"""
    if states.empty:
        return pd.DataFrame(np.nan, index=q.index, columns=values)
    left = q[keys + ['_day']].copy()
    if year_start:
        left['_day'] -= pd.Timedelta(days=365)
    right = states[keys + ['_day'] + values].rename(columns={'_day': '_asof'})
    found = pd.merge_asof(left, right.sort_values('_asof', kind='stable'),
                          left_on='_day', right_on='_asof', by=keys, direction='backward',
                          allow_exact_matches=year_start)
    bad = found._asof > found._day if year_start else found._asof >= found._day
    if bad.any():
        raise ValueError('締切を過ぎた履歴')
    found.index = q.index
    return found[values]


def _stats(q, h, keys, metrics, *, annual=False):
    """同日全場をまとめた後に合計・有効件数を累積。既出でもその量が欠測なら数えない。"""
    daily = h.groupby(keys + ['_day'], sort=True)[metrics].agg(['sum', 'count'])
    daily.columns = [f'{name}_{func}' for name, func in daily.columns]
    state = daily.groupby(level=list(range(len(keys))), sort=False).cumsum().reset_index()
    totals = _lookup(q, state, keys, list(daily.columns)).fillna(0.)
    if annual:
        older = _lookup(q, state, keys, ['res_sum', 'res_count'], year_start=True).fillna(0.)
        for kind in ('sum', 'count'):
            totals['res1y_' + kind] = totals['res_' + kind] - older['res_' + kind]
    return totals


def _mean(totals, name, k):
    return totals[name + '_sum'] / (totals[name + '_count'] + k)


def _connections(q, h, out):
    for person in ('jockey', 'trainer'):
        extra = ['debut', 'layoff'] if person == 'trainer' else []
        t = _stats(q, h, [person], ['res', 'rel', 'win'] + extra, annual=True)
        for metric in ['res', 'res1y', 'rel', 'win'] + extra:
            k = 30 if metric in extra else (100 if metric == 'win' else 50)
            out[person + '_' + metric] = _mean(t, metric, k)
        out[person + '_n'] = np.log1p(t.win_count)
    for parent in ('sire', 'bms'):
        t = _stats(q, h, [parent], ['rel', 'debut'])
        out[parent + '_all'] = _mean(t, 'rel', 50)
        out[parent + '_debut'] = _mean(t, 'debut', 30)
        out[parent + '_n'] = np.log1p(t.rel_count)
        for suffix, keys, k in [('surf', ['surface'], 50), ('sd', ['surface', '_band'], 80)]:
            out[parent + '_' + suffix] = _mean(_stats(q, h, [parent] + keys, ['rel']), 'rel', k)


def _recent(q, h):
    # 状態はその走を含む。前日以前の最後の状態だけを出馬表に結合する。
    if h.empty:
        return pd.DataFrame(np.nan, index=q.index, columns=GROUPS[4])
    state = h[['horse', '_day']].copy()
    by = h.groupby('horse', sort=False)
    for name, source, count in [('F', 'Fadj_p_public', 3), ('rel', 'rel', 3),
                                ('fn', 'fn', 2), ('l3r', 'l3r', 2)]:
        for lag in range(count):
            state[name + str(lag + 1)] = by[source].shift(lag)
    state['Fbest5'] = by.Fadj_p_public.rolling(5, min_periods=1).max().droplevel(0)
    ew = by.Fadj_p_public.ewm(alpha=.2, adjust=True, ignore_na=False).mean().droplevel(0)
    state['Ftrend'] = h.Fadj_p_public - ew
    state['resm3'] = by.res.rolling(3, min_periods=1).mean().droplevel(0)
    recent = _lookup(q, state, ['horse'], GROUPS[4])
    for name in ('F1', 'F2', 'F3', 'Fbest5'):
        recent[name] -= recent[name].groupby(q.RACE_CODE, sort=False).transform('mean')
    return recent


def build_features(card, history):
    """出馬表と履歴は分離する。複数日も可。返り値は出馬表と同じ順・索引の Z だけ。

    card の bw_prior は発走前の保存値。history は対象外競走を含む走表で、
    正常かつ着順のある走だけを日付で切って使う。初出走には過去走を補わない。
    """
    q = _prepare(card[_CARD].reset_index(drop=True))
    if (q.empty or q[_CARD].isna().any().any() or (q.bw_prior <= 0).any()
            or not q.groupby('RACE_CODE').date.nunique().eq(1).all()
            or not q.groupby('RACE_CODE').UMABAN.transform('size').eq(q.field).all()
            or not q.UMABAN.between(1, q.field).all()):
        raise ValueError('出馬表が空、必須値欠測、日付・頭数・馬番・馬体重の異常')
    past = history.loc[history.date < q.date.max(), _COMMON + _RESULT]
    if not past.normal.isin([True, False]).all():
        raise ValueError('正常区分の異常')
    h = _prepare(past.loc[past.normal.eq(True) & past.fin.notna()].reset_index(drop=True))
    h = _results(h)
    out = _recent(q, h)
    _connections(q, h, out)
    for cond, keys in [('surf', ['surface']), ('dist', ['surface', '_band']), ('venue', ['venue'])]:
        stats = _stats(q, h, ['horse'] + keys, ['res'])
        out['fit_' + cond] = _mean(stats, 'res', 2)
        out['n_' + cond] = stats.res_count
    out['sexc'] = q.sex
    out['month'] = q._day.dt.month
    out['bw'] = q.bw_prior
    out['wt_bw'] = q.weight / q.bw_prior
    out['bw_dev'] = q.bw_prior - q.bw_prior.groupby(q.RACE_CODE, sort=False).transform('mean')
    out = out.loc[range(len(q)), Z].astype(float)
    if (np.isinf(out.to_numpy()).any() or out.drop(columns=GROUPS[4]).isna().any().any()):
        raise ValueError('Z に無限大または想定外の欠測')
    out.index = card.index
    return out


def columns(stage):
    """Q1 の角のみ K2 の学習物を使う。ほかの学習対象は 87 列か 88 列。"""
    if stage not in ('first', 'direct', 'goal'):
        raise ValueError('未登録の学習段')
    return first.columns((1, 3, 4), 0) + Z + (['first_in'] if stage == 'goal' else [])


def fit(frame, stage, seed):
    """K2 の全頭 PL（角）または上位 3 頭 PL（着順）を登録どおり T0 で学習。"""
    import lightgbm as lgb
    if seed not in first.SEEDS or lgb.__version__ != '4.6.0':
        raise ValueError('系列または LightGBM の版が未登録')
    names = columns(stage)
    if stage == 'goal':
        # 学習時だけ実測角を使い、渡された first_in は採用しない。
        first.pl_objective(frame, 0)  # 0 始まりの置換と頭数を検査
        x = frame[names[:-1]].assign(first_in=frame['first'].astype(float) / frame.field)
    else:
        x = frame[names]
    if np.isinf(x.to_numpy(float)).any():
        raise ValueError('学習入力に無限大')
    target = frame['first'] if stage == 'first' else frame.fin
    objective = first.pl_objective(frame, 0) if stage == 'first' else goal.goal_objective(frame)
    params = dict(objective=objective, metric='None', learning_rate=.05, num_leaves=31,
                  min_data_in_leaf=200, feature_fraction=.8, bagging_fraction=.8, bagging_freq=1,
                  seed=seed, num_threads=10, verbosity=-1, force_col_wise=True, deterministic=True)
    model = lgb.train(params, lgb.Dataset(x, label=target), num_boost_round=200)
    if model.num_trees() != 200 or model.feature_name() != names:
        raise ValueError('学習列順または木の本数が不一致')
    return model


def scenarios(scores, ranks):
    """前・中・後ろの各区分に該当する角の本数と、調整後勝率の区分内合計。"""
    ranks = np.asarray(ranks)
    if (ranks.ndim != 3 or ranks.shape[1] != 32 or ranks.shape != np.shape(scores)
            or not (np.sort(ranks, axis=-1) == np.arange(ranks.shape[-1])).all()):
        raise ValueError('角の抽選は 32 本の 0 始まり置換')
    band = 3 * ranks // ranks.shape[-1]
    prob = goal.softmax(scores)
    count = np.stack([(band == j).sum(axis=1) for j in range(3)], axis=-1)
    total = np.stack([(prob * (band == j)).sum(axis=1) for j in range(3)], axis=-1)
    return count, total


def deciles(rows):
    """1 系列・全期の対象馬を 10 等分する。実角で該当した区分の本数と合計を渡す。"""
    if (rows.duplicated(_KEY).any() or not rows.band.isin([0, 1, 2]).all()
            or not rows.draws.between(0, 32).all()
            or not rows.total.between(0, rows.draws).all() or rows.fin.isna().any()):
        raise ValueError('展開別の入力が不正')
    result = []
    for j in range(3):
        d = rows.loc[rows.band.eq(j) & rows.draws.ge(4)].copy()
        if len(d) < 10:
            raise ValueError('10 等分する対象が不足')
        d['p'] = d.total / d.draws
        d = d.sort_values(['p', *_KEY])
        for k, chunk in enumerate(np.array_split(np.arange(len(d)), 10), 1):
            part = d.iloc[chunk]
            result.append((j, k, len(part), part.p.mean(), part.fin.eq(1).mean()))
    return pd.DataFrame(result, columns=['band', 'bin', 'n', 'forecast', 'observed'])
