"""K3 Q5。最初の角から 4 角を引き、両方の並びから着順を引く。"""
import numpy as np
import pandas as pd

if __package__:
    from . import chain_first as first, chain_goal as goal, chain_strength as strength
    from . import chain_strength_q4 as q4
else:
    import chain_first as first
    import chain_goal as goal
    import chain_strength as strength
    import chain_strength_q4 as q4


def columns(stage):
    if stage not in ('c4', 'goal'):
        raise ValueError('未登録の学習段')
    return strength.columns('goal') + (['c4_in'] if stage == 'goal' else [])


def training_data(frame, stage):
    """実測した角を使うのは学習時。4 角用の全頭 PL には 4 角の教師を渡す。"""
    names = columns(stage)
    keys = frame[['RACE_CODE', 'UMABAN', 'field', 'cls']]
    first.pl_objective(keys.assign(first=frame['first']), 0)
    c4_objective = first.pl_objective(keys.assign(first=frame.c4_order), 0)
    x = frame[strength.columns('first')].assign(first_in=frame['first'].astype(float) / frame.field)
    if stage == 'goal':
        x['c4_in'] = frame.c4_order.astype(float) / frame.field
    if x.columns.tolist() != names or np.isinf(x.to_numpy(float)).any():
        raise ValueError('学習入力の列または値が不正')
    if stage == 'c4':
        return x, frame.c4_order, c4_objective
    return x, frame.fin, goal.goal_objective(frame)


def fit(frame, stage, seed):
    """K4 の T0 と同じパラメータで 1 系列学習する。"""
    import lightgbm as lgb
    if seed not in first.SEEDS or lgb.__version__ != '4.6.0':
        raise ValueError('系列または LightGBM の版が未登録')
    x, y, objective = training_data(frame, stage)
    params = dict(objective=objective, metric='None', learning_rate=.05, num_leaves=31,
                  min_data_in_leaf=200, feature_fraction=.8, bagging_fraction=.8, bagging_freq=1,
                  seed=seed, num_threads=10, verbosity=-1, force_col_wise=True, deterministic=True)
    model = lgb.train(params, lgb.Dataset(x, label=y), num_boost_round=200)
    if model.num_trees() != 200 or model.feature_name() != columns(stage):
        raise ValueError('木の本数または学習列順が不一致')
    return model


def predict_scores(model, features, first_rank, c4_rank=None):
    """同じ頭数の競走を馬番順で受け取る。実角の検査は 1 本、通常は 32 本。"""
    x = np.asarray(features, dtype=float)
    if (x.ndim != 3 or not x.size or not 2 <= x.shape[1] <= 18
            or x.shape[-1] != len(strength.columns('first')) or np.isinf(x).any()):
        raise ValueError('発走前入力が不正')
    r, n, width = x.shape
    stage = 'c4' if c4_rank is None else 'goal'
    if model.feature_name() != columns(stage):
        raise ValueError('学習列と予測列が不一致')
    ranks = [np.asarray(first_rank, dtype=float)]
    if c4_rank is not None:
        ranks.append(np.asarray(c4_rank, dtype=float))
    for a in ranks:
        if (a.ndim != 3 or a.shape != ranks[0].shape or a.shape[0] != r or a.shape[-1] != n
                or a.shape[1] not in (1, 32) or not (np.sort(a, axis=-1) == np.arange(n)).all()):
            raise ValueError('角順位は同じ形の 0 始まり置換')
    shape = ranks[0].shape
    data = np.empty((*shape, width + len(ranks)))
    data[..., :width] = x[:, None]
    for j, rank in enumerate(ranks):
        data[..., width + j] = rank / n
    scores = np.asarray(model.predict(data.reshape(-1, data.shape[-1]), raw_score=True,
                                      num_threads=10), dtype=float)
    if scores.shape != (np.prod(shape),) or not np.isfinite(scores).all():
        raise ValueError('予測点数の形状または値が不正')
    return scores.reshape(shape)


def draw_c4(scores, rng):
    """最初の角の各試行から 4 角を 1 本ずつ引く。完全同値は馬番順。"""
    z = np.asarray(scores, dtype=float)
    if (z.ndim != 3 or not z.size or z.shape[1] != 32 or not 2 <= z.shape[2] <= 18
            or not np.isfinite(z).all()):
        raise ValueError('4 角の点数が不正')
    order = np.argsort(-z - rng.gumbel(size=z.shape), axis=-1, kind='stable')
    return np.argsort(order, axis=-1).astype(np.int8)


def simulate(c4_model, goal_model, features, first_scores, c, rng):
    """系列・期内で頭数ごとに呼ぶ。実角・着順を受け取らず c に合わせる。"""
    rank = first.draw_first(first_scores, rng)
    corner = draw_c4(predict_scores(c4_model, features, rank), rng)
    z = predict_scores(goal_model, features, rank, corner)
    scores, adjustment, steps, err = q4.adjust(z, c)
    noise = rng.gumbel(size=(*rank.shape[:2], 8, rank.shape[2]))
    return dict(first=rank, c4=corner, finish=goal.draw_finish(scores, noise),
                prob=goal.softmax(scores), adjustment=adjustment, steps=steps, err=err)


def probability_deciles(rows):
    """位置に入る確率の 10 等分。実角や該当本数で絞らず、0 本の馬も含める。"""
    keys = ['RACE_CODE', 'UMABAN']
    n = rows[['n0', 'n1', 'n2']].to_numpy(float)
    if (len(rows) < 10 or rows.duplicated(keys).any() or rows[keys].isna().any().any()
            or not rows.band.isin(range(3)).all() or not np.isfinite(n).all()
            or (n < 0).any() or (n % 1 != 0).any() or (n.sum(axis=1) != 32).any()):
        raise ValueError('位置確率の集計入力が不正')
    values = []
    for j in range(3):
        d = rows.assign(p=n[:, j] / 32).sort_values(['p', *keys])
        for k, chunk in enumerate(np.array_split(np.arange(len(d)), 10), 1):
            part = d.iloc[chunk]
            values.append((j, k, len(part), part.p.mean(), part.band.eq(j).mean()))
    return pd.DataFrame(values, columns=['band', 'bin', 'n', 'forecast', 'observed'])


def peak_gap(forecast, observed):
    """1 区分の 5 系列×10 段。各段で系列平均を取ってから最大絶対差をポイントで返す。"""
    f, y = np.asarray(forecast, dtype=float), np.asarray(observed, dtype=float)
    for arr in (f, y):
        if (arr.shape != (len(first.SEEDS), 10) or not np.isfinite(arr).all()
                or (arr < 0).any() or (arr > 1).any()):
            raise ValueError('各段の予測・実績が不正')
    return float(100 * np.max(np.abs(f.mean(axis=0) - y.mean(axis=0))))
