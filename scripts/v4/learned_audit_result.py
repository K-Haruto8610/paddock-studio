"""通しの時刻・通過表・各試行から、組と馬ごとの量を独立に集計する。"""
from math import ceil, log

from learned_env import sm
from learned_audit_common import (ARMS, ENDS, K, crps, diffs, middle, order, pairs,
                                  require, width_cover)
from learned_audit_table import (BURDEN, OUTCOMES, interval_metrics, primary_groups,
                                 put, race_row)
from learned_audit_trials import cells, membership
import numpy as np


def paired_loss(early, late, actual_early, actual_late):
    """4分類は正解セルの割合と全セルの二乗和から算出する。"""
    state = early.astype(int) * 2 + late
    truth = actual_early.astype(int) * 2 + actual_late
    p = np.stack([(state == i).mean(0) for i in range(4)])
    good = (state == truth).mean(0)
    q = (early != late).mean(0)
    z = actual_early != actual_late
    return 1 - 2 * good + (p * p).sum(0), (q - z) ** 2, q, z


def reliability(q, z):
    band = np.minimum(9, np.floor(10 * q).astype(int))
    out = []
    for i in range(10):
        valid = band == i
        out.append(dict(count=int(valid.sum()), sum_pred=float(q[valid].sum()), sum_actual=int(z[valid].sum())))
    return out


def tau(x, y, ij):
    return float(np.mean(np.sign(diffs(x, ij)) * np.sign(diffs(y, ij))))


def slope(x):
    """切片付き回帰の傾きは、全組の馬番差との積の和を馬番差二乗和で割った値。"""
    ij = pairs(len(x))
    dx = np.subtract(*ij).astype(float)
    return float(np.dot(dx, diffs(x, ij)) / (dx @ dx))


def length(a, corner, gaps, widths):
    k = ceil(.8 * a.n) - 1
    ids = np.nonzero(a.orders[corner] == k)[0]
    weights = np.array([sm.om.LENGTHS[k] for k in sm.om.SEPS], float)
    actual = a.symbols[corner][ids[0]] @ weights
    sec = np.array([widths[corner][k] for k in sm.om.SEPS])
    steps = np.diff(np.sort(gaps, axis=1)[:, :k + 1], axis=1)
    closest = np.abs(steps[..., None] - sec).argmin(axis=2)
    return middle(weights[closest].sum(axis=1)), float(actual)


def corner_metrics(a, trials, rec, b, evidence):
    ij = pairs(a.n)
    f, l = a.first, 4
    observed = diffs(a.orders[f], ij) > 0, diffs(a.orders[l], ij) > 0
    clear = (diffs(a.groups[f], ij) != 0) & (diffs(a.groups[l], ij) != 0)
    total = len(clear)
    count = rec["counts"]
    by_pair = rec["detail"]["pair"]
    values = {}

    def add(key, arm, value):
        values.setdefault(key, {})[arm] = float(value)

    true_c = cells(np.array([0]), np.array([a.early3]), a.card["cuts"])[0]
    # #58 c_eval.lead_sets の集合は、併走の群ではなく先頭までの記号数と表記の有無で決まる。
    leaders = np.flatnonzero((a.symbols[f].sum(axis=1) == 0) & np.isfinite(a.orders[f]))
    require(len(leaders), "初角先頭が空")
    for arm in ARMS:
        r = trials[arm]
        first, fourth, freq, counts = membership(a, r, evidence)
        count["cells"][arm] = counts
        initial, final = diffs(first, ij) > 0, diffs(fourth, ij) > 0
        joint, flip, rate, z = paired_loss(initial, final, *observed)
        by_pair[arm] = dict(joint=joint, flip=flip)
        if arm == "C":
            copy, fixed, _, _ = paired_loss(initial, initial, *observed)
            by_pair["copy"] = dict(joint=copy, flip=fixed)
        count["reliability"][arm] = reliability(rate, z)
        right1 = initial == observed[0]
        right4 = final == observed[1]
        add("tau_first", arm, 2 * right1.mean() - 1)
        add("tau_fourth", arm, 2 * right4.mean() - 1)
        raw = count["correct"][arm] = {}
        for key, mask in zip(OUTCOMES, (right1 & right4, right1 & ~right4, ~right1 & right4,
                                       ~right1 & ~right4), strict=True):
            raw[key] = int(mask.sum())
            add(key, arm, mask.mean())
        for corner, title in ((f, "first"), (l, "fourth")):
            t = r["point_times"][a.corners[corner]]
            pred, truth = length(a, corner, t - t.min(1, keepdims=True), b["widths"])
            add(f"length_{title}_pred", arm, pred)
            add(f"length_{title}_actual", "obs", truth)
            add(f"length_{title}_mae", arm, abs(pred - truth))
        add("cell_log", arm, log(K + 1) - np.log(freq[leaders, true_c] + 1 / (3 * a.n)).mean())

    for key in ("joint", "flip"):
        vals = {arm: arr[key].mean() for arm, arr in by_pair.items()}
        put(rec, key, "all", vals, a.n, 0, total)
        if key == "joint":
            for group in primary_groups(a):
                put(rec, key, group, vals, a.n, 0, total)
        if clear.any():
            n = np.unique(np.array(ij)[:, clear]).size
            vals = {arm: arr[key][clear].mean() for arm, arr in by_pair.items()}
            put(rec, key, "clear", vals, n, 0, int(clear.sum()))
    for key, vals in values.items():
        put(rec, key, "all", vals, a.n, 0, total if key.startswith("tau_") or key in OUTCOMES else 0)


