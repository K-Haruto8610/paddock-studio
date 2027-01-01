"""学習型移管の採点単体試験。固定済みの実績・保存試行に依存しない。"""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parent)]
    os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = "1"

import numpy as np

import learned_metrics as lm
import learned_score as ls
import learned_stats as st


class Arithmetic(unittest.TestCase):
    def test_crps_all_ordered_pairs_and_signed_residual(self):
        x = np.array([[1., 2.], [1., -3.], [4., 1.], [5., -4.]])
        y = np.array([2., -1.])
        score, error, spread = lm.crps(x, y)
        expected = .5 * np.abs(x[:, None] - x[None, :]).mean(axis=(0, 1))
        np.testing.assert_allclose(error, np.abs(x - y).mean(axis=0))
        np.testing.assert_allclose(spread, expected)
        np.testing.assert_allclose(score, error - expected)
        np.testing.assert_allclose(lm.crps(np.zeros_like(x), y)[0], np.abs(y))
        np.testing.assert_array_equal(lm.crps(x, y)[0], lm.crps(x[::-1], y)[0])
        with self.assertRaises(ValueError):
            lm.crps(x, np.array([1., np.nan]))

    def test_width_boundaries(self):
        x = np.arange(5.)[:, None] + np.zeros((1, 3))
        width, covered = lm.width_cover(x, np.array([1., 3., 3.1]))
        np.testing.assert_array_equal(width, [2., 2., 2.])
        np.testing.assert_array_equal(covered, [True, True, False])
        x = np.arange(4.)[:, None]
        self.assertEqual(lm.width_cover(x, [2.])[0][0], 1.5)

    def test_same_trial_not_product_of_marginals(self):
        f = np.array([[True], [False]])
        start = np.array([True])
        joint, flip, p, _ = lm.joint_loss(f, f, start, start)
        self.assertEqual((joint[0], flip[0], p[0]), (.5, 0., 0.))
        joint, flip, p, _ = lm.joint_loss(f, ~f, start, start)
        self.assertEqual((joint[0], flip[0], p[0]), (1.5, 1., 1.))
        certain = np.ones((3, 1), bool)
        self.assertEqual(lm.joint_loss(certain, certain, ~start, ~start)[0][0], 2.)

    def test_reliability_inclusive_final_edge(self):
        q = np.array([0., .0999, .1, .8999, .9, 1.])
        result = lm.reliability(q, q >= .9)
        self.assertEqual([x["count"] for x in result], [2, 1, 0, 0, 0, 0, 0, 0, 1, 2])
        self.assertEqual(result[-1]["sum_actual"], 2)
        with self.assertRaises(ValueError):
            lm.reliability(np.array([1.01]), np.array([False]))

    def test_two_pace_definitions(self):
        x = np.array([1.9, 2., 2.1, 3., 3.1])
        np.testing.assert_array_equal(lm.pace(x, [2., 3.]), ["H", "H", "M", "S", "S"])
        np.testing.assert_array_equal(lm.cell_column(x, [2., 3.]), [0, 1, 1, 1, 2])

    def test_signed_gaps_and_slope(self):
        t = np.array([31., 32., 33.])
        last = np.array([37., 36., 35.])
        i, j = np.triu_indices(3, 1)
        a, b, c = lm.signed_gaps(t, last, t + last, i, j)
        np.testing.assert_array_equal(a, [-1., -2., -1.])
        np.testing.assert_array_equal(b, -a)
        np.testing.assert_array_equal(c, np.zeros(3))
        self.assertEqual(lm.slope(t), 1.)
        self.assertEqual(lm.slope(t[::-1]), -1.)
        with self.assertRaises(ValueError):
            lm.signed_gaps(t, last, np.array([68., 68., 67.]), i, j)

    def test_tau_a_ties_and_first_error(self):
        i, j = np.triu_indices(3, 1)
        actual = np.array([1, 2, 2])
        self.assertAlmostEqual(lm.tau_a(np.array([2, 2, 3]), actual, i, j), 1 / 3)
        gap = np.array([[.5, -.4, .1, -.5], [np.nan, -.5, 0, .7], [np.nan, 0., 0., 0.]])
        times = lm.first_error(gap)
        self.assertEqual((times["end200"], times["end400"], times["none"], times["missing"]), (2, 1, 1, 0))
        gap[0, 0] = .49
        self.assertEqual(lm.first_error(gap)["missing"], 1)

    def test_cell_smoothing_and_shared_lead(self):
        n = 4
        k = st.K
        t = np.tile(np.arange(n), (k, 1))
        counts = np.zeros((n, 3), int)
        counts[0, 1] = k
        reps = np.full_like(counts, -1)
        reps[0, 1] = 0
        top = np.full((n, 3, n), np.nan)
        top[0, 1] = [1., 1., 1., 0.]
        record = dict(counts=counts, ids=np.ones(k, int), prob=counts / k, representatives=reps, top3=top)
        args = t, t, np.full(k, 35.), 36., np.array([True, True, False, False]), [35., 36.]
        score, totals = lm.score_cells(record, *args)
        logloss = -np.log((np.array([k, 0]) + 1 / 12) / (k + 1)).mean()
        self.assertAlmostEqual(score, logloss)
        self.assertEqual(totals, dict(total=12, filled=1, empty=11, representatives=1, trials=k))
        reps[-1, -1] = 10
        with self.assertRaises(ValueError):
            lm.score_cells(record, *args)
        reps[-1, -1] = -1
        top[-1, -1] = 0.
        with self.assertRaises(ValueError):
            lm.score_cells(record, *args)


