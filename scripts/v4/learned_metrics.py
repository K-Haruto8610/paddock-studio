"""LS の1競走1系列の採点。観測資料の取得・学習・走行・期間判定を含まない。"""
import numpy as np

from learned_stats import (ARMS, BURDEN, ENDS, K, LANE, MATCH, PRIMARY,
                           layout, require)


def array(raw, shape, name):
    x = np.asarray(raw, dtype=float)
    require(x.shape == shape and np.isfinite(x).all(), f"{name} の形または非有限値")
    return x


def aligned(x, expected, name):
    a = array(x, np.shape(expected), name)
    require(np.allclose(a, expected, atol=1e-10, rtol=0), f"{name} が不一致")


def nullable(x):
    """機内の行別照合用。記録の欠測と発馬区間の対象外にのみ null を使う。"""
    require(not np.isinf(x).any(), "照合列に無限大")
    return np.where(np.isnan(x), None, x).tolist()


def crps(samples, y):
    """全 K² 組。隣接する順序統計量の差に、その境界をまたぐ組数を掛ける。"""
    x = np.asarray(samples, dtype=float)
    y = np.asarray(y, dtype=float)
    k = len(x)
    require(k > 0 and x.shape[1:] == y.shape and np.isfinite(x).all()
            and np.isfinite(y).all(), "CRPS の標本と実測")
    j = np.arange(1, k, dtype=float)
    spread = np.tensordot(j * (k - j), np.diff(np.sort(x, axis=0), axis=0), axes=1) / k**2
    loss = np.abs(x - y).mean(axis=0)
    return loss - spread, loss, spread


def width_cover(x, y):
    q1, q3 = np.quantile(x, [.25, .75], axis=0, method="linear")
    return q3 - q1, (q1 <= y) & (y <= q3)


def slope(t):
    x = np.arange(1, len(t) + 1, dtype=float)
    x -= x.mean()
    return float(x @ (t - np.mean(t)) / (x @ x))


def tau_a(predicted, actual, i, j):
    return float(np.mean(np.sign(predicted[i] - predicted[j]) * np.sign(actual[i] - actual[j])))


def signed_gaps(at600, last, goal, i, j):
    gaps = tuple(x[..., i] - x[..., j] for x in (at600, last, goal))
    aligned(gaps[0] + gaps[1], gaps[2], "通過差と上がり差の合計")
    return gaps


def joint_loss(first, fourth, true_first, true_fourth):
    """入力は馬番の小さい方が先なら True。試行軸を保ったまま分類する。"""
    require(first.shape == fourth.shape and first.shape[1:] == true_first.shape == true_fourth.shape,
            "初角と4角のペア対応")
    joint = 2 * (~first).astype(int) + ~fourth
    actual = 2 * (~true_first).astype(int) + ~true_fourth
    p = np.stack([(joint == c).mean(axis=0) for c in range(4)])
    loss = ((p - (np.arange(4)[:, None] == actual)) ** 2).sum(axis=0)
    q = p[1] + p[2]
    z = true_first ^ true_fourth
    return loss, (q - z) ** 2, q, z


def reliability(q, z):
    require(np.isfinite(q).all() and np.all((q >= 0) & (q <= 1)) and q.shape == z.shape, "逆転確率")
    # 0.1 刻みの左端を含み、最後の帯だけ 1 を含む。
    group = np.searchsorted(np.arange(1, 10) / 10, q, side="right")
    return [dict(count=int((group == b).sum()), sum_pred=float(q[group == b].sum()),
                 sum_actual=int(z[group == b].sum())) for b in range(10)]


def first_error(gap):
    """既観測で該当しない馬を、末尾の未観測と完走まで該当なしに分ける。"""
    crossed = np.abs(gap) >= .5
    hit = crossed.any(axis=0)
    index = crossed.argmax(axis=0)
    missing = np.isnan(gap).any(axis=0)
    result = {end: int(np.sum(hit & (index == j))) for j, end in enumerate(ENDS)}
    result.update(none=int(np.sum(~hit & ~missing)), missing=int(np.sum(~hit & missing)))
    return result


def pace(t, bands):
    lo, hi = bands
    require(np.isfinite([lo, hi]).all() and lo <= hi, "H/M/S 境界")
    return np.where(t <= lo, "H", np.where(t >= hi, "S", "M"))


def cell_column(t, cuts):
    lo, hi = cuts
    require(np.isfinite([lo, hi]).all() and lo < hi, "展開の時計境界")
    return np.where(t < lo, 0, np.where(t > hi, 2, 1))


