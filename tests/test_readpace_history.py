"""保存資料を使わない区間履歴の境界・持ち越し検査。"""
from copy import deepcopy
import sys
import unittest

sys.path.insert(0, "scripts/v4")
import readpace_history as h
import check_readpace_history as check


def splits(laps, pos=2, zones="中内内", start=200):
    return [dict(end_m=start + 200 * i, lap_s=t, position=pos, zone=z)
            for i, (t, z) in enumerate(zip(laps, zones, strict=True))]


class TestSegments(unittest.TestCase):
    def test_ties_and_leading_threshold(self):
        # 2番は先頭から0.3秒、横位置差が2。4番は0.4秒差で対象外。
        rows = {1: splits([12, 11.0, 12]), 2: splits([12, 11.3, 12], 4),
                3: splits([12.1, 11.1, 12.3]), 4: splits([12.2, 11.2, 12], 4)}
        obs = h.observations(600, rows)
        self.assertEqual(obs, {1: (2/3, 0, None), 2: (2/3, 1, -1),
                               3: (-1/3, 1, 1), 4: (-1, 0, None)})
        rows[3][1]["position"] = 1
        self.assertEqual(h.observations(600, rows)[2][1:], (0, None))

    def test_tie_break_and_outward(self):
        rows = {1: splits([12, 11, 12.2]), 2: splits([12, 11, 12]), 3: splits([12, 11, 12.4])}
        # 1番の相手は3番でなく、番号の小さい2番。
        self.assertEqual(h.observations(600, rows)[1], (0, 1, 1))
        rows[1][2]["zone"] = "外"
        self.assertEqual(h.observations(600, rows)[2], (0, 1, 0))
        rows[2][1]["position"] += 1
        self.assertEqual(h.observations(600, rows)[1], (0, 1, -1))
        rows[3][1]["lap_s"] = 11.1
        self.assertEqual(h.observations(600, rows)[1], (0, 1, 0))

    def test_lag_and_missing(self):
        rows = {1: splits([12, 11.1, 12.1]), 2: splits([12, 11, 12.0])}
        self.assertEqual(h.observations(600, rows)[1], (0, 1, 0))  # 差は0.2秒でも拡大は0.1秒
        rows[2][2]["lap_s"] = None
        self.assertEqual(h.observations(600, rows)[1], (0, 1, None))
        rows[2][1]["lap_s"] = None
        self.assertEqual(h.observations(600, rows)[1], (0, None, None))
        rows[2][0]["lap_s"] = None
        self.assertEqual(h.observations(600, rows)[1], (None, None, None))
        rows[1][0]["lap_s"] = None
        self.assertEqual(h.observations(600, rows)[1], (None, None, None))

    def test_short_and_missing_late(self):
        cells = splits([7, 12, 11, None], zones="内中外中", start=100)
        self.assertEqual(h.split_times(700, cells), [70, 190, 300])
        with self.assertRaises(ValueError):
            h.split_times(800, cells)
        cells[1]["lap_s"] = 12.01
        with self.assertRaises(ValueError):
            h.split_times(700, cells)


class TestPrior(unittest.TestCase):
    def test_only_prior_days(self):
        past, same, target, future = [f"2001010{i:09d}" for i in (100000001, 200000001, 200000002, 300000001)]
        entries, segments = {}, {}
        for c in (past, same, target, future):
            # 1番は過去と同じ騎手。2番は乗り替わった騎手が別馬で前に出た。
            entries[c] = [h.Entry(c, 1, "A", "P", 600, 0),
                          h.Entry(c, 2, "B" if c != target else "C", "Q", 600, 0)]
            segments[c] = {1: splits([12, 11, 12.2]), 2: splits([12.1, 10.9, 12])}
        targets = [past, target]
        before, audit = h.history(entries, segments, targets)
        summary = check.verify(entries, segments, targets, before, audit)
        self.assertEqual(summary["used_races"], 1)
        self.assertEqual(summary["used_runs"], 2)
        self.assertEqual(before[past]["n_start"], [0, 0])
        self.assertEqual(before[target]["start"], [1/3, 0])
        self.assertEqual(before[target]["pressure"], [1/3, 0])
        self.assertEqual(before[target]["n_yield"], [0, 1])
        self.assertEqual(before[target]["yield_score"], [0, -1/6])
        self.assertEqual(audit[target]["yield_score"][1]["used"], [[past, 2, 1.]])
        altered = deepcopy(segments)
        for c in (same, target, future):
            altered[c][2][0]["lap_s"] = 10
        self.assertEqual(h.history(entries, altered, targets), (before, audit))
        audit[target]["yield_score"][1]["through"] = same[:8]
        with self.assertRaises(ValueError):
            check.verify(entries, segments, targets, before, audit)

    def test_weights_and_cutoff(self):
        current = h.Entry("20010102", 1, "A", "P", 1600, 1)
        prior = [(h.Entry("20010101", 1, "A", "P", 1200, 0), (1, 0, None)),
                 (h.Entry("20001231", 1, "A", "P", 1000, 0), (-1, 0, None))]
        value, audit = h.summarize(current, prior[::-1], 0, 2)
        self.assertEqual(value, .25 / 2.75)
        self.assertEqual(audit["through"], "20010101")
        with self.assertRaises(ValueError):
            h.summarize(current, [(current, (1, 0, None))], 0, 2)


if __name__ == "__main__":
    unittest.main()
