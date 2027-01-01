"""発走前の共通初動と、標識通過時の次区間予測。通しでも条件付きでも同じ回帰を使う。"""
from numbers import Integral

from learned_env import rb, sm
from learned_data import HALF, field_for
import numpy as np


K = 128
SEEDS = (42, 43, 44, 45)
require = rb.require
BASE = ("distance", "surface", "cls", "field", "waku", "weight", "age", "rating_pre",
        "figure_sd", "n_obs", "pace_expected")
STATIC = BASE + ("f", "F", "I")
SEGMENT = ("remaining", "s", "next_s", "first", "at_600", "at_400", "at_200")
STATE = ("lap_minus_s", "leader_minus_std", "gap", "ahead_fraction", "is_leader",
         "late_f", "late_gap", "late_leader_minus_std", "late_lap_minus_s")
RIVAL = ("previous_gap", "lap_minus_previous")
COMMON = STATIC + SEGMENT + STATE
COLUMNS = {"B": COMMON, "C": COMMON + RIVAL}


def _finite(values, label):
    require(np.isfinite(values).all(), f"{label} に欠測または非有限値")
    return values


def _p11(field, overseas, clip):
    """#58 と同じ順。元の能力・rating_pre は card に残す。"""
    fig = np.clip(field.fig_pre_ctx.to_numpy(float), *clip)
    rating = field.rating_pre.to_numpy(float, copy=True)
    date = field.attrs["race"].date
    require(overseas.index.is_unique and overseas.lt(date).all(), "海外初走の時点")
    n_obs = field.n_obs.to_numpy(float)
    known = n_obs > 0
    use = (n_obs == 0) & field.horse.isin(overseas.index).to_numpy() & known.any()
    if use.any():
        fig[use] = fig[known].mean()
        rating[use] = rating[known].mean()
    return fig, rating, field.loc[use, "UMABAN"].astype(int).tolist()


def _intent(f, cuts, model):
    # #58 recalibration_base.predict で履歴がない馬にも適用する既存の変換。
    z = f.copy()
    z["change"] = ((z.distance - z.previous_distance) / 400).where(z.previous_distance.notna(), 0)
    z["speed"] = 1 - z.past_first_rank.fillna(.5)
    z["prior"] = z.past_lead_rate.fillna(.1)
    z["pressure"] = z.prior.sum()
    z["gate"] = z.waku / 8
    z["size"] = z.field / 18
    z["lo"], z["hi"] = cuts
    rf = z.set_index("UMABAN").loc[f.UMABAN.to_numpy()]
    prior = rb.Draw(z, model).probabilities(rf)
    n = len(z)
    require(prior.shape == (n, 3) and (prior > 0).all() and abs(prior.sum() - 1.) <= 1e-10, "展開事前確率")
    p = prior.sum(axis=1)
    return np.clip(np.log(n * p), -2., 2.) + (prior[:, 0] - prior[:, 2]) / p


def _effects(policy, f, count, rng, sample):
    return policy.effects(f.jockey.astype(str).tolist(), f.horse.astype(str).tolist(), count, rng, sample=sample)


