"""固定前のデータに依存せず、架空の時計・区分・群で採点と選定を検査する。"""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/v4"))
import slow_metrics as sl
from recalibration_fit import display_summary
from test_dynamics_metrics import race_sample
from test_recalibration_metrics import WIDTHS


class TestSlowMetrics(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sl.sm.om, "_W", WIDTHS))

    def test_trials_and_median_use_same_boundaries(self):
        rec, race, runs = race_sample()
        # 32本が上限ちょうど。中央値と実測は下限ちょうど。
        rec["scale"]["bands"] = (-.25, .75)
        row = sl.measure(rec, race, runs)
        self.assertEqual((row["actual"], row["predicted"]), ("H", "H"))
        self.assertEqual((row["metrics"]["s_rate"], row["metrics"]["s_brier"]), (.25, .0625))
        # 96本が S。実測も S。展開別の分位点は変更しない。
        rec["scale"]["bands"] = (-1.25, -.25)
        row = sl.measure(rec, race, runs)
        self.assertEqual((row["actual"], row["predicted"]), ("S", "S"))
        self.assertEqual((row["metrics"]["s_rate"], row["metrics"]["s_brier"]), (.75, .0625))

    def sample(self, group):
        window = sl.GROUPS[group][0]
        month = {"sel": "202506", "rep": "202509", "pub": "202602"}[window]
        codes = [f"{month}{i + 1:02d}{j:08d}" for i in range(10) for j in (1, 2)]
        order = sorted(codes, key=lambda c: sl.rb.ids_hash([c]))
        self.enterContext(patch.dict(sl.GROUPS, {group: (window, 20, 80, sl.rb.ids_hash(order))}))
        self.enterContext(patch.dict(sl.DAYS, {group: 10}))
        row = sl.measure(*race_sample())
        audit = display_summary({c: [dict(count=k, issues=[], rank=i+1) for i, k in enumerate((64, 32, 32))]
                                 for c in codes})
        names = sl.CANDIDATES if group == "sel" else ("balanced",)
        scores, display = {}, {}
        for name in ("sustain", *reversed(names)):
            ref = name == "sustain"
            scores[name] = {}
            for i, c in enumerate(codes):
                actual = "S" if i % 2 == 0 else "H"
                predicted = "M" if ref and actual == "S" else actual
                q = .25 if ref or actual == "H" else .75
                m = dict(row["metrics"], hms_accuracy=float(actual == predicted),
                         hms_error=float(actual != predicted), s_rate=q, s_brier=(q - (actual == "S")) ** 2,
                         length_mae4=3. if ref else 2., last3_bias=-.5, coverage_last3=.25)
                scores[name][c] = dict(row, code=c, actual=actual, predicted=predicted, metrics=m)
            display[name] = copy.deepcopy(audit)
        return scores, display

    def test_matrix_paired_intervals_and_selection(self):
        scores, display = self.sample("sel")
        result = sl.aggregate("sel", scores, display, None)
        self.assertEqual(result["ranking"], list(sl.SELECTABLE))
        self.assertEqual(result["selected"], "balanced")
        ref = result["variants"]["sustain"]
        self.assertEqual(ref["hms"]["matrix"], [[10, 0, 0], [0, 0, 0], [0, 10, 0]])
        self.assertIsNone(ref["slow"]["precision"])
        self.assertEqual((ref["slow"]["recall"], ref["slow"]["f1"]), (0., 0.))
        best = result["variants"]["balanced"]
        self.assertTrue(best["passed"])
        self.assertEqual(best["slow"], dict(tp=10, fn=0, fp=0, observed=10, predicted=10,
                                            precision=1., recall=1., f1=1.))
        signs = np.random.default_rng(27182).choice([-1, 1], size=(9999, 10)).mean(1)
        for key, delta in (("s_brier", -.25), ("hms_error", -.5), ("length_mae4", -1.)):
            self.assertEqual(best["delta"][key], delta)
            self.assertEqual(best[key + "_ci95"], [delta, delta])
            self.assertEqual(best[key + "_p"], (1 + (signs >= 1).sum()) / 10000)
        # 選外案でも最大統計量に入る。単独なら各日1馬身の改善。
        for row in scores["intent"].values():
            row["metrics"]["length_mae4"] = 0.
        result = sl.aggregate("sel", scores, display, None)
        expected = (1 + (np.maximum(signs, 3 * signs) >= 1).sum()) / 10000
        self.assertEqual(result["variants"]["balanced"]["length_mae4_p"], expected)
        self.assertFalse(result["variants"]["balanced"]["passed"])
        self.assertEqual(result["selected"], "balanced")

    def test_priority_and_failed_display(self):
        scores, display = self.sample("sel")
        for row in scores["quiet"].values():
            q = .875 if row["actual"] == "S" else .125
            row["metrics"].update(s_rate=q, s_brier=.125 ** 2)
        self.assertEqual(sl.aggregate("sel", scores, display, None)["selected"], "quiet")
        display["quiet"]["top3"].update(failed_shapes=1, failed_races=1)
        self.assertEqual(sl.aggregate("sel", scores, display, None)["selected"], "balanced")
        for v in sl.SELECTABLE:
            display[v]["top3"].update(failed_shapes=1, failed_races=1)
        result = sl.aggregate("sel", scores, display, None)
        self.assertEqual(result["selected"], "quiet")
        self.assertFalse(result["variants"]["quiet"]["passed"])

    def test_no_actual_s(self):
        scores, display = self.sample("sel")
        for rows in scores.values():
            for row in rows.values():
                if row["actual"] == "S":
                    row.update(actual="M", predicted="M")
                    m = row["metrics"]
                    m.update(s_brier=m["s_rate"] ** 2, hms_accuracy=1., hms_error=0.)
        result = sl.aggregate("sel", scores, display, None)
        self.assertEqual(result["selected"], "balanced")
        for v in sl.SELECTABLE:
            data = result["variants"][v]
            self.assertEqual(data["slow"]["observed"], 0)
            self.assertIsNone(data["slow"]["recall"])
            self.assertIsNone(data["slow"]["f1"])
            self.assertFalse(data["passed"])

    def test_exact_recall_gap_and_tie_breaks(self):
        scores, display = self.sample("held")
        v = sl.aggregate("held", scores, display, "balanced")["variants"]
        base, test = v["sustain"], v["balanced"]
        base["slow"] = sl._slow([[0, 0, 0], [0, 0, 7], [13, 0, 7]])
        test["slow"] = sl._slow([[0, 0, 0], [0, 0, 12], [12, 0, 8]])
        self.assertTrue(sl._conditions(test, base)["s_recall"])  # gain 1/20
        self.assertTrue(sl._conditions(test, base)["s_gap"])
        base["slow"] = sl._slow([[0, 0, 0], [0, 0, 13], [13, 0, 7]])
        self.assertTrue(sl._conditions(test, base)["s_gap"])  # 0 → 0
        test["slow"] = sl._slow([[0, 0, 0], [0, 0, 12], [13, 0, 7]])
        self.assertFalse(sl._conditions(test, base)["s_recall"])
        self.assertFalse(sl._conditions(test, base)["s_gap"])
        worse = copy.deepcopy(test)
        worse["metrics"]["length_mae4"] += 1
        self.assertLess(sl._rank(test), sl._rank(worse))
        worse["metrics"]["hms_accuracy"] += .1
        self.assertLess(sl._rank(worse), sl._rank(test))
        worse["slow"]["f1"] -= .01
        self.assertLess(sl._rank(test), sl._rank(worse))

    def test_frozen_evaluation_and_inconsistencies(self):
        for group in ("held", "known", "year"):
            scores, display = self.sample(group)
            result = sl.aggregate(group, scores, display, "balanced")
            self.assertEqual(result["window"], "pub" if group == "year" else "rep")
            self.assertIsNone(result["ranking"])
            self.assertEqual(result["selected"], "balanced")
            for invalid in (None, "intent", "sustain", "firm"):
                with self.assertRaises(ValueError):
                    sl.aggregate(group, scores, display, invalid)
            first = next(iter(scores["balanced"].values()))
            first["pairing"] = "different"
            with self.assertRaises(ValueError):
                sl.aggregate(group, scores, display, "balanced")
        scores, display = self.sample("sel")
        scores.pop("mutual")
        with self.assertRaises(ValueError):
            sl.aggregate("sel", scores, display, None)
        scores, display = self.sample("sel")
        scores["sustain"].popitem()
        with self.assertRaises(ValueError):
            sl.aggregate("sel", scores, display, None)


if __name__ == "__main__":
    unittest.main()
