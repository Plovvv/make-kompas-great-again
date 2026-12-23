"""Расчёт посадочного места для постановки детали в отверстие (M03, `mkga.core.fasten`), без КОМПАС."""

import unittest

from mkga.core import fasten


def hole(point, direction=(0, 0, 1), r=3.3):
    return {"kind": "face", "surface": "cylinder", "radius": r, "hole": True, "axis_point": point,
            "axis_dir": direction}


def plane(point, normal):
    return {"kind": "face", "surface": "plane", "point": point, "normal": normal}


class SeatTests(unittest.TestCase):
    def test_axis_meets_the_plane(self):
        seat = fasten.seat_from(hole((8, 5, -40), (0, 0, -1)), plane((0, 0, 10), (0, 0, 1)))
        self.assertEqual(seat.point, (8.0, 5.0, 10.0))
        self.assertEqual(seat.normal, (0.0, 0.0, 1.0))

    def test_placement_puts_the_top_above_the_plane_and_the_body_into_the_material(self):
        seat = fasten.seat_from(hole((8, 5, 0)), plane((0, 0, 10), (0, 0, 1)))
        origin, m = fasten.placement_for(seat, 6.0)
        self.assertEqual(origin, (8.0, 5.0, 16.0))
        y = tuple(m[r][1] for r in range(3))
        x = tuple(m[r][0] for r in range(3))
        z = tuple(m[r][2] for r in range(3))
        self.assertEqual(y, (0.0, 0.0, 1.0))
        cross = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
        self.assertEqual(tuple(round(c, 12) for c in cross), z)      # правая тройка

    def test_from_below_and_along_x(self):
        for normal in ((0, 0, -1), (1, 0, 0), (0, -1, 0)):
            with self.subTest(normal=normal):
                seat = fasten.seat_from(hole((1, 2, 3), normal), plane((0, 0, 0), normal))
                origin, m = fasten.placement_for(seat, 2.0)
                self.assertEqual(tuple(m[r][1] for r in range(3)), tuple(float(c) for c in normal))
                for r in range(3):
                    self.assertAlmostEqual(sum(m[r][c] * m[r][c] for c in range(3)), 1.0)

    def test_circle_edge_works_as_a_hole(self):
        edge = {"kind": "edge", "curve": "circle", "radius": 3.3, "axis_point": (4, 4, 10), "axis_dir": (0, 0, -1)}
        self.assertTrue(fasten.is_hole(edge))
        seat = fasten.seat_from_selection([edge, plane((0, 0, 10), (0, 0, 1))])
        self.assertEqual(seat.point, (4.0, 4.0, 10.0))
        self.assertAlmostEqual(seat.radius, 3.3)
        # ребро без прочитанной оси (дуга, отрезок) отверстием не считается
        self.assertFalse(fasten.is_hole({"kind": "edge", "curve": "arc", "radius": 3.3}))
        self.assertFalse(fasten.is_hole({"kind": "edge", "curve": "circle", "radius": 3.3}))

    def test_bad_selection_is_explained(self):
        with self.assertRaises(fasten.FastenError):
            fasten.seat_from(hole((0, 0, 0), (1, 0, 0)), plane((0, 0, 0), (0, 0, 1)))
        with self.assertRaises(fasten.FastenError):
            fasten.seat_from_selection([plane((0, 0, 0), (0, 0, 1))])
        seat = fasten.seat_from_selection([plane((0, 0, 2), (0, 0, 1)), hole((4, 4, 0))])
        self.assertEqual(seat.point, (4.0, 4.0, 2.0))


class SlotTests(unittest.TestCase):
    def test_slot_axis_is_in_the_middle(self):
        slot = fasten.slot_from(hole((-10, 0, 5)), hole((10, 0, 5)))
        self.assertEqual(slot["axis_point"], (0.0, 0.0, 5.0))
        self.assertAlmostEqual(slot["slot_half"], 10.0)
        self.assertAlmostEqual(slot["radius"], 3.3)
        seat = fasten.seat_from(slot, plane((0, 0, 8), (0, 0, 1)))
        self.assertEqual(seat.point, (0.0, 0.0, 8.0))

    def test_walls_at_different_heights_and_opposite_axes(self):
        slot = fasten.slot_from(hole((0, -2, 0), (0, 0, 1)), hole((0, 2, 7), (0, 0, -1)))
        self.assertEqual(slot["axis_point"][:2], (0.0, 0.0))
        self.assertAlmostEqual(slot["slot_half"], 2.0)

    def test_not_a_slot_is_explained(self):
        for a, b in ((hole((0, 0, 0)), hole((5, 0, 0), (1, 0, 0))),      # оси не параллельны
                     (hole((0, 0, 0)), hole((5, 0, 0), r=2.0)),          # радиусы разные
                     (hole((0, 0, 0)), hole((0, 0, 9))),                 # одна ось
                     (hole((0, 0, 0)), {"kind": "edge", "curve": "arc", "radius": 3.3})):
            with self.subTest(b=b), self.assertRaises(fasten.FastenError):
                fasten.slot_from(a, b)


