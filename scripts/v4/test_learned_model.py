"""移管研究の人工例。外部の実績、学習資産、認証情報を使わない。"""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from learned_env import sm, rb, ce, NoDatabase
import learned_data as ld
import learned_model as lm
import numpy as np
import pandas as pd


CODE = "2026010401010101"
N, M = 5, 6
NUMS = [1, 3, 4, 6, 7]
ATOL = 1e-10


def same(x, y):
    np.testing.assert_allclose(x, y, rtol=0, atol=ATOL, equal_nan=True)


def exact(x, y):
    np.testing.assert_array_equal(x, y)


class ToyPolicy:
    @staticmethod
    def mu(base):
        # 海外初走処理後の fig_mean、rating と最初の区間を使用する。
        if not (base.perf_rho.eq(0).all() and base.seg_len.eq(350).all()):
            raise ValueError("発揮度・最初の観測区間")
        return (base.fig_mean + base.rating_pre / 20).to_numpy(float)

    @staticmethod
    def effects(jockeys, horses, K, rng, sample):
        fixed = np.arange(len(horses)) / 10
        return fixed + (rng.standard_normal((K, len(horses))) if sample else np.zeros((K, len(horses))))


def _noise(name, k, n, rng, sample):
    if name != "S0" or not sample:
        raise ValueError("発馬以外の方策")
    return .2 * rng.standard_t(4, size=(k, n))


def toy():
    race = pd.Series(dict(date=CODE[:8], distance=1200, surface=0, venue=1, track=3,
                          kind="flat", going=2, cls=5, field=N), index=["date", *sm.tr.RACE_COLS])
    f = pd.DataFrame(0., index=range(N), columns=ld.FIELDS)
    for key in sm.tr.RACE_COLS:
        f[key] = race[key]
    f["RACE_CODE"], f["UMABAN"] = CODE, NUMS
    f["horse"] = [f"{i:010d}" for i in NUMS]
    f["jockey"] = [f"{i:05d}" for i in NUMS]
    f["waku"] = np.arange(1, N + 1)
    f["weight"], f["age"], f["pace_expected"] = 55., 3, -.2
    f["past_first_rank"], f["past_lead_rate"] = np.nan, np.nan
    f["fig_pre_ctx"], f["rating_pre"] = [-3., 1., 2., .5, -2.], [2., 4., 6., 8., 0.]
    f["b_fast"], f["n_obs"] = .25, [2, 3, 1, 3, 0]
    f["previous_distance"] = [1400., 1200., 1600., 1200., np.nan]
    f.attrs["race"] = race
    card = dict(field=f, pgm=pd.DataFrame(columns=["horse", "seg_cat", "date", "csum", "cnt"]),
                overseas=pd.Series(["20250201"], index=[f.horse.iloc[-1]]),
                cuts=(34., 36.), scale={"basis": "all", "bands": (-.2, .2)}, std600=36.)
    pace = SimpleNamespace(c={0: {"c0": -.1, "c1": 2., "sd": .5}}, _std=lambda r: 12. * np.arange(1, M + 1))
    tm = {"points": [("start", 0.), ("c3", 350.), ("c4", 900.), ("goal", 1200.)], "seg": [(0., 0., 1.)] * 3}
    sim = SimpleNamespace(templ=None, tmpl={(1, 3, 1200): tm}, pace=pace, fig_clip=(-1., 1.),
                          thr={"turf": -.5}, pol={"S0": ToyPolicy()}, _noise=_noise,
                          _seg_vals=sm.Sim._seg_vals, fit_end="20260101")
    model = dict(leader=[0.] * 5, pace=[0.] * 8, temperature=1.)
    return dict(cards={CODE: card}, sim=sim, model=model)


def observations():
    lap = np.full((M, N), 12.)
    lap[:2] = [[12., 12.1, 12.1, 12.2, 12.7], [11.9, 11.8, 12., 11.9, 12.3]]
    return dict(lap=lap)


def models():
    # 同一の共通係数に C のみ2係数を追加。実測で係数を選ばない。
    result = {}
    for arm, keys in lm.COLUMNS.items():
        d = len(keys)
        result[arm] = dict(columns=keys, mean=np.zeros(d), sd=np.ones(d), min=np.full(d, -100.),
                           max=np.full(d, 100.), beta=np.arange(d + 1) * .0001, gamma=np.zeros(d + 1), k=.01)
    return result


