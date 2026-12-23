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


class StaggerPlanTest(unittest.TestCase):
    def test_two_tiers_when_half_length_fits(self):
        # звенья по 8 мм, число 12 мм: 2·8 >= 14, хватает двух ярусов, выносится каждое второе
        lengths, widths = [8.0] * 4, [12.0] * 4
        self.assertEqual(d2.stagger_plan(lengths, widths), [1, 3])
        self.assertEqual(d2.fan_runs(lengths, widths), [])

    def test_fan_when_two_tiers_not_enough(self):
        # звенья по 4,4 мм: два яруса не спасают, серия разводится веером целиком
        lengths, widths = [30.0, 4.4, 4.4, 4.4, 4.4, 30.0], [14.0] + [12.0] * 4 + [14.0]
        self.assertEqual(d2.stagger_plan(lengths, widths), [])
        self.assertEqual(d2.fan_runs(lengths, widths), [[1, 2, 3, 4]])

    def test_single_tight_link_is_left(self):
        self.assertEqual(d2.fan_runs([30.0, 5.0, 30.0], [14.0, 12.0, 14.0]), [])
