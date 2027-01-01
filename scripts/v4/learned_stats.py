"""LS 2026. 競走・系列の対応、開催日の再抽出、採否を担当する。"""
import numpy as np

SEEDS = ("42", "43", "44", "45")
K = 128
ARMS = {1: ("B", "C"), 2: ("A", "B", "C")}
PRIMARY = {1: "crps", 2: "joint"}
ENDS = tuple(f"end{x}" for x in range(200, 2001, 200))
COURSE = ("turf", "dirt", "d1200", "d1400", "d1600", "d1800", "d2000",
          "small", "large", "corner12", "corner3")
SPLITS = ("early", "middle", "late", "inner", "outer", "few", "many", "seen", "new")
CONDITIONAL = ("ahead0", "ahead1", "ahead2", "clean", "affected")
MATCH = ("both", "first_only", "fourth_only", "neither")
BURDEN = ("denied", "brake", "brake_m", "outside_m")
PACE = ("slow_brier", "slow_rate", "slow_actual")
LANE = ("lane_in", "lane_same", "lane_out")
TRACE = ("lead_gap", "lead_mae", "lap_gap", "lap_mae", "cum_gap", "cum_mae",
         "distance_gap", "distance_mae")
THROUGH_CI = ("joint", "flip", "tau_first", "tau_fourth", "length_first_mae",
              "length_fourth_mae", "pass_crps", "last_crps", "goal_crps",
              "bias", "early_mae", "cell_log")
REFERENCE = {"joint": "copy", "flip": "copy", "pass_crps": "zero", "finish_tau": "fig",
             "win_log": "uniform", "top3_brier": "uniform"}


def require(ok, reason):
    if not ok:
        raise ValueError(f"LS 採点保留　{reason}")


def layout(stage):
    """群の母数が0でも、事前に決めた名前を消さない。"""
    all_ = ("all",)
    groups = dict(speed_width=all_, speed_cover=all_)
    if stage == 1:
        groups.update(crps=all_ + SPLITS + ENDS[1:] + COURSE + CONDITIONAL,
                      abs_term=all_, spread_term=all_)
    else:
        require(stage == 2, "段階の指定")
        names = (*THROUGH_CI, *MATCH, *PACE, "length_first_pred", "length_first_actual",
                 "length_fourth_pred", "length_fourth_actual", "slope_pred", "slope_actual",
                 "slope_gap", "last_width", "last_cover", "accel_pred", "accel_actual",
                 "accel_mae", "fade_pred", "fade_actual", "fade_mae", "finish_tau",
                 "win_log", "top3_brier")
        groups.update(dict.fromkeys(names, all_))
        groups.update(crps=all_ + SPLITS + ENDS, joint=all_ + ("clear",) + COURSE,
                      flip=all_ + ("clear",))
        groups.update(dict.fromkeys(BURDEN, all_ + ("inner", "outer")))
        groups.update(dict.fromkeys(TRACE, ENDS))
        groups.update(dict.fromkeys((*LANE, *(x + "_actual" for x in LANE), "lane_brier"), ENDS[1:]))
    return groups


def columns(stage, name):
    if name.endswith("_actual"):
        return ("obs",)
    arms = ARMS[stage]
    return arms + (REFERENCE[name],) if name in REFERENCE else arms


def contrasts(arms):
    if arms == ("obs",):
        return []
    pairs = [("C", "A"), ("C", "B"), ("B", "A")] if "A" in arms else [("C", "B")]
    if arms[-1] != "C":
        pairs.append(("C", arms[-1]))
    return pairs


def bootstrap(codes):
    """同じ日を引いた全戦に同じ復元回数を与える。1日の重みは戦数に比例。"""
    dates, index = np.unique([code[:8] for code in codes], return_inverse=True)
    require(len(dates) == 46 and len(codes) == len(set(codes)) == 94, "開催日数・競走数")
    draws = np.random.default_rng(42).integers(46, size=(10000, 46))
    # 日別の出現回数 → 戦ごとの出現回数。抽選の列順は日付昇順と対応する。
    reps = np.zeros((len(draws), 46), dtype=np.int32)
    np.add.at(reps, (np.arange(len(draws))[:, None], draws), 1)
    return reps[:, index].astype(float)


