"""戦内の重み付け、曜日によらない開催日単位の復元抽出と全判定。"""
from collections import Counter
from math import fsum

from learned_audit_common import (ARMS, K, SEEDS, ENDS, crps, quantiles, require,
                                  width_cover)
import numpy as np


GROUPS = ("turf", "dirt", "d1200", "d1400", "d1600", "d1800", "d2000",
          "small", "large", "corner12", "corner3")
HORSE = ("inner", "outer", "few", "many", "seen", "new")
SPECIAL = ("ahead0", "ahead1", "ahead2", "clean", "affected")
STRETCH = ("early", "middle", "late")
OUTCOMES = ("both", "first_only", "fourth_only", "neither")
BURDEN = ("denied", "brake", "brake_m", "outside_m")
ENDS_ONLY = ("lead_gap", "lead_mae", "lap_gap", "lap_mae", "cum_gap", "cum_mae",
             "distance_gap", "distance_mae")
LANE = ("lane_in", "lane_same", "lane_out", "lane_in_actual", "lane_same_actual",
        "lane_out_actual", "lane_brier")
INTERVALS = ("joint", "flip", "tau_first", "tau_fourth", "length_first_mae",
             "length_fourth_mae", "pass_crps", "last_crps", "goal_crps", "bias",
             "early_mae", "cell_log")
SLOW = ("slow_brier", "slow_rate", "slow_actual")
FULL = ("length_first_pred", "length_fourth_pred", "length_first_actual", "length_fourth_actual",
        "slope_pred", "slope_actual", "slope_gap", "last_width", "last_cover", "accel_pred",
        "accel_actual", "accel_mae", "fade_pred", "fade_actual", "fade_mae", "finish_tau",
        "win_log", "top3_brier")
EXTRA = {"joint": "copy", "flip": "copy", "pass_crps": "zero", "finish_tau": "fig",
         "win_log": "uniform", "top3_brier": "uniform"}
ALL = ("all",)


def catalog(stage):
    groups = dict(speed_width=ALL, speed_cover=ALL)
    base = ALL + STRETCH + HORSE
    if stage == 1:
        groups.update(crps=base + ENDS[1:] + GROUPS + SPECIAL, abs_term=ALL, spread_term=ALL)
    else:
        groups.update({name: ALL for name in INTERVALS + SLOW + FULL + OUTCOMES})
        groups.update(crps=base + ENDS, joint=ALL + GROUPS + ("clear",), flip=ALL + ("clear",))
        groups.update({name: ALL + ("inner", "outer") for name in BURDEN})
        groups.update({name: ENDS for name in ENDS_ONLY})
        groups.update({name: ENDS[1:] for name in LANE})
    return groups


def arms(stage, name):
    if stage == 1:
        return ("B", "C")
    if name.endswith("_actual"):
        return ("obs",)
    return ARMS + ((EXTRA[name],) if name in EXTRA else ())


def contrasts(stage, name):
    if stage == 1:
        return ("C-B",)
    if name.endswith("_actual"):
        return ()
    return ("C-A", "C-B", "B-A") + (("C-" + EXTRA[name],) if name in EXTRA else ())


def primary_groups(a):
    return ("turf" if a.r.surface == 0 else "dirt", f"d{200 * a.m}",
            "small" if a.n <= 12 else "large", "corner12" if a.first <= 2 else "corner3")


def race_row(a, stage):
    missing = np.isnan(a.lap)
    counts = dict(horses=a.n, pairs=a.n * (a.n - 1) // 2, missing=int(missing.sum()),
                  rows=int(np.isfinite(a.lap[2 - stage:]).sum()),
                  missing_end={s: int(missing[j].sum()) if j < a.m else 0 for j, s in enumerate(ENDS)})
    return dict(metrics={}, counts=counts, detail=dict(nums=a.nums, horse=a.horses, lap=a.lap, crps={}))


def put(rec, name, group, values, horses, rows, pairs):
    require(horses and all(np.isfinite(v) for v in values.values()), "非有限または空の戦内平均")
    bucket = rec["metrics"].setdefault(name, {})
    require(group not in bucket, "指標の群が重複")
    bucket[group] = dict(value=values, horses=int(horses), rows=int(rows), pairs=int(pairs))


