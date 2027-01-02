"""K2 2 回目。着順の上位 3 着 PL と、抽選した角の並びごとの条件付き勝率。"""
import numpy as np

if __package__:
    from . import chain_first as first
else:
    import chain_first as first


def goal_columns(tag):
    """列順も学習の一部。P2 は P1、D0 は D1 の学習物を共有する。"""
    if tag == 'A':
        return list(first.A)
    if tag not in ('B0', 'B', 'D0', 'D1', 'P1', 'P2'):
        raise ValueError(f'登録にない着順モデル {tag}')
    groups = (1, 3, 4) if tag in ('B', 'P1', 'P2') else ()
    return first.columns(groups, 0) + ([] if tag in ('B0', 'B') else ['first_in'])


def _check_finish(fin, n):
    if not (np.isfinite(fin).all() and ((fin >= 1) & (fin <= n) & (fin % 1 == 0)).all()):
        raise ValueError('着順の範囲が不正')


def goal_objective(frame):
    """同着は馬番順に学習する。競走和の勾配と対角ヘシアンを元の馬番順で返す。"""
    size, mask, pos = first._layout(frame)
    fin = frame.fin.to_numpy(float)
    _check_finish(fin, frame.field.to_numpy())
    y = np.r_[fin, np.inf][pos]
    if not np.all(y.min(axis=1) == 1):
        raise ValueError('勝ち馬なし')
    order = np.argsort(y, axis=1, kind='stable')
    idx = np.take_along_axis(pos, order, axis=1)
    selected = (np.arange(size.max())[None, :] < np.minimum(size, 3)[:, None]).astype(float)
    undo = np.argsort(idx[mask])

    def objective(score, dataset):
        # 分母は 4 着以下も含む。選択する段だけを上位 3 着までに限る。
        e = np.r_[np.exp(score), 0.][idx]
        den = e[:, ::-1].cumsum(axis=1)[:, ::-1]
        inv = np.divide(selected, den, out=np.zeros_like(den), where=den > 0)
        p = e * inv.cumsum(axis=1)
        grad = p - selected
        hess = p - e * e * (inv * inv).cumsum(axis=1)
        return grad[mask][undo], hess[mask][undo]

    return objective


def fit_goal(frame, tag, seed):
    """登録 T0 で 1 系列学習。実測角を first_in に使うのは学習時に限る。"""
    import lightgbm as lgb
    if seed not in first.SEEDS or tag not in ('A', 'B0', 'B', 'D1', 'P1') or lgb.__version__ != '4.6.0':
        raise ValueError('登録外の乱数・学習対象・LightGBM の版')
    cols = goal_columns(tag)
    if cols[-1] == 'first_in':
        size, mask, pos = first._layout(frame)
        y = frame['first'].to_numpy(float)
        ordered = np.sort(np.r_[y, np.inf][pos], axis=1)
        if not np.array_equal(ordered[mask], np.broadcast_to(np.arange(size.max()), mask.shape)[mask]):
            raise ValueError('実測角の並びが置換でない')
        x = frame[cols[:-1]].assign(first_in=y / frame.field.to_numpy(float))
    else:
        x = frame[cols]
    if np.isinf(x.to_numpy(float)).any():
        raise ValueError('入力に無限大')
    params = dict(objective=goal_objective(frame), metric='None', learning_rate=.05,
                  num_leaves=31, min_data_in_leaf=200, feature_fraction=.8,
                  bagging_fraction=.8, bagging_freq=1, seed=seed, num_threads=10,
                  verbosity=-1, force_col_wise=True, deterministic=True)
    model = lgb.train(params, lgb.Dataset(x, label=frame.fin), num_boost_round=200)
    if model.feature_name() != cols or model.num_trees() != 200:
        raise ValueError('学習列順または木の本数が不一致')
    return model


def _probability(p):
    if (not np.isfinite(p).all() or (p <= 0).any() or (p > 1).any()
            or np.any(np.abs(p.sum(axis=-1) - 1.) > 1e-9)):
        raise ValueError('馬ごとの勝率・競走内の和が不正')
    return p


def softmax(z):
    z = np.asarray(z, dtype=float)
    if z.ndim == 0 or not z.size or not np.isfinite(z).all():
        raise ValueError('スコアが空または非有限')
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return _probability(e / e.sum(axis=-1, keepdims=True))


