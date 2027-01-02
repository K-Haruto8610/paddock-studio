"""K4 2 回目。登録した鋭さの選択と、保存済み Q2 の勝率調整だけを行う。"""
import numpy as np

if __package__:
    from . import chain_first as first, chain_goal as goal
else:
    import chain_first as first
    import chain_goal as goal


GRID = tuple(i / 100 for i in range(100, 141))


def sharpen(b, g):
    """1 系列の B′ の勝率（競走×頭数）を、競走内で累乗・再正規化する。"""
    b = np.asarray(b, dtype=float)
    if (b.ndim != 2 or not b.size or b.shape[1] < 2 or isinstance(g, (bool, np.bool_))
            or not np.isscalar(g) or g not in GRID):
        raise ValueError('勝率の形状または登録した鋭さの範囲が不正')
    goal._probability(b)
    if g == 1.:
        return b.copy()
    # 共通の最大値を先に除き、同じ確率の馬は累乗後も同じ重みにする。
    w = (b / b.max(axis=1, keepdims=True)) ** g
    return goal._probability(w / w.sum(axis=1, keepdims=True))


def grid_losses(b, fin):
    """競走×候補。系列間で勝率を平均せず、各系列で勝ち同着を含む損失を求める。"""
    fin = np.asarray(fin, dtype=float)
    if fin.ndim != 2 or np.shape(b) != fin.shape:
        raise ValueError('着順と勝率の形状が不一致')
    goal._check_finish(fin, fin.shape[1])
    return np.column_stack([goal.winner_loss(sharpen(b, g), fin) for g in GRID])


def select_g(losses, folds):
    """期間番号のキーにはその期を除いて選んだ値、all には固定用の値を返す。"""
    losses = np.asarray(losses, dtype=float)
    folds = np.asarray(folds)
    if (folds.ndim != 1 or losses.shape != (len(folds), len(first.SEEDS), len(GRID))
            or not np.isfinite(losses).all() or (losses < 0).any()
            or not np.array_equal(np.unique(folds), [1, 2, 3])):
        raise ValueError('3 期間・5 系列・41 候補の競走別損失が必要')
    races = losses.mean(axis=1)
    # 昇順の最初の最小値を取る。期間ごとの戦数の違いはそのまま残す。
    return {str(k) if k else 'all': GRID[np.argmin(races[folds != k].mean(axis=0))]
            for k in (1, 2, 3, 0)}


def adjust(z, b, g):
    """抽選した角 32 本の勝率平均を c に合わせる。実角の検算にも同じ a を使う。"""
    c = sharpen(b, g)
    a, steps, error = goal.match_win(z, c)
    adjusted = np.asarray(z, dtype=float) + a[:, None, :]
    if np.max(np.abs(goal.softmax(adjusted).mean(axis=1) - c)) >= 1e-10:
        raise ValueError('Q3 の勝率平均が許容差を超えた')
    return c, adjusted, a, steps, error
