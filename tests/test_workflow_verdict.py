"""採否を数字から決める検査（scripts/check_verdict.py）の回帰試験。"""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_verdict", ROOT / "scripts" / "check_verdict.py")
cv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cv)


def good():
    rows = {k: [0.02 * s, *sorted((0.01 * s, 0.03 * s))] for k, s in cv.ROWS.items()}
    return {"task": "K2", "kind": "採否", "verdict": "採用", "seeds": 5, "period": ["2027-01-01", "2027-12-31"],
            "scopes": {"all": {"races": 2000, "rows": rows}, "op": {"races": 200, "rows": copy.deepcopy(rows)}}}


class Verdict(unittest.TestCase):
    def test_all_conditions_met(self):
        self.assertEqual(cv.check_block(good()), [])

    def test_each_metric_alone_can_block(self):
        for scope in cv.MIN_RACES:
            for name, sign in cv.ROWS.items():
                with self.subTest(scope=scope, name=name):
                    b = good()
                    b["scopes"][scope]["rows"][name] = [-0.02 * sign, *sorted((-0.01 * sign, -0.03 * sign))]
                    if (scope, name) == ("op", "win_ll:direct"):
                        self.assertEqual(cv.check_block(b), [])      # OP 以上の直接予測との差は併記だけ
                        continue
                    self.assertTrue(cv.check_block(b))
                    b["verdict"] = "不採用"
                    self.assertEqual(cv.check_block(b), [])

    def test_spread_only_gain_is_rejected(self):
        """PR 58 の型：隊列の広がりだけ良くなり、着順が能力順より悪い案は採用と書けない。"""
        b = good()
        for scope in b["scopes"].values():
            scope["rows"]["fin_tau:ability"] = [-0.12, -0.15, -0.09]
            scope["rows"]["win_ll:ability"] = [1.1, 0.9, 1.3]
        self.assertIn("不採用", cv.check_block(b)[0])

    def test_uncertain_gain_and_small_sample(self):
        b = good()
        b["scopes"]["all"]["rows"]["win_ll:ability"] = [-0.004, -0.010, 0.002]
        self.assertTrue(cv.check_block(b))
        b = good()
        b["scopes"]["all"]["races"] = 420
        self.assertTrue(cv.check_block(b))

    def test_missing_unknown_and_broken_rows(self):
        for change in (lambda r: r.pop("win_ll:v4"), lambda r: r.update({"fin_tau:previous": [1, 0, 2]}),
                       lambda r: r.update({"c4_tau:past": None}), lambda r: r.update({"c4_tau:past": [0.5, 0.0, 0.1]}),
                       lambda r: r.update({"c4_tau:past": [float("nan")] * 3}), lambda r: r.update({"c4_tau:past": [True] * 3})):
            b = good()
            change(b["scopes"]["all"]["rows"])
            self.assertTrue(cv.check_block(b))

    def test_exploration_cannot_claim(self):
        b = good()
        b["kind"] = "探索"
        self.assertTrue(cv.check_block(b))
        b["verdict"] = "採否なし"
        b["scopes"]["op"]["rows"]["win_ll:v4"] = None
        self.assertEqual(cv.check_block(b), [])
        del b["scopes"]["op"]["rows"]["win_ll:v4"]
        self.assertTrue(cv.check_block(b))

    def test_block_count(self):
        text = "```paddock-verdict\n" + json.dumps(good(), ensure_ascii=False) + "\n```\n"
        self.assertEqual(cv.check_text(text), [])
        self.assertTrue(cv.check_text("本文だけ"))
        self.assertTrue(cv.check_text(text + text))

    def test_third_rejection_stops_the_line(self):
        b = good()
        b["scopes"]["all"]["rows"]["win_ll:ability"] = [0.1, 0.05, 0.15]
        b["verdict"] = "不採用"
        text = "```paddock-verdict\n" + json.dumps(b, ensure_ascii=False) + "\n```\n"
        rejected = {}
        self.assertEqual([bool(cv.check_text(text, rejected)) for _ in range(3)], [False, False, True])
        self.assertEqual(cv.check_text(text.replace('"K2"', '"K3"'), rejected), [])

    def test_first_stage(self):
        def stage():
            b = good()
            b.update(kind="段階", stage="first", verdict="次へ進む")
            for part in b["scopes"].values():
                part["rows"].update({"c4_tau:past": None, "fin_tau:v4": None, "win_ll:v4": None})
            return b
        self.assertEqual(cv.check_block(stage()), [])
        b = stage()
        b["verdict"] = "採用"
        self.assertTrue(cv.check_block(b))
        b = stage()
        b["stage"] = "last"
        self.assertTrue(cv.check_block(b))
        b = stage()
        b["scopes"]["all"]["rows"]["win_ll:ability"] = None
        self.assertTrue(cv.check_block(b))
        for scope, name, value in (("op", "first_tau:past", [-0.006, -0.016, 0.004]), ("all", "win_ll:direct", [0.006, 0.001, 0.01]),
                                   ("op", "win_ll:ability", [0.01, -0.01, 0.03]), ("all", "first_tau:past", [0.001, -0.001, 0.003])):
            b = stage()
            b["scopes"][scope]["rows"][name] = value
            self.assertTrue(cv.check_block(b))
            b["verdict"] = "不採用"
            self.assertEqual(cv.check_block(b), [])

    def test_matched_needs_evidence_of_the_corner(self):
        b = good()
        b["matched"] = True
        self.assertTrue(cv.check_block(b))                       # 行が無い
        for part in b["scopes"].values():
            part["rows"][cv.MATCHED_ROW] = [-0.10, -0.12, -0.08]
        self.assertEqual(cv.check_block(b), [])
        b["scopes"]["all"]["rows"][cv.MATCHED_ROW] = [-0.001, -0.004, 0.002]
        self.assertTrue(cv.check_block(b))
        b["verdict"] = "不採用"
        self.assertEqual(cv.check_block(b), [])
        del b["matched"]
        self.assertTrue(cv.check_block(b))                       # 合わせた案の行だけを書いた

    def test_single_seed_cannot_decide(self):
        for seeds in (1, None, True, 4):
            b = good()
            b["seeds"] = seeds
            self.assertTrue(cv.check_block(b))

    def test_task_number_required(self):
        b = good()
        del b["task"]
        self.assertTrue(cv.check_block(b))


if __name__ == "__main__":
    unittest.main()
