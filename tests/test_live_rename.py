"""Живая проверка переименования (M01) на запущенном КОМПАС. НЕ ВЫПОЛНЯЛАСЬ: написана без КОМПАС 23.12.2026.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_rename -v

Только СВОИ временные файлы (две сборки и подсборка, кириллица и пробелы в именах); файлы пользователя не
открываются. Сверка `assembly.summarize_assembly` до и после, откат побайтно, число документов прежнее.
Перед запуском закройте КОМПАС с документами пользователя или убедитесь, что в нём нет несохранённых правок.
"""

from __future__ import annotations

import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS") == "1", "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveRenameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga.core.kompas import connect
        cls.k = connect()
        cls.folder = Path(tempfile.mkdtemp(prefix="mkga-live-rename-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def build_project(self):
        from mkga.core import constants as C
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        work = Path(tempfile.mkdtemp(dir=self.folder))
        self.store = BackupStore(work / "backups", trash=lambda p: p.unlink())
        proj = work / "Проект с пробелами"
        proj.mkdir()
        part = proj / "Деталь для теста.m3d"
        other = proj / "Другая деталь.m3d"
        with self.store.begin("t", "детали") as s:
            for path, radius in ((part, 10), (other, 5)):
                with Part.new(self.k) as p:
                    with p.sketch("XOY") as sk:
                        sk.circle(0, 0, radius)
                    p.extrude(sk, 20)
                    p.verify_volume(math.pi * radius * radius * 20)
                    p.save_as(s, path)
        sub, top = proj / "Подсборка.a3d", proj / "Главная сборка.a3d"
        with self.store.begin("t", "сборки") as s:
            for path, parts in ((sub, [part, other]), (top, [part])):
                doc = self.k.new_document(C.ksDocumentAssembly, False)
                for item in parts:
                    doc.TopPart.Parts.AddFromFile(str(item), True, False)
                if path is top:
                    doc.TopPart.Parts.AddFromFile(str(sub), True, False)
                self.k.save_as(s, doc, path)
                self.k.close_document(doc)
        return proj, part, sub, top

    def test_rename_keeps_references_and_undo_is_bytewise(self):
        from mkga.core import assembly, rename
        count = self.k.app7.Documents.Count
        proj, part, sub, top = self.build_project()
        before = {p: p.read_bytes() for p in (part, sub, top)}
        summaries = {p: assembly.summarize_assembly(self.k, p) for p in (sub, top)}
        plan = rename.plan_rename(part, "Деталь после переименования", proj, self.k)
        self.assertTrue(plan.ok, plan.lines())
        self.assertEqual({p.name for p in plan.direct}, {"Подсборка.a3d", "Главная сборка.a3d"})
        with self.store.begin("rename", "t") as session:
            rename.apply_rename(plan, self.k, session)
            sid = session.info.id
        self.assertFalse(part.exists())
        for asm in (sub, top):
            after = assembly.summarize_assembly(self.k, asm)
            self.assertEqual(after["mass_g"], summaries[asm]["mass_g"])
            files = [Path(c["file"]).name for c in after["components"]]
            self.assertIn("Деталь после переименования.m3d", files)
            self.assertNotIn(part.name, files)
        self.assertEqual(self.k.app7.Documents.Count, count)
        self.assertTrue(self.store.undo(sid).ok)
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data, path.name)
        self.assertFalse(plan.dst.exists())
        self.assertEqual(self.k.app7.Documents.Count, count)


if __name__ == "__main__":
    unittest.main()
