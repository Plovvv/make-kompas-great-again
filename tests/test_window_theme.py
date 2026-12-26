"""Отдельные окна всех модов берут тему, выбранную в хабе (а не всегда светлую)."""

import gc
import importlib.util
import os
import shutil
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from tests.test_ui import display_available

ROOT = Path(__file__).resolve().parent.parent
MODS = ("agent", "automations", "bom", "components", "explorer", "export", "materials", "oldversion", "versions", "visibility")


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class StandaloneWindowThemeTests(unittest.TestCase):
    def open_mod(self, mod_id: str, theme: str):
        """Запустить мод как отдельное окно (`run`) с темой хаба `theme`; вернуть, тёмное ли оно."""
        from mkga.core.fake import make_fake_kompas
        from mkga.core.safe_io import BackupStore
        from mkga.core.settings import Settings
        from mkga.runner import ModContext
        from mkga.ui.base import WindowBase

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        mod_dir = base / "mods" / mod_id
        shutil.copytree(ROOT / "mods" / mod_id, mod_dir, ignore=shutil.ignore_patterns("__pycache__"))
        Settings(base / "data" / "hub" / "settings.json").set("theme", theme)
        ctx = ModContext(mod_dir=mod_dir, data_dir=base / "data" / mod_id, mod_id=mod_id,
                         backups=BackupStore(base / "backups", trash=lambda p: p.unlink()),
                         connect=lambda: make_fake_kompas((25, 0, 5, 0)))
        ctx.data_dir.mkdir(parents=True, exist_ok=True)

        seen = []

        def closing(window) -> None:       # вместо цикла событий: запомнить тему и закрыть окно
            seen.append(window.theme.palette.dark)
            window.close()

        path = sys.path[:]
        self.addCleanup(sys.path.__setitem__, slice(None), path)
        sys.path.insert(0, str(mod_dir))
        for name in [n for n in sys.modules if n.split(".")[0] == f"mkga_{mod_id}"]:
            del sys.modules[name]
        spec = importlib.util.spec_from_file_location(f"theme_main_{mod_id}", mod_dir / "main.py")
        main = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(main)
        with mock.patch.object(WindowBase, "mainloop", closing), \
                mock.patch.dict(os.environ, {"MKGA_HOME": str(base / "home")}), \
                mock.patch("tkinter.messagebox.askyesno", return_value=True):
            main.run(ctx)
        for name in [n for n in sys.modules if n.split(".")[0] == f"mkga_{mod_id}"]:
            del sys.modules[name]
        gc.collect()
        self.assertEqual(len(seen), 1, mod_id)
        return seen[0]

    def test_every_mod_window_follows_hub_theme(self):
        for mod_id in MODS:
            with self.subTest(mod=mod_id):
                self.assertTrue(self.open_mod(mod_id, "dark"))
                self.assertFalse(self.open_mod(mod_id, "light"))

    def test_confirm_window_follows_hub_theme(self):
        from mkga.ui import confirm_window

        with mock.patch.object(confirm_window, "hub_palette", wraps=confirm_window.hub_palette) as spy:
            window = confirm_window.ConfirmWindow({"title": "Проверка"}, timeout=5)
            window.close()
        spy.assert_called_once()
