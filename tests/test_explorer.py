"""Мод «Обозреватель проекта»: чтение свойств из файла, таблица, окно. Документы выдуманные."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tests.explorer_samples import demo_project, make

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "explorer"
sys.path.insert(0, str(MOD_DIR))

from mkga.core.docinfo import BROKEN, NO_PROPERTIES, OLD_FORMAT, clean, read_info  # noqa: E402
from mkga_explorer import table  # noqa: E402


def display_available() -> bool:
    try:
        import tkinter as tk

        root = tk.Tk()
        root.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()


class DocInfoTests(Base):
    def test_part(self):
        info = read_info(make(self.tmp / "a.m3d", version=25, name="Ножка", base="СТ.002", number="01",
                              material="Сталь 20", mass=3.5))
        self.assertEqual((info.kind, info.version, info.designation, info.name, info.material, info.mass_kg),
                         ("Деталь", "v25", "СТ.002-01", "Ножка", "Сталь 20", 3.5))
        self.assertEqual((info.sheet_format, info.sheets, info.problem), ("", None, ""))

    def test_drawing_takes_document_stamp(self):
        info = read_info(make(self.tmp / "a.cdw", name="Стол@/Сборочный чертеж", base="СТ.000СБ",
                              material="Лист$d4 ГОСТ 1;Д16 ГОСТ 2$", sheet_format="2xA4", sheets=7))
        self.assertEqual(info.name, "Стол Сборочный чертеж")
        self.assertEqual(info.material, "Лист 4 ГОСТ 1 / Д16 ГОСТ 2")
        self.assertEqual((info.kind, info.sheet_format, info.sheets, info.mass_kg), ("Чертёж", "2xA4", 7, None))

    def test_base_embodiment_is_chosen(self):
        xml = ('<?xml version="1.0"?><document><product thisDocument="d">'
               '<infObject type="embodiment"><property id="name" value="Без шайб"/>'
               '<property id="marking"><property id="base" value="X"/><property id="embodimentNumber" value="01"/>'
               '</property></infObject>'
               '<infObject type="embodiment"><property id="name" value="Основная"/></infObject></product></document>')
        path = self.tmp / "a.a3d"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("MetaProductInfo", xml.encode("utf-16"))
        self.assertEqual(read_info(path).name, "Основная")

    def test_unreadable_files_do_not_raise(self):
        old = self.tmp / "old.m3d"
        old.write_bytes(b"\xd0\xcf\x11\xe0")
        broken = self.tmp / "broken.m3d"
        broken.write_bytes(b"PK\x03\x04 garbage")
        empty = self.tmp / "empty.a3d"
        with zipfile.ZipFile(empty, "w") as archive:
            archive.writestr("FileInfo", "AppFullVersion=23.0.1".encode("utf-16"))
        evil = self.tmp / "evil.m3d"
        with zipfile.ZipFile(evil, "w") as archive:
            archive.writestr("MetaProductInfo", '<!DOCTYPE x [<!ENTITY a "b">]><x/>'.encode("utf-16"))
        self.assertEqual(read_info(old).problem, OLD_FORMAT)
        self.assertTrue(read_info(broken).problem.startswith(BROKEN))
        self.assertEqual((read_info(empty).problem, read_info(empty).version), (NO_PROPERTIES, "v23"))
        self.assertTrue(read_info(evil).problem.startswith(BROKEN))
        self.assertTrue(read_info(self.tmp / "нет.m3d").problem.startswith(BROKEN))

    def test_clean(self):
        self.assertEqual(clean("Модуль@@Сборочный  чертеж"), "Модуль Сборочный чертеж")


class TableTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = demo_project(self.tmp / "Стол")
        (self.folder / "Стол сварочный.a3d.bak").write_bytes(b"x")
        (self.folder / ".git").mkdir()
        make(self.folder / ".git" / "hidden.m3d", name="служебный")
        self.rows, self.truncated = table.scan(self.folder, True)
        self.cells = [table.cells(i, self.folder) for i in self.rows]

    def test_scan(self):
        self.assertEqual(len(self.rows), 12)
        self.assertFalse(self.truncated)
        self.assertEqual(len(table.scan(self.folder, False)[0]), 4)
        rows, truncated = table.scan(self.folder, True, limit=5)
        self.assertEqual((len(rows), truncated), (5, True))
        self.assertEqual(table.scan(self.folder, True, cancelled=lambda: True)[0], [])

    def test_filter_and_sort(self):
        found = [c for c in self.cells if table.matches(c, "ножка ст.002", "Деталь")]
        self.assertEqual(sorted(c["file"] for c in found), ["Ножка длинная.m3d", "Ножка.m3d"])
        order = sorted(range(len(self.rows)), key=lambda i: table.sort_key(self.rows[i], self.cells[i], "mass"))
        masses = [self.rows[i].mass_kg for i in order]
        filled = [m for m in masses if m is not None]
        self.assertEqual(filled, sorted(filled))
        self.assertEqual(masses[len(filled):], [None] * (len(masses) - len(filled)))

    def test_csv(self):
        data = table.csv_bytes([{**self.cells[0], "name": "=HYPERLINK(1)", "mass": "0,18"}])
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        text = data.decode("utf-8-sig")
        self.assertIn("Файл;Обозначение;Наименование", text)
        self.assertIn(";'=HYPERLINK(1);", text)
        self.assertEqual(table.mass_text(0.012), "0,012")
        self.assertEqual(table.mass_text(48.6), "48,6")


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class WindowTests(Base):
    def setUp(self):
        super().setUp()
        from mkga.runner import ModContext
        from mkga_explorer.ui import ExplorerWindow

        self.folder = demo_project(self.tmp / "Стол")
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=self.tmp / "data", mod_id="explorer")
        ctx.data_dir.mkdir(parents=True, exist_ok=True)
        self.win = ExplorerWindow(ctx)
        self.addCleanup(self.win.close)

    def wait(self, done) -> None:
        deadline = time.monotonic() + 10
        while not done():
            self.assertLess(time.monotonic(), deadline, "действие не закончилось")
            self.win.root.update()
            time.sleep(0.02)

    def scan(self) -> None:
        self.win.folder_var.set(str(self.folder))
        self.win.scan_folder()
        self.wait(lambda: not self.win._busy and len(self.win.documents) == 12)
        self.win.root.update()

    def test_scan_search_sort_and_save(self):
        w = self.win
        self.scan()
        self.assertEqual(len(w.tree.get_children()), 12)
        self.assertEqual(w.result_bar.kind, "warn")                      # старый файл не прочитан
        self.assertTrue(w.kompas_btn.winfo_manager())
        w.query_var.set("ножка")
        self.assertEqual(len(w.tree.get_children()), 3)
        w.sort_by("mass")
        w.sort_by("mass")
        self.assertEqual(w.shown_rows()[0]["mass"], "3,9")
        target = self.tmp / "out.csv"
        with mock.patch("mkga_explorer.ui.filedialog.asksaveasfilename", return_value=str(target)):
            w.save_table()
        self.assertEqual(len(target.read_bytes().decode("utf-8-sig").splitlines()), 4)

    def test_actions_without_selection_explain(self):
        self.win.open_selected()
        self.win.show_in_folder()
        self.win.save_table()
        self.win.root.update()
        self.wait(lambda: self.win.result_bar.kind == "error")

    def test_missing_folder(self):
        self.win.folder_var.set(str(self.tmp / "нет"))
        self.win.scan_folder()
        self.wait(lambda: "Такой папки нет" in self.win.result_bar.text)

    def test_read_through_kompas(self):
        from dataclasses import replace

        w = self.win
        self.scan()

        def fake_read(_kompas, info):
            return replace(info, problem="", name="Старая плита")

        w.ctx.connect = lambda: mock.Mock(version=(25, 0, 0, 0))
        with mock.patch("mkga_explorer.ui.read_with_kompas", fake_read):
            w.read_missing()
            self.wait(lambda: not w._busy and not any(d.needs_kompas for d in w.documents))
        w.root.update()
        self.assertFalse(w.kompas_btn.winfo_manager())
        self.assertIn("Старая плита", [r["name"] for r in w.shown_rows()])


if __name__ == "__main__":
    unittest.main()
