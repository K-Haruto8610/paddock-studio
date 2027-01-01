"""人工の94戦を戦内採点、同日再抽出、判定、匿名の報告表まで通す。"""
from functools import lru_cache
import json
import os
from pathlib import Path
import sys
import unittest

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from learned_metrics import Race
from learned_report import render
from learned_stats import ARMS, BURDEN, K, SEEDS, summarize
from test_learned_report import _inputs
import numpy as np


@lru_cache(maxsize=32)
def _pair(n, m, corner, new, missing):
    ids = np.arange(n)
    lap = np.full((m, n), 12.)
    if missing:
        lap[-3:, -1] = np.nan
    obs = dict(lap=lap, distance=np.full_like(lap, 200.), position=np.zeros_like(lap))
    args = (obs, ids + 1, [f"horse-{i}" for i in ids], ids, ids >= new, n % 2, corner)
    one, two = (Race(stage, *args) for stage in (1, 2))
    rank = np.where(np.isfinite(lap[:-1]), 1., np.nan)
    affected = np.broadcast_to(np.isnan(rank).any(1)[:, None], rank.shape)
    sample = np.broadcast_to(rank + 11.25, (K, m - 1, n))
    one.conditional(dict(rank=rank, affected=affected, B=sample, C=sample))
    first = np.tile(ids, (K, 1))
    actual = dict(orders=(ids, ids[::-1]), clear=np.ones(len(two.i), bool),
                  goal=np.full(n, 12. * m), at600=np.full(n, 12. * (m - 3)),
                  last=np.full(n, 36.), early=36., lead=12. * np.arange(1, m + 1))
    times = np.broadcast_to(actual["lead"][None, :, None], (K, m, n))
    zero = np.zeros_like(times)
    record = dict(lanes=zero, distance=zero + 200., **dict.fromkeys(BURDEN, zero))
    for arm in ARMS[2]:
        two.corners(arm, first, first, actual)
        two.clocks(arm, times, actual)
        two.leaders(arm, times.min(axis=2), actual, 36., (-.2, .2))
        two.finish(arm, first, ids + 1, -ids)
        two.motion(arm, record, times, obs)
        for key in ("length_first", "length_fourth"):
            two.scalar(key + "_actual", "obs", 1.)
            two.scalar(key + "_pred", arm, 1.)
            two.scalar(key + "_mae", arm, 0.)
        two.scalar("cell_log", arm, .1)
        two.counts["cells"][arm] = dict(total=3 * n, filled=1, empty=3 * n - 1, trials=K, representatives=1)
    return one.record(), two.record()


class TestTables(unittest.TestCase):
    def test_from_race_to_document(self):
        # 頭数・距離の組合せは人工的に決め、登録の分母だけを再現する。
        races = ([(17, 10), (17, 9)] + [(17, 7)] * 6 + [(17, 8)] * 41
                 + [(11, 7)] * 7 + [(11, 8)] * 36 + [(16, 6)] * 2)
        one, two = {}, {}
        for i, (n, m) in enumerate(races):
            code = f"test-{i % 46:03}-{i:02}"
            x, y = _pair(n, m, 1 if i < 33 else 3, 6 if i < 68 else 5, i == 0)
            one[code], two[code] = dict.fromkeys(SEEDS, x), dict.fromkeys(SEEDS, y)
        first = summarize(1, one, True)
        second = summarize(2, two, first["verdict"] == "advance")
        self.assertEqual((first["verdict"], second["verdict"]), ("reject", "diagnostic"))
        self.assertEqual(first["counts"]["affected"], 32)
        self.assertEqual(first["metrics"]["crps"]["all"]["ci"]["C-B"], [0., 0.])
        payload = (first, second, *_inputs()[2:])
        text = render(*json.loads(json.dumps(payload, sort_keys=True, allow_nan=False)))
        for part in ("見送り", "非採用の補助診断", "9,171", "10,509", "9,269", "未定義"):
            self.assertIn(part, text)
        self.assertNotIn("horse-", text)
        self.assertNotIn("test-", text)
        self.assertNotIn("## 段階2", text)
        _pair.cache_clear()


if __name__ == "__main__":
    unittest.main()
