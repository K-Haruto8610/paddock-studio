"""全試行で先頭時計、各展開の所属、代表、時計の恒等式を復元する。"""
from learned_audit_common import K, TOL, require, order, quantiles
from learned_audit_fit import noise, start_key, start_values, target, START_FIELDS
from learned_env import sm
import numpy as np


PARTS = ("carry", "clip", "accel", "follow")


def cells(leader, early, cuts):
    low, high = cuts
    require(low < high and np.isfinite(early).all(), "展開の境界と時計")
    return leader * 3 + np.select([early < low, early > high], [0, 2], default=1)


def ranks_for_medoid(t):
    """全馬を対比較。自馬より早い頭数と、同秒の他馬の半数を足す。"""
    d = t[..., None] - t[:, None, :]
    average = (d > 0).sum(-1) + .5 * ((d == 0).sum(-1) - 1)
    rank = average / (t.shape[1] - 1)
    # #58 の DataFrame 由来のメモリ順が平均との差の浮動小数点計算に影響する。
    # 各群で順位の値そのものを照合し、同一の配列配置で独立した順位を還元する。
    layout = sm.norm_rank(t)
    require(np.array_equal(layout, rank), "代表選出での正規化順位")
    aligned = np.empty_like(layout, order="K")
    aligned[...] = rank
    return aligned


def membership(a, record, evidence):
    pt = record["point_times"]
    times = record["times"]
    first = order(pt[a.corners[a.first]])
    fourth = order(pt[a.corners[4]])
    ids = cells(np.argmin(first, axis=1), np.min(times[:, 2], axis=1), a.card["cuts"])
    by_cell = np.zeros((a.n, 3), int)
    representatives = np.full((a.n, 3), -1, int)
    top = np.full((a.n, 3, a.n), np.nan)
    gaps = [pt[k] - pt[k].min(axis=1, keepdims=True) for k, _ in a.template["points"][1:]]
    # #58 と同じ観測点・試行番号・馬番の順に集計する。同点は元の番号が早い方。
    for key in np.unique(ids):
        ii = np.where(ids == key)[0]
        i, j = divmod(int(key), 3)
        by_cell[i, j] = len(ii)
        top[i, j] = (fourth[ii] < 3).mean(0)
        block = np.stack([ranks_for_medoid(point[ii]) for point in gaps])
        centroid = block.mean(1, keepdims=True)
        loss = np.sum(np.square(block - centroid), axis=(0, 2))
        representatives[i, j] = ii[np.argmin(loss)]
    for name, value in (("ids", ids), ("counts", by_cell), ("prob", by_cell / K),
                        ("representatives", representatives), ("top3", top)):
        evidence.equal("cell_" + name, value, record[name])
    require(by_cell.sum() == K and abs(np.sum(record["prob"]) - 1.) <= TOL, "所属と総数")
    k = int((representatives >= 0).sum())
    counts = dict(total=3 * a.n, filled=k, empty=3 * a.n - k, trials=K, representatives=k)
    return first, fourth, by_cell, counts


def check_control(record, ref, evidence):
    for k in ("ids", "cuts", "scale", "std600", "h", "res"):
        evidence.equal("control_" + k, ref[k], record[k])
    evidence.equal("control_display", ref["prob"], record["control_prob"])
    for item in ref["display"]:
        cell = int(item["cell"])
        sample = item["sample"]
        evidence.equal("control_count", item["count"], record["counts"].flat[cell])
        evidence.equal("control_rep", -1 if sample is None else sample, record["representatives"].flat[cell])