def finish(a, trials, rec, evidence):
    ij = pairs(a.n)
    n_pairs = len(ij[0])
    pair = rec["detail"]["pair"]
    times = {arm: r["times"] for arm, r in trials.items()}
    passed = {arm: v[:, -4] for arm, v in times.items()}
    goal = {arm: v[:, -1] for arm, v in times.items()}
    last = {arm: goal[arm] - passed[arm] for arm in ARMS}
    truth = diffs(a.passage, ij), diffs(a.last, ij), diffs(a.goal, ij)
    evidence.equal("official_sum", truth[0] + truth[1], truth[2])
    for arm in ARMS:
        evidence.equal("trial_sum", diffs(passed[arm], ij) + diffs(last[arm], ij), diffs(goal[arm], ij))
    pair["zero"] = {"pass_crps": np.abs(truth[0])}
    for key, values, actual in zip(("pass_crps", "last_crps", "goal_crps"), (passed, last, goal),
                                   truth, strict=True):
        for arm in ARMS:
            pair[arm][key] = crps(diffs(values[arm], ij), actual)[2]
        put(rec, key, "all", {arm: row[key].mean() for arm, row in pair.items() if key in row},
            a.n, 0, n_pairs)
    actual_slope = slope(a.passage)
    predicted = {arm: slope(x.mean(axis=0)) for arm, x in passed.items()}
    signed = {arm: v - actual_slope for arm, v in predicted.items()}
    put(rec, "slope_pred", "all", predicted, a.n, 0, 0)
    put(rec, "slope_actual", "all", {"obs": actual_slope}, a.n, 0, 0)
    for name in ("slope_gap", "bias"):
        put(rec, name, "all", signed, a.n, 0, 0)
    stats = {arm: width_cover(x, a.last) for arm, x in last.items()}
    for j, key in enumerate(("last_width", "last_cover")):
        put(rec, key, "all", {arm: p[j].mean() for arm, p in stats.items()}, a.n, 0, 0)

    predicted_order = {arm: order(gg) for arm, gg in goal.items()}
    finish_tau = {arm: tau(pos.mean(0), a.fin, ij) for arm, pos in predicted_order.items()}
    finish_tau["fig"] = tau(-a.f.fig_pre_ctx.to_numpy(float), a.fin, ij)
    put(rec, "finish_tau", "all", finish_tau, a.n, 0, n_pairs)
    wins = {"uniform": log(a.n)}
    top3 = {"uniform": np.square(3 / a.n - (a.fin <= 3)).mean()}
    for arm, pos in predicted_order.items():
        victories = int(np.sum(pos[:, a.fin == 1] == 0))
        wins[arm] = log(K + 1) - log(victories + 1 / a.n)
        places = ((pos < 3).sum(0) + 3 / a.n) / (K + 1)
        top3[arm] = np.square(places - (a.fin <= 3)).mean()
    put(rec, "win_log", "all", wins, a.n, 0, 0)
    put(rec, "top3_brier", "all", top3, a.n, 0, 0)


def pace(a, trials, rec):
    lead = {arm: r["times"].min(2) for arm, r in trials.items()}
    upper = a.card["scale"]["bands"][1]
    def threshold(t):
        return t - a.std[2] >= upper

    actual = bool(threshold(a.early3))
    freq, errors = {}, {}
    for arm, t in lead.items():
        early = t[:, 2]
        freq[arm] = float(threshold(early).mean())
        errors[arm] = abs(middle(early) - a.early3)
        med_slow = bool(threshold(middle(early)))
        rec["counts"]["slow"][arm] = dict(miss=int(actual and not med_slow),
                                           false_alarm=int(not actual and med_slow))
    put(rec, "early_mae", "all", errors, a.n, 0, 0)
    put(rec, "slow_actual", "all", {"obs": float(actual)}, a.n, 0, 0)
    put(rec, "slow_rate", "all", freq, a.n, 0, 0)
    put(rec, "slow_brier", "all", {k: (f - actual) ** 2 for k, f in freq.items()}, a.n, 0, 0)
    official = np.diff(a.lead, prepend=0.)
    gap = {arm: middle(np.diff(t, axis=1, prepend=0.)) - official for arm, t in lead.items()}
    for j in range(a.m):
        put(rec, "lead_gap", ENDS[j], {k: x[j] for k, x in gap.items()}, a.n, 1, 0)
        put(rec, "lead_mae", ENDS[j], {k: abs(x[j]) for k, x in gap.items()}, a.n, 1, 0)


