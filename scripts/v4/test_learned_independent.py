"""登録版の独立再計算用の人工例。実際の入力・保存先を参照しない。"""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"

from learned_audit_common import Evidence, K, SEEDS, crps, quantiles
from learned_audit_table import aggregate, day_weights, decide, interval_metrics, race_row
import numpy as np


class TestAuditStatistics(unittest.TestCase):
    def test_empirical_crps_both_terms(self):
        # K² 通りを直接列挙。重複と符号の混在を含む。
        x = np.array([[1., 2.], [1., -2.], [2., -2.], [4., 1.]])
        y = np.array([3., -1.])
        observed = np.abs(x - y).mean(0)
        spread = .5 * np.abs(x[None] - x[:, None]).mean((0, 1))
        np.testing.assert_allclose(crps(x, y), [observed, spread, observed - spread])
        np.testing.assert_allclose(quantiles(np.array([0., 8., 4.]), [.125, .625]), [1., 5.])

    def test_null_and_discrete_comparison(self):
        ev = Evidence()
        ev.equal("obs", np.array([np.nan, 0.]), [None, 1.e-10])
        self.assertEqual(ev.maxima["obs"], 1.e-10)
        for expected, saved in ((True, 1), ({"x": 1}, {"x": 1, "y": None}),
                                (np.array([np.nan]), [0.]), (np.array([1]), [2]),
                                (np.array([0.]), [1.1e-10]), (0., float("inf"))):
            with self.assertRaises(ValueError):
                ev.equal("bad", expected, saved)

    def test_day_bootstrap_weights(self):
        dates = [f"{d:08d}" for d in range(46) for _ in range(2)] + ["00000000", "00000003"]
        weights = day_weights(dates)
        np.testing.assert_allclose(weights.sum(1), 1.)
        days = np.random.default_rng(42).integers(46, size=(10000, 46))
        for j in (0, 187, 9999):
            # 各日内の戦を重複込みで並べ直し、抽出後の戦平均を確認。
            rows = [i for d in days[j] for i, stamp in enumerate(dates) if int(stamp) == d]
            self.assertAlmostEqual(weights[j] @ np.arange(94), np.mean(rows))

    def test_bias_is_absolute_after_averaging(self):
        def series(gap):
            score = dict(horses=7, pairs=0, rows=0, value={"A": .2, "B": -.1, "C": gap})
            return {str(s): dict(metrics=dict(bias=dict(all=score))) for s in SEEDS}
        weights = np.array([[.5, .5], [1., 0.]])
        out = aggregate({"a": series(.3), "b": series(-.3)}, 2, "bias", "all", weights)
        self.assertEqual(out["value"]["C"], 0.)
        self.assertAlmostEqual(out["delta"]["C-B"], -.1)
        np.testing.assert_allclose(out["ci"]["C"], [.0075, .2925])
        self.assertEqual(out["horses"], 14)

    def test_decision_order_and_bounds(self):
        first = {"crps": {"all": {"gain": {"C-B": .01}, "ci": {"C-B": [-.1, 0.]}}}}
        self.assertEqual(decide(first, 1, True)[2], "hold")
        first["crps"]["all"]["gain"]["C-B"] = .009999
        self.assertEqual(decide(first, 1, True)[2], "reject")
        self.assertEqual(decide({}, 2, False), ({}, {}, "diagnostic"))
        limits = dict(joint=-.01, flip=0., length_first_mae=.5, length_fourth_mae=.5, pass_crps=.01,
                      last_crps=.01, early_mae=.05, cell_log=.05, tau_first=-.01, tau_fourth=-.01)
        second = {k: {"all": {"delta": {"C-A": v, "C-B": v}}} for k, v in limits.items()}
        second["bias"] = {"all": {"value": {"C": .02}}}
        second["joint"]["all"].update(gain={"C-A": .01, "C-B": .01},
                                        ci={"C-A": [-1., -.001], "C-B": [-1., -.001]})
        second["joint"]["all"]["delta"]["C-copy"] = -.001
        second["flip"]["all"]["delta"]["C-copy"] = 0.
        second["pass_crps"]["all"]["delta"]["C-zero"] = -.002
        second["pass_crps"]["all"]["ci"] = {"C-zero": [-1., -.001]}
        point, ci, verdict = decide(second, 2, True)
        self.assertEqual((len(point), len(ci), verdict), (24, 3, "advance"))
        second["pass_crps"]["all"]["delta"]["C-zero"] = 0.
        self.assertEqual(decide(second, 2, True)[2], "reject")

    def test_horses_have_equal_weight_even_with_missing_tail(self):
        a = example()
        a.lap[-3:, 0] = np.nan
        row = race_row(a, 1)
        x = np.full((K, 5, 4), 12.)
        x[:, :, 0] += 1
        affected = np.zeros((5, 4), bool)
        affected[-2:] = True
        rank = np.ones((5, 4))
        rank[-2:, 0] = np.nan
        interval_metrics(row, a, {"B": x, "C": x}, rank, affected)
        self.assertAlmostEqual(row["metrics"]["crps"]["all"]["value"]["C"], .25)
        self.assertEqual((row["counts"]["rows"], row["counts"]["affected"]), (17, 6))
        self.assertEqual(row["metrics"]["crps"]["affected"]["value"]["C"], 0.)


