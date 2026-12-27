"""Хаб со вкладками: смена темы применяется сразу (окна пересоздаются, вкладки остаются) и обновления хаба.

Замечания Фёдора 11.12.2026: тёмная тема включалась только после ручного перезапуска хаба; в настройках не было
«Проверить обновления» (и хаб со вкладками вообще не проверял обновления, это умел только старый хаб).
"""

from __future__ import annotations

import gc
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_ui import display_available

try:
    from mkga.ui import browser
    from mkga.ui.theme import LIGHT
except ImportError:  # нет tkinter
    browser = None  # type: ignore[assignment]


def make_release():
    from mkga.updater import Release
    return Release(tag="v9.9.9", version="9.9.9", notes="", zip_name="MKGA-9.9.9.zip", zip_url="", zip_size=0,
                   sums_url="", page_url="")


class FakeOps:
    """Подставные операции обновления: без сети."""

    def __init__(self, release=None):
        self.release = release
        self.checks = 0

    def check(self):
        self.checks += 1
        return self.release

    def app_dir(self):
        return None


class FakeServer:
    def __init__(self):
        self.on_command = None
        self.closed = 0

    def close(self):
        self.closed += 1


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class ThemeRestartTests(unittest.TestCase):
    def setUp(self):
        from tests.test_ui_browser import fake_open_in_tab, write_mod
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.mods = self.base / "mods"
        self.mods.mkdir()
        write_mod(self.mods, "alpha", "Альфа")
        self.patches = [
            mock.patch("mkga.ui.browser.open_in_tab", side_effect=fake_open_in_tab),
            mock.patch("mkga.ui.browser.default_log_dir", return_value=self.base / "logs"),
            mock.patch("mkga.tabs_model.TabsModel.default_path", return_value=self.base / "hub-tabs.json"),
            mock.patch.dict(os.environ, {"MKGA_NO_UPDATE_CHECK": "1"}),
            # тема «как в системе» не должна зависеть от настройки Windows на машине, где идёт тест
            mock.patch("mkga.ui.theme.system_palette", return_value=LIGHT),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        gc.collect()
        self._tmp.cleanup()

    def test_theme_button_recreates_windows_with_new_theme_and_keeps_tabs(self):
        server = FakeServer()
        seen = []
        original_mainloop = browser.BrowserWindow.mainloop

        def fake_mainloop(win):
            app = win.app
            root = win.root
            root.update()
            seen.append((app.theme_name, win.theme.palette.dark,
                         [t.target for t in app.model.windows[0].tabs if t.kind == "mod"]))
            if len(seen) == 1:
                app.open_mod("alpha")
                root.update()
                win.open_service("settings")
                root.update()
                win._set_theme_from_page("dark")   # кнопка «тёмная» на странице настроек
                self.assertTrue(app.restart_requested)
            # второй проход: просто закрываем окно, как человек

        with mock.patch("mkga.ui.browser.acquire_or_forward", return_value=server), \
                mock.patch.object(browser.BrowserWindow, "mainloop", fake_mainloop):
            browser.run_browser("demo", self.mods)
        self.assertEqual(len(seen), 2, "после смены темы хаб должен открыться заново сам")
        self.assertFalse(seen[0][1])
        self.assertEqual(seen[1][0], "dark")
        self.assertTrue(seen[1][1], "новое окно должно быть в тёмной теме")
        self.assertIn("alpha", seen[1][2], "вкладки после смены темы остаются")
        self.assertGreaterEqual(server.closed, 1)
        del original_mainloop


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class UpdateSettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        (self.base / "mods").mkdir()
        self.env = mock.patch.dict(os.environ, {"MKGA_NO_UPDATE_CHECK": "1"})
        self.env.start()

    def tearDown(self):
        if getattr(self, "app", None) is not None:
            self.app.close()
        self.env.stop()
        gc.collect()
        self._tmp.cleanup()

    def make(self, ops):
        self.app = browser.BrowserApp(registry="demo", mods_dir=self.base / "mods", theme_name="light",
                                      tabs_path=self.base / "tabs.json", launcher=lambda *a, **k: None,
                                      loader=lambda _s: [], start_watchdog=False, bundled=[], update_ops=ops)
        self.app.start()
        win = self.app.main_window
        win.open_service("settings")
        win.root.update()
        return win

    def pump(self, win):
        import time
        for _ in range(100):
            win.root.update()
            win._pump()
            if not win._queue.qsize():
                time.sleep(0.01)
        win.root.update()

    def button_texts(self, widget):
        out = []
        for child in widget.winfo_children():
            if child.winfo_class() == "TButton" and child.winfo_manager():
                out.append(str(child.cget("text")))
            out.extend(self.button_texts(child))
        return out

    def test_check_button_finds_new_version_and_offers_update(self):
        release = make_release()
        ops = FakeOps(release)
        win = self.make(ops)
        self.assertIn("Проверить обновления", self.button_texts(win.root))
        win.check_updates_now()
        self.pump(win)
        self.assertEqual(ops.checks, 1)
        self.assertIsNotNone(win._update_release)
        self.assertTrue(any("Обновить до" in text for text in self.button_texts(win.root)))
        self.assertEqual(self.app.update_release.version, "9.9.9")

    def test_check_button_reports_latest_version(self):
        ops = FakeOps(None)
        win = self.make(ops)
        win.check_updates_now()
        self.pump(win)
        self.assertEqual(ops.checks, 1)
        self.assertIsNone(win._update_release)
        self.assertFalse(any("Обновить до" in text for text in self.button_texts(win.root)))
        self.assertIn("последняя версия", "\n".join(t for t, _ in win._hub_log) + self._log_text(win))

    @staticmethod
    def _log_text(win):
        widget = getattr(win, "log_text", None)
        try:
            return widget.get("1.0", "end") if widget is not None else ""
        except Exception:
            return ""

    def test_home_update_line_starts_update_when_version_found(self):
        release = make_release()
        win = self.make(FakeOps(release))
        win._show_update(release)
        with mock.patch.object(win, "_update_clicked") as clicked:
            win._home_update()
        clicked.assert_called_once()


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class HomeModUpdatesTests(unittest.TestCase):
    """Замечание Фёдора 16.12.2026: знак обновления модов должен быть на главной, без перехода в каталог."""

    def setUp(self):
        from tests.test_ui_browser import write_mod
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.mods = self.base / "mods"
        write_mod(self.mods, "alpha", "Альфа")          # установлена 1.0.0
        write_mod(self.mods, "beta", "Бета")            # в поставке та же версия: обновлять нечего
        self.env = mock.patch.dict(os.environ, {"MKGA_NO_UPDATE_CHECK": "1"})
        self.env.start()

    def tearDown(self):
        if getattr(self, "app", None) is not None:
            self.app.close()
        self.env.stop()
        gc.collect()
        self._tmp.cleanup()

    def bundled(self, mod_id, name, version):
        from mkga.bundled import BundledMod
        return BundledMod(mod_id, name, "", version, (), self.base / f"{mod_id}.zip", "0" * 64)

    def make(self, bundled):
        self.app = browser.BrowserApp(registry="demo", mods_dir=self.mods, theme_name="light",
                                      tabs_path=self.base / "tabs.json", launcher=lambda *a, **k: None,
                                      loader=lambda _s: [], start_watchdog=False, bundled=bundled,
                                      update_ops=FakeOps(None))
        self.app.start()
        win = self.app.main_window
        win.root.update()
        return win

    def home(self, win):
        return next(iter(win._home_pages.values()))

    def test_home_shows_mod_updates_and_button_updates_them(self):
        win = self.make([self.bundled("alpha", "Альфа", "1.1.0"), self.bundled("beta", "Бета", "1.0.0")])
        page = self.home(win)
        self.assertEqual(page.card("alpha").version_text, "1.0.0 → 1.1.0")
        self.assertFalse(page.card("beta").has_update)
        self.assertEqual(page.update_all_button.cget("text"), "Обновить все (1)")
        self.assertTrue(page.update_all_button.winfo_manager())
        installed = []
        with mock.patch.object(win, "ask", return_value=True), \
                mock.patch.object(win, "_plan_entry", return_value=[]), \
                mock.patch.object(win, "_install_entry", side_effect=lambda ctx, e: installed.append(e.id)), \
                mock.patch.object(win, "open_service") as opened:
            page.update_all_button.invoke()
            for _ in range(200):
                win.root.update()
                win._pump()
                if installed and not win._busy:
                    break
                import time
                time.sleep(0.01)
        self.assertEqual(installed, ["alpha"])
        opened.assert_not_called()

    def test_declined_update_changes_nothing(self):
        win = self.make([self.bundled("alpha", "Альфа", "1.1.0")])
        installed = []
        with mock.patch.object(win, "ask", return_value=False), \
                mock.patch.object(win, "_plan_entry", return_value=[]), \
                mock.patch.object(win, "_install_entry", side_effect=lambda ctx, e: installed.append(e.id)):
            win._update_mods_from_home()
            for _ in range(50):
                win.root.update()
                win._pump()
        self.assertEqual(installed, [])

    def test_no_updates_hides_button_and_notices(self):
        win = self.make([self.bundled("alpha", "Альфа", "1.0.0")])
        page = self.home(win)
        self.assertFalse(page.update_all_button.winfo_manager())
        self.assertEqual(page.notices, [])
        self.assertIsNone(page.banner)

    def test_footer_takes_space_on_home_only_when_it_says_something(self):
        win = self.make([])
        self.assertFalse(win.footer.winfo_manager())
        for text, shown in (("Установка: ошибка", True), ("Готово", False)):
            win.set_status(text)
            end = time.time() + 5
            while bool(win.footer.winfo_manager()) != shown and time.time() < end:
                win.root.update()
                time.sleep(0.02)
            self.assertEqual(bool(win.footer.winfo_manager()), shown, text)

    def test_favorite_and_open_are_remembered(self):
        win = self.make([])
        page = self.home(win)
        page.card_widgets[1].buttons["☆"].invoke()
        self.assertEqual(self.app.home_state["pinned"], ["beta"])
        self.assertEqual([c.mod_id for c in page.visible_cards()], ["beta", "alpha"])
        with mock.patch.object(self.app, "_target_window") as target, mock.patch.object(self.app, "raise_window"):
            page.card_widgets[0].buttons["Открыть"].invoke()
        target.return_value.open_mod.assert_called_once_with("beta")
        self.assertEqual(self.app.home_state["opens"], {"beta": 1})

    def test_hub_update_banner_and_release_notes(self):
        win = self.make([])
        win._show_update(make_release())
        page = self.home(win)
        self.assertIn("9.9.9", page.banner_label.cget("text"))
        self.assertTrue(page.banner_card.winfo_manager())
        page.banner_news.invoke()
        self.assertIn("Обновить и перезапустить", page.detail_buttons)
        page.back_button.invoke()
        page.banner_close.invoke()
        self.assertFalse(page.banner_card.winfo_manager())

if __name__ == "__main__":
    unittest.main()
