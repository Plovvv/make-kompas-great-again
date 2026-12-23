"""Расстановка размеров чертежа (A29): без КОМПАС."""

import unittest

from mkga.core import drawing_dims as dd


class PlanTest(unittest.TestCase):
    def views(self):
        holes = (dd.Circle(-20, 0, 6), dd.Circle(20, 0, 6))
        front = dd.View("front", (-40, -20, 40, 20), "x", "y", holes)
        top = dd.View("top", (-40, -35, 40, 0), "x", "z")
        left = dd.View("left", (-20, -35, 20, 0), "y", "z")
        return [front, top, left]

    def test_each_overall_size_once(self):
        linear = [d for d in dd.plan(self.views()) if isinstance(d, dd.Linear)]
        self.assertEqual(sorted(d.value for d in linear if d.value in (80, 40, 35)), [35, 40, 80])

    def test_diameter_once_with_count(self):
        diameters = [d for d in dd.plan(self.views()) if isinstance(d, dd.Diameter)]
        self.assertEqual(len(diameters), 1)
        self.assertEqual(diameters[0].prefix, "2 отв. ")

    def test_hole_positions_and_ladder(self):
        front = [d for d in dd.plan(self.views()) if isinstance(d, dd.Linear) and d.view == "front" and d.horizontal]
        self.assertEqual([d.value for d in front], [20, 60, 80])
        offsets = [d.offset for d in front]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual(len(set(offsets)), 3)


if __name__ == "__main__":
    unittest.main()
