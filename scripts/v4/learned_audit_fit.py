"""回帰の独立再計算。S0 と展開事前の凍結した変換だけを共有する。"""
from hashlib import sha256
import json
from types import SimpleNamespace

from learned_env import sm, rb
from learned_audit_common import K, require
import numpy as np


FIELDS = ("distance", "surface", "cls", "field", "waku", "weight", "age",
          "rating_pre", "figure_sd", "n_obs", "pace_expected")
COLUMNS = FIELDS + ("f", "F", "I", "remaining", "s", "next_s", "first", "at_600", "at_400",
                    "at_200", "lap_minus_s", "leader_minus_std", "gap", "ahead_fraction",
                    "is_leader", "late_f", "late_gap", "late_leader_minus_std", "late_lap_minus_s",
                    "previous_gap", "lap_minus_previous")


def regression_columns(f, pre):
    """S0 に渡した列は保持し、回帰用には同じ馬番順の出馬表から既往観測数を加える。"""
    require(f.index.equals(pre.index), "回帰の馬順")
    return pre.assign(n_obs=f["n_obs"])[list(FIELDS)].to_numpy(float)


def prepare(b, a):
    f, sim = a.f, b["sim"]
    pre = f[sm.STATIC].copy()
    ability = np.clip(f.fig_pre_ctx.to_numpy(float), *sim.fig_clip)
    rating = f.rating_pre.to_numpy(float, copy=True)
    foreign = (f.n_obs.eq(0) & f.horse.isin(a.card["overseas"].index)).to_numpy(bool)
    known = f.n_obs.gt(0).to_numpy(bool)
    if foreign.any() and known.any():
        ability[foreign] = np.mean(ability[known])
        rating[foreign] = np.mean(rating[known])
    c = sim.pace.c[int(a.r.surface)]
    hint = float(c["c0"] + c["c1"] * float(f.pace_expected.iloc[0]))
    fast = hint <= sim.thr[("turf", "dirt")[int(a.r.surface)]]
    pre["rating_pre"] = rating
    pre["fig_mean"] = ability + fast * f.b_fast.to_numpy(float)
    pre["perf_rho"] = 0.
    pre["pace_expected"] = float(f.pace_expected.iloc[0])
    t = a.template
    for k, v in sim._seg_vals(t["seg"][0], float(a.r.distance), 0., t["points"][1][1], a.n).items():
        pre[k] = v
    policy = sim.pol["S0"]
    mu = np.asarray(policy.mu(pre), float)
    jockey = f.jockey.astype(str).tolist()
    fixed = mu + policy.effects(jockey, a.horses, 1, None, sample=False)[0]
    # 発走前の展開事前は #58 固有の既存変換をそのまま使う。
    draw = f.copy()
    draw["change"] = (f.distance - f.previous_distance).fillna(0) / 400
    draw["speed"] = 1 - f.past_first_rank.fillna(.5)
    draw["prior"] = f.past_lead_rate.fillna(.1)
    draw["pressure"] = draw.prior.sum()
    draw["gate"] = f.waku / 8
    draw["size"] = f.field / 18
    draw["lo"], draw["hi"] = a.card["cuts"]
    prior = rb.Draw(draw, b["model"]).probabilities(draw.set_index("UMABAN").loc[a.nums])
    require(prior.shape == (a.n, 3) and (prior > 0).all(), "事前確率")
    p = prior.sum(axis=1)
    intent = np.log(a.n * p).clip(-2., 2.) + (prior[:, 0] - prior[:, 2]) / p
    a.static = np.column_stack((regression_columns(f, pre), ability, fixed, intent))
    require(np.isfinite(a.static).all(), "発走前変換")
    a.start = (a.std, mu, fixed, intent, ability, rating, hint)
    a.jockey = jockey


def noise(a, seed):
    """通過順で引き直さず、馬別に全始点の対応を先に確定する。"""
    between = np.random.default_rng([seed, int(a.code), 2]).standard_normal((K, a.n, 1))
    within = np.random.default_rng([seed, int(a.code), 3]).standard_normal((K, a.n, a.m - 1))
    return np.swapaxes(between * .5 + np.sqrt(.75) * within, 1, 2)


START_FIELDS = ("std", "M", "F", "I", "f", "rating_pre", "H", "P", "u", "noise")


