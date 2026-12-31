"""スロー確率の発走前列、期限、較正と同率時の検査。すべて架空の入力。"""
from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

if Path.cwd().resolve() != Path(__file__).resolve().parents[1]:
    raise RuntimeError("提出版のルートで実行してください")
sys.path.insert(0, "scripts/v4")
import readpace_signal as rs


def field():
    return pd.DataFrame(dict(RACE_CODE=["race"] * 3, UMABAN=[1, 2, 3], horse=["h1", "h2", "h3"],
                             jockey=["a", "b", "c"], waku=[1, 4, 8],
                             past_first_n=[2, 6, 0], past_first_rank=[0., .25, np.nan],
                             past_lead_rate=[1., .5, np.nan], pace_expected=-.25,
                             field=3, distance=1800, surface=1, cls=5, venue=4, going=3))


class Signal(unittest.TestCase):
    def test_formula(self):
        codes, x = rs.features(field(), [.2, -.1, .3])
        self.assertEqual(codes.tolist(), ["race"])
        cols = dict(zip(rs.COLUMNS, x[0], strict=True))
        self.assertEqual(len(cols), 50)
        expected = dict(e2=.0625, U=1, A=.875, max_a=.5, B=.875, max_b=.5, rest_b=.375,
                        L=.1875, gate=(-3.5 * .5 - .5 * .375) / 7, sum_J=.4, F=.0625,
                        rivals=.5*.375*(.2-.1), op=1, gi=0, venue4=1, going3=1, unknown=0)
        expected.update({"s*going3": 1., "d*A": .875, "e*L": -.25 * .1875, "c*e": -1.25})
        for key, value in expected.items():
            self.assertAlmostEqual(cols[key], value, msg=key)
        _, x = rs.features(field().assign(going=np.nan), np.zeros(3))
        self.assertEqual(x[0, rs.COLUMNS.index("unknown")], 1.)

    def test_fields(self):
        f = field()
        for bad in (f.assign(d_gap=.1), f.assign(past_first_n=[1, .1, 1]),
                    f.assign(past_lead_rate=[np.nan, 0, 0]), f.assign(cls=[4, 5, 5]), f.iloc[::-1]):
            with self.assertRaises(ValueError):
                rs.features(bad, [0., 0., 0.])

    def test_day_boundary(self):
        rows = pd.DataFrame(dict(RACE_CODE=np.repeat(["20230101a", "20230101b", "20230102a"], 2),
                                 jockey=["a", "b"] * 3, d_gap=[0, 1, 0, 1, 1, 0]))
        values, frozen = rs.jockey_history(rows)
        np.testing.assert_array_equal(values, [0, 0, 0, 0, 1/32, -1/32])
        self.assertEqual(frozen["a"]["J"], .5 / 33)
        after, _ = rs.jockey_history(rows.assign(d_gap=[0, 1, 0, 1, 0, 1]))
        np.testing.assert_array_equal(after, values)
        changed, _ = rs.jockey_history(rows.assign(d_gap=[1, 0, 1, 0, 1, 0]))
        np.testing.assert_array_equal(changed[:4], values[:4])
        with self.assertRaises(ValueError):
            rs.jockey_history(rows.assign(RACE_CODE=rs.END))

    def test_newton(self):
        x = np.arange(6.)[:, None] - 2.5
        y = np.array([0, 0, 0, 1, 1, 1])
        (a, b), norm = rs.solve(x, y, 10., [0., 0.])
        self.assertLessEqual(norm, 1.e-6)
        self.assertAlmostEqual(a, 0.)
        self.assertAlmostEqual(x[:, 0] @ (rs.sigmoid(a + b * x[:, 0]) - y), -20 * b)
        with self.assertRaises(ValueError):
            rs.solve(x, np.ones(6), 10., [0., 0.])
        np.testing.assert_allclose(rs.sigmoid(np.array([-1000., 0., 1000.])), [0., .5, 1.])

    def test_calibration_cannot_change_primary_fit(self):
        x = np.zeros((60, len(rs.COLUMNS)))
        x[:, 0] = np.arange(60.) % 5
        x[30:, 1] = 4.  # 較正期間だけで変動する列は使用しない。
        x[:, rs.COLUMNS.index("op")] = 1.
        y = np.tile([0., 1., 0., 1., 1.], 12)
        codes = [f"{year}0101{i:08d}" for year in [2023, 2024] for i in range(30)]
        m = rs.estimate(x, y, codes)
        self.assertEqual(m["kept"], [0])
        self.assertEqual(m["alert"]["alerts"], 30)
        altered = rs.estimate(x, np.r_[y[:30], 1. - y[30:]], codes)
        self.assertEqual(m["beta"], altered["beta"])
        self.assertNotEqual(m["calibration"], altered["calibration"])
        self.assertEqual(m["centers"]["0_1"]["center_s"], .6)
        with self.assertRaises(ValueError):
            rs.estimate(x, y, codes[:-1] + [rs.END + "a"])

    def test_threshold_and_ties(self):
        p = [.8] * 30 + [.6] * 5 + [.5] * 10
        y = [1] * 12 + [0] * 18 + [1] * 3 + [0] * 12
        self.assertEqual(rs.cutoff(p, y)["threshold_s"], .6)
        self.assertEqual(rs.cutoff(p[:30], y[:30])["threshold_s"], .8)
        self.assertIsNone(rs.cutoff(p[:29], y[:29])["threshold_s"])
        self.assertIsNone(rs.cutoff(p, [0] * len(p))["threshold_s"])
        self.assertEqual(rs.cutoff(p, [1] * 20 + [0] * 25)["threshold_s"], .8)
        x = np.zeros((2, len(rs.COLUMNS)))
        m = dict(mean=[0.], sd=[1.], kept=[0], beta=[0., 1.], calibration=dict(coef=[0., 1.]),
                 centers={"0_0": dict(center_s=.125)}, alert=dict(threshold_s=.5))
        a = rs.forecast(x, m)[0]
        self.assertTrue(a["flag_s"])
        self.assertEqual(a["signal_s"], .375)
        m["alert"]["threshold_s"] = None
        self.assertFalse(rs.forecast(x, m)[0]["flag_s"])


if __name__ == "__main__":
    unittest.main()