class Sampling(unittest.TestCase):
    def test_resampling_days_with_all_races(self):
        # 45日が2戦ずつ、最後だけ4戦。抽出日の等重み平均にはならない。
        codes = [f"{day:08d}{race:08d}" for day in range(46) for race in range(4 if day == 45 else 2)]
        weights = st.bootstrap(codes)
        draws = np.random.default_rng(42).integers(46, size=(10000, 46))
        n = (draws == 45).sum(axis=1)
        np.testing.assert_array_equal(weights[:, -4:].sum(axis=1), 4 * n)
        np.testing.assert_array_equal(weights.sum(axis=1), 2 * (46 + n))
        np.testing.assert_array_equal(weights[:, 1], weights[:, 0])
        with self.assertRaises(ValueError):
            st.bootstrap(codes[:-1])

    def test_abs_after_average_and_paired_interval(self):
        weights = np.array([[1., 1.], [0., 2.], [2., 0.]])
        values = np.array([[1., -.5, .75], [-1., -.5, .25]])
        ci = st.intervals(weights, values, st.ARMS[2], True)
        np.testing.assert_allclose(ci["A"], [.05, 1.])
        np.testing.assert_allclose(ci["C-A"], np.quantile([.5, -.75, -.25], [.025, .975]))
        rows = [[dict(horses=3, rows=0, pairs=0, value=dict(zip(st.ARMS[2], v))) for _ in st.SEEDS]
                for v in values]
        result = st.aggregate_metric(2, "bias", "all", rows, weights)
        self.assertEqual(result["value"], {"A": 0., "B": .5, "C": .5})
        self.assertEqual(result["delta"]["C-A"], .5)

    def test_series_then_race_and_empty_groups(self):
        rows = [[dict(horses=4, rows=10, pairs=0, value={"B": float(j + 1), "C": 1.})
                 for j in range(4)]]
        out = st.aggregate_metric(1, "crps", "all", rows, np.ones((3, 1)))
        self.assertEqual(out["value"], {"B": 2.5, "C": 1.})
        self.assertEqual(out["series"]["43"]["delta"]["C-B"], -1.)
        self.assertAlmostEqual(out["gain"]["C-B"], .6)
        self.assertEqual((out["races"], out["horses"], out["rows"]), (1, 4, 10))
        empty = st.aggregate_metric(1, "crps", "middle", [], np.ones((3, 1)))
        self.assertEqual(empty["races"], 0)
        self.assertIsNone(empty["value"]["C"])
        self.assertIsNone(empty["delta"]["C-B"])
        rows[0][1]["rows"] -= 1
        with self.assertRaises(ValueError):
            st.aggregate_metric(1, "crps", "all", rows, np.ones((3, 1)))

    def test_gate_order(self):
        x = {"crps": {"all": dict(gain={"C-B": .01}, ci={"C-B": [-.1, -.001]})}}
        self.assertEqual(st.decision(1, x, True)["verdict"], "advance")
        x["crps"]["all"]["ci"]["C-B"][1] = 0.
        self.assertEqual(st.decision(1, x, True)["verdict"], "hold")
        x["crps"]["all"]["gain"]["C-B"] = .009999
        self.assertEqual(st.decision(1, x, True)["verdict"], "reject")
        x["crps"]["all"]["gain"]["C-B"] = None
        with self.assertRaises(ValueError):
            st.decision(1, x, True)
        self.assertEqual(st.decision(2, {}, False), dict(verdict="diagnostic", point={}, interval={}))

    def test_all_joint_limits(self):
        metrics = {}
        for key in st.THROUGH_CI:
            keys = [f"{a}-{b}" for a, b in st.contrasts(st.columns(2, key))]
            cap = {"tau_first": -.01, "tau_fourth": -.01, "length_first_mae": .5,
                   "length_fourth_mae": .5, "early_mae": .05, "cell_log": .05,
                   "last_crps": .01, "pass_crps": .01, "joint": -.01}.get(key, 0.)
            metrics[key] = {"all": dict(gain=dict.fromkeys(keys, .01), delta=dict.fromkeys(keys, cap),
                                        ci={k: [-.1, -.01] for k in keys}, value={"C": .02})}
        metrics["pass_crps"]["all"]["delta"]["C-zero"] = -.0001
        result = st.decision(2, metrics, True)
        self.assertEqual(result["verdict"], "advance")
        self.assertEqual((len(result["point"]), len(result["interval"])), (24, 3))
        metrics["joint"]["all"]["ci"]["C-A"][1] = 0
        self.assertEqual(st.decision(2, metrics, True)["verdict"], "hold")
        for name, contrast, bad in (("joint", "C-copy", 0.), ("pass_crps", "C-zero", 0.),
                                    ("flip", "C-copy", .0001), ("tau_fourth", "C-B", -.01001),
                                    ("last_crps", "C-A", .01001)):
            d = metrics[name]["all"]["delta"]
            old, d[contrast] = d[contrast], bad
            self.assertEqual(st.decision(2, metrics, True)["verdict"], "reject")
            d[contrast] = old
        metrics["bias"]["all"]["value"]["C"] = .02001
        self.assertFalse(st.decision(2, metrics, True)["point"]["bias.C"])


