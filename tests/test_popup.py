"""Всплывающее меню MKGA (mkga/ui/popup.py): состав, размещение, мышь, клавиатура, закрытие."""

from __future__ import annotations

import tkinter as tk
import unittest
from types import SimpleNamespace

from tests.test_ui import display_available

from mkga.ui.popup import PopupMenu, work_area
from mkga.ui.theme import DARK, LIGHT, apply_theme


@unittest.skipUnless(display_available(), "нужен дисплей для tkinter")
class PopupMenuTests(unittest.TestCase):
    PALETTE = LIGHT

    def setUp(self) -> None:
        self.root = tk.Tk()
        self.theme = apply_theme(self.root, self.PALETTE)
        self.root.geometry("400x300+100+100")
        self.root.update()
        self.picked: list[str] = []
        self.menu = PopupMenu(self.root, self.theme)
        self.menu.add_command(label="Первый", command=lambda: self.picked.append("1"))
        self.menu.add_command(label="Нельзя", command=lambda: self.picked.append("x"), state="disabled")
        self.menu.add_separator()
        sub = self.menu.submenu()
        sub.add_command(label="Вложенный", command=lambda: self.picked.append("sub"))
        self.menu.add_cascade(label="Ещё", menu=sub)
        self.flag = tk.BooleanVar(master=self.root, value=False)
        self.menu.add_checkbutton(label="Звук", variable=self.flag,
                                  command=lambda: self.picked.append(f"flag={self.flag.get()}"))

    def tearDown(self) -> None:
        if PopupMenu._active is not None:
            PopupMenu._active.close()
        self.root.destroy()

    def _open(self, x=150, y=150, **kw):
        self.menu.popup(x, y, **kw)
        self.root.update()
        return PopupMenu._active

    def _key(self, session, keysym: str) -> None:
        session._on_key(SimpleNamespace(keysym=keysym))
        self.root.update()

    def _click(self, session, x_root: int, y_root: int) -> None:
        event = SimpleNamespace(x_root=x_root, y_root=y_root, num=1)
        session._on_press(event)
        session._on_release(event)
        self.root.update()

    def _center(self, panel, index):
        top, bottom = panel.rows[index]
        return panel.x + panel.width // 2, panel.y + (top + bottom) // 2

    def test_keyboard_skips_disabled_and_runs_command(self) -> None:
        session = self._open()
        self._key(session, "Down")
        self.assertEqual(session.panels[0].hover, 0)
        self._key(session, "Down")
        self.assertEqual(session.panels[0].hover, 3)      # «Нельзя» и разделитель пропущены
        self._key(session, "Up")
        self._key(session, "Return")
        self.assertEqual(self.picked, ["1"])
        self.assertTrue(session.closed)
        self.assertIsNone(PopupMenu._active)

    def test_submenu_opens_right_and_escape_closes_level_by_level(self) -> None:
        session = self._open()
        session.panels[0].set_hover(3)
        self._key(session, "Right")
        self.assertEqual(len(session.panels), 2)
        self.assertEqual(session.panels[1].hover, 0)
        self._key(session, "Escape")
        self.assertEqual(len(session.panels), 1)
        self.assertFalse(session.closed)
        self._key(session, "Escape")
        self.assertTrue(session.closed)
        self.assertEqual(self.picked, [])

    def test_click_on_item_submenu_and_outside(self) -> None:
        session = self._open()
        self._click(session, *self._center(session.panels[0], 1))     # выключенный: ничего
        self.assertFalse(session.closed)
        self._click(session, *self._center(session.panels[0], 3))     # подменю по щелчку
        self.assertEqual(len(session.panels), 2)
        self._click(session, *self._center(session.panels[1], 0))
        self.assertEqual(self.picked, ["sub"])
        session = self._open()
        self._click(session, 5, 5)
        self.assertTrue(session.closed)
        self.assertEqual(self.picked, ["sub"])

    def test_checkbutton_toggles_before_command(self) -> None:
        session = self._open()
        self._click(session, *self._center(session.panels[0], 4))
        self.assertEqual(self.picked, ["flag=True"])

    def test_stays_on_screen_and_flips_up(self) -> None:
        left, top, right, bottom = work_area(self.root, 0, 0)
        panel = self._open(right - 5, bottom - 5, above=bottom - 40).panels[0]
        self.assertLessEqual(panel.x + panel.width, right)
        self.assertEqual(panel.y + panel.height, bottom - 40)
        session = self._open(right - panel.width, 100)
        session.panels[0].set_hover(3)
        self._key(session, "Right")
        child = session.panels[1]
        self.assertLess(child.x, session.panels[0].x)     # справа места нет: подменю слева
        self.assertGreaterEqual(child.x, left)

    def test_long_list_scrolls_with_keyboard(self) -> None:
        menu = PopupMenu(self.root, self.theme)
        for n in range(200):
            menu.add_command(label=f"Модель {n}", command=lambda n=n: self.picked.append(str(n)))
        menu.popup(50, 50)
        self.root.update()
        session = PopupMenu._active
        panel = session.panels[0]
        _l, top, _r, bottom = work_area(self.root, 50, 50)
        self.assertLessEqual(panel.height, bottom - top)
        self.assertTrue(panel.scrolls)
        self._key(session, "End")
        self.assertIn(199, panel.rows)
        panel.scroll(-1000)
        self.assertIn(0, panel.rows)
        self._key(session, "End")
        self._key(session, "Return")
        self.assertEqual(self.picked, ["199"])

    def test_second_menu_replaces_first_and_window_move_closes(self) -> None:
        first = self._open()
        second = self._open()
        self.assertTrue(first.closed)
        self.root.geometry("420x320+140+140")
        for _ in range(30):
            self.root.update()
            self.root.after(20)
            if second.closed:
                break
        self.assertTrue(second.closed)

    def test_empty_menu_opens_nothing(self) -> None:
        PopupMenu(self.root, self.theme).popup(10, 10)
        self.assertIsNone(PopupMenu._active)


class DarkPopupMenuTests(PopupMenuTests):
    PALETTE = DARK


if __name__ == "__main__":
    unittest.main()
