"""架空の競走を使った候補Aの履歴・時点・係数の検査。"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts/v4")]
import check_slow_prior as study
import slow_prior as sp


class Prior(unittest.TestCase):
    def test_pre_race_columns(self):
        x = sp.features(4, 1800, 5, -.2, [2, 2, 0, 6], [.1, .2, np.nan, .8])
        np.testing.assert_allclose(x, [4, 1, 5, 1, 2, 1, 1, .875, .1875, -.4])
        for t, r in ((-1, .1), (1.2, .1), (1, np.nan), (1, 1.1)):
            with self.assertRaises(ValueError):
                sp.features(1, 1800, 3, .1, [t], [r])

    def test_orthogonal(self):
        rng = np.random.default_rng(53)
        p = rng.normal(size=120)
        x = rng.normal(size=(120, 10))
        y = 1 + 2 * p + x[:, 1]
        m = sp.estimate(p, x, y)
        line, extra = sp.components(m, p, x)
        h = np.column_stack([np.ones(len(p)), p])
        z = x - h @ np.linalg.pinv(h) @ x
        w = z / (np.linalg.norm(z, axis=0) / np.sqrt(len(p)))
        theta = np.linalg.lstsq(np.vstack([w, np.sqrt(6) * np.eye(10)]),
                                np.r_[y - line, np.zeros(10)], rcond=None)[0]
        np.testing.assert_allclose(extra, w @ theta, atol=1e-12)
        np.testing.assert_allclose(h.T @ extra, 0, atol=1e-12)
        with self.assertRaises(ValueError):
            sp.estimate(np.ones(120), x, y)

    def test_future(self):
        rng = np.random.default_rng(17)
        days = ["20230101", "20230102", "20230103", "20240221"]
        labels = [day + f"{k:08d}" for day in days for k in range(10)]
        f = pd.DataFrame(rng.normal(size=(40, 10)), index=labels, columns=sp.COLUMNS)
        f["surface"], f["p"] = np.arange(40) % 2, rng.normal(size=40)
        r = pd.DataFrame(dict(venue=1, track=2, distance=1600,
                              lead=[[12, 23, t] for t in rng.normal(36, 1, size=40)]), index=labels)
        norms = ({(1, 2, 1600): [12, 23, 36]}, {})
        m = study.fit(r, f, sp.SPLIT, norms)
        pred = study.predict(f, m)
        for i in labels[-10:]:
            r.at[i, "lead"] = [12, 23, 99]
        again = study.fit(r, f, sp.SPLIT, norms)
        self.assertEqual(m, again)
        pd.testing.assert_frame_equal(pred, study.predict(f, again))

    def test_application(self):
        code = "2025060200000001"
        f = pd.DataFrame(dict(RACE_CODE=code, field=3, UMABAN=[1, 2, 3], cls=4, surface=1,
                              distance=1400, pace_expected=-.1, past_first_n=[2, 3, 0],
                              past_first_rank=[.3, .1, np.nan]))
        mock = dict(n=4, beta=[0, 0], projection=[[0] * 10] * 2,
                    scale=[1] * 10, theta=[0] * 4 + [.1] + [0] * 5)
        data = dict(plan=sp.PLAN, start=sp.START, before=sp.END, columns=sp.COLUMNS, ridge=.05,
                    surfaces={"0": mock, "1": mock})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prior.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            model = sp.load_prior(path, sha)
            self.assertAlmostEqual(sp.adjustment(model, code, f), .1)
            f.loc[0, "past_first_rank"] = .18
            self.assertAlmostEqual(sp.adjustment(model, code, f), .2)
            with self.assertRaises(ValueError):
                sp.adjustment(model, "2025053100000001", f)
            with self.assertRaises(ValueError):
                sp.adjustment((model[0], "0" * 64), code, f)
            data["before"] = sp.SPLIT
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                sp.load_prior(path, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_scoring(self):
        score = study.score([1, 2], np.array([[1, 2, 0, 1], [2, 3, 3, 2]]))
        self.assertEqual(score["mae"], [0., 1., 1., 0.])
        self.assertTrue(score["improves_basic"] and score["improves_line"])


if __name__ == "__main__":
    unittest.main()