class RaceDetails(unittest.TestCase):
    def setUp(self):
        self.k = st.K
        self.n = 4
        self.m = 6
        self.obs = dict(lap=np.full((6, 4), 12.), position=np.tile([-1, 2, 0, 1], (6, 1)),
                        distance=np.full((6, 4), 200.))
        self.obs["lap"][-3:, -1] = np.nan
        self.args = (self.obs, [1, 3, 7, 8], ["a", "b", "c", "d"], [0, 2, 3, 8],
                     [True, False, True, False], 1, 3)

    def test_conditional_not_flattened(self):
        score = lm.Race(1, *self.args)
        rank = np.ones((5, 4))
        rank[-2:, -1] = np.nan
        affected = np.broadcast_to(np.isnan(rank).any(axis=1, keepdims=True), rank.shape)
        b = np.full((self.k, 5, 4), 12.)
        b[:, :, -1] = 16.
        b[:, -2:, -1] = np.nan
        prediction = dict(rank=rank, affected=affected, B=b, C=b.copy())
        score.conditional(prediction)
        record = score.record()
        groups = record["metrics"]["crps"]
        self.assertEqual(record["counts"]["rows"], 17)
        self.assertEqual(record["counts"]["affected"], 6)
        self.assertEqual(groups["all"]["value"]["C"], 1.)
        self.assertEqual(groups["clean"]["rows"], 11)
        self.assertNotIn("ahead1", groups)
        self.assertNotIn("middle", groups)
        self.assertIsNone(record["detail"]["crps"]["B"][-1][-1])
        self.assertIsNone(record["detail"]["crps"]["B"][0][0])
        json.dumps(record, allow_nan=False)
        prediction["B"][0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            lm.Race(1, *self.args).conditional(prediction)

    def test_context_errors(self):
        self.obs["lap"][1, -1] = np.nan
        with self.assertRaises(ValueError):
            lm.Race(1, *self.args)
        self.obs["lap"][1, -1] = 12.
        bad = dict(rank=np.ones((5, 4)), affected=np.zeros((5, 4), bool))
        with self.assertRaises(ValueError):
            lm.Race(1, *self.args).conditional(bad)

    def test_full_race_and_copy(self):
        score = lm.Race(2, *self.args)
        k, n, m = self.k, self.n, self.m
        shape = (k, m, n)
        times = np.cumsum(np.full(shape, 12.), axis=1)
        lead = times.min(axis=2)
        pred = np.tile([15., 15., 16., 17.], (k, 1))
        fourth = 60. + np.tile([2., 1., 0., 3.], (k, 1))
        nums = np.array([1, 3, 7, 8])
        orders = [np.arange(n), np.array([2, 1, 0, 3])]
        actual = dict(lead=lead[0], early=36., at600=np.full(n, 36.), last=np.full(n, 36.),
                      goal=np.full(n, 72.), fin=np.array([1, 2, 3, 3]), fig=np.array([9., 8., 7., 7.]),
                      first=3, corners={3: "c3", 4: "c4"}, orders=orders, clear=np.arange(6) != 0,
                      leaders=np.array([True, False, False, False]), lengths={3: 1., 4: 1.})
        card = dict(std600=36., cuts=(35., 37.), scale={"bands": [-.2, .2]})
        res = dict(code="test", nums=nums, horses=["a", "b", "c", "d"], D=1200, K=k,
                   marks=np.arange(1, m + 1) * 200, lead=lead, lead600=lead[:, 2], T=times[:, -1],
                   t600=times[:, -4], last3=times[:, -1] - times[:, -4], P=lead[:, 2] - 36.,
                   points=[("start", 0), ("c3", 250), ("c4", 1000)],
                   gap={"c3": pred - 15., "c4": fourth - 60.})
        counts = np.zeros((n, 3), int)
        counts[0, 1] = k
        reps = np.full_like(counts, -1)
        reps[0, 1] = 0
        top = np.full((n, 3, n), np.nan)
        top[0, 1] = [1., 1., 1., 0.]
        record = dict(code="test", seed=42, res=res, times=times, finish_order=np.tile(np.arange(n), (k, 1)),
                      point_times={"c3": pred, "c4": fourth}, counts=counts, representatives=reps, top3=top,
                      prob=counts / k, ids=np.ones(k, int), lanes=np.zeros(shape), distance=np.full(shape, 200.),
                      **card, **{key: np.zeros(shape) for key in st.BURDEN})
        # この試験だけ隊列長の変換と代表選択を固定。#58 の関数との照合は全件の独立検査で行う。
        mock = SimpleNamespace(ce=SimpleNamespace(l80_lengths=lambda x, c, pos: np.ones(len(x))),
                               sm=SimpleNamespace(corner_of=lambda r: actual["corners"], medoid=lambda r: 0),
                               rb=SimpleNamespace(subset=lambda r, ix: r))
        with patch.dict(sys.modules, {"learned_env": mock}):
            for arm in st.ARMS[2]:
                ls.through(score, dict(record, arm=arm), card, "test", 42, arm, actual, self.obs)
            bad = dict(record, arm="A", seed=41)
            with self.assertRaises(ValueError):
                ls.through(score, bad, card, "test", 42, "A", actual, self.obs)
        result = score.record()
        v = result["metrics"]
        self.assertEqual(v["joint"]["all"]["value"]["C"], 0.)
        self.assertEqual(v["joint"]["all"]["value"]["copy"], 1.)
        self.assertEqual(v["joint"]["clear"]["pairs"], 5)
        self.assertEqual(v["crps"]["all"]["rows"], 21)
        self.assertEqual(v["lap_mae"]["end1200"]["rows"], 3)
        self.assertEqual(v["lane_in"]["end1200"]["rows"], 4)
        self.assertEqual(v["distance_mae"]["end1200"]["rows"], 4)
        self.assertEqual(v["accel_mae"]["all"]["horses"], 3)
        self.assertEqual(v["last_cover"]["all"]["horses"], 4)
        self.assertEqual(result["counts"]["first_error"]["C"]["missing"], 1)
        self.assertEqual(result["counts"]["first_error"]["C"]["none"], 3)
        self.assertEqual(result["counts"]["correct"]["C"]["both"], 6 * k)
        self.assertEqual(result["counts"]["cells"]["A"]["empty"], 11)
        for name in v:
            for cell in v[name].values():
                self.assertEqual(set(cell["value"]), set(st.columns(2, name)))
        json.dumps(result, allow_nan=False)

    def test_no_unique_winner(self):
        score = lm.Race(2, *self.args)
        with self.assertRaises(ValueError):
            score.finish("C", np.tile(np.arange(4), (self.k, 1)), np.array([1, 1, 3, 4]), np.arange(4.))

    def test_unconfirmed_audit_stops_stage2(self):
        staged = dict(stage=1, verdict="advance")
        files = {"stage1.json": staged, "audit1.json": {"ok": False}}
        mock = SimpleNamespace(read_json=lambda out, name: files[name], load_trial=None)
        with patch.dict(sys.modules, {"learned_check": mock}):
            with self.assertRaisesRegex(ValueError, "独立照合"):
                ls.stage2(None, None, None, None, None, None, staged)


if __name__ == "__main__":
    unittest.main()