def example():
    def series(x):
        return SimpleNamespace(to_numpy=lambda *args: np.array(x, float))
    return SimpleNamespace(n=4, m=6, nums=[1, 2, 3, 5], horses=["a", "b", "c", "d"],
                           r=SimpleNamespace(surface=0), f=SimpleNamespace(n_obs=series([0, 2, 3, 4]),
                           fig_pre_ctx=series([3, 2, 1, 0])), seen=np.array([True, False, True, True]),
                           first=1, lap=np.full((6, 4), 12.), static=np.zeros((4, 14)),
                           step=np.full(6, 12.), std=np.arange(1, 7) * 12.)


class TestAuditRecords(unittest.TestCase):
    def test_observation_counts_come_from_card_without_changing_s0(self):
        from learned_audit_fit import FIELDS, regression_columns
        import pandas as pd

        f = pd.DataFrame({k: [1., 2., 3.] for k in FIELDS})
        f["n_obs"] = [0, 6, 2]
        pre = f.drop(columns=["n_obs"])
        pre["rating_pre"] = [2.5, 2., 3.]  # P11 適用後の値を保つ。
        x = regression_columns(f, pre)
        np.testing.assert_array_equal(x[:, FIELDS.index("n_obs")], [0., 6., 2.])
        np.testing.assert_array_equal(x[:, FIELDS.index("rating_pre")], [2.5, 2., 3.])
        self.assertNotIn("n_obs", pre)
        with self.assertRaises(KeyError):
            regression_columns(f.drop(columns=["n_obs"]), pre)
        with self.assertRaises(ValueError):
            regression_columns(f.iloc[::-1], pre)

    def test_initial_and_fourth_corners_must_be_distinct(self):
        from learned_audit_source import first_observed
        self.assertEqual(first_observed([3, 4], {3: "c3", 4: "c4"},
                                        [("start", 0), ("c3", 400), ("c4", 800)]), 3)
        with self.assertRaises(ValueError):
            first_observed([3, 4], {3: "c3+c4", 4: "c3+c4"}, [("start", 0), ("c3+c4", 600)])

    def test_widths_match_the_saved_schema(self):
        from learned_audit_source import check_widths
        from learned_env import sm
        saved = {i: dict(zip(sm.om.SEPS, (0., .1, .2, .3, .4), strict=True)) for i in range(1, 5)}
        schema = dict(transitions_meta=dict(fit_end="20250601", widths={
            str(i): dict(seconds=dict(row)) for i, row in saved.items()}))
        check_widths(schema, saved)
        saved[4]["-"] += .01
        with self.assertRaises(ValueError):
            check_widths(schema, saved)

    def test_conditional_identity_includes_the_start_before_missing_teacher(self):
        from learned_audit_fit import conditional_identity
        a = example()
        a.code = "2026070100000000"
        positions = np.ones((5, a.n))
        positions[-2:, 0] = np.nan
        stored = {key: np.zeros((K, 5, a.n)) for key in ("B", "C")}
        first = conditional_identity(a, 42, positions, stored)
        self.assertNotEqual(first["sha256"]["B"], first["sha256"]["C"])
        stored["C"][1, 2, 0] = 12.
        revised = conditional_identity(a, 42, positions, stored)
        self.assertNotEqual(first["sha256"]["C"], revised["sha256"]["C"])
        self.assertEqual(first["rows_sha256"], revised["rows_sha256"])
        positions[2, 0] = np.nan
        self.assertNotEqual(first["rows_sha256"], conditional_identity(a, 42, positions, stored)["rows_sha256"])

    def test_start_bytes_and_continuous_tolerance_are_separate(self):
        from learned_audit_fit import start_key, START_FIELDS
        from learned_audit_trials import check_start
        a = example()
        a.code = "2026070100000000"
        a.r = SimpleNamespace(to_dict=lambda: dict(distance=1200))
        a.f = SimpleNamespace(to_dict=lambda kind: dict(horse=a.horses))
        values = tuple(np.array([float(i)]) for i, _ in enumerate(START_FIELDS))
        expected = tuple(x + 5.e-11 for x in values)
        key = start_key(a, 42, values)
        trials = {arm: dict(start_key=key, start_values=values, times=np.full((K, 1, 4), 12.))
                  for arm in ("B", "C")}
        trials["C"]["times"][0, 0, 1] = 12.1  # 最早ではない通過時刻は同一でなくてよい。
        check_start(a, 42, trials, expected, Evidence())
        trials["C"]["times"][1, 0, 2] -= .01
        with self.assertRaises(ValueError):
            check_start(a, 42, trials, expected, Evidence())
        trials["C"]["times"][1, 0, 2] = 12.
        with self.assertRaises(ValueError):
            check_start(a, 42, trials, tuple(x + 2.e-10 for x in values), Evidence())
        trials["C"]["start_key"] = start_key(a, 42, expected)
        with self.assertRaises(ValueError):
            check_start(a, 42, trials, expected, Evidence())

    def test_reference_medoid_reduction(self):
        from learned_env import sm
        from learned_audit_trials import ranks_for_medoid
        # 2本は数学上同距離。丸め後の #58 の番号を要求する。
        for n in (4, 12, 18):
            x = np.arange(n, dtype=float)
            gaps = {"c1": np.stack((x, x[::-1])), "c4": np.stack((np.roll(x, 2), x))}
            block = np.stack([ranks_for_medoid(v) for v in gaps.values()])
            costs = np.square(block - block.mean(1, keepdims=True)).sum(axis=(0, 2))
            self.assertEqual(int(np.argmin(costs)), sm.medoid({"gap": gaps}))

    def test_simultaneous_group_and_hidden_finish(self):
        from learned_audit_fit import observed
        a = example()
        a.lap[:2] = [[12., 12.1, 12.1, 12.2], [11.9, 11.8, 12., 11.9]]
        a.lap[2:, 0] = np.nan
        s = observed(a)
        np.testing.assert_equal(s.rank[0, 1], [1, 1, 3, 3])
        np.testing.assert_equal(s.peers[0, 1, 2], [True, True, False, False])
        np.testing.assert_allclose(s.x[6, -2:], [.2, .15])
        self.assertTrue(np.isnan(s.rank[0, 2, 0]))
        a.lap[2:] = 14.
        np.testing.assert_equal(observed(a).x[:8], s.x[:8])

    def test_pair_copy_and_reliability(self):
        from learned_audit_result import paired_loss, reliability, slope, first_error
        actual = np.array([True, False])
        early = np.array([[True, False], [True, True]])
        late = np.array([[False, False], [True, True]])
        joint, flip, q, z = paired_loss(early, late, actual, actual)
        np.testing.assert_equal(joint, [.5, .5])
        np.testing.assert_equal(flip, [.25, 0.])
        self.assertEqual(reliability(q, z)[5]["count"], 1)
        bands = reliability(np.array([.1, .9, 1.]), np.array([True, False, True]))
        self.assertEqual([b["count"] for b in bands], [0, 1, 0, 0, 0, 0, 0, 0, 0, 2])
        self.assertAlmostEqual(slope(np.array([1., 1.02, 1.04])), .02)
        e = first_error(np.array([[.5, 0., 0.], [np.nan, np.nan, .1]]))
        self.assertEqual((e["end200"], e["missing"], e["none"]), (1, 1, 1))

    def test_full_diagnostics_on_one_trial_pattern(self):
        from learned_env import sm
        from learned_audit_result import race2
        from learned_audit_source import official_early
        from learned_audit_trials import cells, membership
        np.testing.assert_equal(cells(np.zeros(4, int), np.array([35, 36, 38, 39]), [36, 38]),
                                [0, 1, 1, 2])
        a = example()
        a.corners = {1: "c1", 4: "c4"}
        a.template = {"points": [("start", 0), ("c1", 400), ("c4", 800), ("goal", 1200)]}
        a.card = {"cuts": [36., 38.], "scale": {"bands": [-.35, 0.]}}
        a.lead = a.std.copy()
        a.lead[2] = np.nextafter(36., 0.)  # 先頭累積のみ境界のごく下。公式前半は下端ちょうど。
        a.early3 = official_early(a.lead, 36.)
        with self.assertRaises(ValueError):
            official_early(a.lead, 36.1)
        a.orders = {1: np.arange(4), 4: np.arange(4)}
        a.groups = {1: np.arange(4), 4: np.array([0, 0, 2, 3])}
        cnt = np.zeros((4, 5))
        cnt[:, 1] = np.arange(4)
        a.symbols = {1: cnt, 4: cnt}
        a.position, a.distance = np.zeros((6, 4)), np.full((6, 4), 200.)
        a.fin = np.array([1., 2., 3., 3.])
        a.goal = np.full(4, 72.)
        a.passage = a.last = np.full(4, 36.)
        times = np.tile(a.std[None, :, None], (K, 1, 4))
        point_times = dict(c1=times[:, 1], c4=times[:, 3], goal=times[:, 5])
        top3 = np.full((4, 3, 4), np.nan)
        top3[0, 1] = [1., 1., 1., 0.]
        reps, counts = np.full((4, 3), -1), np.zeros((4, 3), int)
        reps[0, 1], counts[0, 1] = 0, K
        r = dict(times=times, lanes=np.zeros_like(times, int), distance=np.full_like(times, 200.),
                 point_times=point_times, top3=top3, ids=np.ones(K, int), counts=counts, prob=counts / K,
                 representatives=reps, brake=np.zeros_like(times), denied=np.zeros_like(times),
                 brake_m=np.zeros_like(times), outside_m=np.zeros_like(times))
        b = {"widths": {c: dict(zip(sm.om.SEPS, np.arange(5), strict=True)) for c in (1, 4)}}
        row = race2(a, dict(A=r, B=r, C=r), b, Evidence())
        self.assertEqual(row["metrics"]["joint"]["clear"]["pairs"], 5)
        self.assertEqual(row["metrics"]["joint"]["all"]["value"]["copy"], 0.)
        self.assertEqual(row["counts"]["correct"]["A"]["both"], 6 * K)
        self.assertEqual(row["counts"]["first_error"]["B"]["none"], 4)
        self.assertEqual(row["metrics"]["early_mae"]["all"]["value"]["B"], 0.)
        self.assertEqual(row["metrics"]["slow_actual"]["all"]["value"]["obs"], 1.)
        self.assertGreater(row["metrics"]["lead_gap"]["end600"]["value"]["A"], 0.)
        self.assertAlmostEqual(row["metrics"]["cell_log"]["all"]["value"]["C"],
                               -np.log((K + 1 / 12) / (K + 1)))
        reps[0, 1] = 1
        with self.assertRaises(ValueError):
            membership(a, r, Evidence())

    def test_no_second_stage_before_match(self):
        import learned_independent as v
        with patch.object(v, "read_json", return_value={"ok": False}), patch.object(v, "_inputs") as inputs:
            with self.assertRaises(ValueError):
                v.audit2(None, None)
            inputs.assert_not_called()


if __name__ == "__main__":
    unittest.main()
