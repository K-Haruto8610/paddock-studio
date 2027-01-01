"""日本語の作表。合成した匿名の入力だけで全表と判定欄を確かめる。"""

import copy
import json
import os
from pathlib import Path
import sys
import unittest


os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from learned_report import render


SEEDS = ("42", "43", "44", "45")
ENDS = tuple(f"end{m}" for m in range(200, 2001, 200))
COURSES = ("turf", "dirt", "d1200", "d1400", "d1600", "d1800", "d2000",
           "small", "large", "corner12", "corner3")
SPLITS = ("early", "middle", "late", "inner", "outer", "few", "many", "seen", "new")
MATCH = ("both", "first_only", "fourth_only", "neither")
PACE = ("slow_brier", "slow_rate", "slow_actual")
BOUNDS = ("joint", "flip", "tau_first", "tau_fourth", "length_first_mae", "length_fourth_mae",
          "pass_crps", "last_crps", "goal_crps", "early_mae", "cell_log", "bias")
REFS = {"joint": "copy", "flip": "copy", "pass_crps": "zero",
        "finish_tau": "fig", "win_log": "uniform", "top3_brier": "uniform"}


def _fixture_metric(number, key, group):
    arms = ["B", "C"] if number == 1 else ["A", "B", "C"]
    differences = ["C-B"] if number == 1 else ["C-A", "C-B", "B-A"]
    if key in REFS:
        arms.append(REFS[key])
        differences.append("C-" + REFS[key])
    if key.endswith("_actual"):
        arms = ["obs"]
        differences = []
    primary = group == "all" and key == ("crps" if number == 1 else "joint")
    row = {"races": 2, "horses": 10, "rows": 12, "pairs": 20,
           "value": {a: {"C": .2, "B": .25, "A": .3}.get(a, .5) for a in arms},
           "delta": {}, "series": {}, "gain": {}, "ci": {}}
    if key == "bias":
        row["value"] = {"A": .03, "B": .02, "C": .015}
        row["ci"] = {a: [.001, .04] for a in arms}
    if key.startswith("tau_"):
        row["value"] = {"A": .6, "B": .7, "C": .8}
    for d in differences:
        left, right = d.split("-")
        x, y = row["value"][left], row["value"][right]
        row["delta"][d] = x - y
        if primary:
            row["gain"][d] = 1 - x / y
        if primary or (group == "all" and key in BOUNDS):
            row["ci"][d] = [x - y - .012, x - y + .012]
    if primary or key in PACE:
        row["series"] = {s: {"value": row["value"].copy(), "delta": row["delta"].copy()} for s in SEEDS}
    return row


def _counts(number):
    counts = dict(days=2, races=2, horses=10, rows=12, pairs=20, missing=3,
                  missing_end={k: int(k in ENDS[-3:]) for k in ENDS})
    if number == 1:
        return dict(**counts, affected=3)
    counts.update(reliability={}, correct={}, first_error={}, slow={}, cells={})
    for a in ("A", "B", "C"):
        counts["reliability"][a] = [dict(count=0, pred=None, actual=None) for _ in range(10)]
        counts["reliability"][a][3] = dict(count=80, pred=.375, actual=.25)
        counts["correct"][a] = dict.fromkeys(MATCH, 2560)
        counts["first_error"][a] = {s: dict.fromkeys((*ENDS, "none", "missing"), 0) for s in SEEDS}
        for s in SEEDS:
            counts["first_error"][a][s].update(end800=3, none=6, missing=1)
        counts["slow"][a] = {s: dict(miss=1, false_alarm=0) for s in SEEDS}
        counts["cells"][a] = dict(total=120, filled=72, empty=48, trials=1024, representatives=72)
    return counts


