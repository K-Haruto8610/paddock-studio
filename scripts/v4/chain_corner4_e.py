"""K3 Q5e。両角の生点数だけを 5 系列で共有する。ゴールと抽選は系列別。"""
import numpy as np

if __package__:
    from . import chain_first as first, chain_goal as goal, chain_strength as strength
    from . import chain_corner4 as q5, chain_corner4_n as q5n
else:
    import chain_first as first
    import chain_goal as goal
    import chain_strength as strength
    import chain_corner4 as q5
    import chain_corner4_n as q5n


def _check_seeds(data):
    if not isinstance(data, dict) or set(data) != set(first.SEEDS):
        raise ValueError('最初の角と 4 角にはそれぞれ系列 42〜46 の 5 本が必要')


def _check_scores(f, t):
    if (f.ndim != 2 or not f.size or not 2 <= f.shape[1] <= 18
            or t.shape != (*f.shape, f.shape[1])
            or not np.isfinite(f).all() or not np.isfinite(t).all()):
        raise ValueError('角の生点数または順位別の表の形が不正')


def mean_scores(first_scores, c4_scores):
    """馬ごとの点数と、馬×最初の角の順位ごとの点数を、系列順で平均する。"""
    _check_seeds(first_scores)
    _check_seeds(c4_scores)
    f, t = [], []
    for s in first.SEEDS:
        a = np.asarray(first_scores[s], dtype=float)
        b = np.asarray(c4_scores[s], dtype=float)
        _check_scores(a, b)
        if f and a.shape != f[0].shape:
            raise ValueError('系列間で競走数または頭数が不一致')
        f.append(a)
        t.append(b)
    return np.stack(f).mean(axis=0), np.stack(t).mean(axis=0)


def predict_corners(first_models, c4_models, features, *, threads):
    """発走前の 87 列だけで、同じ頭数の競走について角の共通点数を作る。"""
    _check_seeds(first_models)
    _check_seeds(c4_models)
    x = np.asarray(features, dtype=float)
    names = strength.columns('first')
    if (x.ndim != 3 or not x.size or x.shape[-1] != len(names) or not 2 <= x.shape[1] <= 18
            or np.isinf(x).any() or isinstance(threads, (bool, np.bool_))
            or not isinstance(threads, (int, np.integer)) or not 1 <= threads <= 20):
        raise ValueError('発走前入力または並列数が不正')
    r, n, width = x.shape
    base = np.ascontiguousarray(x.reshape(-1, width))
    expanded = np.empty((r * n, n, width + 1))
    expanded[:, :, :width] = base[:, None, :]
    expanded[:, :, width] = np.arange(n) / n
    by_rank = expanded.reshape(-1, width + 1)
    f, t = {}, {}
    for s in first.SEEDS:
        fm, cm = first_models[s], c4_models[s]
        if fm.feature_name() != names or cm.feature_name() != q5.columns('c4'):
            raise ValueError('角の学習列が不一致')
        a = np.asarray(fm.predict(base, raw_score=True, num_threads=threads), dtype=float)
        b = np.asarray(cm.predict(by_rank, raw_score=True, num_threads=threads), dtype=float)
        if a.shape != (r * n,) or b.shape != (r * n * n,):
            raise ValueError('角の点数の行数が不一致')
        f[s], t[s] = a.reshape(r, n), b.reshape(r, n, n)
    return mean_scores(f, t)


def simulate(first_scores, c4_table, goal_table, c, k1, k4, randoms):
    """共通点数と 1 系列分のゴールの表・乱数を使い、512 組を順に抽選する。"""
    f, t = np.asarray(first_scores, dtype=float), np.asarray(c4_table, dtype=float)
    _check_scores(f, t)
    z1, z4, g = randoms
    rank = q5n.draw(f, k1, z1)
    corner = q5n.draw(q5n.scores_at(t, rank), k4, z4)
    scores = q5n.scores_at(goal_table, rank, corner)
    adjusted, a, steps, err = q5n.adjust(scores, c)
    return dict(first=rank, c4=corner, finish=q5n.finish(adjusted, g), prob=goal.softmax(adjusted),
                adjustment=a, steps=steps, err=err)