def intervals(weights, by_race, arms, absolute):
    """馬番偏りだけは各復元標本で「平均した後に絶対値」を取り直す。"""
    require(weights.shape[1] == len(by_race), "対応のない再抽出")
    estimates = weights @ by_race / weights.sum(axis=1, keepdims=True)
    if absolute:
        estimates = np.abs(estimates)

    def bounds(v):
        require(np.isfinite(v).all(), "再抽出の非有限値")
        return np.quantile(v, [.025, .975], method="linear").tolist()

    sample = dict(zip(arms, estimates.T, strict=True))
    ci = {f"{a}-{b}": bounds(sample[a] - sample[b]) for a, b in contrasts(arms)}
    if absolute:
        ci.update({a: bounds(v) for a, v in sample.items()})
    return ci


def compare(arms, values):
    value = dict(zip(arms, values, strict=True))
    delta = {f"{a}-{b}": None if value[a] is None else value[a] - value[b]
             for a, b in contrasts(arms)}
    return dict(value=value, delta=delta)


def aggregate_metric(stage, name, group, records, weights):
    """records は全戦の並び。戦ごとに4系列の辞書（非該当の戦は空のリスト）。"""
    arms = columns(stage, name)
    total = dict(races=0, horses=0, rows=0, pairs=0)
    scores = []
    for row in records:
        if not row:
            continue
        require(len(row) == len(SEEDS), f"{name} の系列抜け")
        for slot in ("horses", "rows", "pairs"):
            count = row[0][slot]
            require(count >= 0 and all(item[slot] == count for item in row), f"{name} の対応件数")
            total[slot] += count
        require(all(set(x["value"]) == set(arms) for x in row), f"{name} の対象版")
        scores.append([[x["value"][a] for a in arms] for x in row])
        total["races"] += 1

    out = dict(**total, ci={}, gain={}, series={})
    if not scores:
        require(group != "all", f"必須の群が空　{name}")
        out.update(compare(arms, [None] * len(arms)))
        return out
    data = np.asarray(scores, dtype=float)
    require(np.isfinite(data).all(), f"{name} の計算値")
    by_race = data.mean(axis=1)
    overall = by_race.mean(axis=0)
    if name == "bias":
        overall = np.abs(overall)
    out.update(compare(arms, overall.tolist()))
    if group != "all":
        return out
    require(total["races"] == len(records), f"{name} の戦数不足")
    primary = name == PRIMARY[stage]
    if primary or name in THROUGH_CI:
        out["ci"] = intervals(weights, by_race, arms, name == "bias")
    if primary:
        value = out["value"]
        out["gain"] = {f"{a}-{b}": 1 - value[a] / value[b] if value[b] else None
                       for a, b in contrasts(arms)}
    if primary or name in PACE:
        out["series"] = {seed: compare(arms, avg.tolist())
                         for seed, avg in zip(SEEDS, data.mean(axis=0), strict=True)}
    return out


def aggregate_counts(stage, counts):
    """分母を増やさない件数、系列別件数、試行や系列を数える延べ件数を区別する。"""
    base = [row[SEEDS[0]] for row in counts]
    keys = ["horses", "rows", "pairs", "missing"] + (["affected"] if stage == 1 else [])
    for row in counts:
        for key in (*keys, "missing_end"):
            require(all(x[key] == row[SEEDS[0]][key] for x in row.values()), f"{key} の系列間齟齬")
    out = {k: sum(x[k] for x in base) for k in keys}
    out.update(days=46, races=len(base),
               missing_end={end: sum(x["missing_end"][end] for x in base) for end in ENDS})
    require((out["horses"], out["pairs"], out["missing"]) == (1338, 9269, 3)
            and out["rows"] == {1: 9171, 2: 10509}[stage]
            and sum(out["missing_end"].values()) == out["missing"], "登録件数")
    if stage == 1:
        return out

    all_rows = [row[seed] for row in counts for seed in SEEDS]
    for k, fields in (("correct", MATCH), ("cells", ("total", "filled", "empty", "trials", "representatives"))):
        out[k] = {a: {f: sum(x[k][a][f] for x in all_rows) for f in fields} for a in ARMS[2]}
    for k, fields in (("first_error", (*ENDS, "none", "missing")), ("slow", ("miss", "false_alarm"))):
        out[k] = {a: {s: {f: sum(x[s][k][a][f] for x in counts) for f in fields}
                      for s in SEEDS} for a in ARMS[2]}
    out["reliability"] = {}
    for a in ARMS[2]:
        bands = []
        for j in range(10):
            band = [row["reliability"][a][j] for row in all_rows]
            count = sum(item["count"] for item in band)
            bands.append(dict(count=count,
                              pred=sum(item["sum_pred"] for item in band) / count if count else None,
                              actual=sum(item["sum_actual"] for item in band) / count if count else None))
        out["reliability"][a] = bands
        cells = out["cells"][a]
        require(cells["trials"] == len(all_rows) * K and cells["representatives"] == cells["filled"]
                and cells["filled"] + cells["empty"] == cells["total"] == 3 * out["horses"] * len(SEEDS)
                and sum(out["correct"][a].values()) == out["pairs"] * len(SEEDS) * K
                and sum(x["count"] for x in bands) == out["pairs"] * len(SEEDS)
                and all(sum(x.values()) == out["horses"] for x in out["first_error"][a].values()),
                "診断の総数")
    return out