def _stage(number):
    groups = {"speed_width": ("all",), "speed_cover": ("all",)}
    if number == 1:
        groups["crps"] = ("all", *SPLITS, *ENDS[1:], *COURSES, "ahead0", "ahead1", "ahead2", "clean", "affected")
        groups.update(abs_term=("all",), spread_term=("all",))
        needed = {"crps.C-B": True}
        point = needed.copy()
    else:
        names = (*BOUNDS, *MATCH, *PACE, "length_first_pred", "length_first_actual",
                 "length_fourth_pred", "length_fourth_actual", "slope_actual", "slope_pred",
                 "slope_gap", "last_width", "last_cover", "accel_actual", "accel_pred", "accel_mae",
                 "fade_actual", "fade_pred", "fade_mae", "finish_tau", "win_log", "top3_brier")
        groups.update(dict.fromkeys(names, ("all",)))
        groups.update(joint=("all", "clear", *COURSES), flip=("all", "clear"), crps=("all", *SPLITS, *ENDS))
        for name in ("brake", "brake_m", "denied", "outside_m"):
            groups[name] = ("all", "inner", "outer")
        for prefix in ("lead", "lap", "cum", "distance"):
            groups[prefix + "_gap"] = groups[prefix + "_mae"] = ENDS
        for direction in ("in", "out", "same"):
            groups["lane_" + direction] = groups["lane_" + direction + "_actual"] = ENDS[1:]
        groups["lane_brier"] = ENDS[1:]
        needed = dict.fromkeys(("joint.C-A", "joint.C-B", "pass_crps.C-zero"), True)
        point = {f"{name}.C-{a}": True for a in ("A", "B") for name in BOUNDS
                 if name not in ("goal_crps", "bias")}
        point.update(dict.fromkeys(("joint.C-copy", "flip.C-copy", "pass_crps.C-zero", "bias.C"), True))
    metrics = {k: {g: _fixture_metric(number, k, g) for g in labels} for k, labels in groups.items()}
    return dict(stage=number, verdict="advance", metrics=metrics, counts=_counts(number),
                interval=needed, point=point)


def _consistency(series):
    result = dict(races=2, series=series)
    for a in ("B", "C"):
        group = dict(count=512, mean_s=.22, mae_s=.28, p95_s=.34, carry=.01,
                     clip=-.02, accel=.1, follow=.13, warning=True)
        groups = {k: group.copy() for k in ("all", "brake", "no_brake", "outside", "no_outside",
                                            "both", "brake_only", "outside_only", "neither")}
        groups["neither"] = dict.fromkeys(group)
        groups["neither"]["count"] = 0
        result[a] = {"max_error_s": 1.5e-13, "groups": groups}
    return result


def _inputs():
    ranges = {k: {a: dict(outside=2, clipped=17) for a in ("B", "C")}
              for k in ("fit", "train", "conditional", "run")}
    return _stage(1), _stage(2), _consistency(1), _consistency(4), ranges