def prepare(bundle, code):
    """対象競走のカード以外の馬別情報を読まず、S0 に試行個別の補正を重ねない。"""
    sim, card = bundle["sim"], bundle["cards"][code]
    f = field_for(card, code)
    r, n = f.attrs["race"], len(f)
    std = np.asarray(sim.pace._std(r), float).copy()
    require(std.shape == (int(r.distance // 200),) and np.isfinite(std).all()
            and np.all(np.diff(std, prepend=0.) > 0), "先頭標準時計の欠測・逆転")
    template = sim.tmpl[r.venue, r.track, r.distance]
    surface = int(r.surface)
    pace = sim.pace.c[surface]
    H = float(pace["c0"] + pace["c1"] * float(f.pace_expected.iloc[0]))
    edge = sim.thr["dirt" if surface == 1 else "turf"]
    _finite([H, edge, pace["sd"], *sim.fig_clip], "発馬基準")
    fig, rating, field_avg = _p11(f, card["overseas"], sim.fig_clip)
    policy = sim.pol["S0"]
    base = f[sm.STATIC].copy()
    base["rating_pre"] = rating
    base["pace_expected"] = float(f.pace_expected.iloc[0])
    base["fig_mean"] = fig + (H <= edge) * f.b_fast.to_numpy(float)
    base["perf_rho"] = 0.
    for k, v in sim._seg_vals(template["seg"][0], float(r.distance), 0., template["points"][1][1], n).items():
        base[k] = v
    M = np.asarray(policy.mu(base), float)
    F = M + _effects(policy, f, 1, None, False)[0]
    I = _intent(f, card["cuts"], bundle["model"])
    # B2 の既往観測数は S0 の入力に含めず、回帰のときだけ同じ馬番順で加える。
    regression = base.assign(n_obs=f["n_obs"])
    static = np.column_stack([regression[list(BASE)].to_numpy(float), fig, F, I])
    require(static.shape == (n, len(STATIC)) and M.shape == F.shape == I.shape == (n,), "発走前列の形")
    _finite(M, "S0")
    _finite(static, "回帰の発走前列")
    return dict(code=code, field=f, std=std, s=np.diff(std, prepend=0.), H=H, M=M, F=F, I=I, f=fig,
                rating_pre=rating, field_avg=field_avg, static=static)


def draws(bundle, code, prepared, seed):
    """発馬と全区間の乱数を、試行・馬番・始点の順で、観測や走行の前に一括割当。"""
    require(isinstance(seed, Integral) and seed in SEEDS and code == prepared["code"], "系列・競走")
    key = [int(seed), int(code)]
    sim, f = bundle["sim"], prepared["field"]
    n, m = len(f), len(prepared["std"])
    rng = np.random.default_rng([*key, 1])
    sd = sim.pace.c[int(f.attrs["race"].surface)]["sd"]
    P = prepared["H"] + sd * rng.standard_normal(K)
    effects = _effects(sim.pol["S0"], f, K, rng, True)
    opening = prepared["M"] + effects + sim._noise("S0", K, n, rng, sample=True)
    _finite(opening, "S0 抽選")
    tendency = -.65 * (opening - np.median(opening, axis=1, keepdims=True))
    u = .9 * np.tanh(2 * (tendency + .13 * prepared["I"]))
    z = np.random.default_rng([*key, 2]).standard_normal((K, n))
    zj = np.random.default_rng([*key, 3]).standard_normal((K, n, m - 1))
    noise = (.5 * z[:, :, None] + np.sqrt(.75) * zj).transpose(0, 2, 1)
    _finite(P, "発馬のペース")
    require((3 * (prepared["s"][0] - 1) + np.clip(P, -4., 4.) > 0).all(), "発馬の速度分母")
    return dict(P=P, u=_finite(u, "発馬の差"), noise=_finite(noise, "区間抽選"))


def _observed(lap, m, n):
    """個別ラップを整数で加算する。最初の欠測から先はイベントを発行しない。"""
    lap = np.asarray(lap, float)
    require(lap.shape == (m, n) and not np.isinf(lap).any(), "区間時計の形と値")
    valid = ~np.isnan(lap)
    ticks = np.rint(lap[valid] * 10)
    require((ticks >= 1).all() and np.all(np.abs(lap[valid] * 10 - ticks) <= 1e-10), "区間時計の単位・順序")
    reached = np.logical_and.accumulate(valid, axis=0)
    times = np.full((m, n), np.inf)
    totals = np.zeros(n, dtype=np.int64)
    for j in range(m):
        ok = reached[j]
        totals[ok] += np.rint(lap[j, ok] * 10).astype(np.int64)
        times[j, ok] = totals[ok] / 10
    return times


def _previous(times, k, j, i):
    # j=0 を配列の末尾で参照しない。通過済みの自馬・相手にだけ使用する。
    before = np.zeros(len(k))
    used = j > 0
    before[used] = times[k[used], j[used] - 1, i[used]]
    return np.floor(10 * _finite(before, "直前標識") + .5)


def _state(times, k, j, i):
    """一括更新済みの同じ標識のうち、自馬より厳密に早い時刻だけを相手にする。"""
    row = np.arange(len(i))
    current = np.floor(10 * times[k, j] + .5)
    require(((current > 0) & (np.isfinite(current) | np.isposinf(current))).all(), "通過時刻")
    T = _finite(current[row, i], "自馬の未通過")
    L = T - _previous(times, k, j, i)
    require((L > 0).all(), "自馬の時刻の逆転")
    earlier = current < T[:, None]
    a = earlier.sum(axis=1)
    U = np.minimum(T, np.min(current, axis=1, where=earlier, initial=np.inf))
    V = np.max(current, axis=1, where=earlier, initial=-np.inf)
    rivals = earlier & (current == V[:, None])
    # 直前が同時通過の群なら全馬の直前ラップの平均。将来の欠測は一切参照しない。
    r, h = np.nonzero(rivals)
    laps = V[r] - _previous(times, k[r], j[r], h)
    require((laps > 0).all(), "相手の時刻の逆転")
    has = a > 0
    delta = np.zeros((len(i), 2))
    delta[has, 0] = T[has] - V[has]
    sums = np.bincount(r, weights=laps, minlength=len(i))
    delta[has, 1] = L[has] - sums[has] / rivals.sum(axis=1)[has]
    return L / 10, U / 10, (T - U) / 10, a, rivals, delta / 10


def _features(p, times, k, j, i):
    n, m = len(p["static"]), len(p["std"])
    require(times.ndim == 3 and times.shape[1:] == (m, n)
            and k.shape == j.shape == i.shape and k.ndim == 1 and len(k)
            and all(np.issubdtype(v.dtype, np.integer) and np.all((v >= 0) & (v < bound))
                    for v, bound in ((k, len(times)), (j, m - 1), (i, n))), "通過行の指定")
    L, U, G, a, rivals, extra = _state(times, k, j, i)
    R = 200 * (m - 1 - j)
    late = R <= 600
    s, nxt = p["s"][j], p["s"][j + 1]
    dL, dU = L - s, U - p["std"][j]
    X = np.column_stack((p["static"][i], R, s, nxt, j == 0, R == 600, R == 400, R == 200,
                         dL, dU, G, a / (n - 1), a == 0, late * p["f"][i], late * G, late * dU, late * dL,
                         extra))
    require(X.shape == (len(i), len(COLUMNS["C"])), "回帰列数")
    return _finite(X, "標識の回帰列"), a + 1, rivals


def _events(p, lap):
    """教師列に触れる前に、観測できた全ての始点で両版共通の行を生成。"""
    times = _observed(lap, len(p["std"]), len(p["static"]))
    j, i = np.nonzero(np.isfinite(times[:-1]))
    X, rank, rivals = _features(p, times[None], np.zeros_like(j), j, i)
    return j, i, X, rank, rivals


def _standardize(X, model):
    _finite(X, "入力")
    scale = model["sd"]
    changed = (X < model["min"]) | (X > model["max"])
    z = np.divide(X - model["mean"], scale, where=scale != 0, out=np.zeros_like(X, dtype=float))
    _finite(z, "標準化")
    clipped = np.abs(z) > 4
    return np.column_stack([np.ones(len(z)), np.clip(z, -4., 4.)]), changed.sum(1), clipped.sum(1)


def _regress(X, y, arm):
    require(X.shape == (len(y), len(COLUMNS[arm])) and y.ndim == 1 and len(y), "学習行の対応")
    _finite(y, "対数比")
    _finite(X, "学習行")
    model = dict(columns=COLUMNS[arm], mean=X.mean(axis=0), sd=X.std(axis=0, ddof=0),
                 min=X.min(axis=0), max=X.max(axis=0), rows=len(y))
    # 同じ値の反復でも浮動小数点の加算誤差で小さい標準偏差が残る場合を含む。
    model["sd"][model["min"] == model["max"]] = 0.
    A, outside, clipped = _standardize(X, model)
    penalty = 32. * np.eye(A.shape[1])
    penalty[0, 0] = 0.
    system = A.T @ A + penalty

    def ridge(target):
        return _finite(np.linalg.solve(system, A.T @ target), "リッジ係数")

    beta = ridge(y)
    err = y - A @ beta
    gamma = ridge(.5 * np.log(err ** 2 + .001 ** 2))
    w = _finite(np.exp(A @ gamma), "残差尺度")
    require(np.all(w > 0), "残差尺度が非正")
    scale = float(np.sqrt(np.mean((err / w) ** 2)))
    require(np.isfinite(scale), "残差倍率")
    model.update(beta=beta, gamma=gamma, k=scale,
                 ranges=dict(outside=int(outside.sum()), clipped=int(clipped.sum())))
    return model


def fit(bundle, observations):
    """上半期全件で各版を一度推定。馬・区間の行重みはすべて等しい。"""
    codes = sorted(c for c in bundle["cards"] if c[:8] < HALF)
    require(len(codes) == 111 and set(codes) == set(observations), "上半期111戦だけを学習")
    rows, response = [], []
    for code in codes:
        p = prepare(bundle, code)
        lap = observations[code]["lap"]
        j, i, X, _, _ = _events(p, lap)
        teacher = lap[j + 1, i]
        require(np.isfinite(teacher).all() and len(X) == (lap.shape[0] - 1) * lap.shape[1],
                f"{code} 上半期の教師欠測")
        rows.append(X)
        response.append(np.log(teacher / p["s"][j + 1]))
    X, y = np.vstack(rows), np.concatenate(response)
    require(len(y) == 11261, "学習行数")
    # 行鍵・教師の配列を共用し、B は末尾の相手2列を設計行列に含めない。
    return {arm: _regress(X[:, :len(columns)], y, arm) for arm, columns in COLUMNS.items()}


def _sample(models, arm, X, s_next, noise):
    """同一イベントの試行をまとめても、1試行ずつ前進しても同じ変換を通す。"""
    model = models[arm]
    columns = COLUMNS[arm]
    require(model["columns"] == columns and noise.shape[-1] == len(X) == len(s_next), "標本の対応")
    A, outside, clipped = _standardize(X[:, :len(columns)], model)
    mu = _finite(A @ model["beta"], "予測中心")
    w = _finite(np.exp(A @ model["gamma"]), "予測尺度")
    sigma = np.clip(_finite(model["k"] * w, "対数標準偏差"), .008, .12)
    target = _finite(s_next * np.exp(mu + sigma * noise), "次区間の目標")
    require((target > 0).all(), "目標秒が非正")
    return target, outside, clipped


def predict_at(prepared, models, arm, times, noise, k, j, i):
    """走行側から、その秒に通過した全イベントを受け取る。"""
    require(noise.shape == (len(times), times.shape[1] - 1, times.shape[2]), "通し乱数表")
    X, rank, rivals = _features(prepared, times, k, j, i)
    target, outside, clipped = _sample(models, arm, X, prepared["s"][j + 1], noise[k, j, i])
    return dict(target=target, rank=rank, rivals=rivals, outside=outside, clipped=clipped)


def conditional(bundle, code, obs, models, seed):
    """当該標識までの観測から直接予測。次の教師の有無は採点時まで参照しない。"""
    p = prepare(bundle, code)
    noise = draws(bundle, code, p, seed)["noise"]
    n, m = len(p["static"]), len(p["std"])
    j, i, X, rank, rivals = _events(p, obs["lap"])
    out = dict(rank=np.full((m - 1, n), np.nan), rivals=np.zeros((m - 1, n, n), bool), ranges={})
    out["rank"][j, i], out["rivals"][j, i] = rank, rivals
    for arm in COLUMNS:
        target, outside, clipped = _sample(models, arm, X, p["s"][j + 1], noise[:, j, i])
        out[arm] = np.full((K, m - 1, n), np.nan)
        out[arm][:, j, i] = target
        # 1組の特徴から128本を発生。特徴の範囲監査は学習と同じく各入力行を1回数える。
        out["ranges"][arm] = dict(outside=int(outside.sum()), clipped=int(clipped.sum()))
    # 事後の感度分析用。標識の欠測状態はどちらの予測行列にも含めない。
    out["affected"] = np.broadcast_to(np.isnan(out["rank"]).any(axis=1, keepdims=True), (m - 1, n)).copy()
    return out
