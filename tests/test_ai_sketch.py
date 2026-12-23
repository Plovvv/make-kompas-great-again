"""Набросок на снимке вида (A37): фигуры, отрисовка, описание; окно (при наличии дисплея)."""

import os
import unittest

from mkga import png
from mkga.ai import sketch as sk


def base_png(w=120, h=80, color=(200, 200, 200)):
    return png.encode(png.Pixels(w, h, bytes(color + (255,)) * (w * h)))


def pixel(data, x, y):
    px = png.decode(data)
    i = (y * px.width + x) * 4
    return tuple(px.rgba[i:i + 3])


class SketchModelTests(unittest.TestCase):
    def test_line_draws_color_and_keeps_size(self):
        out = sk.render(base_png(), [sk.Shape("line", [(10, 40), (100, 40)], (230, 40, 40), 4)])
        self.assertEqual(pixel(out, 50, 40), (230, 40, 40))
        self.assertEqual(pixel(out, 50, 70), (200, 200, 200))
        self.assertEqual((png.decode(out).width, png.decode(out).height), (120, 80))

    def test_marker_is_translucent(self):
        out = sk.render(base_png(), [sk.Shape("marker", [(10, 40), (100, 40)], (250, 200, 0), 4)])
        r, g, b = pixel(out, 50, 40)
        self.assertTrue(200 < r < 250 and b < 200)

    def test_circle_and_rect_outline_only(self):
        out = sk.render(base_png(), [sk.Shape("rect", [(20, 10), (100, 70)], (0, 0, 255), 3),
                                     sk.Shape("circle", [(40, 20), (80, 60)], (0, 255, 0), 3)])
        self.assertEqual(pixel(out, 20, 40), (0, 0, 255))
        self.assertEqual(pixel(out, 60, 40), (200, 200, 200))        # внутри пусто
        self.assertEqual(pixel(out, 80, 40), (0, 255, 0))

    def test_label_numbers_and_description(self):
        s = sk.Sketch()
        s.add(sk.Shape("label", [(30, 30)], text="отверстие Ø6"))
        s.add(sk.Shape("label", [(80, 30)], text="фаска"))
        self.assertEqual([x.number for x in s.labels], [1, 2])
        text = sk.describe(s, "Вид: изометрия.")
        self.assertIn("Метка 1: отверстие Ø6", text)
        self.assertIn("Метка 2: фаска", text)
        self.assertIn("Вид: изометрия.", text)
        out = sk.render(base_png(), s.shapes)
        self.assertEqual(pixel(out, 30, 42), (230, 40, 40))

    def test_undo_redo_and_eraser(self):
        s = sk.Sketch()
        s.add(sk.Shape("line", [(0, 0), (50, 0)]))
        s.add(sk.Shape("rect", [(10, 10), (60, 60)]))
        self.assertTrue(s.undo())
        self.assertEqual(len(s.shapes), 1)
        self.assertTrue(s.redo())
        self.assertEqual(len(s.shapes), 2)
        self.assertFalse(s.remove_at(300, 300))
        self.assertTrue(s.remove_at(30, 10))                       # по ребру прямоугольника
        self.assertEqual([x.kind for x in s.shapes], ["line"])
        s.add(sk.Shape("pen", [(1, 1), (2, 2)]))
        self.assertFalse(s.redo())                                  # новая фигура сбрасывает повтор

    def test_crop(self):
        out = sk.render(base_png(), [], (10, 10, 50, 40))
        px = png.decode(out)
        self.assertEqual((px.width, px.height), (40, 30))
        with self.assertRaises(ValueError):
            sk.render(base_png(), [], (10, 10, 12, 12))

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            sk.Shape("star", [(0, 0)])


@unittest.skipUnless(os.environ.get("DISPLAY") or os.name == "nt", "нужен дисплей")
class SketchWindowTests(unittest.TestCase):
    def test_window_draws_and_applies(self):
        import tkinter as tk
        import sys
        sys.path.insert(0, "mods/agent")
        from mkga_agent.sketch_ui import open_sketch
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("нет дисплея")
        self.addCleanup(root.destroy)
        got = {}
        win = open_sketch(root, base_png(300, 200), "Вид: тест.", lambda d, t: got.update(data=d, text=t))
        win.update()

        class Ev:
            def __init__(self, x, y):
                self.x, self.y = x, y
        win.tool.set("line")
        win._press(Ev(20, 50)); win._drag(Ev(100, 50)); win._release(Ev(100, 50))
        win.tool.set("crop")
        win._press(Ev(10, 10)); win._drag(Ev(150, 100)); win._release(Ev(150, 100))
        self.assertEqual(len(win.sketch.shapes), 1)
        win.undo(); self.assertEqual(len(win.sketch.shapes), 0)
        win.redo(); self.assertEqual(len(win.sketch.shapes), 1)
        win.apply()
        self.assertTrue(got["data"].startswith(b"\x89PNG"))
        self.assertIn("Вид: тест.", got["text"])
        self.assertLess(png.decode(got["data"]).width, 300)

    def test_small_snapshot_window_shows_all_tools_and_buttons(self):
        """Живой v25 (23.12.2026): снимок 284x302 давал окно 174x301, кнопки были обрезаны."""
        import sys
        import tkinter as tk
        sys.path.insert(0, "mods/agent")
        from mkga_agent.sketch_ui import open_sketch
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("нет дисплея")
        self.addCleanup(root.destroy)
        win = open_sketch(root, base_png(284, 302), "")
        win.update()
        self.assertGreaterEqual(win.scale, 1.0)                  # маленькая картинка не уменьшается
        self.assertLessEqual(win.winfo_height(), win.winfo_screenheight() - win.theme.px(120))   # низ не уходит за экран
        self.assertGreaterEqual(win.winfo_width(), win.theme.px(660) - 2)
        for widget in (win.ok_btn, win.undo_btn, *win.tool_buttons.values()):
            self.assertTrue(widget.winfo_ismapped())
            right = widget.winfo_rootx() + widget.winfo_width()
            bottom = widget.winfo_rooty() + widget.winfo_height()
            self.assertLessEqual(right, win.winfo_rootx() + win.winfo_width())
            self.assertLessEqual(bottom, win.winfo_rooty() + win.winfo_height())

        class Ev:
            def __init__(self, x, y):
                self.x, self.y = x, y
        win.tool.set("line")
        win._press(Ev(0, 0)); win._drag(Ev(win._photo.width() - 1, 0)); win._release(Ev(win._photo.width() - 1, 0))
        x2 = win.sketch.shapes[0].points[1][0]
        self.assertAlmostEqual(x2, 283, delta=1.5)               # экранные координаты пересчитаны в пиксели снимка


if __name__ == "__main__":
    unittest.main()