class TestLearnedReport(unittest.TestCase):
    def test_deterministic_markdown_and_units(self):
        data = _inputs()
        original = copy.deepcopy(data)
        text = render(*data)
        self.assertEqual(original, data)
        self.assertEqual(render(*json.loads(json.dumps(data, sort_keys=True))), text)
        self.assertTrue(text.startswith("## 段階1"))
        self.assertLess(text.index("## 段階2"), text.index("<details>"))
        self.assertEqual(text.count("<details>"), text.count("</details>"))
        self.assertEqual(text.count("<summary>"), text.count("<details>"))
        self.assertNotIn("**×**", text)
        self.assertNotIn("| 状態 |", text)
        for part in ("次の研究候補", "20.000%", "−0.050000", "初角複写", "C−同時通過",
                     "パーセントポイント", "馬身", "秒／頭", "m/s", "nat", "上端 < 0",
                     "−0.020000", "1.5e-13秒", "B・両方なし | 0 | 未定義", "2,560",
                     "37.500%／25.000%", "**注意**", "末尾未観測", "学習期に出走なし"):
            self.assertIn(part, text)
        for part in ("None", "False", "True", "slow_rate", "end200", "C-copy", "C-zero", "bias.C"):
            self.assertNotIn(part, text)
        for block in text.split("\n\n"):
            if block.startswith("|"):
                lines = block.splitlines()
                self.assertGreaterEqual(len(lines), 3)
                self.assertEqual(len({line.count("|") for line in lines}), 1)

    def test_group_definitions_and_registered_feature_denominators(self):
        text = render(*_inputs())
        self.assertIn("始点で自馬より先に通過していた全頭数", text)
        self.assertIn("自馬と同時に通過した馬は含めない", text)
        self.assertNotIn("始点で直前にいた馬の頭数", text)
        self.assertIn("次の2表の「600mまで」で、条件付きは400m・600m終点の2区間、"
                      "通しは発馬から最初の200mも含む3区間を集計した。\n\n| 条件付き CRPS", text)
        self.assertIn("1秒分の前進距離が10⁻⁹mを超えて短くなった刻み", text)
        self.assertIn("区間の制動量が0mを超えれば「制動あり」", text)
        self.assertIn("採点した9,171行に、始点まで観測できて次のラップが欠測の1行", text)
        self.assertIn("B全要素数（30列） | C全要素数（32列）", text)
        for label, rows in (("上半期の回帰 | 11,261行", 11_261),
                            ("上半期の通し | 11,261行×128本", 11_261 * 128),
                            ("下半期の条件付き | 9,172行×4系列", (9_171 + 1) * 4),
                            ("下半期の通し | 9,174行×4系列×128本", (10_512 - 1_338) * 4 * 128)):
            self.assertIn(f"| {label} | {rows * 30:,} | {rows * 32:,} |", text)

    def test_ineligible_through_is_diagnostic_even_with_good_scores(self):
        for verdict in ("hold", "reject"):
            data = _inputs()
            first, second = data[:2]
            first["verdict"] = verdict
            if verdict == "hold":
                first["interval"]["crps.C-B"] = False
                first["metrics"]["crps"]["all"]["ci"]["C-B"][1] = 0.
            else:
                first["point"]["crps.C-B"] = False
                first["metrics"]["crps"]["all"]["gain"]["C-B"] = .009999999
            second.update(verdict="diagnostic", point={}, interval={})
            text = render(*data)
            intro, rest = text.split("## 通し　非採用の補助診断")
            self.assertIn("保留" if verdict == "hold" else "見送り", intro)
            self.assertIn("**×**", intro)
            for part in ("○", "**×**", "次の研究候補", "| 点 | 上端 |"):
                self.assertNotIn(part, rest)
            self.assertIn("判定を行わない", rest)
            self.assertIn("−0.100000", rest)
            self.assertIn("95%区間", rest)

    def test_point_and_interval_marks_come_from_unrounded_decision(self):
        data = _inputs()
        second = data[1]
        second["interval"]["pass_crps.C-zero"] = False
        second["metrics"]["pass_crps"]["all"]["ci"]["C-zero"][1] = 1e-8
        second["verdict"] = "hold"
        text = render(*data)
        self.assertIn("**保留。**", text)
        self.assertIn("+1e-08", text)
        second["point"]["bias.C"] = False
        second["metrics"]["bias"]["all"]["value"]["C"] = .020000001
        second["verdict"] = "reject"
        text = render(*data)
        self.assertIn("**見送り。**", text)
        self.assertEqual(text.count("**×**"), 2)
        self.assertIn("Cの絶対値 | 0.020000", text)

    def test_empty_groups_undefined_gain_and_coverage(self):
        data = _inputs()
        item = data[1]["metrics"]["joint"]["d1400"]
        item.update(races=0, horses=0, rows=0, pairs=0)
        for slot in ("value", "delta"):
            item[slot] = dict.fromkeys(item[slot])
        data[1]["metrics"]["joint"]["all"]["gain"]["C-copy"] = None
        data[1]["metrics"]["lane_same_actual"]["end1600"]["value"]["obs"] = .78123
        data[1]["metrics"]["crps"]["end400"]["value"]["C"] = .456789
        data[0]["metrics"]["crps"]["end400"]["value"]["C"] = .123456
        data[4]["conditional"]["C"]["clipped"] = 34567
        text = render(*data)
        self.assertIn("1,400m | 0／0／0／0 | 未定義", text)
        self.assertIn("C−初角複写 | −0.300000 | 未定義", text)
        self.assertIn("78.123%", text)
        self.assertIn("34,567", text)
        self.assertTrue(any("0.123456" in line and "0.456789" in line for line in text.splitlines()))

    def test_refuse_stage_mismatch_incomplete_or_unexpected_data(self):
        for change in (
            lambda x: x[1].update(verdict="diagnostic", point={}, interval={}),
            lambda x: x[1]["metrics"].pop("slow_actual"),
            lambda x: x[1]["interval"].pop("joint.C-B"),
            lambda x: x[1]["metrics"]["joint"]["all"]["ci"].pop("B-A"),
            lambda x: x[1]["metrics"]["bias"]["all"]["ci"].pop("A"),
            lambda x: x[1]["metrics"]["joint"].update(unregistered={}),
            lambda x: x[1]["metrics"]["crps"]["end400"].update(rows=0),
            lambda x: x[1]["metrics"]["accel_pred"]["all"]["value"].update(A=float("nan")),
            lambda x: x[1]["metrics"]["crps"]["end200"]["delta"].update({"C-A": None}),
            lambda x: x[1]["metrics"]["slow_rate"]["all"]["series"].pop("44"),
            lambda x: x[1]["counts"]["cells"]["C"].update(total="path|\n<unsafe>"),
            lambda x: x[1]["counts"]["reliability"]["A"].pop(),
            lambda x: x[2]["B"]["groups"]["neither"].update(mean_s=0),
            lambda x: x[3]["C"]["groups"].pop("both"),
            lambda x: x[4]["fit"]["B"].update(outside=-1),
        ):
            data = _inputs()
            change(data)
            with self.subTest(change=change), self.assertRaises((KeyError, ValueError)):
                render(*data)


if __name__ == "__main__":
    unittest.main()
