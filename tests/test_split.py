"""Подвижные границы (mkga/ui/split.py) и прокручиваемая область (mkga/ui/scroll.py): логика без дисплея и окно."""

import os
import unittest

from mkga.ui import split
from mkga.ui.scroll import needs_scroll, scroll_fraction_to_show


class SplitLogicTests(unittest.TestCase):
    def test_clamp_keeps_minimums(self):
        pos = split.clamp_positions([10, 880], [150, 200, 150], 900, 8)
        sizes = split.sizes_from_positions(pos, 900, 8)
        self.assertEqual(pos, [150, 742])
        self.assertTrue(all(s >= m for s, m in zip(sizes, [150, 200, 150])))

    def test_clamp_no_room_shrinks_proportionally(self):
        pos = split.clamp_positions([0, 0], [300, 300, 300], 400, 8)
        sizes = split.sizes_from_positions(pos, 400, 8)
        self.assertTrue(all(s > 0 for s in sizes), sizes)

    def test_clamp_leaves_valid_positions(self):
        self.assertEqual(split.clamp_positions([300, 600], [100, 100, 100], 900, 8), [300, 600])

    def test_default_gives_extra_to_weighted(self):
        pos = split.default_positions([200, 200, 200], [0, 0, 1], [100, 100, 100], 1000, 8)
        self.assertEqual(split.sizes_from_positions(pos, 1000, 8), [200, 200, 584])

    def test_default_shrinks_when_short(self):
        pos = split.default_positions([400, 400], [1, 1], [100, 100], 600, 8)
        sizes = split.sizes_from_positions(pos, 600, 8)
        self.assertEqual(sum(sizes) + 8, 600)
        self.assertTrue(all(s >= 100 for s in sizes))

    def test_fractions_round_trip(self):
        self.assertEqual(split.from_fractions(split.to_fractions([250, 750], 1000), 1000), [250, 750])
        self.assertEqual(split.to_fractions([1], 0), [])

    def test_single_pane(self):
        self.assertEqual(split.clamp_positions([], [100], 500, 8), [])


class ScrollLogicTests(unittest.TestCase):
    def test_needs_scroll(self):
        self.assertTrue(needs_scroll(500, 300))
        self.assertFalse(needs_scroll(300, 300))

    def test_fraction_to_show(self):
        self.assertIsNone(scroll_fraction_to_show(10, 50, 1000, 300, 0.0))      # уже видно
        self.assertAlmostEqual(scroll_fraction_to_show(900, 950, 1000, 300, 0.0), 0.65)   # к нижнему краю
        self.assertAlmostEqual(scroll_fraction_to_show(100, 150, 1000, 300, 0.5), 0.1)    # к верхнему краю
        self.assertIsNone(scroll_fraction_to_show(0, 50, 200, 300, 0.0))        # всё помещается


@unittest.skipUnless(os.environ.get("DISPLAY") or os.name == "nt", "нужен дисплей")
class SplitWindowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from mkga.ui.theme import apply_theme
        self.tk = tk
        self.root = tk.Tk()
        apply_theme(self.root)
        self.root.geometry("900x500")

    def tearDown(self):
        self.root.destroy()

    def test_drag_clamp_save_restore(self):
        from tkinter import ttk
        from mkga.ui.scroll import ScrollFrame

        class Store(dict):
            def set(self, k, v):
                self[k] = v

        store = Store()
        sp = split.Split(self.root, "horizontal", key="m", settings=store)
        a, c = ttk.Frame(sp, width=50), ttk.Frame(sp, width=50)
        b = ScrollFrame(sp)
        for i in range(40):
            ttk.Entry(b.inner).grid(row=i, column=0, sticky="ew")
        sp.add_pane(a, min_px=150, weight=0)
        sp.add_pane(b, min_px=200, weight=1)
        sp.add_pane(c, min_px=150, weight=0)
        sp.pack(fill="both", expand=True)
        self.root.update()
        self.root.update()
        self.assertTrue(b.scrollable)
        sp.set_positions([10, 880])
        self.root.update()
        self.assertEqual(sp.positions(), [150, 900 - 150 - sp.sash_px])
        x = sp.positions()[0] + 2
        sp.event_generate("<ButtonPress-1>", x=x, y=100)
        sp.event_generate("<B1-Motion>", x=400, y=100)
        sp.event_generate("<ButtonRelease-1>", x=400, y=100)
        self.root.update()
        self.assertEqual(sp.positions()[0], 400)
        self.assertIn("split.m", store)
        last = b.inner.winfo_children()[-1]
        b.see(last)
        self.root.update()
        self.assertEqual(b.canvas.yview()[1], 1.0)
        # новая панель с теми же настройками восстанавливает положение
        sp2 = split.Split(self.root, "horizontal", key="m", settings=store)
        for _ in range(3):
            sp2.add_pane(ttk.Frame(sp2, width=50), min_px=150, weight=1)
        sp.pack_forget()
        sp2.pack(fill="both", expand=True)
        self.root.update()
        self.root.update()
        self.assertAlmostEqual(sp2.positions()[0], 400, delta=2)
        sp2.reset()
        self.assertIsNone(store["split.m"])

    def test_drag_works_when_window_is_at_its_natural_size(self):
        # замечание владельца 16.12: при окне по размеру содержимого граница не двигалась (минимум = содержимое)
        from tkinter import ttk
        sp = split.Split(self.root, "horizontal", key=None, settings=None)
        panes = [ttk.Frame(sp, width=300, height=100) for _ in range(3)]
        for p in panes:
            sp.add_pane(p, min_px=100, weight=1)
        sp.pack(fill="both", expand=True)
        self.root.geometry(f"{sp.natural_size()}x200")
        self.root.update()
        self.root.update()
        start = sp.positions()[0]
        x = start + 2
        sp.event_generate("<ButtonPress-1>", x=x, y=50)
        sp.event_generate("<B1-Motion>", x=x - 120, y=50)
        sp.event_generate("<ButtonRelease-1>", x=x - 120, y=50)
        self.root.update()
        self.assertLess(sp.positions()[0], start - 100)
        self.assertGreaterEqual(sp.positions()[0], 100)

    def test_set_visible_keeps_order_and_minimums(self):
        from tkinter import ttk
        sp = split.Split(self.root, "horizontal", key="v", settings=None)
        panes = [ttk.Frame(sp, width=50) for _ in range(3)]
        for i, p in enumerate(panes):
            sp.add_pane(p, min_px=100 + i, weight=1)
        sp.pack(fill="both", expand=True)
        self.root.update()
        sp.set_visible(panes[0], False)
        self.assertEqual(sp._mins, [101, 102])
        self.assertEqual(sp._settings_key, "split.v.2")
        sp.set_visible(panes[0], True)
        sp.set_visible(panes[2], False)
        sp.set_visible(panes[2], True)              # вставка в конец
        self.root.update()
        self.assertEqual([str(x) for x in sp.panes()], [str(p) for p in panes])
        self.assertEqual(sp._mins, [100, 101, 102])
        self.assertEqual(sp._settings_key, "split.v")


if __name__ == "__main__":
    unittest.main()