class InputChecks(unittest.TestCase):
    def test_isolated_imports(self):
        for module in (sm, rb, ce):
            self.assertEqual(Path(module.__file__).resolve().parent, HERE)
        self.assertIsInstance(sys.modules["build_forecasts"].settings, NoDatabase)
        with self.assertRaises(RuntimeError):
            _ = sys.modules["build_forecasts"].settings.pymysql_kwargs
        self.assertEqual(sm.ps.DEV.type, "cpu")

    def test_bad_hash_duplicate_json(self):
        with TemporaryDirectory() as path:
            p = Path(path) / "fake.json"
            p.write_bytes(b'{"a":1,"a":2}')
            with self.assertRaises(ValueError):
                ld._read(p, "0" * 64)
            with self.assertRaises(ValueError):
                ld._read(p, rb.digest(p))

    def test_reject_missing_duplicate_future_extra(self):
        def change_race(f, key, value):
            race = f.attrs["race"].copy()
            race.loc[key] = value
            f.attrs["race"] = race

        cases = (
            lambda f: f.pop("jockey"),
            lambda f: f.__setitem__("UMABAN", [1, 1, 4, 6, 7]),
            lambda f: f.__setitem__("horse", ["0000000001"] * N),
            lambda f: f.__setitem__("fig_pre_ctx", np.inf),
            lambda f: f.__setitem__("b_fast", np.nan),
            lambda f: f.__setitem__("rating_pre", np.nan),
            lambda f: f.__setitem__("weight", -np.inf),
            lambda f: f.__setitem__("after_start", 1.),
            lambda f: change_race(f, "date", "20260105"),
            lambda f: change_race(f, "lead", 36.),
        )
        for case in cases:
            b = toy()
            case(b["cards"][CODE]["field"])
            with self.assertRaises(ValueError):
                lm.prepare(b, CODE)
        with self.assertRaises(ValueError):
            ld._before(["20260103", "20260104"], CODE[:8])
        with self.assertRaises(ValueError):
            ld._before(["20260105"], CODE[:8])
        with self.assertRaises(ValueError):
            ld._before(["20251232"], CODE[:8])
        b = toy()
        b["cards"][CODE]["overseas"].iloc[0] = "20260104"
        with self.assertRaises(ValueError):
            lm.prepare(b, CODE)
        b = toy()
        b["sim"].pace._std = lambda r: np.array([12., 24., 36., 35., 55., 65.])
        with self.assertRaises(ValueError):
            lm.prepare(b, CODE)

    def test_history_and_draw_dates(self):
        b = toy()
        card = b["cards"][CODE]
        f = card["field"]
        identity = ld._ids(NUMS, f.horse.tolist())
        row = dict(numbers=NUMS, count=N, identity_sha256=identity)
        meta = dict(nums=NUMS, identity_sha256=identity, distance=1200, surface=0, source="season-2026",
                    before=CODE[:8], policy_before="20260101", p2_before="20260101", calibration_through="20250831",
                    previous_dates=["20251225"] * 4 + [None], prior_through="20251225",
                    draw_reference=dict(before="20250101", basis="venue", races=120))
        ld._check_card(CODE, card, meta, row, b["sim"])
        for change in (dict(previous_dates=["20260105"] * 4 + [None]), dict(prior_through="20251226"),
                       dict(policy_before="20260201"), dict(identity_sha256="0" * 64)):
            with self.assertRaises(ValueError):
                ld._check_card(CODE, card, {**meta, **change}, row, b["sim"])
        card["pgm"].loc[0] = [f.horse.iloc[0], "S1", CODE[:8], 1., 1]
        with self.assertRaises(ValueError):
            ld._check_card(CODE, card, meta, row, b["sim"])

    def test_read_only_three_columns(self):
        seg = dict(lap_s=12.1, distance_m=201.2, position=-1, end_m=200)
        h = {"segments": [seg, dict(seg, end_m=400, lap_s=None)], "jv_time_s": object()}
        obs = ld._segments([h], 2)
        self.assertEqual(set(obs), {"lap", "distance", "position"})
        same(obs["lap"][:, 0], [12.1, np.nan])
        exact(obs["position"][:, 0], [-1, -1])
        for bad in (dict(lap_s=10.15), dict(lap_s=np.inf), dict(position=None),
                    dict(distance_m=0.), dict(end_m=400)):
            with self.assertRaises(ValueError):
                ld._segments([dict(segments=[{**seg, **bad}])], 1)

    def test_isolate_halves(self):
        b = toy()
        other = "2026070401010101"
        m = dict(codes=[CODE, other])
        with patch.object(ld, "_indexes", return_value=(m, {}, {})), patch.object(ld, "_annual") as read:
            for codes in ([], [CODE, CODE], [CODE, other]):
                with self.assertRaises(ValueError):
                    ld.actual(HERE, m, b, codes)
            read.assert_not_called()
        with self.assertRaises(ValueError):
            lm.fit(b, {other: observations()})
        x = pd.DataFrame({"c4_order": [0, 0, 2], "l4": [0, 0, 0]})
        for key in sm.om.SEP_COL.values():
            x[f"c4_{key}"] = 0
        with self.assertRaises(ValueError):
            ld._corner(x, 4)


