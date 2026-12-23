"""Чертёж по модели (A29): преобразование окружностей модели в вид, без КОМПАС."""

import unittest

from mkga.core import drawing2d as d2
from mkga.core import drawing_dims as dd


class DimensionViewTest(unittest.TestCase):
    MODEL = d2.ModelData(bbox=(-40, -20, 0, 40, 20, 35), circles=[
        ((-20, 0, 0), (0, 0, 1), 6), ((-20, 0, 10), (0, 0, -1), 6), ((20, 0, 35), (0, 0, 1), 10)])

    def view(self, basis):
        item = d2._View("v", None, basis, (0, 0, 0, 0))
        corners = [item.project((x, y, z)) for x in (-40, 40) for y in (-20, 20) for z in (0, 35)]
        item.box = (min(c[0] for c in corners), min(c[1] for c in corners),
                    max(c[0] for c in corners), max(c[1] for c in corners))
        return d2.dimension_view(item, self.MODEL)

    def test_front_view_sees_circles_once(self):
        view = self.view(((1, 0), (0, 1), (0, 0)))
        self.assertEqual((view.h_axis, view.v_axis), ("x", "y"))
        self.assertEqual(sorted(c.r for c in view.circles), [6, 10])

    def test_top_view_has_no_face_on_circles(self):
        view = self.view(((1, 0), (0, 0), (0, -1)))
        self.assertEqual((view.h_axis, view.v_axis), ("x", "z"))
        self.assertEqual(view.circles, ())
        self.assertEqual(view.bbox, (-40, -35, 40, 0))
        sizes = [d.value for d in dd.plan([view]) if isinstance(d, dd.Linear)]
        self.assertEqual(sorted(sizes), [25, 35, 80])   # 25: бобышка, от нижнего края вида


class SectionAndRequirementsTest(unittest.TestCase):
    MODEL = DimensionViewTest.MODEL

    def items(self):
        front = d2._View("front", None, ((1, 0), (0, 1), (0, 0)), (-40, -20, 40, 20))
        top = d2._View("top", None, ((1, 0), (0, 0), (0, -1)), (-40, -35, 40, 0))
        return [front, top]

    def test_section_goes_through_largest_face_on_circle(self):
        item, line = d2.section_plan(self.items(), self.MODEL)
        self.assertEqual(item.name, "front")
        self.assertEqual(line, (-45.0, 0, 45.0, 0))

    def test_section_without_circles_goes_through_middle(self):
        item, line = d2.section_plan(self.items(), d2.ModelData(bbox=self.MODEL.bbox))
        self.assertEqual((item.name, line[1], line[3]), ("front", 0.0, 0.0))

    def test_section_on_view_without_it_is_refused(self):
        with self.assertRaises(d2.dl.LayoutError):
            d2.section_plan(self.items(), self.MODEL, "left")

    def test_checks(self):
        self.assertEqual(d2.check_section(None), (False, None))
        self.assertEqual(d2.check_section(True), (True, None))
        self.assertEqual(d2.check_section({"view": "top"}), (True, "top"))
        with self.assertRaises(d2.dl.LayoutError):
            d2.check_section({"view": "iso"})
        self.assertEqual(d2.check_requirements([" a ", ""]), ["a"])
        with self.assertRaises(d2.dl.LayoutError):
            d2.check_requirements(["x"] * 13)
        with self.assertRaises(d2.dl.LayoutError):
            d2.check_requirements("text")


if __name__ == "__main__":
    unittest.main()


class UnfoldHelpersTest(unittest.TestCase):
    def test_check_unfold(self):
        self.assertFalse(d2.check_unfold(None))
        self.assertTrue(d2.check_unfold(True))
        with self.assertRaises(d2.dl.LayoutError):
            d2.check_unfold("yes")

    def test_flat_box_follows_old_orientation(self):
        flat = (-40.0, -30.0, 0.0, 65.969, 30.0, 2.0)          # 105,969 x 60 x 2
        wide = d2.flat_box(flat, (0, 0, 80, 60))
        self.assertAlmostEqual(wide[2] - wide[0], 105.969, places=3)
        self.assertAlmostEqual(wide[3] - wide[1], 60.0, places=3)
        tall = d2.flat_box(flat, (0, 0, 60, 80))
        self.assertAlmostEqual(tall[2] - tall[0], 60.0, places=3)
        self.assertAlmostEqual(tall[3] - tall[1], 105.969, places=3)

    def test_flat_dimensions_cover_the_box(self):
        item = d2._View("front", None, (), (-52.9845, -30.0, 52.9845, 30.0))
        length, width = d2.flat_dimensions(item)
        self.assertTrue(length.horizontal)
        self.assertAlmostEqual(length.value, 105.969, places=3)
        self.assertFalse(width.horizontal)
        self.assertAlmostEqual(width.value, 60.0, places=3)