def first_error(gap):
    values = dict.fromkeys((*ENDS, "none", "missing"), 0)
    for horse in gap.T:
        index = np.flatnonzero(abs(horse) >= .5)
        label = ENDS[index[0]] if len(index) else ("missing" if np.isnan(horse).any() else "none")
        values[label] += 1
    return values


def horse_diagnostics(a, trials, rec):
    laps = {arm: np.diff(r["times"], axis=1, prepend=0.) for arm, r in trials.items()}
    interval_metrics(rec, a, laps, None, None)
    recorded = np.cumsum(np.rint(a.lap * 10), axis=0) / 10
    for key, truth, values in (("lap", a.lap, laps), ("cum", recorded, {k: r["times"] for k, r in trials.items()}),
                               ("distance", a.distance, {k: r["distance"] for k, r in trials.items()})):
        diff = {k: middle(x) - truth for k, x in values.items()}
        if key == "lap":
            rec["counts"]["first_error"] = {k: first_error(g) for k, g in diff.items()}
        for j in range(a.m):
            ok = np.isfinite(truth[j])
            sub = {k: v[j, ok] for k, v in diff.items()}
            n = int(ok.sum())
            put(rec, key + "_gap", ENDS[j], {k: v.mean() for k, v in sub.items()}, n, n, 0)
            put(rec, key + "_mae", ENDS[j], {k: abs(v).mean() for k, v in sub.items()}, n, n, 0)
    for name, index in (("accel", -3), ("fade", -1)):
        truth = 200 / a.lap[-2] - 200 / a.lap[index]
        valid = np.isfinite(truth)
        actual = truth[valid]
        n = len(actual)
        med = {k: middle(200 / v[:, -2, valid] - 200 / v[:, index, valid]) for k, v in laps.items()}
        put(rec, name + "_actual", "all", {"obs": actual.mean()}, n, 0, 0)
        put(rec, name + "_pred", "all", {k: x.mean() for k, x in med.items()}, n, 0, 0)
        put(rec, name + "_mae", "all", {k: abs(x - actual).mean() for k, x in med.items()}, n, 0, 0)
    direction = np.sign(np.diff(a.position, axis=0))
    moves = {k: np.sign(np.diff(r["lanes"].astype(float), axis=1)) for k, r in trials.items()}
    loss = {k: np.zeros_like(direction) for k in ARMS}
    for label, sign in (("lane_in", -1), ("lane_same", 0), ("lane_out", 1)):
        actual = direction == sign
        rate = {k: (v == sign).mean(axis=0) for k, v in moves.items()}
        for k, v in rate.items():
            loss[k] += (v - actual) ** 2
        for j in range(a.m - 1):
            put(rec, label + "_actual", ENDS[j + 1], {"obs": actual[j].mean()}, a.n, a.n, 0)
            put(rec, label, ENDS[j + 1], {k: v[j].mean() for k, v in rate.items()}, a.n, a.n, 0)
    for j in range(a.m - 1):
        put(rec, "lane_brier", ENDS[j + 1], {k: v[j].mean() for k, v in loss.items()}, a.n, a.n, 0)
    burden = rec["detail"]["burden"] = {}
    for arm, r in trials.items():
        burden[arm] = {name: r[name].sum(1) for name in BURDEN}
    for name in BURDEN:
        inner = np.arange(a.n) < a.n // 2
        for key, mask in (("all", np.ones(a.n, bool)), ("inner", inner), ("outer", ~inner)):
            vals = {arm: data[name][:, mask].mean() for arm, data in burden.items()}
            put(rec, name, key, vals, int(mask.sum()), 0, 0)


def race2(a, trials, b, evidence):
    rec = race_row(a, 2)
    rec["counts"].update(correct={}, slow={}, reliability={}, cells={})
    rec["detail"]["pair"] = {}
    corner_metrics(a, trials, rec, b, evidence)
    finish(a, trials, rec, evidence)
    pace(a, trials, rec)
    horse_diagnostics(a, trials, rec)
    return rec