class OrderPlanesTests(unittest.TestCase):
    def plane(self, y, ny):
        return {"surface": "plane", "point": (0.0, y, 0.0), "normal": (0.0, ny, 0.0)}

    def test_upper_face_is_the_one_looking_up_along_y(self):
        top, bottom = self.plane(10.0, 1.0), self.plane(0.0, -1.0)
        self.assertEqual(fasten.order_planes(top, bottom), (0, 10.0))
        self.assertEqual(fasten.order_planes(bottom, top), (1, 10.0))
        self.assertEqual(fasten.order_planes(top, bottom, swap=True), (1, 10.0))

    def test_faces_that_do_not_bound_a_plate_are_refused(self):
        with self.assertRaises(fasten.FastenError):
            fasten.order_planes(self.plane(10.0, 1.0), self.plane(0.0, 1.0))       # смотрят в одну сторону
        with self.assertRaises(fasten.FastenError):
            fasten.order_planes(self.plane(0.0, 1.0), self.plane(10.0, -1.0))      # смотрят друг на друга


if __name__ == "__main__":
    unittest.main()


class CountersinkTests(unittest.TestCase):
    """Зенковка 90° у отверстия и где встанет верх потайной головки (18.12.2026)."""

    HEAD = {"dk": 12.0, "k": 3.3, "d": 6.0}          # DIN 7991 M6: rim 0,3

    def cone(self, rc, slope=1.0, axis=(0, 0, 1), point=(8, 5, 10)):
        # кольца (t, r) вдоль оси от точки на уровне плоскости: ниже плоскости радиус меньше
        return {"kind": "face", "surface": "cone", "axis_point": point, "axis_dir": axis,
                "rings": [(-2.0 * axis[2], rc - 2.0 * slope), (-0.5 * axis[2], rc - 0.5 * slope)]}

    def seat(self):
        return fasten.seat_from(hole((8, 5, 0)), plane((0, 0, 10), (0, 0, 1)))

    def test_head_flush_and_proud(self):
        self.assertAlmostEqual(fasten.countersink_height(self.seat(), self.cone(6.3), self.HEAD), 0.0)
        self.assertAlmostEqual(fasten.countersink_height(self.seat(), self.cone(5.8), self.HEAD), 0.5)
        self.assertAlmostEqual(fasten.countersink_height(self.seat(), self.cone(6.8), self.HEAD), -0.5)
        # ось грани направлена в другую сторону: то же самое
        self.assertAlmostEqual(fasten.countersink_height(self.seat(), self.cone(6.3, axis=(0, 0, -1)), self.HEAD), 0.0)

    def test_not_a_countersink(self):
        self.assertIsNone(fasten.countersink_height(self.seat(), self.cone(6.3, slope=0.58), self.HEAD))  # 120°
        self.assertIsNone(fasten.countersink_height(self.seat(), self.cone(6.3, slope=-1.0), self.HEAD))  # раскрыт вниз
        self.assertIsNone(fasten.countersink_height(self.seat(), self.cone(6.3, point=(9, 5, 10)), self.HEAD))
        self.assertIsNone(fasten.countersink_height(self.seat(), hole((8, 5, 0)), self.HEAD))

    def test_cone_face_is_a_hole_and_same_axis_is_one_hole(self):
        cone = self.cone(6.3)
        self.assertTrue(fasten.is_hole(cone))
        seat = fasten.seat_from(cone, plane((0, 0, 10), (0, 0, 1)))
        self.assertEqual(seat.point, (8.0, 5.0, 10.0))
        self.assertTrue(fasten.same_axis(cone, hole((8, 5, -40), (0, 0, -1))))
        self.assertFalse(fasten.same_axis(cone, hole((20, 5, 0))))
