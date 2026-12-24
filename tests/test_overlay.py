"""Мод в отдельном окне поверх КОМПАС: манифест, поиск открытого окна, переезд из вкладки и обратно."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_ui import display_available
from tests.test_ui_browser import browser, fake_open_in_tab, write_mod

from mkga import overlay, single_instance
from mkga.core import materials as M
from mkga.manifest import ManifestError, load_manifest

ROOT = Path(__file__).resolve().parent.parent


class OverlayLogicTests(unittest.TestCase):
    def test_materials_manifest_allows_window(self):
        self.assertTrue(load_manifest(ROOT / "mods" / "materials").window)
        self.assertFalse(load_manifest(ROOT / "mods" / "components").window)

    def test_window_must_be_boolean(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = write_mod(Path(tmp), "alpha", "Альфа", window="yes")
            with self.assertRaises(ManifestError):
                load_manifest(folder)

    def test_open_window_is_found_by_its_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(overlay.command_window(tmp, "show"))
            got = []
            with single_instance.InstanceServer(got.append, overlay.window_info_path(tmp)):
                self.assertTrue(overlay.command_window(tmp, "show"))
            self.assertEqual([c["cmd"] for c in got], ["show"])
            self.assertFalse(overlay.command_window(tmp, "show"))

    def test_return_starts_hub_only_when_none_is_running(self):
        started = []
        with mock.patch.object(single_instance, "send_command", return_value=True):
            overlay.return_to_hub("mods", "materials", popen=lambda *a, **k: started.append(a))
        self.assertEqual(started, [])
        with mock.patch.object(single_instance, "send_command", return_value=False):
            overlay.return_to_hub("mods", "materials", popen=lambda cmd, **k: started.append(cmd))
        self.assertEqual(started[0][-2:], ["open", "materials"])

    def test_library_keeps_materials_added_in_another_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.json"
            first, second = M.Library(path), M.Library(path)
            first.upsert(M.Material(name="Первый", density=1.0, group="Прочее", source="тест"))
            second.upsert(M.Material(name="Второй материал", density=2.0, group="Прочее", source="тест"))
            self.assertEqual({m.name for m in M.Library(path).items()}, {"Первый", "Второй материал"})


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class OverlayWindowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.mods = self.base / "mods"
        self.mods.mkdir()
        write_mod(self.mods, "alpha", "Альфа", window=True)
        self.running = True
        self.launched: list[str] = []

        def launcher(mods_dir, mod_id, on_line, on_exit):
            self.launched.append(mod_id)
            return mock.Mock(poll=lambda: None if self.running else 0)

        env = mock.patch.dict(os.environ, {"MKGA_HOME": str(self.base / "home"), "MKGA_NO_UPDATE_CHECK": "1"})
        env.start()
        self.addCleanup(env.stop)
        patcher = mock.patch("mkga.ui.browser.open_in_tab", side_effect=fake_open_in_tab)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = browser.BrowserApp(registry=str(self.base / "registry.json"), mods_dir=self.mods,
                                      tabs_path=self.base / "tabs.json", launcher=launcher, loader=lambda _s: [],
                                      bundled=[], start_watchdog=False)
        self.app.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.app.close)

    def open_tab(self):
        """Вкладка, как после «Вернуть в хаб»."""
        overlay.remember_mode(self.app.mod_data_dir("alpha"), overlay.TAB)
        return self.app.main_window.open_mod("alpha")

    def tabs(self) -> list[str]:
        return [t.target for w in self.app.model.windows for t in w.tabs if t.kind == "mod"]

    def test_opens_as_own_window_by_default(self):
        self.assertIsNone(self.app.main_window.open_mod("alpha"))
        self.assertEqual((self.launched, self.tabs()), (["alpha"], []))

    def test_choice_of_tab_and_window_is_remembered(self):
        window = self.app.main_window
        window.open_mod("alpha")
        self.running = False                                   # окно закрылось после «Вернуть в хаб»
        self.app.handle_command({"cmd": "return_mod", "mod": "alpha"})
        window.close_tab(next(t.id for t in window.model_window.tabs if t.kind == "mod"))
        tab = window.open_mod("alpha")
        self.assertEqual((self.tabs(), self.launched), (["alpha"], ["alpha"]))
        window.pop_out(tab.id)
        self.assertIsNone(window.open_mod("alpha"))
        self.assertEqual((self.tabs(), self.launched), ([], ["alpha"] * 3))

    def test_crashed_window_opens_as_tab(self):
        window = self.app.main_window
        window.open_mod("alpha")
        self.running = False
        window._on_mod_exit("alpha", 1)
        self.assertEqual(self.tabs(), ["alpha"])

    def test_pop_out_closes_tab_and_does_not_open_a_second_copy(self):
        window = self.app.main_window
        tab = self.open_tab()
        self.assertTrue(window.pop_out(tab.id))
        self.assertEqual(self.launched, ["alpha"])
        self.assertEqual(self.tabs(), [])
        self.assertIsNone(window.open_mod("alpha"))
        self.assertEqual(self.tabs(), [])

    def test_return_opens_the_tab_again(self):
        window = self.app.main_window
        window.pop_out(self.open_tab().id)
        self.assertTrue(self.app.handle_command({"cmd": "return_mod", "mod": "alpha"}))
        self.assertEqual(self.tabs(), ["alpha"])

    def test_repeated_return_keeps_a_single_tab(self):
        window = self.app.main_window
        window.pop_out(self.open_tab().id)
        for _ in range(3):                                     # «Вернуть в хаб» и повторное «Открыть»
            self.app.handle_command({"cmd": "return_mod", "mod": "alpha"})
        window.open_mod("alpha")
        window.open_mod_tab("alpha")
        self.assertEqual(self.tabs(), ["alpha"])

    def test_closed_window_is_started_again(self):
        window = self.app.main_window
        window.open_mod("alpha")
        self.running = False
        window.open_mod("alpha")
        self.assertEqual((self.launched, self.tabs()), (["alpha", "alpha"], []))

    def test_busy_mod_does_not_move(self):
        window = self.app.main_window
        tab = self.open_tab()
        window._tab_mods[tab.id].leave_reason = lambda: "идёт действие"
        with mock.patch("mkga.ui.browser.messagebox.showinfo") as info:
            self.assertFalse(window.pop_out(tab.id))
        info.assert_called_once()
        self.assertEqual((self.tabs(), self.launched), (["alpha"], []))


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class MaterialsLayoutTests(unittest.TestCase):
    def setUp(self):
        from mkga.runner import ModContext, _load_tab_module

        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        mod_dir = ROOT / "mods" / "materials"
        manifest = load_manifest(mod_dir)
        import sys
        sys.path.insert(0, str(mod_dir))
        self.addCleanup(sys.path.remove, str(mod_dir))
        _load_tab_module(mod_dir, manifest)
        from mkga_materials.ui import MaterialsWindow

        ctx = ModContext(mod_dir=mod_dir, data_dir=base / "data", mod_id="materials",
                         connect=mock.Mock(side_effect=RuntimeError("нет КОМПАС")))
        self.window = MaterialsWindow(ctx)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.window.close)

    def test_narrow_window_stacks_steps_and_wide_puts_them_side_by_side(self):
        w = self.window

        def places(width: int):
            w.root.geometry(f"{w.theme.px(width)}x{w.theme.px(700)}")
            for _ in range(10):
                w.root.update()
            return [(int(c.grid_info()["row"]), int(c.grid_info()["column"]))
                    for c in (w.target_card, w.list_card, w.apply_card)]

        self.assertEqual(places(480), [(0, 0), (1, 0), (2, 0)])
        self.assertEqual(places(1100), [(0, 0), (1, 0), (1, 1)])
        self.assertEqual(places(480), [(0, 0), (1, 0), (2, 0)])

    def test_own_window_gets_the_bar_and_answers_a_second_start(self):
        from mkga.ui import overlay as overlay_ui

        w = self.window
        self.assertTrue(overlay_ui.supported(w.ctx))
        w.overlay = overlay_ui.Overlay(w)
        w.root.update()
        self.assertEqual(int(w.page.grid_info()["row"]), 1)
        self.assertTrue(overlay.command_window(w.ctx.data_dir, "show"))
        w.wait_idle()


if __name__ == "__main__":
    unittest.main()
