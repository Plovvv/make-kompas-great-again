"""Путь человека (T02): каталог на GitHub, установка, обновление, удаление, сбои. Сеть подменена (tests/fake_github.py).

В окне настоящие загрузка каталога, скачивание, проверка хеша и установка; подменены только адрес GitHub и диалог «да/нет».
"""

from __future__ import annotations

import gc
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga.config import DEFAULT_REGISTRY_URL
from mkga.installer import InstallError, install_from_registry, list_installed, uninstall
from mkga.registry import RegistryError, load_registry
from tests.fake_github import FakeGitHub
from tests.helpers import good_manifest, make_zip
from tests.test_ui import display_available

REGISTRY_PATH = DEFAULT_REGISTRY_URL.removeprefix("https://raw.githubusercontent.com/")
TAB_MAIN = """
import tkinter as tk
from helper_of_thirdparty import VERSION


def build_tab(ctx, parent):
    label = tk.Label(parent, text=VERSION)
    label.version = VERSION

    class Mod:
        widget = label

        def state(self):
            return {}

        def restore(self, state):
            pass

        def close(self):
            return True

    return Mod()
"""


class Published:
    """Мод стороннего автора на подставном GitHub и его запись в каталоге."""

    def __init__(self, github: FakeGitHub, tmp: Path):
        self.github, self.tmp = github, tmp

    def release(self, version: str, *, sha256: str | None = None, repo: str = "someone/thirdparty") -> None:
        data = good_manifest(id="thirdparty", version=version, name="Чужой мод")
        archive = make_zip(self.tmp / f"{version}.zip", data, main_py=TAB_MAIN,
                           extra={"helper_of_thirdparty.py": f"VERSION = {version!r}\n"})
        body = archive.read_bytes()
        self.github.files[f"{repo}/releases/download/v{version}/thirdparty-v{version}.zip"] = body
        entry = {"id": "thirdparty", "name": "Чужой мод", "description": "Пример", "repo": repo,
                 "tag": f"v{version}", "sha256": sha256 or hashlib.sha256(body).hexdigest()}
        self.github.files[REGISTRY_PATH] = json.dumps({"schema": 1, "mods": [entry]}, ensure_ascii=False).encode()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.mods = self.base / "mods"
        self.github = FakeGitHub()
        running = self.github.running()
        running.__enter__()
        self.addCleanup(running.__exit__, None, None, None)
        self.published = Published(self.github, self.base)

    def versions(self) -> list[str]:
        return [m.version for m in list_installed(self.mods)]