def score_cells(record, first_time, fourth_time, early, early_actual, leaders, cuts):
    """未平滑化の所属・本数・代表・4角条件付き確率と照合し、対数損失だけを平滑化。"""
    k, n = first_time.shape
    cells = first_time.argmin(axis=1) * 3 + cell_column(early, cuts)
    counts = np.bincount(cells, minlength=n * 3).reshape(n, 3)
    filled = counts > 0
    require(k == K and np.array_equal(cells, record["ids"])
            and np.array_equal(counts, record["counts"]), "展開の所属・本数")
    aligned(record["prob"], counts / k, "生の展開確率")
    representatives = np.asarray(record["representatives"])
    require(representatives.shape == counts.shape and np.issubdtype(representatives.dtype, np.integer)
            and np.all(representatives[~filled] == -1)
            and np.all((representatives[filled] >= 0) & (representatives[filled] < k))
            and np.array_equal(cells[representatives[filled]], np.flatnonzero(filled)), "代表の所属")
    rank4 = np.argsort(np.argsort(fourth_time, axis=1, kind="stable"), axis=1)
    num = np.zeros((n * 3, n))
    np.add.at(num, cells, rank4 < 3)
    top = np.asarray(record["top3"])
    require(top.shape == (n, 3, n) and np.isnan(top[~filled]).all(), "空の条件付き確率")
    aligned(top[filled], num.reshape(n, 3, n)[filled] / counts[filled, None], "条件付き4角3番手以内")
    require(leaders.shape == (n,) and leaders.dtype == bool and leaders.any(), "実測先頭の集合")
    observed = counts[leaders, int(cell_column(early_actual, cuts))]
    loss = -np.log((observed + 1 / (3 * n)) / (k + 1)).mean()
    return float(loss), dict(total=n * 3, filled=int(filled.sum()), empty=int((~filled).sum()),
                             trials=int(counts.sum()), representatives=int((representatives >= 0).sum()))