def interval_metrics(rec, a, predictions, rank, affected):
    conditional = rank is not None
    start = int(conditional)
    if conditional:
        rec["detail"].update(rank=rank, affected=affected)
    valid = np.isfinite(a.lap)
    valid[:start] = False
    i, h = np.nonzero(valid)
    j = i - start
    truth = a.lap[i, h]
    score = {"crps": {}, "speed_width": {}, "speed_cover": {}}
    if conditional:
        score.update(abs_term={}, spread_term={})
    for arm, samples in predictions.items():
        x = samples[:, j, h]
        require(x.shape == (K, len(h)) and np.isfinite(x).all() and np.all(x > 0), "予測標本")
        first, second, loss = crps(x, truth)
        detail = np.full_like(a.lap, np.nan)
        detail[i, h] = loss
        rec["detail"]["crps"][arm] = detail
        score["crps"][arm] = loss
        score["speed_width"][arm], score["speed_cover"][arm] = width_cover(200 / x, 200 / truth)
        if conditional:
            score["abs_term"][arm], score["spread_term"][arm] = first, second

    def average(name, group, select):
        # 有効な各馬が同じ重みになるよう、行ごとに当該馬の行数の逆数を掛ける。
        if not select.any():
            return
        subset = h[select]
        sizes = np.bincount(subset)
        n = np.count_nonzero(sizes)
        weights = 1. / sizes[subset] / n
        vals = {arm: float(weights @ v[select]) for arm, v in score[name].items()}
        put(rec, name, group, vals, n, len(subset), 0)

    all_rows = np.ones(len(h), bool)
    for name in score:
        average(name, "all", all_rows)
    inner = h < a.n // 2
    few = a.f.n_obs.to_numpy()[h] <= 2
    seen = a.seen[h]
    masks = dict(inner=inner, outer=~inner, few=few, many=~few, seen=seen, new=~seen,
                 early=i < 3, middle=(i >= 3) & (i < a.m - 3), late=i >= a.m - 3)
    masks.update({s: i == b for b, s in enumerate(ENDS)})
    if conditional:
        ranks = rank[j, h]
        require(np.isfinite(ranks).all(), "有効行の始点欠測")
        touch = affected[j, h]
        rec["counts"]["affected"] = int(touch.sum())
        masks.update(ahead0=ranks == 1, ahead1=ranks == 2, ahead2=ranks > 2,
                     clean=~touch, affected=touch)
        masks.update({key: all_rows for key in primary_groups(a)})
    for g, selected in masks.items():
        average("crps", g, selected)


def day_weights(codes):
    """日ごとの抽出回数を戦に写し、復元後の全戦数で割った重みを返す。"""
    days, pos = np.unique([c[:8] for c in codes], return_inverse=True)
    require(len(days) == 46 and len(codes) == 94, "日付の母集団")
    draw = np.random.default_rng(42).integers(46, size=(10000, 46))
    times = np.zeros_like(draw)
    np.add.at(times, (np.arange(len(draw))[:, None], draw), 1)
    multiplicity = times[:, pos]
    return multiplicity / multiplicity.sum(axis=1, keepdims=True)


def subtract(vals, names):
    return {k: vals[k.split("-")[0]] - vals[k.split("-")[1]] for k in names}


def interval(x):
    return list(map(float, quantiles(x, [.025, .975])))


def aggregate(table, stage, name, group, weights):
    names = arms(stage, name)
    names_delta = contrasts(stage, name)
    valid = []
    totals = Counter(horses=0, pairs=0, rows=0)
    for samples in table.values():
        records = [samples[str(s)]["metrics"].get(name, {}).get(group) for s in SEEDS]
        if all(v is None for v in records):
            continue
        require(all(v is not None and v["value"].keys() == set(names) for v in records),
                "系列間の対象と比較版")
        for key in totals:
            require(len({v[key] for v in records}) == 1, "系列間の分母")
            totals[key] += records[0][key]
        valid.append([[r["value"][k] for k in names] for r in records])
    out = dict(totals, races=len(valid), value=dict.fromkeys(names), delta=dict.fromkeys(names_delta),
               series={}, gain={}, ci={})
    if not valid:
        return out
    values = np.asarray(valid)
    by_race = values.mean(1)
    bias = name == "bias"
    means = {k: fsum(by_race[:, i]) / len(valid) for i, k in enumerate(names)}
    if bias:
        means = {k: abs(v) for k, v in means.items()}
    out.update(value=means, delta=subtract(means, names_delta))
    if group != "all":
        return out
    primary = name == ("crps" if stage == 1 else "joint")
    if primary or name in SLOW:
        for i, s in enumerate(SEEDS):
            by_seed = dict(zip(names, values[:, i].mean(0), strict=True))
            out["series"][str(s)] = dict(value=by_seed, delta=subtract(by_seed, names_delta))
    if primary:
        for k in names_delta:
            arm, base = k.split("-")
            out["gain"][k] = 1 - means[arm] / means[base] if means[base] else None
    if primary or (stage == 2 and name in INTERVALS):
        require(len(valid) == weights.shape[1], "抽出に必要な競走の欠落")
        sample_means = weights @ by_race
        estimates = dict(zip(names, (abs(sample_means) if bias else sample_means).T, strict=True))
        compare = subtract(estimates, names_delta)
        if bias:
            compare.update(estimates)
        out["ci"] = {key: interval(x) for key, x in compare.items()}
    return out


