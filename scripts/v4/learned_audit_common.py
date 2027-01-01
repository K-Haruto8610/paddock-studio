"""移管研究の独立再計算。比較結果には匿名の件数と最大絶対誤差だけを残す。"""
from collections import Counter
from numbers import Integral, Real

import numpy as np


K = 128
SEEDS = (42, 43, 44, 45)
ARMS = ("A", "B", "C")
ENDS = tuple(f"end{i}" for i in range(200, 2001, 200))
TOL = 1.e-10


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Evidence:
    """離散値・型・欠測位置は完全一致。連続値に相対許容差を設けない。"""

    def __init__(self):
        self.counts = Counter()
        self.maxima = {}

    def result(self, phase, omitted, **sizes):
        require(self.counts and self.maxima, "照合対象なし")
        return dict(ok=True, stage=phase, checked=dict(self.counts), max_abs=self.maxima,
                    sizes=sizes, not_recomputed=omitted)

    def equal(self, tag, expected, saved):
        if isinstance(expected, dict):
            require(isinstance(saved, dict) and expected.keys() == saved.keys(), tag + " キー")
            for key, value in expected.items():
                self.equal(tag, value, saved[key])
            return
        if isinstance(expected, np.ndarray):
            self._array(tag, expected, saved)
            return
        if hasattr(expected, "equals"):  # 凍結した競走属性のSeries
            require(expected.equals(saved), tag + " 属性")
            self.counts[tag] += 1
            return
        if isinstance(expected, (list, tuple)):
            require(isinstance(saved, (list, tuple)) and len(saved) == len(expected), tag + " 長さ")
            for x, y in zip(expected, saved, strict=True):
                self.equal(tag, x, y)
            return
        self.counts[tag] += 1
        boolean = (bool, np.bool_)
        if isinstance(expected, boolean):
            require(isinstance(saved, boolean) and saved == expected, tag + " 真偽")
        elif isinstance(expected, Integral):
            require(isinstance(saved, Real) and not isinstance(saved, boolean)
                    and saved == expected, tag + " 整数")
        elif isinstance(expected, Real):
            require(isinstance(saved, Real) and not isinstance(saved, boolean), tag + " 数値")
            self.error(tag, abs(float(expected) - float(saved)))
        else:
            require(saved == expected, tag + " 記載")

    def error(self, tag, error):
        require(error <= TOL, tag + " 絶対差")
        self.maxima[tag] = max(self.maxima.get(tag, 0.), float(error))

    def _array(self, tag, a, saved):
        b = np.asarray(saved)
        require(a.shape == b.shape, tag + " 配列長")
        self.counts[tag] += int(a.size)
        if a.dtype.kind in "biu":
            require(b.dtype.kind in ("iuf" if a.dtype.kind != "b" else "b")
                    and np.array_equal(a, b), tag + " 離散配列")
            return
        # JSONでは未観測をnull、制作機の配列ではNaNで表す。
        if b.dtype == object:
            require(all(t is None or (type(t) in (int, float) and np.isfinite(t))
                        for t in b.flat), tag + " 欠測記号")
            b = b.astype(float)
        require(b.dtype.kind in "iuf" and not np.isinf(a).any() and not np.isinf(b).any()
                and np.array_equal(np.isnan(a), np.isnan(b)), tag + " 欠測位置")
        ok = ~np.isnan(a)
        self.error(tag, np.max(np.abs(a[ok] - b[ok]), initial=0.))


def quantiles(x, levels):
    """第0軸の昇順統計量から区間を線形補間する。"""
    s = np.sort(x, axis=0)
    result = []
    for p in levels:
        ix = p * (len(s) - 1)
        a, b = int(ix), int(np.ceil(ix))
        result.append(s[a] + (s[b] - s[a]) * (ix - a))
    return result


def crps(x, truth):
    """2項を別々に計算。隣接差 j にはそれをまたぐ j(K−j) 組がある。"""
    n = len(x)
    require(x.shape[1:] == np.shape(truth) and n > 0, "CRPSの標本と教師")
    first = np.abs(x - truth).mean(axis=0)
    j = np.arange(1, n, dtype=float)
    gaps = np.diff(np.sort(x, axis=0), axis=0)
    second = np.tensordot(j * (n - j) / n**2, gaps, axes=(0, 0))
    return first, second, first - second


def middle(x):
    return quantiles(x, [.5])[0]


def width_cover(x, obs):
    a, b = quantiles(x, [.25, .75])
    return b - a, ((obs >= a) & (obs <= b)).astype(float)


def pairs(n):
    return np.triu_indices(n, k=1)


def order(x):
    """同時なら馬番順。順位は0始まり。"""
    return np.argsort(np.argsort(x, axis=-1, kind="stable"), axis=-1)


def diffs(x, ij):
    return x[..., ij[0]] - x[..., ij[1]]