def decision(stage, metrics, eligible):
    if not eligible:
        require(stage == 2, "段階の順序")
        return dict(verdict="diagnostic", point={}, interval={})
    point, interval = {}, {}
    primary = PRIMARY[stage]

    def upper(name, key):
        value = metrics[name]["all"]["ci"][key][1]
        require(value is not None and np.isfinite(value), "必須区間の上端未定義")
        interval[f"{name}.{key}"] = value < 0

    for key in (("C-B",) if stage == 1 else ("C-A", "C-B")):
        gain = metrics[primary]["all"]["gain"][key]
        require(gain is not None and np.isfinite(gain), "必須の相対改善率未定義")
        point[f"{primary}.{key}"] = gain >= .01
        upper(primary, key)
        if stage == 1:
            continue
        for name, cap in (("flip", 0), ("length_first_mae", .50), ("length_fourth_mae", .50),
                          ("pass_crps", .010), ("last_crps", .010), ("early_mae", .05), ("cell_log", .05)):
            point[f"{name}.{key}"] = metrics[name]["all"]["delta"][key] <= cap
        for name in ("tau_first", "tau_fourth"):
            point[f"{name}.{key}"] = metrics[name]["all"]["delta"][key] >= -.010
    if stage == 2:
        point["joint.C-copy"] = metrics["joint"]["all"]["delta"]["C-copy"] < 0
        point["flip.C-copy"] = metrics["flip"]["all"]["delta"]["C-copy"] <= 0
        point["pass_crps.C-zero"] = metrics["pass_crps"]["all"]["delta"]["C-zero"] < 0
        point["bias.C"] = metrics["bias"]["all"]["value"]["C"] <= .020
        upper("pass_crps", "C-zero")
    verdict = "reject" if not all(point.values()) else "hold" if not all(interval.values()) else "advance"
    return dict(verdict=verdict, point=point, interval=interval)


def summarize(stage, records, eligible):
    codes = sorted(records)
    weights = bootstrap(codes)
    expected = layout(stage)
    groups = {}
    counts = []
    for idx, code in enumerate(codes):
        record = records[code]
        require(set(record) == set(SEEDS), f"{code} の系列")
        counts.append({seed: row["counts"] for seed, row in record.items()})
        first = record[SEEDS[0]]["metrics"]
        require(set(first) == set(expected), f"{code} の診断項目")
        for seed in SEEDS:
            metrics = record[seed]["metrics"]
            require(set(metrics) == set(first) and all(set(metrics[k]) == set(first[k]) for k in first),
                    f"{code} の系列間で診断の対象が不一致")
        for name, listed in first.items():
            require(set(listed) <= set(expected[name]), f"登録外の群　{name}")
            for group in listed:
                key = name, group
                if key not in groups:
                    groups[key] = [[] for _ in codes]
                groups[key][idx] = [record[s]["metrics"][name][group] for s in SEEDS]

    totals = aggregate_counts(stage, counts)
    results = {}
    for name, labels in expected.items():
        results[name] = {g: aggregate_metric(stage, name, g, groups.get((name, g), []), weights)
                         for g in labels}
    main = results[PRIMARY[stage]]
    require(main["corner12"]["races"] == 33 and main["corner3"]["races"] == 61
            and results["crps"]["new"]["horses"] == 538
            and results["crps"]["all"]["rows"] == totals["rows"], "登録の部分集計件数")
    if stage == 1:
        require(results["crps"]["affected"]["rows"] == totals["affected"], "欠測始点の件数")
    else:
        require(main["all"]["pairs"] == totals["pairs"], "4分類の組数")
    return dict(stage=stage, metrics=results, counts=totals, **decision(stage, results, eligible))