class OpeningChecks(unittest.TestCase):
    def test_s0_and_p11(self):
        p = lm.prepare(toy(), CODE)
        same(p["H"], -.5)
        same(p["f"], [-1., 1., 1., .5, .375])
        same(p["rating_pre"], [2., 4., 6., 8., 5.])
        exact(p["field_avg"], [7])
        same(p["M"], p["f"] + .25 + p["rating_pre"] / 20)
        same(p["F"], p["M"] + np.arange(N) / 10)
        same(p["field"].fig_pre_ctx, [-3., 1., 2., .5, -2.])
        same(p["field"].rating_pre, [2., 4., 6., 8., 0.])
        same(p["static"][:, lm.BASE.index("rating_pre")], p["rating_pre"])
        exact(p["static"][:, lm.BASE.index("n_obs")], [2, 3, 1, 3, 0])
        self.assertNotIn("going", lm.COMMON)
        same(p["I"], np.full(N, .5 - 1 / (1 + np.exp(1.))))

    def test_order_and_random_streams(self):
        b = toy()
        p = lm.prepare(b, CODE)
        card = b["cards"][CODE]
        card["field"] = card["field"].iloc[::-1].reset_index(drop=True)
        reverse = lm.prepare(b, CODE)
        exact(reverse["field"].UMABAN, NUMS)
        same(p["static"], reverse["static"])
        for seed in lm.SEEDS:
            draw = lm.draws(b, CODE, p, seed)
            mirror = lm.draws(b, CODE, reverse, seed)
            for name in ("u", "P", "noise"):
                same(draw[name], mirror[name])
            g = np.random.default_rng([seed, int(CODE), 1])
            same(draw["P"], -.5 + .5 * g.standard_normal(128))
            O = p["F"] + g.standard_normal((128, N)) + .2 * g.standard_t(4, (128, N))
            u = .9 * np.tanh(2 * (-.65 * (O - np.median(O, axis=1)[:, None]) + .13 * p["I"]))
            same(draw["u"], u)
            z = np.random.default_rng([seed, int(CODE), 2]).standard_normal((128, N))
            zz = np.random.default_rng([seed, int(CODE), 3]).standard_normal((128, N, M - 1))
            same(draw["noise"].transpose(0, 2, 1), .5 * z[:, :, None] + np.sqrt(.75) * zz)
        with self.assertRaises(ValueError):
            lm.draws(b, CODE, p, 46)