def combine_counts(table, stage):
    out = dict(days=len({c[:8] for c in table}), races=len(table))
    single = [rows["42"]["counts"] for rows in table.values()]
    keys = ("horses", "rows", "pairs", "missing") + (("affected",) if stage == 1 else ())
    out.update({k: sum(v[k] for v in single) for k in keys})
    out["missing_end"] = {k: sum(v["missing_end"][k] for v in single) for k in ENDS}
    require((out["horses"], out["pairs"], out["missing"], out["rows"])
            == (1338, 9269, 3, 9171 if stage == 1 else 10509), "登録済の比較件数")
    if stage == 1:
        return out
    out.update(reliability={}, correct={}, cells={}, first_error={}, slow={})
    for arm in ARMS:
        rows = [r["counts"] for v in table.values() for r in v.values()]
        for name in ("correct", "cells"):
            out[name][arm] = {key: sum(v[name][arm][key] for v in rows) for key in rows[0][name][arm]}
        for name in ("first_error", "slow"):
            out[name][arm] = {}
            for seed in map(str, SEEDS):
                group = [v[seed]["counts"][name][arm] for v in table.values()]
                out[name][arm][seed] = {k: sum(r[k] for r in group) for k in group[0]}
        bands = []
        for band in range(10):
            entries = [r["reliability"][arm][band] for r in rows]
            n = sum(x["count"] for x in entries)
            bands.append(dict(count=n, pred=fsum(x["sum_pred"] for x in entries) / n if n else None,
                              actual=fsum(x["sum_actual"] for x in entries) / n if n else None))
        out["reliability"][arm] = bands
        require(sum(x["count"] for x in bands) == out["pairs"] * 4
                and sum(out["correct"][arm].values()) == out["pairs"] * 4 * K,
                "逆転率帯と両角の正誤件数")
    return out


def decide(metrics, stage, active):
    """登録する不等号を項目別に分離。参考区間は判定に渡さない。"""
    point, ci = {}, {}
    if not active:
        require(stage == 2, "第1段階は必ず判定")
        return point, ci, "diagnostic"
    primary = "crps" if stage == 1 else "joint"
    for key in (("C-B",) if stage == 1 else ("C-A", "C-B")):
        entry = metrics[primary]["all"]
        gain = entry["gain"][key]
        require(gain is not None, "相対改善率の分母が0")
        point[f"{primary}.{key}"] = bool(gain >= .01)
        ci[f"{primary}.{key}"] = bool(entry["ci"][key][-1] < 0)
    if stage == 2:
        bounds = dict(flip=0., length_first_mae=.50, length_fourth_mae=.50,
                      pass_crps=.010, last_crps=.010, early_mae=.05, cell_log=.05)
        for key in ("C-A", "C-B"):
            for name, bound in bounds.items():
                point[f"{name}.{key}"] = bool(metrics[name]["all"]["delta"][key] <= bound)
            for name in ("tau_first", "tau_fourth"):
                point[f"{name}.{key}"] = bool(metrics[name]["all"]["delta"][key] >= -.010)
        point["bias.C"] = bool(metrics["bias"]["all"]["value"]["C"] <= .020)
        point["joint.C-copy"] = bool(metrics["joint"]["all"]["delta"]["C-copy"] < 0)
        point["flip.C-copy"] = bool(metrics["flip"]["all"]["delta"]["C-copy"] <= 0)
        point["pass_crps.C-zero"] = bool(metrics["pass_crps"]["all"]["delta"]["C-zero"] < 0)
        ci["pass_crps.C-zero"] = bool(metrics["pass_crps"]["all"]["ci"]["C-zero"][1] < 0)
    verdict = "reject" if not all(point.values()) else ("advance" if all(ci.values()) else "hold")
    return point, ci, verdict


def summary(table, stage, active):
    weights = day_weights(list(table))
    metrics = {k: {g: aggregate(table, stage, k, g, weights) for g in groups}
               for k, groups in catalog(stage).items()}
    point, intervals, verdict = decide(metrics, stage, active)
    return dict(stage=stage, point=point, interval=intervals, verdict=verdict,
                counts=combine_counts(table, stage), metrics=metrics)
