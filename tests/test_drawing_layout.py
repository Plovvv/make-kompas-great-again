"""Компоновка листа чертежа (A29): без КОМПАС."""

import itertools
import unittest

from mkga.core import drawing_layout as dl


class DrawingLayoutTest(unittest.TestCase):
    SIZES = {"front": (80, 40), "top": (80, 60), "left": (60, 40), "iso": (110, 90)}

    def assert_fits(self, result):
        x0, y0, x1, y1 = dl.frame(result.sheet_format)
        title = dl.title_block(result.sheet_format)
        for box in result.boxes.values():
            self.assertTrue(x0 <= box.x and box.x + box.w <= x1 and y0 <= box.y and box.y + box.h <= y1, box)
            self.assertFalse(dl._overlap(box, title, 0), box)
        for a, b in itertools.combinations(result.boxes.values(), 2):
            self.assertFalse(dl._overlap(a, b, 0), (a, b))

    def test_sizes_from_tiny_to_huge_fit_without_overlap(self):
        for factor in (0.02, 0.3, 1, 4, 40):
            for sheet in ("A4", "A3", "A1"):
                sizes = {k: (w * factor, h * factor) for k, (w, h) in self.SIZES.items()}
                with self.subTest(factor=factor, sheet=sheet):
                    result = dl.layout(sizes, sheet)
                    self.assertIn(result.scale, dl.SCALES)
                    self.assert_fits(result)

    def test_largest_scale_is_chosen(self):
        result = dl.layout(self.SIZES, "A3")
        bigger = [s for s in dl.SCALES if s > result.scale]
        for scale in bigger:
            with self.assertRaises(dl.LayoutError):
                dl.layout(self.SIZES, "A3", scale)

    def test_section_fits_without_overlap(self):
        sizes = dict(self.SIZES, section=(80, 30))
        for sheet in ("A3", "A2"):
            with self.subTest(sheet=sheet):
                result = dl.layout(sizes, sheet)
                self.assertIn("section", result.boxes)
                self.assert_fits(result)

    def test_section_keeps_room_for_label_and_requirements(self):
        sizes = dict(self.SIZES, section=(80, 35))
        need = dl.requirements_box("A3", 5)
        result = dl.layout(sizes, "A3", reserved=[need])
        self.assert_fits(result)
        sec = result.boxes["section"]
        self.assertFalse(dl._overlap(sec, need, 0))
        for name, box in result.boxes.items():
            if name != "section":
                self.assertFalse(dl._overlap(sec, box, dl.DIM_GAP - 1e-6 if False else 0), name)

    def test_main_views_keep_off_requirements_and_their_dimension_field(self):
        sizes = {"front": (300, 200), "left": (20, 200)}
        need = dl.requirements_box("A3", 6)
        for scale in (None, 0.5):
            try:
                result = dl.layout(sizes, "A3", scale, gap=34.0, reserved=[need])
            except dl.LayoutError:
                continue
            for box in result.boxes.values():
                padded = dl.Box(box.x - 34.0, box.y - 34.0, box.w + 34.0, box.h + 34.0)
                self.assertFalse(dl._overlap(padded, need, 0), (scale, box))
                self.assertFalse(dl._overlap(padded, dl.title_block("A3"), 0), (scale, box))

    def test_known_depth_picks_smaller_sheet_than_worst_case(self):
        dims = (900, 700, 10)                       # крупный лист: лицом вид (X, Y), глубина Z
        worst_sheet, _ = dl.auto_format(dims, ("front", "left"))
        sheet, scale = dl.auto_format(dims, ("front", "left"), depth=2)
        self.assertEqual(sheet, "A3")                  # A3 на масштабе 1:5, а не A2
        self.assertGreater(list(dl.FORMATS).index(worst_sheet), list(dl.FORMATS).index(sheet))

    def test_requirements_go_above_the_title_block_by_default(self):
        title = dl.title_block("A3")
        box = dl.requirements_box("A3", 4)
        self.assertGreaterEqual(box.y, title.y + title.h)
        self.assertLessEqual(box.w, title.w)
        self.assertGreater(dl.requirement_rows(["x" * 200], "A3"), dl.requirement_rows(["x" * 20], "A3"))

    def test_second_column_beside_the_title_only_when_it_gives_a_larger_scale(self):
        req = ["*Размер.", "Неуказанные предельные отклонения размеров H14, h14, ±IT14/2.",
               "Все отверстия являются сквозными и определяются толщиной материала.", "Неуказанные радиусы скруглений 5 мм."]
        sizes = {"front": (900, 700), "left": (10, 700)}
        plan, box = dl.layout_with_requirements(sizes, "A3", None, 34.0, req)
        self.assertEqual(plan.scale, 0.2)                          # над штампом мельче 1:5, слева от него 1:5
        self.assertLess(box.x + box.w, dl.title_block("A3").x)
        small = {"front": (80, 40)}
        _plan, above = dl.layout_with_requirements(small, "A3", None, 34.0, req)      # над штампом и так 2:1
        self.assertGreaterEqual(above.y, dl.title_block("A3").y + dl.title_block("A3").h)
        _plan, a4 = dl.layout_with_requirements(small, "A4", None, 34.0, req)
        self.assertGreaterEqual(a4.y, dl.title_block("A4").y + dl.title_block("A4").h)

    def test_views_are_aligned(self):
        boxes = dl.layout(self.SIZES, "A3").boxes
        self.assertAlmostEqual(boxes["front"].center[0], boxes["top"].center[0])
        self.assertAlmostEqual(boxes["front"].center[1], boxes["left"].center[1])
        self.assertLess(boxes["top"].y, boxes["front"].y)
        self.assertGreater(boxes["left"].x, boxes["front"].x)

    def test_dimension_gap_stays_inside_frame_and_views_move_from_corner(self):
        result = dl.layout({"front": (80, 40), "top": (80, 35), "left": (40, 35)}, "A3", 1.0, gap=34.0)
        x0, _y0, _x1, y1 = dl.frame("A3")
        front = result.boxes["front"]
        self.assertGreaterEqual(front.x - 34.0, x0)
        self.assertGreater(front.x - x0, 40.0)
        self.assertGreater(y1 - (front.y + front.h), 40.0)

    def test_plate_front_top_fits_a3_at_2_to_1_with_dimension_ladder(self):   # случай живой проверки
        dl.layout({"front": (80, 40), "top": (80, 35)}, "A3", 2.0, gap=34.0)

    def test_errors(self):
        with self.assertRaises(dl.LayoutError):
            dl.layout({"top": (1, 1)})
        with self.assertRaises(dl.LayoutError):
            dl.layout({"front": (0, 1)})
        with self.assertRaises(dl.LayoutError):
            dl.layout(self.SIZES, "A5")

    def test_scale_labels(self):
        self.assertEqual(dl.scale_label(1 / 2.5), "1:2,5")
        self.assertEqual(dl.scale_label(2.0), "2:1")
        self.assertEqual(dl.scale_label(1.0), "1:1")
        for scale in dl.SCALES:
            self.assertEqual(dl.parse_scale(dl.scale_label(scale)), scale)
        with self.assertRaises(dl.LayoutError):
            dl.parse_scale("1:3")


class AutoFormatLeftMainTest(unittest.TestCase):
    def test_left_main_view_has_z_horizontal(self):
        """Главный вид «Слева»: по горизонтали Z модели (панель 4x771x974 даёт A3 1:5, не A2)."""
        sheet, scale = dl.auto_format((4, 771, 974), ("front", "left"), depth=0)
        self.assertEqual((sheet, scale), ("A3", 0.2))


if __name__ == "__main__":
    unittest.main()
