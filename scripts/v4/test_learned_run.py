"""固定版で実行する、実際の競走や学習物を必要としない走行の機能検査。"""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from learned_env import sm
import numpy as np
import pandas as pd
import learned_motion as motion
import learned_run as run


def scene(rows):
    x, lane, v = np.asarray(rows, dtype=float).T[:, None, :]
    return motion.State(x, lane.astype(int), v, v.copy(), np.ones_like(v))


def tick(state, column):
    q = state.prev.copy()
    if column is not None:
        q[:, column] += 1.
    return motion.step(state, np.arange(1, q.shape[1] + 1), 1200., q, np.zeros_like(q))


def equal(a, b):
    np.testing.assert_allclose(a, b, rtol=0., atol=1e-10, equal_nan=False)


class TestMotion(unittest.TestCase):
    def test_lane_denied_by_nearby_acceleration(self):
        state = scene([(500, 0, 15), (503, 0, 15), (500, 2, 15)])
        normal, e = tick(state, None)
        changed, v = tick(state, 0)
        self.assertEqual(normal.lane[0, 2], 1)
        self.assertEqual(changed.lane[0, 2], 2)
        self.assertEqual(e["denied"][0, 2], -1)
        self.assertEqual(v["denied"][0, 2], 0)
        self.assertEqual(v["wanted"][0, 2], 1)

    def test_chain_and_far_control(self):
        state = scene([(500, 0, 15), (497.8, 0, 17), (495.6, 0, 17), (497.8, 1, 17), (250, 0, 15)])
        base, normal = tick(state, None)
        changed, near = tick(state, 0)
        distant, far = tick(state, 4)
        equal(base.prev[0, 1:3], [15., 15.])
        equal(changed.prev[0, 1:3], [16., 16.])
        for ev in (normal, near):
            np.testing.assert_array_equal(ev["brake"][0, 1:3], [0, 1])
        np.testing.assert_array_equal(normal["wanted"][:, :4], far["wanted"][:, :4])
        np.testing.assert_array_equal(base.lane[:, :4], distant.lane[:, :4])
        for a, b in zip(base, distant, strict=True):
            equal(a[:, :4], b[:, :4])
        self.assertGreater(distant.v[0, 4] - base.v[0, 4], 1e-10)

    def test_ratio_and_reserve(self):
        remaining, cap = [], []
        for ratio in (1., 1.05):
            s = scene([(200, 0, 16)])
            s = s._replace(v=s.v * ratio)
            r = np.array([[ratio]])
            clock = length = 0.
            for _ in range(13):
                nxt, ev = motion.advance(s, np.array([1]), 400., np.array([[16.]]), s.lane, r)
                delta = float(nxt.x[0, 0] - s.x[0, 0])
                clock += delta / ev["advance"][0, 0]
                length += ratio * delta
                s = nxt
            equal([s.x[0, 0], clock, length], [400., 12.5, 200. * ratio])
            remaining.append(s.reserve[0, 0])
            _, probe = motion.advance(s, np.array([1]), 800., np.array([[22.]]), s.lane, r)
            cap.append(probe["cap"][0, 0])
        self.assertGreater(remaining[0] - remaining[1], 1e-10)
        self.assertGreater(cap[0] - cap[1], 1e-10)

    def test_restart_once(self):
        def accelerate(v):
            s = scene([(500, 0, v)])
            nxt, ev = motion.advance(s, np.array([1]), 1200., np.array([[16.]]), s.lane, np.ones_like(s.x))
            equal(nxt.x, [[516.]])
            equal(ev["restart"], [[16. - v]])
            return nxt.reserve[0, 0]
        equal(accelerate(16.) - accelerate(15.), .013)

    def test_opening_and_boundary(self):
        draw = dict(P=np.array([-6., 0., 10.]), u=np.array([[.8, .2], [.1, -.7], [.4, .1]]))
        opening = motion.departure(13., draw)
        x = np.array([[0., 100.], [199., 200.], [300., 0.]])
        equal(motion.request(x, opening, np.full_like(x, 14.)),
              [[600. / 32., 600. / 32. - .3], [600. / 36., 14.], [14., 14.7]])
        with self.assertRaises(ValueError):
            motion.departure(2., draw)

    def test_collision_exchange_and_finished(self):
        for rows, taken in (
            ([(100, 0, 16), (102, 0, 16)], [0, 0]),
            ([(100, 0, 16), (104, 1, 16)], [1, 0]),
            ([(100, 0, 16), (104, 2, 16), (180, 1, 16)], [1, 1, 1]),
        ):
            s = scene(rows)
            with self.assertRaises(ValueError):
                motion.check_lanes(s, s._replace(lane=np.array([taken])), 1200.)
        s = scene([(1199, 0, 16), (1196, 0, 16)])
        with self.assertRaises(ValueError):
            motion.check_lanes(s, s._replace(x=np.array([[1199.5, 1199.1]])), 1200.)
        motion.check_lanes(s, s._replace(x=np.full((1, 2), 1200.)), 1200.)

    def test_split_at_mark_and_partner_numbers(self):
        # 進路確定までに生じた拒否と制動の件数は始点側、距離は両区間に按分。
        s = scene([(198., 0, 15), (195.8, 0, 17), (195.8, 1, 17)])
        nums = np.array([1, 4, 7])
        book = motion.Archive(nums, 1, [200., 400.], [("start", 0.), ("c3", 199.), ("goal", 400.)],
                              choose=None, sample=0)
        nxt, ev = motion.step(s, nums, 400., s.prev, np.zeros_like(s.x))
        book.observe(s, nxt, ev)
        d = book.data
        equal(d["point_times"]["c3"][0, 0], 1. / 15.)
        equal(d["times"][0, 0, 0], 2. / 15.)
        equal(d["brake_m"][0, :, 1], 2. * np.array([4.2, 10.8]) / 15.)
        equal(d["distance"][0, :, 1], [4.2, 10.8])
        np.testing.assert_array_equal(d["denied"][0, :, 1], [1, 0])
        np.testing.assert_array_equal(d["brake"][0, :, 1], [1, 0])
        self.assertEqual(book.trace[0]["horses"][4]["denied"], 7)
        self.assertEqual(book.trace[0]["horses"][4]["brake"], 1)
        with self.assertRaisesRegex(ValueError, "上書き"):
            book.observe(s, nxt, ev)
        with self.assertRaisesRegex(ValueError, "未完走"):
            book.finish(nxt)


