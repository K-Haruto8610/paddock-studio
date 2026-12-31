"""R1 の悪化を負荷式と終盤補正に分ける指定が、片方ずつだけを替えていることを合成入力で検査する。"""
from contextlib import ExitStack
import unittest
from unittest.mock import patch

import numpy as np

from test_spread import inputs, sm


class Causes(unittest.TestCase):
    def setUp(self):
        self.sim, self.field = inputs.fixture(1600)

    def race(self, load, *, d2=None, m2=None, **options):
        self.sim.dynamics, self.sim.spread = 'sustain', 'intent'
        if load is not None:
            self.sim.load = load
        rng = np.random.default_rng(inputs.SEED)
        with ExitStack() as stack:
            if d2 is not None:
                stack.enter_context(patch.dict(self.sim.pace.late, d2=d2))
            if m2 is not None:
                stack.enter_context(patch.object(self.sim, 'm2_k', m2))
            result = self.sim.simulate(inputs.CODE, K=8, field=self.field, rng=rng, **options)
        self.assertFalse({'dynamics', 'spread', 'load'} & vars(self.sim).keys())
        return result, rng.bit_generator.state

    def assertSame(self, a, b):
        self.assertEqual(a[1], b[1])
        for key in ('T', 't600', 'last3', 'lead'):
            np.testing.assert_array_equal(a[0][key], b[0][key])
        for key in a[0]['motion'].keys() & b[0]['motion'].keys():
            np.testing.assert_array_equal(a[0]['motion'][key], b[0]['motion'][key])

    def test_late_terms_match_zero_coefficients(self):
        for base, both, d2, m2 in ((None, 'late', 'p2', 'm2'), ('load', 'r1', 'load_p2', 'load_m2')):
            with self.subTest(base=base):
                self.assertSame(self.race(both), self.race(base, d2=0., m2=0.))
                self.assertSame(self.race(d2), self.race(base, d2=0.))
                self.assertSame(self.race(m2), self.race(base, m2=0.))
                control = self.race(base)[0]['T']
                for name in (both, d2, m2):
                    self.assertFalse(np.array_equal(control, self.race(name)[0]['T']), name)

    def test_draws_and_registered_table(self):
        end = self.race(None)[1]
        for name in sm.LOAD:
            self.assertEqual(self.race(name)[1], end, name)
        self.assertEqual(sm.LOAD, {
            'r1': (True, True, False, False), 'load': (True, True, True, True),
            'late': (False, False, False, False), 'p2': (False, False, False, True),
            'm2': (False, False, True, False), 'load_p2': (True, True, False, True),
            'load_m2': (True, True, True, False), 'brake': (True, False, True, True),
            'reserve': (False, True, True, True)})
        for invalid in ('LATE', 'd2', '', 1):
            with self.assertRaises(ValueError):
                self.race(invalid)

    def test_each_ledger_drives_only_its_own_path(self):
        distance = 1600.
        results = {name: self.race(name, trace_sample=2)[0] for name in ('load', 'brake', 'reserve')}
        for name, result in results.items():
            fresh_brake, fresh_reserve = name != 'reserve', name != 'brake'
            for number in result['nums']:
                load = excess = restart = traveled = 0.
                old = new = 1.
                for record in result['trace']['steps']:
                    row = record['horses'].get(str(number))
                    if row is None:
                        break
                    x, move = row['startM'], row['endM'] - row['startM']
                    self.assertAlmostEqual(row['before'], new if fresh_reserve else old)
                    former = 1.4 * max(0., 1. - old - .42 * x / distance) ** 2
                    self.assertAlmostEqual(row['penalty'], 1.4 * min(load, 1.) if fresh_brake else former)
                    extra = {'duel': .23, 'follow': .18, 'early': .18}.get(row['action'], 0.)
                    old = max(old - move * (.42 + extra) / distance - .004 * row['outside'] - .013 * row['restart'], 0.)
                    traveled += move + row['outside']
                    excess += max(row['speed'] - row['cruise'], 0.) * row['duration']
                    restart += row['restart']
                    load = .004 * excess + .013 * restart
                    new = max(0., 1. - .42 * traveled / distance - load)
                    self.assertAlmostEqual(row['load'], load)
                    self.assertAlmostEqual(row['reserve'], new if fresh_reserve else old)
        # 余力は判断のしきい値と加速上限だけに効くので、少数の試行では時計が同じになり得る。余力の帳簿で区別する。
        for a, b in (('load', 'brake'), ('load', 'reserve'), ('brake', 'reserve')):
            self.assertFalse(np.array_equal(results[a]['motion']['reserve'], results[b]['motion']['reserve']), (a, b))
        self.assertFalse(np.array_equal(results['load']['T'], results['reserve']['T']))


if __name__ == '__main__':
    unittest.main()
