"""Orientation and spacing of the standard horizontal race diagram."""
import math
import unittest

from field_inset import W, H, positions, inside_on_right
from film37.overlay import web_route


class SideTest(unittest.TestCase):
    def test_course_basis_and_unknown_route(self):
        for sign in (1, -1):
            # Heading +x, outward +Y in Blender is outward -z on the Web.
            track = web_route({'route': [[i, 0, 0, 0, sign] for i in range(3)]})
            self.assertEqual(inside_on_right(track, 2, 1), sign == 1)
            track[1][5] *= -1
            with self.assertRaises(ValueError):
                inside_on_right(track, 2, 1)

    def test_order_and_lead_change(self):
        rows = [(18, {7: (0, 1), 4: (4, 4), 9: (8, 8)}),
                (30, {7: (9, 1), 4: (4, 4), 9: (0, 8)})]
        for clockwise in (True,False):
            for (_,group),(labels,span,x0,dx,pins) in zip(rows,positions(rows,clockwise),strict=True):
                self.assertEqual(dx>0,clockwise)
                self.assertEqual(span,max(gap for gap,lane in group.values()))
                self.assertEqual(labels,pins)
                self.assertLess(pins[7][1],pins[4][1])
                self.assertLess(pins[4][1],pins[9][1])
                for n,(gap,lane) in group.items():
                    self.assertAlmostEqual(pins[n][0],x0+gap*dx)
                lead = min(group,key=lambda n:group[n][0])
                edge = min if clockwise else max
                self.assertEqual(labels[lead][0],edge(x for x,y in labels.values()))

    def test_eighteen_starters_and_symmetry(self):
        rows = [(step, {n: ((n-1)*step/40, n*1.36) for n in range(1,19)})
                for step in range(10)]
        left = positions(rows, True)
        right = positions(rows, False)
        self.assertEqual(len(set(x for x,y in left[0][4].values())), 1)
        for a,b in zip(left,right,strict=True):
            for j in (0,4):
                self.assertEqual(len(a[j]),18)
                for n,(x,y) in a[j].items():
                    self.assertEqual(b[j][n],(W-x,y))
                    self.assertTrue(18<=x<=W-18 and 84<=y<=H-18)
            self.assertGreaterEqual(min(math.dist(a[0][i],a[0][j])
                                        for i in a[0] for j in a[0] if i<j),28)
