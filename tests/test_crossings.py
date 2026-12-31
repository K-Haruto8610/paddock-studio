"""通過補間の境界と上がりの読み出し。DB・モデルは使わない。"""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, "scripts/v4")
import crossings


class Crossings(unittest.TestCase):
    def setup_record(self, marks):
        self.clocks = np.full((3, 2, 2), np.inf)
        self.lateral = np.zeros_like(self.clocks, dtype=int)
        self.lead = np.full((2, len(marks)), np.inf)
        self.early, self.pa, self.pmk, self.pz = (np.full(2, np.nan) for _ in range(4))
        self.pace = Mock()
        self.pace.actual.side_effect = lambda race, lead, post: (lead.min(1), post, -post)
        return crossings.recorder(posts=np.array([600., 602., 604.]), mark_ix=np.array(marks),
                                  clocks=self.clocks, lateral=self.lateral, lead=self.lead,
                                  early=self.early, std600=36., pa=self.pa, pmk=self.pmk,
                                  pz=self.pz, pace=self.pace, race="fixture")

    def test_multiple_posts_including_exact_endpoint(self):
        record = self.setup_record([0, 2])
        x = np.array([[596., 592.], [592., 590.]])
        motion = SimpleNamespace(x=np.array([[604., 600.], [596., 594.]]), lane=np.array([[1, 0], [0, 1]]))
        record(35, x, x < 604., motion, {"advance": motion.x - x})
        np.testing.assert_array_equal(self.clocks[:, 0], [[35.5, 36.], [35.75, np.inf], [36., np.inf]])
        self.assertTrue(np.isinf(self.clocks[:, 1]).all())
        np.testing.assert_array_equal(self.early, [-.5, np.nan])
        np.testing.assert_array_equal(self.lead, [[35.5, 36.], [np.inf, np.inf]])

        # 試行0は先頭がゴール済み。後続の進みはゴールで切る前の8mで補間する。
        x = motion.x
        advance = np.array([[0., 8.], [8., 8.]])
        motion = SimpleNamespace(x=np.minimum(x + advance, 604.), lane=np.array([[0, 1], [1, 0]]))
        record(36, x, x < 604., motion, {"advance": advance})
        np.testing.assert_array_equal(self.clocks[:, 0], [[35.5, 36.], [35.75, 36.25], [36., 36.5]])
        np.testing.assert_array_equal(self.clocks[:, 1], [[36.5, 36.75], [36.75, 37.], [37., np.inf]])
        np.testing.assert_array_equal(self.lateral[:, 0], [[1, 0], [1, 1], [1, 1]])
        np.testing.assert_array_equal(self.early, [-.5, .5])
        np.testing.assert_array_equal(self.lead, [[35.5, 36.], [36.5, 37.]])
        # 各標識で各試行の先頭が初めて通過したときだけ、次の判断に使う値を更新。
        self.assertEqual([(c.args[2], len(c.args[1])) for c in self.pace.actual.call_args_list],
                         [(600., 1), (604., 1), (600., 1), (604., 1)])
        np.testing.assert_array_equal(self.pa, [35.5, 36.5])
        np.testing.assert_array_equal(self.pmk, [604., 604.])
        np.testing.assert_array_equal(self.pz, [-604., -604.])

    def test_600_between_lap_marks(self):
        record = self.setup_record([2])
        x = np.full((2, 2), 599.)
        motion = SimpleNamespace(x=x + 4., lane=np.ones_like(x, dtype=int))
        record(35, x, x < 604., motion, {"advance": motion.x - x})
        np.testing.assert_array_equal(self.early, [-.75, -.75])
        np.testing.assert_array_equal(self.clocks[:, 1, 0], [35.25, 35.75, np.inf])
        self.assertTrue(np.isinf(self.lead).all())
        self.pace.actual.assert_not_called()

    def test_finish_uses_each_horses_own_split(self):
        res = dict(marks=[1100., 1300., 1500., 1700.], lead=np.array([[65., 77., 89., 101.]]),
                   mark_gap={1100.: np.array([[0., .75]]), 1700.: np.array([[.5, 0.]])})
        self.assertIs(crossings.finish(res), res)
        np.testing.assert_array_equal(res["T"], [[101.5, 101.]])
        np.testing.assert_array_equal(res["t600"], [[65., 65.75]])
        np.testing.assert_array_equal(res["last3"], [[36.5, 35.25]])

    def test_invalid_finish_interval(self):
        with self.assertRaisesRegex(ValueError, "上がりの始点が一致しません"):
            crossings.finish(dict(marks=[1110., 1300., 1500., 1700.], lead=np.zeros((1, 4))))