class Race:
    """各スコアはここで戦内を集約。群で空になる馬・戦だけを分母から除く。"""

    def __init__(self, stage, obs, nums, horses, n_obs, seen, surface, first):
        self.stage = stage
        self.n = n = len(nums)
        lap = self.lap = np.asarray(obs["lap"], dtype=float)
        m = self.m = len(lap)
        require(6 <= m <= 10 and 3 <= n <= 18 and lap.shape == (m, n)
                and len(set(horses)) == len(horses) == n and list(nums) == sorted(set(nums)),
                "距離・頭数・出走順")
        valid = self.valid = np.isfinite(lap)
        missing = np.isnan(lap)
        require(not np.isinf(lap).any() and np.all(lap[valid] > 0)
                and np.all(np.abs(lap[valid] * 10 - np.rint(lap[valid] * 10)) <= 1e-10)
                and (not missing.any() or (missing.sum() == 3 and missing[-3:].all(axis=0).sum() == 1)),
                "登録外の欠測・個別ラップ")
        self.i, self.j = np.triu_indices(n, 1)
        self.scores = {name: {} for name in layout(stage)}
        self.counts = dict(horses=n, rows=int(valid[2 - stage:].sum()), pairs=len(self.i),
                           missing=int(missing.sum()),
                           missing_end={end: int(missing[j].sum()) if j < m else 0
                                        for j, end in enumerate(ENDS)})
        self.detail = dict(nums=list(map(int, nums)), horse=list(map(str, horses)), lap=nullable(lap), crps={})
        if stage == 2:
            self.detail.update(pair={}, burden={})
            self.counts.update(slow={}, first_error={}, correct={}, reliability={}, cells={})
        require(surface in (0, 1) and first in (1, 2, 3), "路盤または初角")
        self.course = ("turf" if surface == 0 else "dirt", "d" + str(m * 200),
                       "small" if n <= 12 else "large", "corner12" if first < 3 else "corner3")
        n_obs = array(n_obs, (n,), "B2既往")
        require(np.all(n_obs >= 0) and np.all(n_obs == np.floor(n_obs)), "B2既往の件数")
        self.inner = np.arange(1, n + 1) <= n / 2
        seen = np.asarray(seen, dtype=bool)
        require(seen.shape == (n,), "学習馬の対応")
        j = np.arange(1, m + 1)[:, None]
        self.split = dict(early=j <= 3, middle=(j > 3) & (j <= m - 3), late=j > m - 3,
                          inner=self.inner, outer=~self.inner, few=n_obs <= 2, many=n_obs >= 3,
                          seen=seen, new=~seen)

    def put(self, name, group, arm, value, horses, rows, pairs):
        require(np.isfinite(value) and horses > 0, f"{name} の非有限値・対象なし")
        count = dict(horses=int(horses), rows=int(rows), pairs=int(pairs))
        item = self.scores[name].setdefault(group, dict(**count, value={}))
        require(all(item[k] == v for k, v in count.items()), f"{name} の件数差")
        if arm in item["value"]:
            require(arm == "obs" and item["value"][arm] == value, f"{name} の重複・実測差")
        item["value"][arm] = float(value)

    def scalar(self, name, arm, value):
        self.put(name, "all", arm, value, self.n, 0, 0)

    def by_horse(self, name, group, arm, values, mask):
        if mask.any():
            self.put(name, group, arm, np.mean(values[mask]), mask.sum(), 0, 0)

    def by_row(self, name, group, arm, values, mask):
        """まず各馬で有効区間の平均。その後に対象馬の平均。"""
        lengths = mask.sum(axis=0)
        use = lengths > 0
        if use.any():
            total = np.sum(values, axis=0, where=mask, dtype=float)
            self.put(name, group, arm, np.mean(total[use] / lengths[use]), use.sum(), mask.sum(), 0)

    def by_pair(self, name, group, arm, values, mask):
        if mask.any():
            horses = np.unique(np.concatenate((self.i[mask], self.j[mask])))
            self.put(name, group, arm, values[mask].mean(), len(horses), 0, mask.sum())

    def interval(self, arm, samples, valid, extra):
        """B/C 条件付きまたは通し全区間。欠測値の穴は予測・採点とも別管理する。"""
        require(samples.shape == (K, self.m, self.n) and np.all(samples[:, valid] > 0),
                "個別区間の予測")
        x, y = samples[:, valid], self.lap[valid]
        loss, first, second = crps(x, y)
        width, cover = width_cover(200 / x, 200 / y)

        def grid(v):
            out = np.full(valid.shape, np.nan)
            out[valid] = v
            return out

        score = grid(loss)
        self.detail["crps"][arm] = nullable(score)
        self.by_row("speed_width", "all", arm, grid(width), valid)
        self.by_row("speed_cover", "all", arm, grid(cover), valid)
        if self.stage == 1:
            self.by_row("abs_term", "all", arm, grid(first), valid)
            self.by_row("spread_term", "all", arm, grid(second), valid)
        masks = dict(all=valid, **self.split, **extra)
        if PRIMARY[self.stage] == "crps":
            masks.update(dict.fromkeys(self.course, valid))
        for group, mask in masks.items():
            self.by_row("crps", group, arm, score, valid & mask)
        self.endpoints("crps", arm, score, valid, 2 - self.stage)

    def endpoints(self, name, arm, values, valid, start):
        for j in range(start, self.m):
            mask = valid[j]
            if mask.any():
                self.put(name, ENDS[j], arm, np.mean(values[j, mask]), mask.sum(), mask.sum(), 0)

    def conditional(self, prediction):
        require(self.stage == 1, "条件付きの段階")
        starts = self.valid[:-1]
        rank = np.asarray(prediction["rank"], dtype=float)
        affected = np.asarray(prediction["affected"])
        expected = np.broadcast_to(~starts.all(axis=1, keepdims=True), starts.shape)
        ticks = np.cumsum(np.rint(self.lap * 10), axis=0)[:-1]
        true_rank = 1 + (ticks[:, None, :] < ticks[:, :, None]).sum(axis=2)
        require(rank.shape == starts.shape and np.array_equal(rank[starts], true_rank[starts])
                and np.isnan(rank[~starts]).all() and affected.dtype == bool
                and np.array_equal(affected, expected), "条件付きの始点・先着数・欠測影響")
        self.detail.update(rank=nullable(rank), affected=affected.tolist())
        valid = self.valid.copy()
        valid[0] = False
        valid[1:] &= starts
        self.counts["affected"] = int((valid[1:] & affected).sum())
        extra = {g: np.vstack((np.zeros(self.n, dtype=bool), x))
                 for g, x in dict(ahead0=rank == 1, ahead1=rank == 2, ahead2=rank >= 3,
                                  clean=~affected, affected=affected).items()}
        for arm in ARMS[1]:
            x = np.asarray(prediction[arm], dtype=float)
            require(x.shape == (K, self.m - 1, self.n) and np.isnan(x[:, ~starts]).all()
                    and np.isfinite(x[:, starts]).all() and np.all(x[:, starts] > 0),
                    "条件付きの予測と始点")
            self.interval(arm, np.pad(x, ((0, 0), (1, 0), (0, 0)), constant_values=np.nan), valid, extra)

    def corners(self, arm, first, fourth, actual):
        i, j = self.i, self.j
        fp, lp = first[:, i] <= first[:, j], fourth[:, i] <= fourth[:, j]
        fo, lo = (x[i] < x[j] for x in actual["orders"])
        all_pairs = np.ones_like(fo)
        clear = actual["clear"]
        scores = [(arm, fp, lp)]
        if arm == "C":
            scores.append(("copy", fp, fp))
        for label, early, late in scores:
            joint, flip, q, z = joint_loss(early, late, fo, lo)
            self.detail["pair"][label] = dict(joint=joint.tolist(), flip=flip.tolist())
            for name, loss in (("joint", joint), ("flip", flip)):
                self.by_pair(name, "all", label, loss, all_pairs)
                self.by_pair(name, "clear", label, loss, clear)
            for course in self.course:
                self.by_pair("joint", course, label, joint, all_pairs)
            if label == arm:
                self.counts["reliability"][arm] = reliability(q, z)
        first_hit, last_hit = fp == fo, lp == lo
        self.counts["correct"][arm] = {}
        patterns = (first_hit & last_hit, first_hit & ~last_hit,
                    ~first_hit & last_hit, ~first_hit & ~last_hit)
        for name, mask in zip(MATCH, patterns, strict=True):
            self.counts["correct"][arm][name] = int(mask.sum())
            self.by_pair(name, "all", arm, mask.mean(axis=0), all_pairs)
        for label, hits in (("first", first_hit), ("fourth", last_hit)):
            self.put("tau_" + label, "all", arm, (2 * hits.mean(axis=1) - 1).mean(), self.n, 0, len(i))

    def clocks(self, arm, times, actual):
        goal, at600 = times[:, -1], times[:, -4]
        last = goal - at600
        y600, ylast, ygoal = actual["at600"], actual["last"], actual["goal"]
        i, j = self.i, self.j
        predicted = signed_gaps(at600, last, goal, i, j)
        observed = signed_gaps(y600, ylast, ygoal, i, j)
        names = ("pass_crps", "last_crps", "goal_crps")
        for name, x, y in zip(names, predicted, observed, strict=True):
            loss = crps(x, y)[0]
            self.detail["pair"][arm][name] = loss.tolist()
            self.put(name, "all", arm, loss.mean(), self.n, 0, len(i))
        if arm == "C":
            zero = np.abs(observed[0])
            self.detail["pair"]["zero"] = dict(pass_crps=zero.tolist())
            self.put("pass_crps", "all", "zero", zero.mean(), self.n, 0, len(i))
        pred, obs = slope(at600.mean(axis=0)), slope(y600)
        self.scalar("slope_pred", arm, pred)
        self.scalar("slope_actual", "obs", obs)
        self.scalar("slope_gap", arm, pred - obs)
        # 再抽出で平均を取り直すので、ここは絶対値を取らない。
        self.scalar("bias", arm, pred - obs)
        width, cover = width_cover(last, ylast)
        self.scalar("last_width", arm, width.mean())
        self.scalar("last_cover", arm, cover.mean())

    def finish(self, arm, order, fin, fig):
        n, i, j = self.n, self.i, self.j
        require(np.sum(fin == 1) == 1, "勝者が一意に定まらない")
        ranks = np.argsort(order, axis=1) + 1
        winner = (ranks == 1).sum(axis=0)
        placed = (ranks <= 3).sum(axis=0)
        self.put("finish_tau", "all", arm, tau_a(ranks.mean(axis=0), fin, i, j), n, 0, len(i))
        self.scalar("win_log", arm, -np.log((winner[fin == 1][0] + 1 / n) / (K + 1)))
        self.scalar("top3_brier", arm, np.mean(((placed + 3 / n) / (K + 1) - (fin <= 3)) ** 2))
        if arm == "C":
            self.put("finish_tau", "all", "fig", tau_a(-fig, fin, i, j), n, 0, len(i))
            self.scalar("win_log", "uniform", -np.log(1 / n))
            self.scalar("top3_brier", "uniform", np.mean((3 / n - (fin <= 3)) ** 2))

    def leaders(self, arm, lead, actual, std, bands):
        early, observed = lead[:, 2], actual["early"]
        self.scalar("early_mae", arm, abs(np.median(early) - observed))
        pred = early - std
        rate = (pace(pred, bands) == "S").mean()
        slow_actual = bool(pace(observed - std, bands) == "S")
        slow_median = bool(pace(np.median(pred), bands) == "S")
        self.scalar("slow_brier", arm, (rate - slow_actual) ** 2)
        self.scalar("slow_rate", arm, rate)
        self.scalar("slow_actual", "obs", int(slow_actual))
        self.counts["slow"][arm] = dict(miss=int(slow_actual and not slow_median),
                                        false_alarm=int(not slow_actual and slow_median))
        x, y = np.diff(lead, axis=1, prepend=0.), np.diff(actual["lead"], prepend=0.)
        for j, gap in enumerate(np.median(x, axis=0) - y):
            self.put("lead_gap", ENDS[j], arm, gap, self.n, 1, 0)
            self.put("lead_mae", ENDS[j], arm, abs(gap), self.n, 1, 0)

    def motion(self, arm, record, times, obs):
        valid = self.valid
        laps = np.diff(times, axis=1, prepend=0.)
        self.interval(arm, laps, valid, {})
        lap_gap = np.median(laps, axis=0) - self.lap
        self.counts["first_error"][arm] = first_error(lap_gap)
        cum = np.cumsum(np.rint(self.lap * 10), axis=0) / 10
        cum_gap = np.median(times, axis=0) - cum
        distance = array(record["distance"], times.shape, "区間実走距離")
        y_dist = array(obs["distance"], self.lap.shape, "実測距離")
        require(np.all(distance > 0) and np.all(y_dist > 0), "実走距離が非正")
        dist_gap = np.median(distance, axis=0) - y_dist
        all_rows = np.ones_like(valid)
        for label, diff, use in (("lap", lap_gap, valid), ("cum", cum_gap, valid),
                                 ("distance", dist_gap, all_rows)):
            self.endpoints(label + "_gap", arm, diff, use, 0)
            self.endpoints(label + "_mae", arm, np.abs(diff), use, 0)
        # 横位置、距離、個別ラップは別々の観測。横の番号 −1 も有効。
        lane = array(record["lanes"], times.shape, "仮想進路")
        positions = array(obs["position"], self.lap.shape, "位置番号")
        require(np.all(lane == np.floor(lane)) and np.all((lane >= 0) & (lane < self.n))
                and np.all(positions == np.floor(positions)), "進路の範囲・位置番号")
        direction = np.sign(np.diff(lane, axis=1))
        observed = np.sign(np.diff(positions, axis=0))
        loss = np.zeros_like(self.lap)
        for idx, name in enumerate(LANE):
            rate = np.zeros_like(loss)
            rate[1:] = (direction == idx - 1).mean(axis=0)
            truth = np.zeros_like(loss)
            truth[1:] = observed == idx - 1
            self.endpoints(name, arm, rate, all_rows, 1)
            self.endpoints(name + "_actual", "obs", truth, all_rows, 1)
            loss += (rate - truth) ** 2
        self.endpoints("lane_brier", arm, loss, all_rows, 1)

        v, y = 200 / laps[:, -3:], 200 / self.lap[-3:]
        for name, other in (("accel", 0), ("fade", 2)):
            mask = valid[-2] & valid[-3 + other]
            pred = np.median(v[:, 1] - v[:, other], axis=0)
            truth = y[1] - y[other]
            self.by_horse(name + "_pred", "all", arm, pred, mask)
            self.by_horse(name + "_actual", "all", "obs", truth, mask)
            self.by_horse(name + "_mae", "all", arm, np.abs(pred - truth), mask)

        self.detail["burden"][arm] = {}
        for name in BURDEN:
            values = array(record[name], times.shape, name)
            require(np.all(values >= 0), "拒否・制動・外回りの符号")
            if name in ("brake", "denied"):
                require(np.all(values == np.floor(values)), "制動・拒否の件数")
                values = values.astype(np.int64)
            total = values.sum(axis=1)
            self.detail["burden"][arm][name] = total.tolist()
            for group, mask in (("all", np.ones_like(self.inner)), ("inner", self.inner), ("outer", ~self.inner)):
                self.by_horse(name, group, arm, total.mean(axis=0), mask)

    def record(self):
        require(all(self.scores.values()), "戦内の欠落指標")
        return dict(metrics=self.scores, counts=self.counts, detail=self.detail)
