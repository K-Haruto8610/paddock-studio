"""保存済みの S 試行率と発走前確率・予告の比較。docs/readpace-direct-prereg.md。"""
import numpy as np

from readpace_signal import require

THRESHOLD = 0.3145020383022401


def _ap(y, p, weights):
    """1行が1回の復元抽出。各戦の重みは開催日が選ばれた回数。同じ確率を一括する。"""
    order = np.argsort(-p, kind="stable")
    start = np.r_[0, np.flatnonzero(np.diff(p[order])) + 1]
    counts = np.add.reduceat(weights[:, order], start, axis=1)
    hits = np.add.reduceat((weights * y)[:, order], start, axis=1)
    seen = counts.cumsum(axis=1)
    precision = np.divide(hits.cumsum(axis=1), seen, out=np.zeros_like(seen, float), where=seen > 0)
    observed = hits.sum(axis=1)
    return np.divide((hits * precision).sum(axis=1), observed, out=np.full(len(weights), np.nan),
                     where=observed > 0)


def _alerts(y, flags):
    tp = int((flags & y).sum())
    pred, observed = int(flags.sum()), int(y.sum())
    return dict(tp=tp, fp=pred - tp, fn=observed - tp, predicted=pred, observed=observed,
                precision=tp / pred if pred else None, recall=tp / observed if observed else None,
                f1=2 * tp / (pred + observed) if pred + observed else None)


def _forecast(y, p, flags, quota, order):
    """同数枠の境界だけを目録順で分ける。AP・AUC の同率は保つ。"""
    require(y.shape == p.shape == flags.shape and len(y) and ((p >= 0.) & (p <= 1.)).all(),
            "確率の件数または範囲")
    rank = order[np.argsort(-p[order], kind="stable")]

    def top(count):
        chosen = np.zeros(len(y), bool)
        chosen[rank[:count]] = True
        return _alerts(y, chosen)

    gaps = p[y, None] - p[None, ~y]
    values = dict(s_rate=float(p.mean()), observed_rate=float(y.mean()), s_brier=float(((p - y) ** 2).mean()),
                  ap=float(_ap(y, p, np.ones((1, len(y)), int))[0]) if y.any() else None,
                  auc=float(((gaps > 0) + .5 * (gaps == 0)).mean()) if gaps.size else None)
    return dict(metrics=values, slow=_alerts(y, flags), top20=top((len(y) + 4) // 5), same_count=top(quota))


def _intervals(dates, y, p, q, inference):
    # 日付・開催ID昇順で従来の _inference に渡す。直接推定1案のみの符号反転。
    ci, pv = inference(((p - y) ** 2 - (q - y) ** 2)[:, None], dates)
    days, inverse = np.unique(dates, return_inverse=True)
    draws = np.random.default_rng(31415).integers(len(days), size=(2000, len(days)))
    counts = np.zeros(draws.shape, int)
    np.add.at(counts, (np.arange(len(draws))[:, None], draws), 1)
    weights = counts[:, inverse]
    diff = _ap(y, p, weights) - _ap(y, q, weights)
    valid = np.isfinite(diff)
    return dict(s_brier_ci95=ci[0].tolist(), s_brier_p=float(pv[0]),
                ap_ci95=np.quantile(diff[valid], [.025, .975]).tolist() if valid.any() else None,
                ap_empty=int((~valid).sum()))


def _conditions(base, direct, diff):
    """確率と予告は独立。対照の予告がないときだけ適合率に40%を用いる。"""
    prob = dict(ap=diff["ap"] is not None and diff["ap"] >= .02,
                auc=diff["auc"] is not None and diff["auc"] >= 0., brier=diff["s_brier"] < 0.,
                top20=direct["top20"]["tp"] >= base["top20"]["tp"])
    alert, ref = direct["slow"], base["slow"]
    n = ref["observed"]
    precision = (alert["tp"] * ref["predicted"] >= ref["tp"] * alert["predicted"]
                 if ref["predicted"] else 5 * alert["tp"] >= 2 * alert["predicted"])
    flags = dict(threshold=direct["threshold_s"] is not None, alerts=alert["predicted"] > 0,
                 recall=n > 0 and (alert["tp"] - ref["tp"]) * 20 >= n,
                 precision=alert["predicted"] > 0 and precision,
                 f1=n > 0 and alert["f1"] > ref["f1"], same_count=alert["tp"] > base["same_count"]["tp"])

    def result(checks, insufficient):
        return dict(checks=checks, insufficient=insufficient, passed=not insufficient and all(checks.values()))

    return dict(p_s=result(prob, diff["auc"] is None), flag_s=result(flags, n == 0))


def aggregate(rows, labels, inference):
    """rows は入力目録順。実測 labels は保存済みの境界で分類した開催ID別 H/M/S。"""
    codes = sorted(rows)
    require(codes and rows.keys() == labels.keys(), "予測と実績の対応")
    index = {c: i for i, c in enumerate(codes)}
    order = np.array([index[c] for c in rows])
    dates = [c[:8] for c in codes]
    actual = np.array([labels[c] for c in codes])
    median = np.array([rows[c]["median"] for c in codes])
    matrix = np.zeros((3, 3), int)
    for a, b in zip(actual, median, strict=True):
        require(a in ("H", "M", "S") and b in ("H", "M", "S"), "H/M/S の区分")
        matrix["HMS".index(a), "HMS".index(b)] += 1
    hms = dict(matrix=matrix.tolist(), accuracy=float((actual == median).mean()),
               predicted={k: float((median == k).mean()) for k in "HMS"},
               actual={k: float((actual == k).mean()) for k in "HMS"})
    hms["gap"] = {k: hms["predicted"][k] - hms["actual"][k] for k in "HMS"}
    p = np.array([rows[c]["p_s"] for c in codes], float)
    q = np.array([rows[c]["q"] for c in codes], float)
    y = actual == "S"
    flags = np.array([rows[c]["flag_s"] for c in codes])
    require(flags.dtype == bool and np.array_equal(flags, p >= THRESHOLD), "予告の閾値")
    quota = int(flags.sum())
    base = _forecast(y, q, median == "S", quota, order)
    direct = _forecast(y, p, flags, quota, order)
    direct["threshold_s"] = THRESHOLD
    require(direct["same_count"] == direct["slow"], "予告と同数枠の不一致")

    def difference(a, b):
        return {k: v - b[k] if v is not None and b[k] is not None else None for k, v in a.items()}

    delta = {k: difference(direct[k], base[k]) for k in ("metrics", "slow", "top20", "same_count")}
    return dict(races=len(codes), days=len(set(dates)), hms=hms, sustain=base, direct=direct, delta=delta,
                inference=_intervals(dates, y, p, q, inference),
                verdicts=_conditions(base, direct, delta["metrics"]))
