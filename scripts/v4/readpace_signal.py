"""発走前のスロー確率を直接推定する研究用の式。docs/readpace-s-prereg.md。"""
import numpy as np

PLAN = "272339743f8827f1f09ff7edf151892a62d83020"
START, SPLIT, END = "20210101", "20240101", "20250601"
FIELD = ["RACE_CODE", "UMABAN", "horse", "jockey", "waku", "past_first_n",
         "past_first_rank", "past_lead_rate", "pace_expected",
         "field", "distance", "surface", "cls", "venue", "going"]
COLUMNS = [
    "e", "e2", "n", "d", "d2", "s", "c", "op", "gi",
    *(f"venue{k}" for k in range(1, 11)), *(f"going{k}" for k in range(1, 5)), "unknown",
    "s*e", "s*d", "s*n", "s*c", *(f"s*going{k}" for k in range(1, 5)), "d*n", "d*e", "c*e",
    "U", "A", "max_a", "B", "max_b", "rest_b", "L", "gate",
    "sum_J", "F", "b*J", "rivals", "d*A", "s*A", "e*L",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def jockey_history(rows):
    """騎手表を日ごとに更新する。行順は日付・開催ID・馬番順、d_gap は当該日の入力に使わない。"""
    codes = rows.RACE_CODE.to_numpy()
    days = rows.RACE_CODE.str[:8].to_numpy()
    jockeys = rows.jockey.to_numpy()
    gaps = rows.d_gap.to_numpy(float)
    require(len(days) and START <= days[0] <= days[-1] < END and rows.RACE_CODE.is_monotonic_increasing
            and np.isfinite(gaps).all() and (gaps >= 0).all(), "騎手集計の期限・順序・先頭との差")
    lead = (gaps <= 1.e-9).astype(float)
    starts = np.r_[0, np.flatnonzero(codes[1:] != codes[:-1]) + 1]
    sizes = np.diff(np.r_[starts, len(lead)])
    residual = lead - np.repeat(np.add.reduceat(lead, starts) / sizes, sizes)
    change = np.r_[0, np.flatnonzero(days[1:] != days[:-1]) + 1, len(days)]
    totals, counts = {}, {}
    before = np.empty(len(days))
    for i, j in zip(change[:-1], change[1:], strict=True):
        for k in range(i, j):
            rider = jockeys[k]
            before[k] = totals.get(rider, 0.) / (counts.get(rider, 0) + 30)
        for k in range(i, j):
            rider = jockeys[k]
            totals[rider] = totals.get(rider, 0.) + float(residual[k])
            counts[rider] = counts.get(rider, 0) + 1
    frozen = {j: dict(n=counts[j], total=value, J=value / (counts[j] + 30)) for j, value in totals.items()}
    return before, frozen


def features(field, jockey):
    """発走前の列だけから1競走1行を作る。先頭実績は観測数0なら数えない。"""
    require(list(field.columns) == FIELD and len(field) and not field.duplicated(["RACE_CODE", "UMABAN"]).any()
            and not field.duplicated(["RACE_CODE", "horse"]).any(), "説明列・馬番・登録番号")
    code = field.RACE_CODE.to_numpy()
    ix = np.r_[0, np.flatnonzero(code[1:] != code[:-1]) + 1]
    sizes = np.diff(np.r_[ix, len(code)])
    nums = field.UMABAN.to_numpy()
    require(len(ix) == len(set(code)) and np.array_equal(sizes, field.field.to_numpy()[ix])
            and ((code[1:] != code[:-1]) | (nums[1:] > nums[:-1])).all()
            and (nums > 0).all(), "競走内の頭数・馬番順")
    common = field[["pace_expected", "field", "distance", "surface", "cls", "venue", "going"]].to_numpy(float)
    require(np.array_equal(np.repeat(common[ix], sizes, axis=0), common, equal_nan=True)
            and np.isfinite(common[:, :-1]).all(), "競走条件が全馬で不一致")
    e, n, distance, s, c, venue, g = common[ix].T
    require(np.isin(distance, np.arange(1200, 2001, 200)).all() and np.isin(s, (0, 1)).all()
            and np.isin(c, np.arange(8)).all() and np.isin(venue, np.arange(1, 11)).all()
            and (np.isnan(g) | np.isin(g, (1, 2, 3, 4))).all(), "距離・場・馬場・クラス")
    t, r, lead, gate = field[["past_first_n", "past_first_rank", "past_lead_rate", "waku"]].to_numpy(float).T
    j = np.asarray(jockey, dtype=float)
    require(np.isfinite(t).all() and (t >= 0).all() and (t == np.floor(t)).all()
            and np.isin(gate, np.arange(1, 9)).all() and j.shape == t.shape
            and (np.abs(j) <= 1.).all(), "履歴・枠・騎手")
    use = t > 0
    for x in (r[use], lead[use]):
        require(((0 <= x) & (x <= 1)).all(), "過去の初観測点の順位・先頭割合")
    a, b = np.zeros_like(t), np.zeros_like(t)
    weight = t[use] / (t[use] + 2)
    a[use] = weight * np.maximum(0., 1. - 2 * r[use])
    b[use] = weight * lead[use]

    def total(values):
        return np.add.reduceat(values, ix)

    d = (distance - 1600.) / 200.
    going = [g == k for k in range(1, 5)]
    A, B = total(a), total(b)
    peak = np.maximum.reduceat(b, ix)
    pairs = .5 * (B * B - total(b * b))
    x = np.column_stack([
        e, e * e, n, d, d * d, s, c, c >= 4, c == 7, *(venue == k for k in range(1, 11)), *going, np.isnan(g),
        s * e, s * d, s * n, s * c, *(s * k for k in going), d * n, d * e, c * e,
        total(~use), A, np.maximum.reduceat(a, ix), B, peak, B - peak, pairs, total(a * (gate - 4.5) / 7.),
        total(j), total(a * j), total(b * j), total(a * j * (np.repeat(A, sizes) - a)), d * A, s * A, e * pairs,
    ])
    require(x.shape == (len(ix), len(COLUMNS)) and np.isfinite(x).all(), "説明変数")
    return code[ix], x


def sigmoid(z):
    return np.exp(-np.logaddexp(0., -z))


def solve(x, labels, penalty, start):
    """切片を除く二乗罰則。主推定は原点、較正は傾き1の周囲で縮小する。"""
    y = np.asarray(labels, dtype=float)
    origin = np.asarray(start, dtype=float)
    require(x.shape == (len(y), len(origin) - 1) and np.isfinite(x).all()
            and y.ndim == 1 and set(y) == {0., 1.}, "空・単一のラベルまたは不正な入力")
    design = np.column_stack([np.ones(len(y)), x])
    ridge = np.full(len(origin), 2. * penalty)
    ridge[0] = 0.

    def objective(beta):
        z = design @ beta
        cost = np.logaddexp(0., (1. - 2. * y) * z).sum() + .5 * (ridge @ np.square(beta - origin))
        p = sigmoid(z)
        grad = design.T @ (p - y) + ridge * (beta - origin)
        return cost, p, grad

    beta = origin.copy()
    for _ in range(60):
        value, p, grad = objective(beta)
        require(np.isfinite(value) and np.isfinite(grad).all(), "非有限の目的関数・勾配")
        norm = float(np.max(np.abs(grad)))
        if norm <= 1.e-8:
            return beta.tolist(), norm
        hessian = design.T @ (design * (p * (1. - p))[:, None]) + np.diag(ridge)
        step = np.linalg.solve(hessian, grad)
        for iteration in range(40):
            new = beta - step * (2. ** -iteration)
            if objective(new)[0] <= value + 1.e-12 * max(value, 1.):
                beta = new
                break
        else:
            raise ValueError("目的関数を下げられない")
    raise ValueError("推定が未収束")


def cutoff(probabilities, labels):
    """OP以上に限定した較正データ。同確率はまとめ、整数件数で順位を決める。"""
    p, y = np.asarray(probabilities, float), np.asarray(labels, float)
    require(p.shape == y.shape and p.ndim == 1 and np.isin(y, (0, 1)).all()
            and ((p >= 0) & (p <= 1)).all(), "予告閾値の入力")
    # 実測S数は全候補共通なので、再現率最大はTP最大。TP同数なら予告数最小が高精度。
    results = []
    for candidate in np.unique(p):
        selected = p >= candidate
        n, tp = int(selected.sum()), int(y[selected].sum())
        if n >= 30 and 5 * tp >= 2 * n:
            results.append((tp, -n, float(candidate)))
    tp, minus_n, threshold = max(results) if results else (0, 0, None)
    return dict(threshold_s=threshold, n=len(p), positives=int(y.sum()), alerts=-minus_n, tp=tp)


def linear(x, model):
    cols = model["kept"]
    z = (x[:, cols] - np.asarray(model["mean"])) / np.asarray(model["sd"])
    beta = np.asarray(model["beta"])
    return beta[0] + z @ beta[1:]


def estimate(x, y, codes):
    """主推定後に、固定した線形予測を後続期間だけで較正する。"""
    dates = [c[:8] for c in codes]
    require(len(codes) == len(y) == len(x) and len(set(codes)) == len(codes)
            and dates == sorted(dates) and dates and START <= dates[0] < SPLIT <= dates[-1] < END,
            "主推定・較正の期間")
    n = sum(day < SPLIT for day in dates)
    kept = np.flatnonzero(np.ptp(x[:n], axis=0) > 0)
    train = x[:n, kept]
    mean, sd = train.mean(axis=0), train.std(axis=0)
    require(len(kept) and np.isfinite(sd).all() and np.all(sd > 0.), "標準化の分母")
    beta, g1 = solve((train - mean) / sd, y[:n], 10., np.zeros(len(kept) + 1))
    model = dict(columns=COLUMNS, kept=kept.tolist(), dropped=[k for i, k in enumerate(COLUMNS) if i not in kept],
                 mean=mean.tolist(), sd=sd.tolist(), beta=beta, gradient=g1,
                 fit=dict(start=dates[0], last=dates[n - 1], n=n))
    z = linear(x[n:], model)
    labels = y[n:]
    cal, g2 = solve(z[:, None], labels, 1., [0., 1.])
    prob = sigmoid(cal[0] + cal[1] * z)
    surface = x[n:, COLUMNS.index("s")]
    op = x[n:, COLUMNS.index("op")]
    centers = {}
    for s in (0, 1):
        for level in (0, 1):
            mask = (surface == s) & (op == level)
            k, yes = int(mask.sum()), int(labels[mask].sum())
            centers[f"{s}_{level}"] = dict(n=k, positives=yes, center_s=(yes + 25. * float(labels.mean())) / (k + 25.))
    model.update(calibration=dict(start=dates[n], last=dates[-1], n=len(labels), coef=cal, gradient=g2),
                 centers=centers, alert=cutoff(prob[op == 1], labels[op == 1]))
    return model


def forecast(x, model):
    alpha, gamma = model["calibration"]["coef"]
    p = sigmoid(alpha + gamma * linear(x, model))
    threshold = model["alert"]["threshold_s"]
    require(np.isfinite(p).all(), "予測値")
    results = []
    for row, prob in zip(x, p, strict=True):
        key = f'{int(row[COLUMNS.index("s")])}_{int(row[COLUMNS.index("op")])}'
        center = model["centers"][key]["center_s"]
        results.append(dict(p_s=float(prob), center_s=center, signal_s=float(prob - center),
                            threshold_s=threshold, flag_s=threshold is not None and bool(prob >= threshold)))
    return results