def clocks(a, seed, arm, record, evidence):
    res = record["res"]
    require((record["code"], record["arm"], record["seed"]) == (a.code, arm, seed)
            and res["code"] == a.code and res["K"] == K and a.r.equals(res["race"])
            and list(res["horses"]) == a.horses and list(res["nums"]) == a.nums
            and list(res["marks"]) == list(range(200, a.m * 200 + 1, 200))
            and list(res["points"]) == list(a.template["points"]), "試行の馬・競走と標識")
    for k in ("cuts", "scale", "std600"):
        evidence.equal("pre_race_" + k, a.card[k], record[k])
    t = record["times"]
    require(t.shape == (K, a.m, a.n) and np.isfinite(t).all()
            and np.all(np.diff(t, axis=1, prepend=0.) > 0.), "試行の通過時計")
    first = np.min(t, axis=2)
    for key, value in (("T", t[:, -1]), ("t600", t[:, -4]), ("last3", t[:, -1] - t[:, -4]),
                       ("lead", first), ("lead600", first[:, 2]), ("P", first[:, 2] - a.std[2])):
        evidence.equal("clock_" + key, value, res[key])
    evidence.equal("finish_order", np.argsort(t[:, -1], kind="stable", axis=1), record["finish_order"])
    for key in ("distance", "brake", "denied", "outside_m", "brake_m", "reserve", "speed", "lanes"):
        arr = record[key]
        require(arr.shape == t.shape and np.isfinite(arr).all() and (arr >= 0).all(), "走行明細")
    require((record["lanes"] < a.n).all() and (record["speed"] > 0).all()
            and (record["reserve"] <= 1).all() and (np.diff(record["reserve"], axis=1) <= 0).all(),
            "進路・速度・余力")
    evidence.equal("extra", record["distance"] - 200., record["outside_m"])
    evidence.equal("total_extra", record["outside_m"].sum(1), res["motion"]["outside"])
    evidence.equal("reserve", record["reserve"][:, -1], res["motion"]["reserve"])
    for key, events in record["events"].items():
        require(events.shape[1:] == (K, a.n) and np.isin(events, [0] + a.nums).all()
                and not (events == np.array(a.nums)).any(), "相手馬番")
        if key in ("denied", "brake"):
            require(np.array_equal(np.count_nonzero(events, axis=0), record[key].sum(1)), "相手と制動・拒否")
    timeline = {}
    for j, p in enumerate(res["marks"]):
        evidence.equal("mark_gap", t[:, j] - first[:, j, None], res["mark_gap"][p])
        timeline[p] = (t[:, j], record["lanes"][:, j])
    for name, p in a.template["points"][1:]:
        stamps = record["point_times"][name]
        lanes = record["point_lanes"][name]
        require(stamps.shape == lanes.shape == (K, a.n)
                and np.isfinite(stamps).all() and (stamps > 0).all(), "観測点")
        evidence.equal("point_gap", stamps - stamps.min(1, keepdims=True), res["gap"][name])
        if name in a.corners.values():
            evidence.equal("corner_lane", lanes, res["lane"][name])
        if p in timeline:
            evidence.equal("point_clock", timeline[p][0], stamps)
            require(np.array_equal(timeline[p][1], lanes), "同一通過点の進路")
        timeline[p] = (stamps, lanes)
    sequence = np.stack([timeline[p][0] for p in sorted(timeline)])
    require(np.all(np.diff(sequence, axis=0) > 0), "観測点と標識の時系列")


def check_start(a, seed, trials, expected, evidence):
    """識別子と保存バイトの対応、独立計算の許容差、最早通過を別々に比較する。"""
    evidence.equal("shared_start", trials["B"]["start_key"], trials["C"]["start_key"])
    for r in trials.values():
        saved = r["start_values"]
        require(isinstance(saved, tuple) and len(saved) == len(START_FIELDS)
                and all(isinstance(v, np.ndarray) and v.dtype == np.float64 and np.isfinite(v).all()
                        for v in saved), "発馬値と抽選の記録")
        evidence.equal("start_key", start_key(a, seed, saved), r["start_key"])
        for name, x, y in zip(START_FIELDS, expected, saved, strict=True):
            evidence.equal("start_" + name, x, y)
    # 先頭が200mを通過するまでは両版に異なる目標はない。他馬にはその後の相互作用が及び得る。
    evidence.equal("first_200", trials["B"]["times"][:, 0].min(1), trials["C"]["times"][:, 0].min(1))


def learned_trials(b, a, seed, trials, models, evidence, decompositions):
    """系列・馬・始点の割り当てと、目標から実現までの秒の内訳を確かめる。"""
    z = noise(a, seed)
    check_start(a, seed, {arm: trials[arm] for arm in ("B", "C")}, start_values(b, a, seed, z), evidence)
    ranges = {}
    for arm in ("B", "C"):
        record = trials[arm]
        ranges[arm] = target(a, models[arm], z, record, evidence)
        step = np.diff(record["times"], axis=1)
        goal = record["target"][:, 1:]
        d = step - goal
        require(set(record["parts"]) == set(PARTS)
                and all(np.isnan(x[:, 0]).all() for x in record["parts"].values()), "内訳の範囲")
        values = [record["parts"][k][:, 1:] for k in PARTS]
        brake, outside = record["brake_m"][:, 1:], record["outside_m"][:, 1:]
        require((brake >= 0).all() and (outside >= 0).all(), "負の制動・外回り")
        evidence.equal("follow_m", brake * goal / 200, values[-1])
        require(np.isfinite(d).all() and np.isfinite(values).all(), "非有限の恒等式")
        evidence.equal("identity_" + arm, d, sum(values))
        decompositions[arm].append(np.stack([v.ravel() for v in (d, brake, outside, *values)]))
    return ranges


def consistency(data, races, series):
    result = dict(races=races, series=series)
    for arm, blocks in data.items():
        d, brake, outside, *values = np.concatenate(blocks, axis=1)
        error = np.max(abs(d - sum(values)))
        go, far = brake > 0, outside > 0
        groups = {}
        masks = dict(all=np.ones(len(d), bool), brake=go, no_brake=~go, outside=far, no_outside=~far,
                     both=go & far, brake_only=go & ~far, outside_only=~go & far, neither=~go & ~far)
        for name, mask in masks.items():
            subset = d[mask]
            row = dict.fromkeys(("mean_s", "mae_s", "p95_s", *PARTS, "warning"))
            row["count"] = len(subset)
            if len(subset):
                row.update(mean_s=subset.mean(), mae_s=abs(subset).mean(),
                           p95_s=quantiles(abs(subset), [.95])[0])
                row.update({k: v[mask].mean() for k, v in zip(PARTS, values, strict=True)})
                row["warning"] = bool(abs(row["mean_s"]) > .20 or row["mae_s"] > .40)
            groups[name] = row
        result[arm] = dict(max_error_s=error, groups=groups)
    return result
