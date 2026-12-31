"""研究版の前半巡航。事前に固定した推定式は docs/slow-prereg.md の A を参照。"""
import hashlib
import json
from pathlib import Path

import numpy as np

PLAN = "300a4910d99e3c862b5de375a40a5cdf92e97147"
START = "20210101"
SPLIT = "20240101"
END = "20250601"
COLUMNS = ["n", "distance", "cls", "U", "F", "L", "G", "Q", "J", "p*F"]
DISTANCES = (1200, 1400, 1600, 1800, 2000)
RIDGE = .05


def require(ok, message):
    if not ok:
        raise ValueError(message)


def features(n, distance, cls, p, counts, ranks):
    """発走前の先行度と相手の組数。履歴のない馬は U にだけ含める。"""
    t = np.asarray(counts, dtype=float)
    r = np.asarray(ranks, dtype=float)
    require(distance in DISTANCES and np.isfinite([n, cls, p]).all() and n > 0
            and t.shape == r.shape == (n,) and np.isfinite(t).all()
            and (t >= 0).all() and (np.floor(t) == t).all(), "先行度の頭数・入力")
    use = t > 0
    r, t = r[use], t[use]
    require(np.isfinite(r).all() and (r >= 0).all() and (r <= 1).all(), "過去の初観測順位")
    front = int((r <= .20).sum())
    leaders = int((r <= .10).sum())
    q = t / (t + 2.) * np.clip((.5 - r) / .4, 0., 1.)
    pairs = (q[:, None] * q)[np.triu_indices(len(q), 1)].sum()
    return np.array([n, (distance - 1600.) / 200., cls, n - len(t), front, leaders,
                     front * (front - 1) / 2, q.sum(), pairs, p * front], dtype=float)


def estimate(p, x, target):
    """学習期間・路面ごとに既存の予測値からの残差だけを回帰する。"""
    p, x, target = (np.asarray(a, dtype=float) for a in (p, x, target))
    n = len(p)
    require(n > 0 and x.shape in ((n, 3), (n, len(COLUMNS))) and target.shape == p.shape == (n,)
            and all(np.isfinite(a).all() for a in (p, x, target)), "学習対象")
    h = np.column_stack([np.ones(n), p])
    fit, _, rank, _ = np.linalg.lstsq(h, np.column_stack([target, x]), rcond=None)
    require(rank == 2, "ペース一次式の階数")
    beta, b = fit[:, 0], fit[:, 1:]
    z = x - h @ b
    scale = np.sqrt(np.mean(z**2, axis=0))
    require(np.isfinite(scale).all() and (scale > 0).all(), "残差尺度")
    w = z / scale
    theta = np.linalg.solve(w.T @ w / n + RIDGE * np.eye(x.shape[1]), w.T @ (target - h @ beta) / n)
    require(np.isfinite(theta).all(), "係数")
    return dict(n=n, beta=beta.tolist(), projection=b.tolist(), scale=scale.tolist(), theta=theta.tolist())


def components(model, p, x):
    h = np.column_stack([np.ones(len(p)), p])
    z = np.asarray(x, dtype=float) - h @ model["projection"]
    return h @ model["beta"], (z / model["scale"]) @ model["theta"]


def _decode(raw, sha256):
    require(isinstance(raw, bytes) and hashlib.sha256(raw).hexdigest() == sha256, "前半係数の版")
    m = json.loads(raw)
    require(m["plan"] == PLAN and m["before"] == END and m["start"] == START
            and m["columns"] == COLUMNS and m["ridge"] == RIDGE and set(m["surfaces"]) == {"0", "1"},
            "前半係数の適用条件")
    for group in m["surfaces"].values():
        require(group["n"] >= 2, "前半係数の学習数")
        for name, shape in (("projection", (2, len(COLUMNS))), ("scale", (len(COLUMNS),)),
                            ("theta", (len(COLUMNS),)), ("beta", (2,))):
            a = np.asarray(group[name], dtype=float)
            require(a.shape == shape and np.isfinite(a).all() and (name != "scale" or (a > 0).all()),
                    f"前半係数の形・値 {name}")
    return m


def load_prior(path, sha256):
    """固定した本試験用の全列版だけを、変更できない形で渡す。"""
    raw = Path(path).read_bytes()
    _decode(raw, sha256)
    return raw, sha256


def adjustment(prior, code, f):
    """指定した1戦に適用する追加秒。倍率は希望速度の側で適用する。"""
    require(isinstance(prior, tuple) and len(prior) == 2, "先行度の係数が必要")
    m = _decode(*prior)
    require(len(code) == 16 and code.isascii() and code.isdigit() and code[:8] >= END and len(f) > 0
            and f.RACE_CODE.eq(code).all() and f.UMABAN.is_unique and f.UMABAN.is_monotonic_increasing
            and f.field.eq(len(f)).all(), "先行度の対象競走")
    keys = ["surface", "distance", "cls", "pace_expected"]
    require(all(f[k].nunique(dropna=False) == 1 for k in keys), "競走内の情報不一致")
    surface, d, cls, p = (float(f[k].iloc[0]) for k in keys)
    require(surface in (0., 1.), "路面")
    x = features(len(f), d, cls, p, f.past_first_n, f.past_first_rank)
    _, delta = components(m["surfaces"][str(int(surface))], [p], x[None, :])
    require(np.isfinite(delta[0]), "前半の推定")
    return float(delta[0])
