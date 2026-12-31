"""研究用の係数切替と表示診断を架空入力だけで検査する。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/v4"))
import recalibration_fit as fit
from test_interaction import CODE, fixture
import numpy as np


class Recalibration(unittest.TestCase):
    def test_switch_restore_identity(self):
        sim, field = fixture(1600)
        sim.m2_k, sim.pace.late["d2"] = .23, -.27
        original = (fit.sm.Motion.step, fit.sm.Sim.simulate)
        other, _ = fixture(1600)
        def run():
            rng = np.random.default_rng([42, int(CODE)])
            result = sim.simulate(CODE, K=16, field=field, rng=rng)
            return result, rng.bit_generator.state

        expected, state = run()
        base = fit.coefficients(sim, "base")
        self.assertEqual(base, dict(urge=1.8, reserve=1.4, m2_k=.23, d2=-.27))
        for i, variant in enumerate((*fit.rm.CANDIDATES, "base")):
            fit.configure(sim, variant)
            c = fit.coefficients(sim, variant)
            diff = [key for key in base if base[key] != c[key]]
            self.assertEqual(diff, [] if i == 8 else [fit.KEYS[i // 2]])
            for key in diff:
                self.assertAlmostEqual(c[key] / base[key], (.5, 1.5)[i % 2])
            self.assertEqual(c["m2_k"], sim.m2_k)
            self.assertEqual(c["d2"], sim.pace.late["d2"])
            scope = sim.simulate.__func__.__globals__
            self.assertEqual(scope["RC_URGE"], c["urge"])
            self.assertEqual(scope["Motion"].step.__globals__["RC_RESERVE"], c["reserve"])
            actual, rng_state = run()
            self.assertEqual(state, rng_state)
            self.assertEqual(original, (fit.sm.Motion.step, fit.sm.Sim.simulate))
            self.assertIs(other.simulate.__func__, original[1])
            if variant != "base":
                self.assertFalse(np.array_equal(expected["T"], actual["T"]))
                continue
            for key in ("P", "T", "lead", "lead600", "last3", "t600"):
                np.testing.assert_array_equal(expected[key], actual[key])
            for key in ("gap", "mark_gap", "lane", "motion"):
                for k in expected[key]:
                    np.testing.assert_array_equal(expected[key][k], actual[key][k])

    def test_invalid_switch(self):
        sim, _ = fixture(1600)
        with self.assertRaises(ValueError):
            fit.configure(sim, "d225")
        with patch.object(fit.inspect, "getsource", return_value="invalid"):
            with self.assertRaises(ValueError):
                fit._method(fit.sm.Motion.step, "a", "b")
        sim, _ = fixture(1600)
        sim.m2_k = float("nan")
        with self.assertRaises(ValueError):
            fit.coefficients(sim, "m205")

    def test_display_intersection(self):
        def row(rank, empty, values):
            return dict(rank=rank, count=0 if empty else 1, sample=None if empty else 7,
                        issues=[dict(key="corner_gap", raw=v) for v in values])
        rows = dict(a=[row(1, False, [61., 62.]), row(2, False, []), row(3, True, [])],
                    b=[row(1, False, []), row(2, False, []), row(3, False, []), row(4, False, [68.])])
        summary = fit.display_summary(rows)
        all_shapes, top = summary["all"], summary["top3"]
        self.assertEqual((all_shapes["shapes"], all_shapes["empty_shapes"], all_shapes["range_races"]), (6, 0, 2))
        self.assertEqual((top["shapes"], top["empty_shapes"], top["range_shapes"]), (6, 1, 1))
        self.assertEqual((top["empty_races"], top["range_races"], top["failed_races"]), (1, 1, 1))
        self.assertEqual(top["failed_shapes"], 2)
        self.assertEqual(top["reasons"]["corner_gap"], dict(count=2, min=61., max=62.))
        self.assertEqual(top["reasons"]["pace"], dict(count=0, min=None, max=None))
        rows["a"][2]["sample"] = 42
        with self.assertRaises(ValueError):
            fit.display_summary(rows)


if __name__ == "__main__":
    unittest.main()