def start_values(b, a, seed, z):
    """記録とは別に発馬の初期値・抽選を復元する。"""
    sim = b["sim"]
    rng = np.random.default_rng([seed, int(a.code), 1])
    _, mu, _, intent, _, _, hint = a.start
    pace = hint + sim.pace.c[int(a.r.surface)]["sd"] * rng.standard_normal(K)
    effects = sim.pol["S0"].effects(a.jockey, a.horses, K, rng, sample=True)
    initial = mu + effects + sim._noise("S0", K, a.n, rng, sample=True)
    turn = -.65 * (initial - np.median(initial, axis=1, keepdims=True))
    u = .9 * np.tanh(2 * (turn + .13 * intent))
    require(np.all(3 * (a.step[0] - 1) + pace.clip(-4, 4) > 0), "発馬の分母")
    return tuple(np.ascontiguousarray(v, dtype=np.float64) for v in (*a.start, pace, u, z))


def start_key(a, seed, values):
    """識別子は保存値から復元する。別計算した連続値との一致は絶対差で測る。"""
    h = sha256(repr((a.code, seed, a.r.to_dict(), a.f.to_dict("list"))).encode("utf-8"))
    for value in values:
        h.update(value.tobytes("C"))
    return h.hexdigest()


def ranks(tick):
    """時刻の昇順で同秒群の開始位置を前へたどる。欠測は列の末尾に退避する。"""
    valid = np.isfinite(tick)
    times = np.where(valid, tick, np.inf)
    ix = np.argsort(times, axis=-1, kind="stable")
    ordered = np.take_along_axis(times, ix, axis=-1)
    new = ordered[..., 1:] > ordered[..., :-1]
    n = tick.shape[-1]
    head = np.zeros_like(ix)
    head[..., 1:] = new * np.arange(1, n)
    block = np.maximum.accumulate(head, axis=-1)
    earlier = np.take_along_axis(block, np.argsort(ix, axis=-1), axis=-1)
    prev = np.take_along_axis(ordered, np.maximum(0, earlier - 1), axis=-1)
    peers = ((times[..., None, :] == prev[..., None])
             & (valid & (earlier > 0))[..., None])
    return np.where(valid, earlier + 1., np.nan), peers


def matrix(a, tick):
    # tick は K'×(標識数−1)×頭数、観測時は K'=1。未来の欠測は特徴に含めない。
    rank, peers = ranks(tick)
    k, j, i = np.nonzero(np.isfinite(rank))
    where = (k, j, i)
    lap = np.diff(tick, axis=1, prepend=0.)
    require((lap[where] > 0).all(), "時刻の逆転または途中欠測")
    t = tick[where]
    first = np.nanmin(tick, axis=2)[k, j]
    gap = (t - first) / 10
    ahead = rank[where] - 1
    who = peers[where]
    rows, cols = np.nonzero(who)
    labels = where[0][rows], where[1][rows], cols
    relative = np.zeros((len(k), 2))
    relative[rows, 0] = t[rows] - tick[labels]
    np.add.at(relative[:, 1], rows, lap[labels])
    count = who.sum(1)
    ii = count > 0
    relative[ii, 1] = lap[where][ii] - relative[ii, 1] / count[ii]
    remaining = 200 * (a.m - j - 1)
    late = (remaining <= 600).astype(float)
    ds = lap[where] / 10 - a.step[j]
    du = first / 10 - a.std[j]
    x = np.column_stack((a.static[i], remaining, a.step[j], a.step[j + 1], j == 0,
                         remaining == 600, remaining == 400, remaining == 200, ds, du, gap,
                         ahead / (a.n - 1), ~ii, late * a.static[i, len(FIELDS)],
                         late * gap, late * du, late * ds, relative / 10))
    require(np.isfinite(x).all() and np.array_equal(ii, ahead > 0), "状態の列")
    return SimpleNamespace(x=x, where=where, rank=rank, peers=peers)


def observed(a):
    ticks = np.cumsum(np.rint(a.lap[:-1] * 10), axis=0)
    return matrix(a, ticks[None, :, :])


def standardized(x, model):
    sd = model["sd"]
    z = np.divide(x - model["mean"], sd, out=np.zeros_like(x), where=sd > 0)
    ranges = dict(outside=int(np.count_nonzero((x < model["min"]) | (x > model["max"]))),
                  clipped=int(np.count_nonzero(abs(z) > 4)))
    return np.column_stack((np.ones(len(z)), z.clip(-4., 4.))), ranges


