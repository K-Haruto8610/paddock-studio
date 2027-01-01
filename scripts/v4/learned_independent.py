"""登録した二段階の独立再計算。CLIから固定済みのファイルだけを照合する。

stage=1 は学習係数、条件付き予測、段階1の表に限る。通しの結果や
両段階を含む範囲外件数の表は、stage=2 の入口を通ってから初めて開く。
"""
from math import isnan

from learned_env import sm  # 既存の凍結資産をCPU・DB遮断の環境で初期化する
from learned_check import load_models, load_trial, read_json
from learned_audit_common import K, ARMS, SEEDS, Evidence, require
from learned_audit_source import source, control
from learned_audit_fit import prepare, fit_upper, observed, conditional
from learned_audit_table import interval_metrics, race_row, summary
from learned_audit_trials import clocks, consistency, check_control, learned_trials
from learned_audit_result import race2


def _empty_ranges():
    return {arm: dict(clipped=0, outside=0) for arm in ("B", "C")}


def _add(ranges, counts):
    for arm in ranges:
        for k in ranges[arm]:
            ranges[arm][k] += counts[arm][k]


def _check_race(evidence, computed, saved):
    evidence.equal("race_keys", sorted(computed), sorted(saved))
    evidence.equal("race_counts", computed["counts"], saved["counts"])
    evidence.equal("race_metrics", computed["metrics"], saved["metrics"])
    evidence.equal("detail_keys", sorted(computed["detail"]), sorted(saved["detail"]))
    if "rank" in computed["detail"]:
        for x, y in zip(computed["detail"]["rank"], saved["detail"]["rank"], strict=True):
            for i, j in zip(x, y, strict=True):
                require((j is None and isnan(i)) or (j is not None and i == j), "保存した厳密先着順位")
    for key, expected in computed["detail"].items():
        evidence.equal("detail_" + key, expected, saved["detail"][key])


def _computed_table(test, saved):
    require({a.code for a in test} == set(saved)
            and all(set(x) == set(map(str, SEEDS)) for x in saved.values()), "競走と全系列の対応")
    return {a.code: {} for a in test}


def _compare_stage(out, stage, table, active, evidence):
    actual = summary(table, stage, active)
    saved = read_json(out, f"stage{stage}.json")
    evidence.equal("stage_keys", sorted(actual), sorted(saved))
    for key in ("stage", "verdict", "point", "interval", "counts"):
        evidence.equal("stage_" + key, actual[key], saved[key])
    expected = actual["metrics"]
    evidence.equal("metric_keys", sorted(expected), sorted(saved["metrics"]))
    for name, groups in expected.items():
        evidence.equal("metric_" + name, groups, saved["metrics"][name])
    return actual["verdict"]


def _inputs(root, out, stage, evidence):
    b, train, test = source(root, stage)
    for a in train + test:
        prepare(b, a)
    models = fit_upper(train, load_models(out), evidence)
    return b, train, test, models


def audit1(root, out):
    """学習行・時点ごとの入力・全4系列の標本と集計を照合する。"""
    evidence = Evidence()
    _, train, test, models = _inputs(root, out, 1, evidence)
    saved = read_json(out, "race1.json")
    table = _computed_table(test, saved)
    totals = _empty_ranges()
    starts = 0
    for a in test:
        events = observed(a)
        starts += len(events.x)
        for seed in SEEDS:
            r = load_trial(out, a.code, seed, "conditional")
            forecasts, rank, affected = conditional(a, events, models, seed, r, evidence)
            _add(totals, r["ranges"])
            row = race_row(a, 1)
            interval_metrics(row, a, forecasts, rank, affected)
            _check_race(evidence, row, saved[a.code][str(seed)])
            del row["detail"]
            table[a.code][str(seed)] = row
    verdict = _compare_stage(out, 1, table, True, evidence)
    result = evidence.result(1, [
        "S0方策・既存の展開事前・標準時計は凍結した変換を使用。再推定と原履歴の再取得は対象外",
        "通しの試行・整合記録・成績・全段階の範囲件数は段階1では参照しない",
    ], train_races=len(train), train_rows=11261, starts=starts, rows=9171, races=len(test),
       series=len(SEEDS), forecasts=starts * 2 * K * len(SEEDS), draws=10000)
    result.update(verdict=verdict, conditional_ranges=totals)
    return result


def _run_phase(root, out, phase, b, races, models, evidence):
    training = phase == "train"
    arms = ("B", "C") if training else ARMS
    seeds = (42,) if training else SEEDS
    stored = None if training else read_json(out, "race2.json")
    table = None if training else _computed_table(races, stored)
    decompositions = {"B": [], "C": []}
    totals = _empty_ranges()
    for seed in seeds:
        references = None if training else control(root, seed, b["cards"])
        for a in races:
            r = {arm: load_trial(out, a.code, seed, arm) for arm in arms}
            for arm in arms:
                clocks(a, seed, arm, r[arm], evidence)
            _add(totals, learned_trials(b, a, seed, r, models, evidence, decompositions))
            if not training:
                check_control(r["A"], references[a.code], evidence)
                row = race2(a, r, b, evidence)
                _check_race(evidence, row, stored[a.code][str(seed)])
                del row["detail"]
                table[a.code][str(seed)] = row
        del references
    comparison = consistency(decompositions, len(races), len(seeds))
    evidence.equal(phase + "_consistency", comparison, read_json(out, f"{phase}-consistency.json"))
    return table, totals


def audit2(root, out):
    """照合済みの段階1を先に確認し、上半期の整合と下半期の通しを照合する。"""
    previous = read_json(out, "audit1.json")
    require(previous["ok"] is True and previous["stage"] == 1, "段階1の独立再計算が未確定")
    first = read_json(out, "stage1.json")["verdict"]
    require(first in ("advance", "reject", "hold") and first == previous["verdict"], "段階1判定の一致")
    evidence = Evidence()
    b, train, test, models = _inputs(root, out, 2, evidence)
    _, upper = _run_phase(root, out, "train", b, train, models, evidence)
    table, lower = _run_phase(root, out, "run", b, test, models, evidence)
    expected = dict(train=upper, run=lower, conditional=previous["conditional_ranges"],
                    fit={key: value["ranges"] for key, value in models.items()})
    evidence.equal("ranges", expected, read_json(out, "ranges.json"))
    verdict = _compare_stage(out, 2, table, first == "advance", evidence)
    result = evidence.result(2, [
        "毎秒の運動の再走・入出力全ファイルの再生成は提出版の全再実行で別に照合",
        "代表の正規化順位は全馬の対比較で再計算し、#58の配列配置に合わせた浮動小数点のargminを採用",
        "各秒の判断の因果の再推定は対象外。保存された標識・目標・時計の内訳・事象件数から照合",
        "凍結した基礎推定は共用。確定馬場区分の当時の発表時刻や保存前の履歴は独立に保証できない",
    ], train_races=len(train), train_trials=len(train) * 2 * K, races=len(test), series=len(SEEDS),
       trials=len(test) * K * len(SEEDS) * len(ARMS), pairs=9269, rows=10509, draws=10000)
    result["verdict"] = verdict
    return result
