"""各馬の上がり・群ごとの比較と選定を架空データで検査する。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/v4"))
import dynamics_metrics as dm
from recalibration_fit import display_summary
from test_recalibration_metrics import WIDTHS, fixture
import numpy as np


def race_sample():
    record, race, rows = fixture()
    res = record["res"]
    # 上がりと時刻を負に相関させ、時刻の中央値同士の差を使う誤りを検出。
    res["t600"] = np.repeat([38., 35., 36.], [40, 48, 40])[:, None] + np.zeros((1, 4))
    res["T"] = res["t600"] + res["last3"]
    return record, race, rows


class TestDynamicsMetrics(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(dm.rm.sm.om, "_W", WIDTHS))

    def test_last3(self):
        record, race, rows = race_sample()
        # 馬番順と実測の表の行順を逆にし、馬によって異なる予測を与える。
        res = record["res"]
        res["last3"][:, 3] += 2
        res["T"][:, 3] += 2
        score = dm.measure(record, race, rows)
        pred = res["last3"]
        observed = np.array([35., 36., 37., 38.])
        crps = np.abs(pred - observed).mean() - np.abs(pred[:, None, :] - pred[None, :, :]).mean() / 2
        m = score["metrics"]
        self.assertAlmostEqual(m["last3_crps"], crps)
        self.assertEqual((m["last3_bias"], m["last3_mae"], m["coverage_last3"]), (0., .5, 1.))
        self.assertEqual(m["hms_accuracy"], 1.)
        self.assertNotEqual(np.median(res["T"][:, 0]) - np.median(res["t600"][:, 0]), np.median(pred[:, 0]))
        res["T"][7, 3] += 1
        with self.assertRaises(ValueError):
            dm.measure(record, race, rows)

    def sample(self, group):
        window, n, _, _ = dm.GROUPS[group]
        month = 6 if window == "sel" else 9
        codes = [f"2025{month:02d}{i % 16 + 1:02d}{i:08d}" for i in range(n)]
        order = sorted(codes, key=lambda c: dm.rb.ids_hash([c]))
        lock = (window, n, 4 * n, dm.rb.ids_hash(order))
        self.enterContext(patch.dict(dm.GROUPS, {group: lock}))
        row = dm.measure(*race_sample())
        audit = display_summary({c: [dict(count=k, issues=[], rank=i+1) for i, k in enumerate((64, 32, 32))]
                                 for c in codes})
        names = dm.CANDIDATES if window == "sel" else ("sustain",)
        scores, display = {}, {}
        for name in ("base", *reversed(names)):
            metrics = dict(row["metrics"], crps=1., last3_crps=2., last3_mae=2., lead600_mae=1.,
                           length_mae_first=1., length_mae4=1., last3_bias=2.)
            if name != "base":
                metrics.update(crps=.5, last3_crps=1., last3_mae=1., lead600_mae=.5,
                               length_mae_first=.5, length_mae4=.5, last3_bias=.5, coverage_last3=.25)
            scores[name] = {c: dict(row, code=c, metrics=metrics.copy()) for c in codes}
            display[name] = dict(audit, top3=audit["top3"].copy())
        return scores, display

    def test_selection_display_and_ties(self):
        scores, display = self.sample("sel")
        for row in scores["relative"].values():
            row["metrics"]["last3_crps"] = .1
        result = dm.aggregate("sel", scores, display, None)
        self.assertEqual(result["ranking"], ["full", "sustain"])
        self.assertEqual(result["selected"], "full")
        best = result["variants"]["full"]
        self.assertTrue(best["passed"])
        # 選外の relative は毎日1.9秒改善、他案は毎日1秒改善。日ごとの符号を全案で共有する。
        signs = np.random.default_rng(27182).choice([-1, 1], size=(9999, 16)).mean(1)
        expected = (1 + (np.maximum(1.9 * signs, signs) >= 1).sum()) / 10000
        self.assertEqual((best["p"], best["last3_p"]), (.0001, expected))
        self.assertEqual((best["crps_ci95"], best["last3_crps_ci95"]), ([-.5, -.5], [-1., -1.]))
        display["full"]["top3"].update(failed_shapes=1, failed_races=1)
        for row in scores["sustain"].values():
            row["metrics"]["last3_crps"] = 1.1
        result = dm.aggregate("sel", scores, display, None)
        self.assertFalse(result["variants"]["full"]["checks"]["display"])
        self.assertEqual(result["selected"], "sustain")
        # 両案が未達なら上がりCRPSだけで固定し、選外案への変更や未達の削除をしない。
        for row in scores["sustain"].values():
            row["metrics"]["last3_bias"] = -.501
        failed = dm.aggregate("sel", scores, display, None)
        self.assertEqual(failed["selected"], "full")
        self.assertFalse(failed["variants"]["full"]["passed"])

    def test_maximum_over_all_nine(self):
        scores, display = self.sample("sel")
        for row in scores["relative"].values():
            row["metrics"]["last3_crps"] = 20.
        result = dm.aggregate("sel", scores, display, None)
        self.assertGreater(result["variants"]["full"]["last3_p"], .05)
        self.assertEqual(result["variants"]["full"]["p"], .0001)

    def test_known_and_held(self):
        for group in ("known", "held"):
            scores, display = self.sample(group)
            code = next(iter(scores["base"]))
            scores["sustain"][code].update(predicted="S")
            scores["sustain"][code]["metrics"]["hms_accuracy"] = 0.
            result = dm.aggregate(group, scores, display, "sustain")
            self.assertEqual(result["window"], "rep")
            self.assertEqual(result["selected"], "sustain")
            self.assertIsNone(result["ranking"])
            n = result["races"]
            self.assertEqual(n, 87 if group == "held" else 128)
            self.assertAlmostEqual(result["variants"]["sustain"]["metrics"]["hms_accuracy"], 1 - 1/n)
            self.assertAlmostEqual(result["variants"]["sustain"]["hms"]["gap"]["H"], -1/n)
            for invalid in (None, "full", "relative"):
                with self.assertRaises(ValueError):
                    dm.aggregate(group, scores, display, invalid)
            scores["sustain"][code]["pairing"] = "wrong"
            with self.assertRaises(ValueError):
                dm.aggregate(group, scores, display, "sustain")

    def test_candidate_or_race_missing(self):
        scores, display = self.sample("sel")
        with self.assertRaises(ValueError):
            dm.aggregate("sel", scores, display, "full")
        display.pop("curve")
        with self.assertRaises(ValueError):
            dm.aggregate("sel", scores, display, None)
        scores.pop("curve")
        with self.assertRaises(ValueError):
            dm.aggregate("sel", scores, display, None)
        scores, display = self.sample("held")
        scores["base"].pop(next(iter(scores["base"])))
        with self.assertRaises(ValueError):
            dm.aggregate("held", scores, display, "sustain")


if __name__ == "__main__":
    unittest.main()