CODE = "2026010401010101"


class TestControl(unittest.TestCase):
    def test_read_only_observer_and_restore(self):
        nums = np.array([1, 4, 7])
        sim = SimpleNamespace()
        bundle = dict(sim=sim, model={})
        marks = np.arange(200., 1201., 200.)
        points = [("start", 0.), ("c3", 255.), ("c4", 800.), ("goal", 1200.)]
        saved = run.rb.SEED

        def predict(engine, code, card, model):
            self.assertIsNot(engine, sim)
            self.assertEqual((engine.dynamics, engine.spread, run.rb.SEED), ("sustain", "intent", 44))
            del engine.dynamics, engine.spread
            obj = sm.Motion(nums, 128, 1200., None)
            obj.excess_only = True
            for _ in range(150):
                if (obj.x >= 1200.).all():
                    break
                obj.step(np.full_like(obj.x, 16.), np.full_like(obj.x, .5), np.zeros_like(obj.lane),
                         np.zeros_like(obj.x))
            return dict(res={"motion": {"restart": obj.restart, "reserve": obj.reserve}},
                        ids=np.ones(128, dtype=int), prob=np.full((3, 3), 1. / 9.))

        book = motion.Archive(nums, 128, marks, points, choose=None, sample=1)
        with patch.object(run.rb, "predict", predict):
            res, _, _ = run._control(bundle, {}, CODE, 44, book)
        self.assertEqual(vars(sim), {})
        self.assertEqual(run.rb.SEED, saved)
        self.assertIsNone(sys.monitoring.get_tool(3))
        equal(book.data["reserve"][:, -1], res["motion"]["reserve"])
        equal(book.data["distance"], np.full((128, 6, 3), 200.))
        with patch.object(run.rb, "predict", side_effect=ValueError("停止")):
            with self.assertRaisesRegex(ValueError, "停止"):
                run._control(bundle, {}, CODE, 44, book)
        self.assertEqual(run.rb.SEED, saved)
        self.assertIsNone(sys.monitoring.get_tool(3))


def fake_bundle():
    f = pd.DataFrame(dict(RACE_CODE=[CODE] * 3, UMABAN=[1, 4, 7], horse=list("abc"), jockey=list("xyz"),
                          field=[3] * 3, pace_expected=[0.] * 3))
    f.attrs["race"] = pd.Series(dict(date=CODE[:8], distance=1200, venue=1, track=10))
    points = [("start", 0.), ("c3", 255.), ("c4", 800.), ("goal", 1200.)]
    template = dict(points=points, races=1, share=1.)
    sim = SimpleNamespace(tmpl={(1, 10, 1200): template}, h=dict(rank=.25, last3=.25))
    card = dict(field=f, cuts=(20., 60.), scale=dict(basis="all", bands=(-1., 1.)), std600=37.5)
    return dict(sim=sim, cards={CODE: card})


def fake_prep(bundle, code):
    f = bundle["cards"][code]["field"].sort_values("UMABAN").reset_index(drop=True)
    return dict(field=f, std=np.array([13.5, 25.5, 37.5, 49.5, 61.5, 73.5]),
                M=np.zeros(3), F=np.zeros(3), I=np.zeros(3), f=np.zeros(3),
                H=0., rating_pre=np.zeros(3), field_avg=[])


def fake_draws(bundle, code, prep, seed):
    return dict(P=np.zeros(128), u=np.zeros((128, 3)), noise=np.zeros((128, 5, 3)))


