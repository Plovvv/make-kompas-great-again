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

    def test_many_holes_make_one_chain_not_a_ladder(self):
        holes = tuple(dd.Circle(-60 + 30 * i, 0, 3) for i in range(5))
        front = dd.View("front", (-80, -20, 80, 20), "x", "y", holes)
        horizontal = [d for d in dd.plan([front], roomy=True) if isinstance(d, dd.Linear) and d.horizontal]
        chain_offset = dd.FIRST_OFFSET + dd.STEP       # место под числа на полках у тесных звеньев
        chain = [d for d in horizontal if d.offset == chain_offset]
        self.assertEqual([d.value for d in chain], [20, 30, 30, 30, 30])
        self.assertEqual(sorted({d.offset for d in horizontal}), [chain_offset, chain_offset + dd.STEP])

    def test_compact_plan_keeps_the_chain_near_the_view(self):
        holes = tuple(dd.Circle(-60 + 30 * i, 0, 3) for i in range(5))
        front = dd.View("front", (-80, -20, 80, 20), "x", "y", holes)
        offsets = sorted({d.offset for d in dd.plan([front]) if isinstance(d, dd.Linear) and d.horizontal})
        self.assertEqual(offsets, [dd.FIRST_OFFSET, dd.FIRST_OFFSET + dd.STEP])

    def test_vertical_chain_leaves_room_for_shelf_text(self):
        holes = tuple(dd.Circle(0, -30 + 15 * i, 3) for i in range(5))
        front = dd.View("front", (-20, -40, 20, 40), "x", "y", holes)
        vertical = [d for d in dd.plan([front], roomy=True) if isinstance(d, dd.Linear) and not d.horizontal]
        self.assertEqual(sorted({d.offset for d in vertical}),
                         [dd.FIRST_OFFSET + dd.STEP, dd.FIRST_OFFSET + 3 * dd.STEP])

    def test_few_holes_keep_positions_from_edge(self):
        front = dd.View("front", (-40, -20, 40, 20), "x", "y", (dd.Circle(-20, 0, 6), dd.Circle(20, 0, 6)))
        values = [d.value for d in dd.plan([front]) if isinstance(d, dd.Linear) and d.horizontal]
        self.assertEqual(values, [20, 60, 80])

    def test_crowded_dimensions_are_found_by_scale(self):
        planned = [dd.Linear("front", (0, 0), (4, 0), True, 10.0, 4.0), dd.Linear("front", (0, 0), (80, 0), True, 18.0, 80.0)]
        self.assertEqual([d.value for d in dd.crowded(planned, 1.0)], [4.0])
        self.assertEqual(dd.crowded(planned, 4.0), [])


if __name__ == "__main__":
    unittest.main()
