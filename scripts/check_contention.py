"""Deterministic formation checks; no database or model fitting required."""
import unittest

import numpy as np
import pandas as pd

from pace_model import (CORNERS, add_history_features, add_traffic, corner_sets,
                        simulate, upcoming_rows)


class CardHistoryTests(unittest.TestCase):
    def test_card_features_equal_training_path(self):
        # Unsorted history, two missing corners, more than five starts, one debutant.
        rows = []
        for day in range(7, 0, -1):
            for n in range(1, 6):
                row = dict(date=f'2025010{day}', RACE_CODE=str(day), UMABAN=n,
                           KETTO_TOROKU_BANGO=str(n), venue=9, distance=1600, track=18,
                           surface=0, early3=34 + day/10, last3=33 + n/10,
                           close3=0, close4=0, out3=0, out4=0)
                for c in CORNERS:
                    rank = ((n + c + day) % 5) / 4 if c >= 3 else np.nan
                    row.update({f'r{c}': rank, f'g{c}': rank*3, f'l{c}': rank})
                rows.append(row)
        horses = [dict(status='entered', number=n, horseId=str(n), blinker=False,
                       weight=56, age=3) for n in range(1, 7)]
        card = dict(raceId='test', horses=horses, race=dict(
            date='20250108', distance=1600, surface='芝', venueCode='09', trackCode=18))
        state = dict(num={'1': 2}, den={'1': 3}, prior=1)
        full = add_traffic(add_history_features(pd.DataFrame(rows)))
        short = add_history_features(pd.DataFrame(rows), card_only=True)
        self.assertNotIn('past_r3', short)
        self.assertEqual(corner_sets(short)(9, 18, 1600), corner_sets(full)(9, 18, 1600))
        pd.testing.assert_frame_equal(upcoming_rows(card, short, state),
                                      upcoming_rows(card, full, state), check_exact=True)


class ContentionTests(unittest.TestCase):
    def formation(self, ranks, early=None, lanes=None):
        n = len(next(iter(ranks.values())))
        pred = {}
        for c, values in ranks.items():
            pred.update({f'r{c}': np.array(values), f'g{c}': np.arange(n, dtype=float),
                         f'l{c}': np.zeros(n) if lanes is None else np.array(lanes)})
        return simulate(list(range(1, n + 1)), np.ones(n) if early is None else early,
                        pred, {c: 6 for c in ranks}, list(ranks),
                        {'alpha': 0, 'delta': .04, 'width': 4, 'front': .35, 'hold': .06})

    def test_normal_and_front_runner_limits(self):
        normal = self.formation({1: [0] * 12})[1]
        front = self.formation({1: [0] * 12}, np.zeros(12))[1]
        self.assertEqual(max(normal['lane']), 3)
        self.assertEqual(max(front['lane']), 4)
        self.assertTrue(any(normal['held']))
        self.assertGreater(normal['gap'][4], normal['gap'][0])

    def test_held_horse_loses_the_position_it_wanted(self):
        # Row of four at 0; horse 5 (0.035, not a front-runner) wants 5th but the row is full, so it tucks in by
        # `hold` (-> 0.095) and horse 6 (0.04, a new row) goes past it before it finds a place (0.095 is more than
        # `delta` behind horse 6's row, so it does not run abreast of it). A held horse that is not passed within
        # `hold` keeps its rank, which is why the published races can show a held cost of 0.
        form = self.formation({1: [0, 0, 0, 0, .035, .04]})[1]
        self.assertTrue(form['held'][4])
        self.assertEqual(form['want'][4], 5)
        self.assertEqual(form['rank'][4], 6)
        self.assertEqual(form['rank'][5], 5)

    def test_fourth_corner_has_no_headcount_limit(self):
        form = self.formation({4: [0] * 12})[4]
        self.assertEqual(max(form['lane']), 11)
        self.assertFalse(any(form['held']))

    def test_advancing_horses_go_outside_without_headcount_limit(self):
        form = self.formation({2: np.linspace(0, 1, 12), 3: np.arange(12)[::-1] * .001})
        first, later = form[2], form[3]
        # The last six horses all try to pass the front half before corner 4.
        for i in range(6, 12):
            self.assertFalse(later['held'][i])
            self.assertGreater(later['lane'][i], max(first['lane'][:i]))
            self.assertLess(later['rank'][i], first['rank'][i])
        self.assertEqual(len({later['gap'][i] for i in range(6, 12)}), 1)
        self.assertTrue(all(v >= 0 for v in later['out']))

    def test_separate_rows_keep_their_lateral_offset(self):
        form = self.formation({2: [0, 1], 3: [0, 1]}, lanes=[2, 4])
        self.assertEqual(form[2]['lane'], [2, 4])
        self.assertEqual(form[3]['lane'], [2, 4])
        self.assertEqual(form[3]['out'], [0, 0])
        self.assertEqual(form[3]['localLane'], [0, 0])

    def test_yielding_horse_drops_back_while_overtaker_moves_outside(self):
        form = self.formation({2: [0, 1], 3: [1, 0]})[3]
        self.assertEqual(form['rank'], [2, 1])
        self.assertGreater(form['gap'][0], form['gap'][1])
        self.assertEqual(form['lane'][0], 0)
        self.assertGreater(form['lane'][1], form['lane'][0])


if __name__ == '__main__':
    unittest.main()
