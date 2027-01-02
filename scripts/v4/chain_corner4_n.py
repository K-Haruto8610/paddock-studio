"""K3 の 2 回目。既存の各段の点数から正規乱数で角を引き、着順を 1 本ずつ引く。"""
import numpy as np
import pandas as pd

if __package__:
    from . import chain_goal as goal
else:
    import chain_goal as goal

DRAWS = 512
MIN_DRAWS = 64
GRID = tuple(i / 100 for i in range(80, 131, 5))


def position_loss(count):
    """平滑化するのは位置の対数損失に限る。"""
    a = np.asarray(count, dtype=float)
    if (not a.size or not np.isfinite(a).all() or (a < 0).any()
            or (a > DRAWS).any() or (a % 1 != 0).any()):
        raise ValueError('位置の該当本数が不正')
    return -np.log((a + 1) / (DRAWS + 3))


def profile(losses, folds, exclude):
    """馬、系列、倍率の順。指定の評価期を除いてから系列平均、出走等重み。"""
    loss, f = np.asarray(losses, dtype=float), np.asarray(folds)
    if (exclude not in (0, 1, 2, 3) or f.ndim != 1 or loss.shape != (f.size, 5, len(GRID))
            or not np.array_equal(np.unique(f), [1, 2, 3])):
        raise ValueError('評価期または損失表の形が不正')
    sub = loss[f != exclude]
    if not np.isfinite(sub).all() or (sub < 0).any():
        raise ValueError('位置損失が不正')
    return sub.mean(axis=1).mean(axis=0)


def choose(losses, folds, exclude):
    """昇順の先頭を採る。端に達したら選択を止める。"""
    k = GRID[np.argmin(profile(losses, folds, exclude))]
    if k in (GRID[0], GRID[-1]):
        raise ValueError(f'除外期 {exclude} で倍率が端に達した {k}')
    return k


def noise(rng, r, n):
    if r < 1 or not 2 <= n <= 18:
        raise ValueError('競走数または頭数が不正')
    shape = (r, DRAWS, n)
    return rng.standard_normal(shape), rng.standard_normal(shape), rng.gumbel(size=shape)


def _rank(values):
    order = np.argsort(-values, axis=-1, kind='stable')
    result = np.empty(order.shape, dtype=np.int8)
    np.put_along_axis(result, order, np.arange(order.shape[-1], dtype=np.int8), axis=-1)
    return result


def _trials(arr):
    return (arr.ndim == 3 and arr.shape[0] > 0 and arr.shape[1] == DRAWS
            and 2 <= arr.shape[2] <= 18 and np.isfinite(arr).all())


def draw(scores, k, z):
    """最初の角は全試行共通の点数、4 角は最初の角の試行別の点数。"""
    x, z = np.asarray(scores, dtype=float), np.asarray(z, dtype=float)
    if (not _trials(z) or x.shape not in ((z.shape[0], z.shape[2]), z.shape)
            or not np.isfinite(x).all() or isinstance(k, (bool, np.bool_)) or k not in GRID):
        raise ValueError('角の点数・倍率・乱数が不正')
    return _rank((x[:, None, :] if x.ndim == 2 else x) * k + z)


def scores_at(table, first_rank, c4_rank=None):
    """馬ごとに実際に引いた順位の組を添字にする。実角の検査は 1 本。"""
    t = np.asarray(table, dtype=float)
    ranks = [np.asarray(first_rank)]
    if c4_rank is not None:
        ranks.append(np.asarray(c4_rank))
    if t.ndim != 2 + len(ranks) or not t.size or not np.isfinite(t).all():
        raise ValueError('順位別点数表が不正')
    r, n = t.shape[:2]
    if not 2 <= n <= 18 or t.shape[2:] != (n,) * len(ranks):
        raise ValueError('順位別点数表の頭数が不正')
    indices = [np.arange(r)[:, None, None], np.arange(n)[None, None, :]]
    for rank in ranks:
        if (rank.shape != ranks[0].shape or rank.shape not in ((r, 1, n), (r, DRAWS, n))
                or not (np.sort(rank, axis=-1) == np.arange(n)).all()):
            raise ValueError('順位は 0 始まりの置換')
        indices.append(rank.astype(np.intp, copy=False))
    return t[tuple(indices)]


def adjust(z, c):
    """K4 と同じ共通調整を 512 組に適用。収束した競走の調整量は動かさない。"""
    z, c = np.asarray(z, dtype=float), np.asarray(c, dtype=float)
    if not _trials(z) or c.shape != (z.shape[0], z.shape[2]):
        raise ValueError('調整入力が不正')
    log_c = np.log(goal._probability(c))
    a = np.zeros_like(c)
    steps = np.zeros(len(c), dtype=int)
    err = np.empty(len(c))
    active = np.arange(len(c))
    for step in range(2001):
        mean = goal._probability(goal.softmax(z[active] + a[active, None, :]).mean(axis=1))
        err[active] = np.abs(mean - c[active]).max(axis=1)
        steps[active] = step
        todo = err[active] >= 1e-10
        active = active[todo]
        if not len(active):
            return z + a[:, None, :], a, steps, err
        if step < 2000:
            a[active] += log_c[active] - np.log(mean[todo])
    raise ValueError(f'未収束の競走 {active.tolist()}')


def finish(adjusted, g):
    z, g = np.asarray(adjusted, dtype=float), np.asarray(g, dtype=float)
    if not _trials(z) or z.shape != g.shape or not np.isfinite(g).all():
        raise ValueError('着順の入力が不正')
    return _rank(z + g)


def deciles(rows, kind):
    """位置は全馬、展開別勝率は実際の区分に 64 本以上入った馬を使う。"""
    key = ['RACE_CODE', 'UMABAN']
    n = rows[['n0', 'n1', 'n2']].to_numpy(float)
    if (kind not in ('win', 'prob') or rows.duplicated(key).any() or rows[key].isna().any().any()
            or not rows.band.isin(range(3)).all() or not np.isfinite(n).all()
            or (n < 0).any() or (n % 1 != 0).any() or (n.sum(axis=1) != DRAWS).any()):
        raise ValueError('位置の集計入力が不正')
    if kind == 'win':
        active = n[np.arange(len(rows)), rows.band.to_numpy(int)]
        if not rows.total.between(0, active).all() or rows.fin.isna().any():
            raise ValueError('条件付き勝率が不正')
    result = []
    for j in range(3):
        if kind == 'win':
            v = rows.loc[rows.band.eq(j) & rows[f'n{j}'].ge(MIN_DRAWS)].copy()
            v['p'] = v.total / v[f'n{j}']
            v['y'] = v.fin.eq(1)
        else:
            v = rows.assign(p=n[:, j] / DRAWS, y=rows.band.eq(j))
        if len(v) < 10:
            raise ValueError('10 等分する対象が不足')
        v = v.sort_values(['p', *key])
        for k, ix in enumerate(np.array_split(np.arange(len(v)), 10), 1):
            sub = v.iloc[ix]
            result.append((j, k, len(sub), sub.p.mean(), sub.y.mean()))
    return pd.DataFrame(result, columns=['band', 'bin', 'n', 'forecast', 'observed'])
