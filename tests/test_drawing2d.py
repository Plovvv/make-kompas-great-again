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


if __name__ == "__main__":
    unittest.main()