class PassageChecks(unittest.TestCase):
    def setUp(self):
        self.bundle = toy()
        self.p = lm.prepare(self.bundle, CODE)
        self.lap = observations()["lap"]
        self.t = lm._observed(self.lap, M, N)[None]
        self.noise = lm.draws(self.bundle, CODE, self.p, 42)["noise"][:1]

    def test_ties_and_reference_values(self):
        k, j, i = np.zeros(4, int), np.ones(4, int), np.arange(4)
        X, rank, rivals = lm._features(self.p, self.t, k, j, i)
        exact(rank, [1, 1, 3, 3])
        exact(rivals, [[0] * N, [0] * N, [1, 1, 0, 0, 0], [1, 1, 0, 0, 0]])
        same(X[:, -2:], [[0., 0.], [0., 0.], [.20, .15], [.20, .05]])
        row = dict(zip(lm.COLUMNS["C"], X[2], strict=True))
        same([row[x] for x in lm.SEGMENT], [800., 12., 12., 0., 0., 0., 0.])
        same([row[x] for x in lm.STATE], [0., -.1, .2, .5, 0., 0., 0., 0., 0.])
        X, _, _ = lm._features(self.p, self.t, k, np.arange(4) + 1, np.full(4, 2))
        same(X[:, lm.COMMON.index("late_gap")], [0., .2, .2, .2])
        same(X[:, lm.COMMON.index("late_f")], [0., 1., 1., 1.])

    def test_hide_same_time_and_future(self):
        k, j, i = np.array([0]), np.array([1]), np.array([2])
        def decision(t):
            X, rank, rivals = lm._features(self.p, t, k, j, i)
            y = [lm.predict_at(self.p, models(), arm, t, self.noise, k, j, i)["target"] for arm in "BC"]
            return X, rank, rivals, y

        ref = decision(self.t)
        absent = self.t.copy()
        absent[:, 1:, 3:] = np.inf  # 同着4頭目・遅い5頭目
        absent[:, 2:] = np.inf       # 既に通過した相手も以後のラップが未記録
        later = self.t.copy()
        later[:, 2:] = later[:, 2:, ::-1].copy()
        later[0, 1, 4] = 24.7
        for changed in (absent, later):
            new = decision(changed)
            same(ref[0], new[0])
            exact(ref[1], new[1])
            exact(ref[2], new[2])
            same(ref[3], new[3])
        # 直前2頭のうち1頭の直前ラップだけを変える。B は変わらず C は変わる。
        changed = self.t.copy()
        changed[0, 0, 0] = 11.5
        X, _, _, y = decision(changed)
        same(X[:, :-2], ref[0][:, :-2])
        same(y[0], ref[3][0])
        self.assertGreater(abs((y[1] - ref[3][1]).item()), ATOL)

    def test_quantization_and_inconsistent_events(self):
        k, j, i = np.zeros(2, int), np.ones(2, int), np.array([0, 1])
        t = self.t.copy()
        t[0, 1, :2] = [23.949, 23.9501]
        _, rank, _ = lm._features(self.p, t, k, j, i)
        exact(rank, [1, 2])
        for point, value in (((0, 1, 0), np.nan), ((0, 0, 0), np.inf),
                             ((0, 1, 0), 11.), ((0, 1, 1), np.inf)):
            bad = t.copy()
            bad[point] = value
            with self.assertRaises(ValueError):
                lm._features(self.p, bad, k, j, i)
        bad = t.copy()
        bad[0, 0, 0] = np.inf  # 他馬の直前ラップが必要なのに欠落
        with self.assertRaises(ValueError):
            lm._features(self.p, bad, k[:1], j[:1], i[1:])

    def test_missing_suffix_does_not_remove_observed_rival(self):
        full = lm.conditional(self.bundle, CODE, dict(lap=self.lap), models(), 42)
        self.lap[2:, 0] = np.nan
        part = lm.conditional(self.bundle, CODE, dict(lap=self.lap), models(), 42)
        exact(part["rivals"][1, 2], [1, 1, 0, 0, 0])
        exact(part["rivals"][2, 2], [0, 1, 0, 0, 0])
        exact(part["affected"][:2], np.zeros((2, N), bool))
        exact(part["affected"][2:], np.ones((M - 3, N), bool))
        self.assertTrue(np.isnan(part["rank"][2:, 0]).all())
        for arm in "BC":
            same(part[arm][:, :2], full[arm][:, :2])
            self.assertTrue(np.isfinite(part[arm][:, 1, 0]).all())  # 教師欠測でも予測がある
            self.assertTrue(np.isnan(part[arm][:, 2:, 0]).all())
        self.lap[-1, 0] = 12.2  # 途中で途切れた場合も通過を再開しない
        self.assertTrue(np.isposinf(lm._observed(self.lap, M, N)[2:, 0]).all())

    def test_conditional_and_through_match_given_same_history(self):
        result = lm.conditional(self.bundle, CODE, dict(lap=self.lap), models(), 42)
        noise = lm.draws(self.bundle, CODE, self.p, 42)["noise"]
        times = np.broadcast_to(self.t, (128, M, N))
        k, j, i = np.indices(noise.shape).reshape(3, -1)
        for arm in "BC":
            rec = lm.predict_at(self.p, models(), arm, times, noise, k, j, i)
            same(rec["target"], result[arm][k, j, i])
            exact(rec["rank"], result["rank"][j, i])
            exact(rec["rivals"], result["rivals"][j, i])
            for key in ("outside", "clipped"):
                self.assertEqual(rec[key].sum(), 128 * result["ranges"][arm][key])