class TestFullRun(unittest.TestCase):
    def setUp(self):
        self.bundle = fake_bundle()
        self.calls = []

        def predict(prep, models, arm, times, noise, k, j, i):
            self.assertFalse(times.flags.writeable)
            self.assertTrue(np.isfinite(times[k, j]).all())
            self.assertTrue(np.isposinf(times[k, j + 1]).all())
            self.calls.extend(zip(k, j, i, strict=True))
            target = 200. / np.array([14., 23., 16., 16., 14.])[j]
            return dict(target=target, rank=np.ones_like(k), rivals=np.zeros((len(k), 3), bool),
                        outside=np.zeros_like(k), clipped=np.zeros_like(k))

        for obj, name, func in ((run.lm, "prepare", fake_prep), (run.lm, "draws", fake_draws),
                                (run.lm, "predict_at", predict),
                                (sm, "local_course", lambda v, t, d: SimpleNamespace(
                                    distance=d, step=10., turn=np.zeros(120)))):
            patcher = patch.object(obj, name, func)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.record = run.simulate(self.bundle, CODE, {}, 42, "B")

    def test_unique_trial_keys_and_clock_identity(self):
        r = self.record
        self.assertEqual(len(self.calls), 128 * 5 * 3)
        self.assertEqual(set(self.calls), set(np.ndindex(128, 5, 3)))
        self.assertGreater(np.abs(r["parts"]["carry"][:, 1:]).max(), 1e-10)
        self.assertGreater(r["parts"]["clip"][:, 2].max(), 1e-10)
        equal(np.diff(r["times"], axis=1) - r["target"][:, 1:],
              sum(col[:, 1:] for col in r["parts"].values()))
        self.assertTrue((r["counts"][0] == [0, 128, 0]).all())
        self.assertEqual(r["representatives"][0, 1], 0)
        self.assertTrue(np.isnan(r["top3"][r["counts"] == 0]).all())
        equal(r["top3"][0, 1], np.ones(3))
        steps = run.replay(self.bundle, {}, r, r["representatives"][0, 1])
        self.assertEqual(steps[0]["second"], 0)
        self.assertEqual(steps[-1]["horses"][4]["end_m"], 1200.)
        self.assertEqual(steps[0]["horses"][4]["denied"], 1)
        self.assertGreater(steps[-1]["horses"][7]["reserve"], 0.)

    def test_same_draws_across_arms(self):
        other = run.simulate(self.bundle, CODE, {}, 42, "C")
        self.assertEqual(self.record["start_key"], other["start_key"])
        run._equal(dict(self.record, arm="C"), other, "同じ人工推論")
        self.assertNotEqual(self.record["start_key"], run.simulate(self.bundle, CODE, {}, 43, "B")["start_key"])
        with self.assertRaises(ValueError):
            run.simulate(self.bundle, CODE, {}, 46, "C")
        with self.assertRaises(ValueError):
            run.replay(self.bundle, {}, other, -1)

    def test_tampering(self):
        for key, index, value in (
            ("representatives", (0, 1), 1), ("representatives", (2, 0), 0),
            ("prob", (0, 1), .9), ("ids", 0, 0), ("counts", (1, 1), 1), ("top3", (1, 1, 1), 0.),
            ("times", (0, 2, 2), np.nan), ("times", (1, 4, 2), 1.), ("finish_order", (1, 0), 2),
            ("target", (0, 0, 0), 12.), ("target", (0, 4, 0), np.nan), ("rivals", (0, 0, 2), 1),
            ("speed", (0, 0, 0), np.inf), ("lanes", (0, 0, 0), 3), ("outside_m", (0, 0, 0), -1.),
            ("distance", (2, 3, 0), 201.), ("denied", (2, 3, 0), 5),
        ):
            with self.subTest(key=key, index=index):
                damaged = deepcopy(self.record)
                damaged[key][index] = value
                with self.assertRaises(ValueError):
                    run.verify_record(damaged)
        for key in ("T", "last3", "t600", "lead"):
            bad = deepcopy(self.record)
            bad["res"][key][0, 1] += .01
            with self.assertRaises(ValueError):
                run.verify_record(bad)
        bad = deepcopy(self.record)
        bad["parts"]["accel"][0, 2, 0] += .01
        with self.assertRaises(ValueError):
            run.verify_record(bad)
        with self.assertRaises(ValueError):
            run.verify_control({CODE: self.record}, {})
        with self.assertRaises(ValueError):
            run.check_training({})

    def test_band_ends(self):
        res = self.record["res"]
        res["lead600"] = np.resize([33.9, 34., 36., 36.1], 128)
        cells = run._cells(res, (34., 36.))
        np.testing.assert_array_equal(cells["ids"][:4], [0, 1, 1, 2])
        np.testing.assert_array_equal(cells["counts"][0], [32, 64, 32])
        np.testing.assert_array_equal(cells["representatives"][0], [0, 1, 3])

    def test_anonymous_summary(self):
        result = run._aggregate([{"B": self.record}], "B")
        self.assertLessEqual(result["max_error_s"], 1e-10)
        groups = result["groups"]
        self.assertEqual(groups["all"]["count"], 128 * 5 * 3)
        self.assertEqual(groups["all"], groups["neither"])
        self.assertEqual(groups["brake"]["count"], 0)
        self.assertIsNone(groups["outside"]["mae_s"])
        self.assertIsNone(groups["outside"]["warning"])


if __name__ == "__main__":
    unittest.main()
