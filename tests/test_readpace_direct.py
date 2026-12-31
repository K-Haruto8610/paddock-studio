"""発走前の確率と予告の手計算例。保存された実績を開かない。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, "scripts/v4")
sys.path.insert(0, "tests")
import readpace_direct as direct
import check_readpace_direct as check


def example(p, q, median, truth):
    # 目録は逆順で、2戦ずつ同日開催とする。
    keys = [f"example{i // 2}-{i}" for i in reversed(range(len(p)))]
    rows = {c: dict(p_s=v, q=w, median=m, flag_s=v >= direct.THRESHOLD)
            for c, v, w, m in zip(keys, p, q, median, strict=True)}

    def mock_inference(delta, dates):
        assert dates == sorted(dates) and delta.shape == (len(p), 1)
        return np.array([[delta.min(), delta.max()]]), [1.]

    return direct.aggregate(rows, dict(zip(keys, truth, strict=True)), mock_inference)


class TestDirect(unittest.TestCase):
    def test_tied_block_and_stable_quota(self):
        r = example([.9, .9, .8, .1], [.5] * 4, "MMHS", "SMSH")
        self.assertAlmostEqual(r["direct"]["metrics"]["ap"], (1/2 + 2/3) / 2)
        self.assertEqual(r["direct"]["metrics"]["auc"], .625)
        self.assertAlmostEqual(r["direct"]["metrics"]["s_brier"], (.01 + .81 + .04 + .01) / 4)
        self.assertEqual(r["sustain"]["top20"]["tp"], 1)
        self.assertEqual(r["direct"]["same_count"]["tp"], 2)
        self.assertEqual(r["sustain"]["same_count"]["tp"], 2)
        self.assertFalse(r["verdicts"]["flag_s"]["checks"]["same_count"])
        self.assertEqual(r["hms"]["matrix"], [[0, 0, 1], [0, 1, 0], [1, 1, 0]])

    def test_resample_blocks(self):
        r = example([.9, .1, .8, .2], [.2, .8, .1, .9], "MMMM", "SMSM")
        # 各開催日に1件ずつ的中し、全復元抽出で AP の差が 1 − (1/3 + 2/4)/2。
        # 同日を重複抽出した場合は同率を一括するため、対照の AP は 1/2 になる。
        np.testing.assert_allclose(r["inference"]["ap_ci95"], [.5, 1 - (1/3 + 2/4) / 2])
        self.assertTrue(r["verdicts"]["p_s"]["passed"])
        self.assertTrue(r["verdicts"]["flag_s"]["passed"])

    def test_absent_classes_or_alerts(self):
        r = example([.1, .2], [.1, .2], "HH", "HH")
        self.assertIsNone(r["direct"]["metrics"]["ap"])
        self.assertIsNone(r["inference"]["ap_ci95"])
        self.assertEqual(r["inference"]["ap_empty"], 2000)
        self.assertTrue(all(x["insufficient"] for x in r["verdicts"].values()))
        r = example([.1, .2], [.1, .2], "MM", "SS")
        self.assertIsNone(r["direct"]["metrics"]["auc"])
        self.assertEqual(r["direct"]["metrics"]["ap"], 1.)
        self.assertEqual(r["sustain"]["same_count"]["predicted"], 0)
        self.assertEqual(r["direct"]["slow"]["f1"], 0.)
        self.assertFalse(r["verdicts"]["flag_s"]["checks"]["precision"])

    def test_threshold_and_precision_fallback(self):
        r = example([direct.THRESHOLD] * 5, [.1] * 5, "MMMMM", "SSMMM")
        self.assertEqual(r["direct"]["slow"]["predicted"], 5)
        self.assertTrue(r["verdicts"]["flag_s"]["checks"]["precision"])
        self.assertFalse(example([.4] * 5, [.1] * 5, "MMMMM", "SMMMM")
                         ["verdicts"]["flag_s"]["checks"]["precision"])

    def test_trial_rate_distinct_from_median(self):
        signal = dict(code="X", nums=[2, 3], horses=["A", "B"], jockeys=["C", "D"],
                      p_s=.5, flag_s=True, threshold_s=direct.THRESHOLD)
        field = pd.DataFrame(dict(UMABAN=signal["nums"], horse=signal["horses"], jockey=signal["jockeys"]))
        times = np.repeat([34., 36.], 64)
        res = dict(code="X", K=128, nums=np.array([2, 3]), horses=["A", "B"], lead600=times,
                   lead=np.tile(times[:, None], (1, 3)), P=times - 35., D=1600)
        rec = dict(res=res, std600=35., scale=dict(bands=[-1., 1.]))

        def extract():
            return check.from_trials(rec, field, signal, "X",
                                     lambda x, limits: "H" if x <= limits[0] else "S" if x >= limits[1] else "M")

        row = extract()
        self.assertEqual((row["q"], row["median"]), (.5, "M"))
        res["K"] = 127
        with self.assertRaises(ValueError):
            extract()
        res["K"] = 128
        signal["flag_s"] = False
        with self.assertRaises(ValueError):
            extract()
        signal["flag_s"] = True
        signal["horses"] = ["B", "A"]
        with self.assertRaises(ValueError):
            extract()

    def test_gate_before_score(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            lock = folder / "direct/sel-lock.json"

            def ensure_lock(*args):
                self.assertTrue(lock.is_file())
                return {"example": 1}

            with patch.object(check, "check_version"), patch.object(check, "predictions",
                              return_value=({"sel": {}}, {"sel": {}}, {})), patch.object(
                    check, "score", side_effect=ensure_lock), patch.object(check.subprocess,
                    "check_output", return_value="revision"), patch.object(check, "print"):
                from unittest.mock import Mock
                backend = Mock()
                args = (backend, None, folder, None, None, "sel", None)
                check.stage(*args, None)
                digest = check.archive.digest(folder / "direct/sel.json")
                check.stage(*args, digest)
                with self.assertRaises(ValueError):
                    check.stage(*args, None)
                lock.write_bytes(b"{}")
                with self.assertRaises(ValueError):
                    check.stage(*args, digest)


if __name__ == "__main__":
    unittest.main()
