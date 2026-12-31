"""固定後の採点専用。docs/dynamics-method-prereg.md と dynamics-prereg.md の3群を別々に扱う。"""
import json

import numpy as np

from dynamics_base import GROUPS, rb, require
import recalibration_metrics as rm

CANDIDATES = ("relative", "reserve", "late", "pace", "pack", "curve", "early", "full", "sustain")
SELECTABLE = ("full", "sustain")
EXTRA = ("last3_crps", "last3_mae", "last3_bias", "hms_accuracy")


def measure(record, race, runs):
    """生の128試行から1戦を測る。上がりの分布は馬番で対応させてから全馬を等重みとする。"""
    row = rm.measure(record, race, runs)
    res = record["res"]
    shape = (rm.K, row["horses"])
    last = rm._array(res["T"], shape, "ゴール") - rm._array(res["t600"], shape, "残り600m")
    require(np.array_equal(last, res["last3"]), f'{row["code"]}: 上がりが通過秒と不一致')
    actual = runs.sort_values("UMABAN").last3.to_numpy(float)
    error = np.median(last, axis=0) - actual
    row["metrics"].update(last3_crps=float(rm._crps(last, actual).mean()),
                          last3_mae=float(np.abs(error).mean()), last3_bias=float(error.mean()),
                          hms_accuracy=float(row["predicted"] == row["actual"]))
    return row


def _conditions(data):
    """その群の128本での各条件。既知群の扱いと1,000本検査を含む最終判定は別工程。"""
    m, d = data["metrics"], data["delta"]
    return dict(last3_crps=d["last3_crps"] <= -.10, last3_p=data["last3_p"] <= .05,
                last3_bias=abs(m["last3_bias"]) <= .50, last3_mae=d["last3_mae"] < 0,
                coverage_last3=m["coverage_last3"] >= .25,
                h_gap=abs(data["hms"]["gap"]["H"]) <= .15, hms_accuracy=d["hms_accuracy"] >= -.05,
                lead600_mae=d["lead600_mae"] < 0,
                length_mae_first=d["length_mae_first"] < 0, length_mae4=d["length_mae4"] < 0,
                display=data["display"]["top3"]["failed_races"] == 0,
                crps=d["crps"] <= -.01, p=data["p"] <= .05,
                tau_first=d["tau_first"] >= -.02, tau4=d["tau4"] >= -.02, logloss=d["logloss"] <= .10)


def _cohort(group, scores):
    window, count, horses, digest = GROUPS[group]
    codes = sorted(scores["base"])
    require(len(codes) == count and all(len(c) == 16 and c.isascii() and c.isdigit() for c in codes),
            f"{group}: 開催IDまたは件数が不正")
    order = sorted(codes, key=lambda c: (rb.ids_hash([c]), c))
    require(rb.ids_hash(order) == digest and sum(r["horses"] for r in scores["base"].values()) == horses,
            f"{group}: 登録した開催IDまたは頭数と不一致")
    dates = [code[:8] for code in codes]
    limits = rm.sm.cc.WINDOWS[window]
    require(limits["start"] <= dates[0] <= dates[-1] <= limits["end"], "期間の不一致")
    return window, codes, dates, horses


def _summarize(name, by_code, base, codes, audit):
    require(by_code.keys() == base.keys(), f"{name}: 開催IDが不一致")
    rows = [by_code[c] for c in codes]
    for c, row in zip(codes, rows, strict=True):
        require(row["code"] == c and all(row[k] == base[c][k] for k in ("horses", "pairing", "actual")),
                f"{name} {c}: 測定対象が不一致")
        require(row["actual"] in ("H", "M", "S") and row["predicted"] in ("H", "M", "S")
                and row["metrics"]["hms_accuracy"] == (row["actual"] == row["predicted"]),
                f"{name} {c}: H/M/S の不一致")
    top = audit["top3"]
    require(top["races"] == audit["all"]["races"] == len(codes) and top["shapes"] == 3 * len(codes)
            and 0 <= top["failed_races"] <= min(len(codes), top["failed_shapes"])
            and top["failed_shapes"] <= 3 * top["failed_races"], f"{name}: 表示検査の件数が不正")
    data = rm._summarize(rows)
    data["metrics"].update({key: float(np.mean([r["metrics"][key] for r in rows])) for key in EXTRA})
    data.update(display=audit, crps_ci95=None, p=None, last3_crps_ci95=None, last3_p=None,
                checks=None, passed=None)
    return data


def aggregate(group, scores, display, selected):
    """scores[案][開催ID] は measure の結果、display[案] は recalibration_fit.display_summary の結果。
    sel では selected=None、known/held では選定記録の selected を渡す。割合は0～1、差も同じ単位。
    """
    require(group in GROUPS, "対象群が不正")
    if group == "sel":
        require(selected is None, "選定前の指定")
        names = CANDIDATES
    else:
        require(selected in SELECTABLE, "選定済みの案が必要")
        names = (selected,)
    require(set(scores) == set(display) == {"base", *names}, f"{group}: 候補が不一致")
    window, codes, dates, horses = _cohort(group, scores)
    variants = {}
    for name in ("base", *names):
        data = _summarize(name, scores[name], scores["base"], codes, display[name])
        variants[name] = data
        data["delta"] = {k: v - variants["base"]["metrics"][k] for k, v in data["metrics"].items()}

    # 主指標と先頭ラップはそれぞれ全変更案の日別最大統計量で比較する。
    for metric, key in (("last3_crps", "last3_p"), ("crps", "p")):
        delta = np.array([[scores[v][c]["metrics"][metric] - scores["base"][c]["metrics"][metric]
                           for v in names] for c in codes])
        ci, p = rm._inference(delta, dates)
        for i, name in enumerate(names):
            variants[name][metric + "_ci95"] = ci[i].tolist()
            variants[name][key] = float(p[i])

    for name in names:
        data = variants[name]
        data["checks"] = _conditions(data)
        data["passed"] = all(data["checks"].values())
    ranking = None
    if group == "sel":
        # 安定ソートで登録順を保持。両案が未達でも選定対象は変えない。
        ranking = sorted(SELECTABLE, key=lambda v: (not variants[v]["passed"], variants[v]["metrics"]["last3_crps"]))
        selected = ranking[0]
    result = dict(group=group, window=window, races=len(codes), horses=horses, days=len(set(dates)),
                  selected=selected, ranking=ranking, variants=variants)
    json.dumps(result, allow_nan=False)
    return result
