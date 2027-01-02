"""K11。保存済み B′ の 5 系列から全系列に共通の目標勝率を作る。"""
import numpy as np

if __package__:
    from . import chain_first as first, chain_goal as goal
else:
    import chain_first as first
    import chain_goal as goal


G1 = tuple(i / 100 for i in range(100, 161))
G2 = tuple(i / 100 for i in range(80, 141))
GRID = tuple((g1, g2) for g1 in G1 for g2 in G2)


def baseline(raw):
    """系列 42〜46 × 競走 × 馬番。softmax の前に生の点数を平均する。"""
    raw = np.asarray(raw, dtype=float)
    if (raw.ndim != 3 or raw.shape[0] != len(first.SEEDS) or not raw.size
            or not 2 <= raw.shape[2] <= 18 or not np.isfinite(raw).all()):
        raise ValueError('B′ の 5 系列の生スコアが必要')
    return goal.softmax(raw.mean(axis=0))


def _offset(b):
    b = np.asarray(b, dtype=float)
    if b.ndim != 2 or not b.size or not 2 <= b.shape[1] <= 18:
        raise ValueError('競走別の勝率の形状が不正')
    return np.log(goal._probability(b)) - np.log(.1)


def _target(offset, g1, g2):
    return goal.softmax(np.where(offset < 0, g1, g2) * offset)


def target(b, g1, g2):
    """10% で折れる 2 本の直線で対数勝率を変換し、競走内で再正規化する。"""
    for g, grid in ((g1, G1), (g2, G2)):
        if isinstance(g, (bool, np.bool_)) or not np.isscalar(g) or g not in grid:
            raise ValueError('未登録の傾き')
    return _target(_offset(b), g1, g2)


def grid_losses(b, fin):
    """競走 × 3,721 組。勝ち同着の損失は Q3 と同じく勝ち馬間で平均する。"""
    offset = _offset(b)
    fin = np.asarray(fin, dtype=float)
    if fin.shape != offset.shape:
        raise ValueError('勝率と着順が対応しない')
    # g1 ごとに 61 組をまとめる。全候補分の馬単位配列を同時に持たない。
    r, n = fin.shape
    labels = np.broadcast_to(fin, (len(G2), r, n)).reshape(-1, n)
    losses = np.empty((r, len(G1), len(G2)))
    for j, g1 in enumerate(G1):
        c = _target(offset[None, :, :], g1, np.asarray(G2)[:, None, None])
        losses[:, j] = goal.winner_loss(c.reshape(-1, n), labels).reshape(len(G2), r).T
    return losses.reshape(r, len(GRID))


def select_g(losses, folds):
    """各評価期を除いた 2 期と、固定用の全期。競走等重み、同値は辞書順。"""
    losses = np.asarray(losses, dtype=float)
    folds = np.asarray(folds)
    if (folds.ndim != 1 or losses.shape != (len(folds), len(GRID))
            or not np.array_equal(np.unique(folds), [1, 2, 3])
            or not np.isfinite(losses).all() or (losses < 0).any()):
        raise ValueError('3 期間の競走別損失が全候補について必要')
    choices = {}
    for fold in (1, 2, 3, 0):
        index = np.argmin(losses[folds != fold].mean(axis=0))
        g1, g2 = GRID[index]
        key = str(fold) if fold else 'all'
        if g1 in (G1[0], G1[-1]) or g2 in (G2[0], G2[-1]):
            raise ValueError(f'{key} で候補の端を選択 {(g1, g2)}')
        choices[key] = (g1, g2)
    return choices


def adjust(z, c):
    """1 系列分のゴールを共通 c に合わせる。実角にも同じ調整量 a を使う。"""
    a, steps, error = goal.match_win(z, c)
    adjusted = np.asarray(z, dtype=float) + a[:, None, :]
    if np.max(np.abs(goal.softmax(adjusted).mean(axis=1) - c)) >= 1e-10:
        raise ValueError('Q4 の勝率平均が許容差を超えた')
    return adjusted, a, steps, error


def ranges(probability, fin):
    """20% 以上の 4 帯について、頭数・平均予測・実勝率を順に返す。"""
    p = np.asarray(probability, dtype=float)
    y = np.asarray(fin, dtype=float)
    if (p.ndim != 1 or p.shape != y.shape or not p.size or not np.isfinite(p).all()
            or (p < 0).any() or (p > 1).any()):
        raise ValueError('勝率帯の入力が不正')
    goal._check_finish(y, 18)
    index = np.searchsorted([.2, .3, .4, .5], p, side='right')
    result = []
    for k in range(1, 5):
        group = index == k
        if not group.any():
            raise ValueError(f'勝率帯 {k} が空')
        result.append((int(group.sum()), p[group].mean(), (y[group] == 1).mean()))
    return result