def match_win(z, b, *, max_iter=2000):
    """P2。競走ごとに全 32 本で共通の調整を求める。実際の角・着順は受け取らない。"""
    z, b = np.asarray(z, dtype=float), np.asarray(b, dtype=float)
    if (z.ndim != 3 or z.shape[1] != 32 or b.shape != (z.shape[0], z.shape[2])
            or not z.size or not 1 <= max_iter <= 2000):
        raise ValueError('P2 の配列形状または反復上限が不正')
    log_b = np.log(_probability(b))
    a = np.zeros_like(b)
    steps = np.zeros(len(b), dtype=int)
    error = np.empty(len(b))
    active = np.arange(len(b))
    # 初期値、各更新後（2,000 回目を含む）に検査し、収束した競走は動かさない。
    for k in range(max_iter + 1):
        mean = _probability(softmax(z[active] + a[active, None, :]).mean(axis=1))
        error[active] = np.max(np.abs(mean - b[active]), axis=1)
        steps[active] = k
        todo = error[active] >= 1e-10
        active = active[todo]
        if not len(active):
            return a, steps, error
        if k < max_iter:
            a[active] += log_b[active] - np.log(mean[todo])
    raise ValueError(f'P2 未収束 {len(active)} 競走、添字 {active.tolist()}、最大差 {error.max()}')


def predict_scores(model, features, first_rank=None):
    """馬番順の発走前入力 (競走, 頭数, 列数) と抽選順位から着順スコアを返す。"""
    x = np.asarray(features, dtype=float)
    if x.ndim != 3 or not x.size or np.isinf(x).any():
        raise ValueError('発走前入力の形状または値が不正')
    r, n, width = x.shape
    x = x[:, None, :, :]
    if first_rank is not None:
        rank = np.asarray(first_rank, dtype=float)
        if (rank.ndim != 3 or rank.shape[0] != r or rank.shape[1] not in (1, 32)
                or rank.shape[2] != n or not (np.sort(rank, axis=-1) == np.arange(n)).all()):
            raise ValueError('角順位は 0 始まりの置換')
        x = np.concatenate([np.broadcast_to(x, (*rank.shape, width)), (rank / n)[..., None]], axis=-1)
    if model.num_feature() != x.shape[-1] or (model.feature_name()[-1] == 'first_in') != (first_rank is not None):
        raise ValueError('着順モデルと入力が不一致')
    scores = model.predict(np.ascontiguousarray(x.reshape(-1, x.shape[-1])), raw_score=True, num_threads=10)
    if not np.isfinite(scores).all():
        raise ValueError('着順スコアに非有限値')
    return scores.reshape(x.shape[:-1])


def draw_finish(scores, noise):
    """各角の試行につき 8 本。完全同値は馬番昇順。"""
    z, g = np.asarray(scores, dtype=float), np.asarray(noise, dtype=float)
    if (z.ndim != 3 or z.shape[1] not in (1, 32) or not z.size
            or g.shape != (z.shape[0], 32, 8, z.shape[-1])
            or not np.isfinite(z).all() or not np.isfinite(g).all()):
        raise ValueError('着順の入力・乱数が不正')
    order = np.argsort(-z[:, :, None, :] - g, axis=-1, kind='stable')
    ranks = np.argsort(order, axis=-1)
    if not np.all(np.take_along_axis(ranks, order, axis=-1) == np.arange(z.shape[-1])):
        raise ValueError('着順が置換でない')
    return ranks.astype(np.int8)


def winner_loss(p, fin):
    """勝ち同着は各勝ち馬の負の対数勝率の平均。"""
    p, fin = np.asarray(p, dtype=float), np.asarray(fin, dtype=float)
    if p.shape != fin.shape or p.ndim != 2 or not (fin == 1).any(axis=1).all():
        raise ValueError('勝ち馬なし、または勝率と着順の形状が不一致')
    _check_finish(fin, p.shape[1])
    win = fin == 1
    return (-np.log(_probability(p)) * win).sum(axis=1) / win.sum(axis=1)


def finish_metrics(scores, noise, fin):
    """各競走の τ-a、勝ち馬の対数損失、3 着内ブライア。系列間の平均は呼出側。"""
    fin = np.asarray(fin, dtype=float)
    rank = draw_finish(scores, noise)
    loss = winner_loss(softmax(scores).mean(axis=1), fin)
    v = rank.mean(axis=(1, 2))
    a, b = np.triu_indices(v.shape[1], 1)
    tau = (np.sign(v[:, a] - v[:, b]) * np.sign(fin[:, a] - fin[:, b])).mean(axis=1)
    brier = (((rank < 3).mean(axis=(1, 2)) - (fin <= 3)) ** 2).mean(axis=1)
    return tau, loss, brier