class FitChecks(unittest.TestCase):
    def test_ridge_mean_scale_and_clipping(self):
        rng = np.random.default_rng(321)
        for arm, columns in lm.COLUMNS.items():
            d = len(columns)
            x = rng.standard_normal((104, d))
            x[:, 0], x[0, 1] = 7.5, 40.
            y = .04 + .02 * x[:, 2] + rng.normal(0., .04, len(x))
            model = lm._regress(x, y, arm)
            z = np.zeros_like(x)
            z[:, 1:] = (x[:, 1:] - x[:, 1:].mean(0)) / x[:, 1:].std(0)
            self.assertEqual(model["ranges"]["clipped"], int((abs(z) > 4).sum()))
            self.assertEqual(model["ranges"]["outside"], 0)
            A = np.column_stack((np.ones(len(x)), np.clip(z, -4., 4.)))
            # 切片を罰しない拡大最小二乗で2回とも照合する。
            augmented = np.vstack((A, np.column_stack((np.zeros(d), np.sqrt(32.) * np.eye(d)))))
            def lstsq(target):
                return np.linalg.lstsq(augmented, np.r_[target, np.zeros(d)], rcond=None)[0]

            beta = lstsq(y)
            e = y - A @ beta
            gamma = lstsq(np.log(np.sqrt(e * e + .001 ** 2)))
            w = np.exp(A @ gamma)
            k = np.sqrt(np.mean(np.square(e / w)))
            same(model["beta"], beta)
            same(model["gamma"], gamma)
            same(model["k"], k)
            noise = rng.normal(size=len(x))
            target, _, _ = lm._sample({arm: model}, arm, x, np.full(len(x), 12.), noise)
            same(target, 12 * np.exp(A @ beta + np.clip(k * w, .008, .12) * noise))
            shifted = x.copy()
            shifted[:, 0] = 1e3
            changed, outside, clipped = lm._sample({arm: model}, arm, shifted, np.full(len(x), 12.), noise)
            same(changed, target)
            exact(outside, np.ones(len(x), int))
            self.assertEqual(clipped.sum(), model["ranges"]["clipped"])
            x[0, 1] = np.nan
            with self.assertRaises(ValueError):
                lm._regress(x, y, arm)
            with self.assertRaises(ValueError):
                lm._sample({arm: model}, arm, x, np.full(len(x), 12.), noise)

    def test_scale_bounds(self):
        for arm, model in models().items():
            X = np.zeros((2, len(model["columns"])))
            for k, sigma in ((.0001, .008), (2., .12)):
                model["k"] = k
                y, _, _ = lm._sample({arm: model}, arm, X, np.full(2, 12.), np.array([-1., 1.]))
                same(y, 12 * np.exp(np.array([-sigma, sigma])))

    def test_frozen_train_rows(self):
        # 111戦・11,261行の人工データ。競走ごとの特徴生成は本体の関数を使う。
        cards, actual, prepared = {}, {}, {}
        rng = np.random.default_rng(55)
        for k in range(111):
            n, m = (14, 8) if k < 56 else ((13, 9) if k < 58 else (15, 8))
            code = f"20260104{k:08d}"
            cards[code] = {}
            actual[code] = dict(lap=rng.integers(110, 131, (m, n)) / 10)
            prepared[code] = dict(static=np.zeros((n, len(lm.STATIC))), std=12. * np.arange(1, m + 1),
                                  s=np.full(m, 12.), f=np.zeros(n))
        future = "2026070401010101"
        cards[future] = object()
        with patch.object(lm, "prepare", side_effect=lambda bundle, c: prepared[c]) as prepare:
            fitted = lm.fit(dict(cards=cards), actual)
            self.assertEqual(prepare.call_count, 111)
            self.assertEqual(set(fitted), {"B", "C"})
            self.assertEqual(fitted["B"]["rows"], 11261)
            self.assertEqual(fitted["C"]["rows"], 11261)
            for key in ("mean", "sd", "max", "min"):
                same(fitted["B"][key], fitted["C"][key][:-2])
            with self.assertRaises(ValueError):
                lm.fit(dict(cards=cards), {**actual, future: observations()})
            actual[min(actual)]["lap"][-1, 0] = np.nan
            with self.assertRaises(ValueError):
                lm.fit(dict(cards=cards), actual)


if __name__ == "__main__":
    unittest.main()