def fit_upper(train, models, evidence):
    """学習期間全行から拡大設計行列を作り、特異値分解による最小二乗で解く。"""
    examples, teachers = [], []
    for a in train:
        events = observed(a)
        _, j, i = events.where
        examples.append(events.x)
        teachers.append(np.log(a.lap[j + 1, i] / a.step[j + 1]))
    x, y = np.vstack(examples), np.concatenate(teachers)
    require(len(y) == 11261 and np.isfinite(y).all() and set(models) == {"B", "C"}, "上半期教師")
    fitted = {}
    for arm, size in (("B", len(COLUMNS) - 2), ("C", len(COLUMNS))):
        raw = x[:, :size]
        lo, hi = raw.min(0), raw.max(0)
        scale = np.std(raw, axis=0)
        m = dict(rows=len(y), columns=COLUMNS[:size], min=lo, max=hi, mean=raw.mean(0),
                 sd=np.where(hi == lo, 0., scale))
        design, m["ranges"] = standardized(raw, m)
        penalty = np.column_stack((np.zeros(size), np.sqrt(32.) * np.eye(size)))
        block = np.vstack((design, penalty))
        beta = np.linalg.lstsq(block, np.pad(y, (0, size)), rcond=None)[0]
        residual = y - design @ beta
        log_scale = np.log(np.hypot(residual, .001))
        gamma = np.linalg.lstsq(block, np.pad(log_scale, (0, size)), rcond=None)[0]
        k = np.linalg.norm(residual / np.exp(design @ gamma)) / np.sqrt(len(y))
        m.update(beta=beta, gamma=gamma, k=k)
        evidence.equal("regression_" + arm, m, models[arm])
        fitted[arm] = m
    return fitted


def sample(events, model, z):
    data = events.x[:, :len(model["columns"])]
    design, counts = standardized(data, model)
    center = design @ model["beta"]
    spread = (model["k"] * np.exp(design @ model["gamma"])).clip(.008, .12)
    return data[:, len(FIELDS) + 5] * np.exp(center + spread * z), counts


def conditional_identity(a, seed, rank, saved):
    """照合用の列を再構成。数値の識別には保存済み標本のバイト列を使う。"""
    def encode(x):
        return (json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                           allow_nan=False) + "\n").encode("utf-8")

    rows = [[a.code, seed, a.nums[i], a.horses[i], 200 * (j + 2)]
            for j, line in enumerate(rank) for i, v in enumerate(line) if np.isfinite(v)]
    row_sha = sha256(encode(rows)).hexdigest()
    digests = {}
    for arm in ("B", "C"):
        data = np.asarray(saved[arm], dtype="<f8")
        h = sha256(encode([a.code, seed, arm, row_sha]))
        h.update(data.tobytes(order="C"))
        digests[arm] = h.hexdigest()
    return dict(code=a.code, seed=seed, arms=["B", "C"], nums=a.nums, horses=a.horses,
                rows_sha256=row_sha, sha256=digests)


def conditional(a, events, models, seed, saved, evidence):
    _, j, i = events.where
    z = noise(a, seed)[:, j, i]
    rank = events.rank[0]
    evidence.equal("conditional_identity", conditional_identity(a, seed, rank, saved), saved["identity"])
    affected = np.broadcast_to(np.isnan(rank).any(axis=1, keepdims=True), rank.shape)
    require(np.array_equal(rank, saved["rank"], equal_nan=True), "厳密先着順位")
    evidence.equal("strict_order", rank, saved["rank"])
    evidence.equal("previous_group", events.peers[0], saved["rivals"])
    evidence.equal("affected", affected, saved["affected"])
    values = {}
    for arm, model in models.items():
        sample_s, counts = sample(events, model, z)
        out = np.full((K, a.m - 1, a.n), np.nan)
        out[:, j, i] = sample_s
        evidence.equal("sample_" + arm, out, saved[arm])
        evidence.equal("conditional_ranges", counts, saved["ranges"][arm])
        values[arm] = out
    return values, rank, affected


def target(a, model, z, trial, evidence):
    tick = np.floor(trial["times"][:, :-1] * 10 + .5)
    events = matrix(a, tick)
    flags = 2 ** np.arange(a.n)
    evidence.equal("run_peers", events.peers @ flags, trial["rivals"])
    prediction, counts = sample(events, model, z[events.where])
    require(np.isnan(trial["target"][:, 0]).all(), "発馬の目標欄")
    evidence.equal("target", prediction.reshape(tick.shape), trial["target"][:, 1:])
    evidence.equal("run_ranges", counts, trial["ranges"])
    return counts