class DownloadTests(Base):
    def entry(self):
        return load_registry(DEFAULT_REGISTRY_URL)[0]

    def test_install_through_redirect_and_uninstall(self):
        self.published.release("1.0.0")
        install_from_registry(self.entry(), self.mods)
        self.assertEqual(self.versions(), ["1.0.0"])
        self.assertTrue(uninstall("thirdparty", self.mods))
        self.assertEqual(list(self.mods.iterdir()), [])

    def test_failures_are_explained_and_keep_the_old_version(self):
        self.published.release("1.0.0")
        install_from_registry(self.entry(), self.mods)
        self.published.release("1.1.0")
        entry = self.entry()
        cases = (("down", True, "нет связи с GitHub"), ("status", 404, "удалил или переименовал релиз"),
                 ("status", 500, "ошибка 500"), ("cut", True, "не полностью"))
        for field, value, text in cases:
            setattr(self.github, field, value)
            with self.subTest(field=field, value=value), self.assertRaisesRegex(InstallError, text):
                install_from_registry(entry, self.mods)
            setattr(self.github, field, None if field == "status" else False)
            self.assertEqual(self.versions(), ["1.0.0"])
        self.published.release("1.1.0", sha256="0" * 64)
        with self.assertRaisesRegex(InstallError, "подменили"):
            install_from_registry(self.entry(), self.mods)
        self.assertEqual(self.versions(), ["1.0.0"])

    def test_busy_folder_is_not_half_removed(self):
        self.published.release("1.0.0")
        install_from_registry(self.entry(), self.mods)
        with mock.patch.object(Path, "rename", side_effect=PermissionError("[WinError 32]")):
            with self.assertRaisesRegex(InstallError, "заняты"):
                uninstall("thirdparty", self.mods)
            with self.assertRaisesRegex(InstallError, "заняты"):
                install_from_registry(self.entry(), self.mods)
        self.assertEqual(self.versions(), ["1.0.0"])
        self.assertEqual([p.name for p in self.mods.iterdir()], ["thirdparty"])

    def test_catalog_in_wrong_encoding(self):
        self.github.files[REGISTRY_PATH] = "каталог".encode("cp1251")
        with self.assertRaisesRegex(RegistryError, "UTF-8"):
            load_registry(DEFAULT_REGISTRY_URL)


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class HubPathTests(Base):
    def setUp(self):
        super().setUp()
        self.published.release("1.0.0")
        from mkga.ui import browser
        self.app = browser.BrowserApp(registry=DEFAULT_REGISTRY_URL, mods_dir=self.mods, theme_name="light",
                                      tabs_path=self.base / "tabs.json", bundled=[], start_watchdog=False)
        self.app.start()
        self.addCleanup(gc.collect)
        self.addCleanup(self.app.close)
        self.win = self.app.main_window
        self.win.open_service("catalog")
        self.wait_catalog()
        self.asked: list[str] = []
        self.answer = True
        patcher = mock.patch("tkinter.messagebox.askyesno", side_effect=self._ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _ask(self, _title, message, **_kw):
        self.asked.append(message)
        return self.answer

    def wait(self):
        import time
        end = time.monotonic() + 10
        while time.monotonic() < end:
            self.win.root.update()
            if not self.win._busy and self.win._queue.empty():
                return
            time.sleep(0.01)
        self.fail("действие не закончилось")

    def refresh(self):
        self.win.catalog_loaded = False
        self.win.refresh_catalog()
        self.wait_catalog()

    def wait_catalog(self):
        import time
        end = time.monotonic() + 10
        while not self.win.catalog_loaded and time.monotonic() < end:
            self.win.root.update()
            time.sleep(0.01)
        self.win.root.update()

    def row(self):
        return self.win._home_row("thirdparty")

    def install(self):
        self.win._install_row(self.row())
        self.wait()
        return self.win.result_bar

    def test_install_update_and_remove(self):
        self.refresh()
        self.answer = False
        bar = self.install()
        self.assertEqual(self.versions(), [])
        self.assertEqual(bar.kind, "info")
        self.assertIn("сторонний код", self.asked[-1])
        self.assertIn("https://github.com/someone/thirdparty", self.asked[-1])

        self.answer = True
        bar = self.install()
        self.assertEqual((self.versions(), bar.kind), (["1.0.0"], "ok"))
        tab = self.win.open_mod_tab("thirdparty")
        self.assertEqual(self.win._tab_mods[tab.id].widget.version, "1.0.0")

        self.published.release("1.1.0")
        self.refresh()
        self.assertEqual(self.row().state, "update")
        bar = self.install()
        self.assertIn("вкладка этого мода закроется", self.asked[-1])
        self.assertEqual((self.versions(), bar.kind), (["1.1.0"], "ok"))
        tab = self.win.open_mod_tab("thirdparty")           # без перезапуска хаба работает уже новый код
        self.assertEqual(self.win._tab_mods[tab.id].widget.version, "1.1.0")

        self.win._uninstall_row(self.row())
        self.wait()
        self.assertEqual(self.versions(), [])
        self.assertEqual(self.win.result_bar.kind, "ok")

    def test_failed_install_says_why_in_the_window(self):
        self.refresh()
        self.github.status = 404
        bar = self.install()
        self.assertEqual(bar.kind, "error")
        self.assertIn("«Чужой мод» не установлен", bar.text)
        self.assertIn("удалил или переименовал релиз", bar.text)
        self.assertTrue(bar.frame.winfo_manager())
        self.assertTrue(self.win.footer.winfo_manager())

    def test_check_updates_before_the_catalog_page_was_ever_opened(self):
        from mkga.ui import browser
        self.app.close()
        self.app = browser.BrowserApp(registry=DEFAULT_REGISTRY_URL, mods_dir=self.mods, theme_name="light",
                                      tabs_path=self.base / "tabs2.json", bundled=[], start_watchdog=False)
        self.addCleanup(self.app.close)
        self.app.start()
        self.win = self.app.main_window
        self.win.refresh_catalog()                      # так делает кнопка «Проверить обновления» на главной
        self.wait_catalog()
        self.assertEqual([e.id for e in self.win.entries], ["thirdparty"])

    def test_offline_catalog_says_so(self):
        self.github.down = True
        self.refresh()
        self.assertEqual(self.win.result_bar.kind, "error")
        self.assertIn("Нет доступа к каталогу", self.win.result_bar.text)


if __name__ == "__main__":
    unittest.main()
