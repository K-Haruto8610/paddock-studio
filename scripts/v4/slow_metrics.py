"""docs/slow-method-prereg.md に従う。群内の全予測を固定した後の採点専用。"""
import json

import numpy as np

from slow_base import GROUPS, rb, require, sm
import dynamics_metrics as dm
import recalibration_metrics as rm

CONTROL = "sustain"
CANDIDATES = tuple(sm.SLOW)
SELECTABLE = ("balanced", "mild", "firm", "quiet")
TESTED = ("s_brier", "hms_error", "length_mae4")
DAYS = {"sel": 27, "known": 36, "held": 36, "year": 98}


def measure(record, race, runs):
    """各走行の前半を H/M/S の共通尺度で区分。形の確率や代表の1走は使わない。"""
    row = dm.measure(record, race, runs)
    bands = record["scale"]["bands"]
    q = sum(rm._pace(p, bands) == "S" for p in record["res"]["P"]) / rm.K
    row["metrics"].update(s_rate=q, s_brier=(q - (row["actual"] == "S")) ** 2,
                          hms_error=1. - row["metrics"]["hms_accuracy"])
    return row


def _cohort(group, base):
    window, count, horses, digest = GROUPS[group]
    codes = sorted(base)
    require(len(codes) == count and all(len(c) == 16 and c.isascii() and c.isdigit() for c in codes),
            f"{group}: 開催IDまたは件数")
    order = sorted(codes, key=lambda c: rb.ids_hash([c]))
    require(rb.ids_hash(order) == digest and sum(r["horses"] for r in base.values()) == horses,
            f"{group}: 対象または頭数の不一致")
    dates = [c[:8] for c in codes]
    limits = sm.cc.WINDOWS[window]
    require(limits["start"] <= dates[0] <= dates[-1] <= limits["end"] and len(set(dates)) == DAYS[group],
            f"{group}: 期間または開催日数")
    return window, codes, dates, horses


def _slow(matrix):
    """行が実測、列が予測。実測 S がない場合は、群の条件判定と選定でも区別する。"""
    tp = matrix[2][2]
    fp = matrix[0][2] + matrix[1][2]
    fn = matrix[2][0] + matrix[2][1]
    return dict(tp=tp, fp=fp, fn=fn, observed=tp + fn, predicted=tp + fp,
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                f1=2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None)


def _summary(name, by_code, base, codes, audit):
    # 前回と同じ対応の検査、角・展開・時計と表示の集計を利用する。
    summary = dm._summarize(name, by_code, base, codes, audit)
    data = {k: summary[k] for k in ("metrics", "lanes", "hms", "calibration", "display")}
    matrix = [[0] * 3 for _ in range(3)]
    rows = [by_code[c] for c in codes]
    for row in rows:
        m, actual, pred = row["metrics"], row["actual"], row["predicted"]
        q = m["s_rate"]
        require(0 <= q <= 1 and int(q * rm.K) == q * rm.K
                and m["s_brier"] == (q - (actual == "S")) ** 2
                and m["hms_error"] == (actual != pred), f"{name}: 区分または S の本数が不正")
        matrix["HMS".index(actual)]["HMS".index(pred)] += 1
    data["metrics"].update({k: float(np.mean([r["metrics"][k] for r in rows]))
                            for k in ("s_rate", "s_brier", "hms_error")})
    data["hms"]["matrix"] = matrix
    data.update(slow=_slow(matrix), checks=None, passed=None)
    for key in TESTED:
        data[key + "_ci95"] = data[key + "_p"] = None
    return data


def _conditions(data, base):
    """群単位・128本の条件。通常本数と他群を含む最終判定は別工程。"""
    m, d = data["metrics"], data["delta"]
    s, ref = data["slow"], base["slow"]
    n = s["observed"]
    gap = abs(s["fp"] - s["fn"])
    previous = abs(ref["fp"] - ref["fn"])
    matrix = data["hms"]["matrix"]
    high_gap = abs(sum(row[0] for row in matrix) - sum(matrix[0]))
    return dict(s_recall=n > 0 and (s["tp"] - ref["tp"]) * 20 >= n,
                s_f1=n > 0 and s["f1"] > ref["f1"], s_brier=n > 0 and d["s_brier"] < 0,
                s_gap=n > 0 and (gap < previous if previous else gap == 0),
                hms_accuracy=d["hms_accuracy"] > 0, h_gap=high_gap * 100 <= 15 * sum(map(sum, matrix)),
                lead600_mae=d["lead600_mae"] <= .05, length_mae4=d["length_mae4"] <= -1.,
                length_mae4_p=data["length_mae4_p"] <= .05, length_mae_first=d["length_mae_first"] <= .05,
                tau_first=d["tau_first"] >= -.02, tau4=d["tau4"] >= -.02, logloss=d["logloss"] <= .10,
                crps=d["crps"] <= .01, last3_crps=d["last3_crps"] <= .01,
                last3_bias=abs(m["last3_bias"]) <= .50, coverage_last3=m["coverage_last3"] >= .25,
                display=data["display"]["top3"]["failed_races"] == 0)


def _rank(data):
    m, s = data["metrics"], data["slow"]
    return (not data["passed"], m["s_brier"], -s["f1"] if s["observed"] else 0.,
            -m["hms_accuracy"], m["length_mae4"])


def aggregate(group, scores, display, selected):
    """scores[案][開催ID] は measure の返値。sel は selected=None、他群は凍結した1案。"""
    require(group in GROUPS, "対象群が不正")
    if group == "sel":
        require(selected is None, "選定前の指定")
        names = CANDIDATES
    else:
        require(selected in SELECTABLE, "選定済みの案が必要")
        names = (selected,)
    require(set(scores) == set(display) == {CONTROL, *names}, f"{group}: 候補の不一致")
    base = scores[CONTROL]
    window, codes, dates, horses = _cohort(group, base)
    variants = {}
    for name in (CONTROL, *names):
        data = _summary(name, scores[name], base, codes, display[name])
        variants[name] = data
        data["delta"] = {k: v - variants[CONTROL]["metrics"][k] for k, v in data["metrics"].items()}

    for key in TESTED:
        # 全変更案で同じ開催日ごとの符号を使用。選外案も最大統計量に含める。
        delta = np.array([[scores[v][c]["metrics"][key] - base[c]["metrics"][key] for v in names]
                          for c in codes])
        ci, p = rm._inference(delta, dates)
        for i, name in enumerate(names):
            variants[name][key + "_ci95"] = ci[i].tolist()
            variants[name][key + "_p"] = float(p[i])
    for name in names:
        data = variants[name]
        data["checks"] = _conditions(data, variants[CONTROL])
        data["passed"] = all(data["checks"].values())
    ranking = None
    if group == "sel":
        # 同値は登録順。全案未達時にも選定対象を広げず、未達のまま1案を固定。
        ranking = sorted(SELECTABLE, key=lambda v: _rank(variants[v]))
        selected = ranking[0]
    result = dict(group=group, window=window, races=len(codes), horses=horses, days=len(set(dates)),
                  selected=selected, ranking=ranking, variants=variants)
    json.dumps(result, allow_nan=False)
    return result
