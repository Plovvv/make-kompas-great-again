"""Переименование (mkga/core/rename.py, задача M01) на фейковом КОМПАС: порядок, откат, отказы."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mkga.core import rename
from mkga.core.fake import make_fake_kompas
from mkga.core.safe_io import BackupStore
from tests.test_bom import save_assembly, save_part
from tests.test_refs_scan import touch, write_a3d


class RenameCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.folder = self.tmp / "Проект"
        self.folder.mkdir()
        self.k = make_fake_kompas()
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        self.part = save_part(self.k, self.folder, "Кронштейн 1.m3d", title="Кронштейн")
        self.sub = save_assembly(self.k, self.folder, "Узел.a3d", "Узел", [(self.part, 2)])
        self.top = save_assembly(self.k, self.folder, "Изделие.a3d", "Изделие", [(self.sub, 1), (self.part, 1)])
        self.other = save_assembly(self.k, self.folder, "Чужая.a3d", "Чужая", [])
        # настоящий формат ссылок для поиска: перезапись файлов сборок синтетическими .a3d
        write_a3d(self.sub, [str(self.part)])
        write_a3d(self.top, [str(self.sub), str(self.part)])
        write_a3d(self.other, [])
        self.bytes_before = {p: p.read_bytes() for p in (self.part, self.sub, self.top, self.other)}

    def run_rename(self, new_name="Кронштейн 2", **kw):
        plan = rename.plan_rename(self.part, new_name, self.folder, self.k)
        with self.store.begin("rename", "t") as session:
            return plan, rename.apply_rename(plan, self.k, session, **kw)


class PlanTests(RenameCase):
    def test_plan_lists_direct_and_indirect(self):
        plan = rename.plan_rename(self.part, "Кронштейн 2", self.folder)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.dst.name, "Кронштейн 2.m3d")
        self.assertEqual({p.name for p in plan.direct}, {"Узел.a3d", "Изделие.a3d"})
        self.assertEqual(plan.indirect, [])
        self.assertTrue(any("Узел.a3d" in line for line in plan.lines()))

    def test_name_checks(self):
        for bad in ("", "a:b", "x.", "CON", "имя.a3d", "Кронштейн 1"):
            plan = rename.plan_rename(self.part, bad, self.folder)
            self.assertFalse(plan.ok, bad)
        taken = touch(self.folder / "Занято.m3d")
        self.assertFalse(rename.plan_rename(self.part, "Занято", self.folder).ok)
        self.assertTrue(taken.exists())

    def test_long_path(self):
        self.assertFalse(rename.plan_rename(self.part, "я" * 300, self.folder).ok)

    def test_changed_open_document_blocks(self):
        doc = self.k.open_document(self.sub)
        doc.Changed = True
        plan = rename.plan_rename(self.part, "Новая", self.folder, self.k)
        self.assertFalse(plan.ok)
        self.assertEqual([p.name for p in plan.open_changed], ["Узел.a3d"])
        with self.assertRaises(rename.RenameError):
            with self.store.begin("rename", "t") as s:
                rename.apply_rename(plan, self.k, s)
        self.assertTrue(self.part.exists())


class ApplyTests(RenameCase):
    def test_success_repoints_and_removes_old(self):
        plan, result = self.run_rename()
        self.assertFalse(self.part.exists())
        self.assertTrue(plan.dst.exists())
        self.assertEqual(len(result.repointed), 2)
        for asm in (self.sub, self.top):
            doc = self.k.open_document(asm)
            names = [doc.TopPart.Parts.Part(i).FileName for i in range(doc.TopPart.Parts.Count)]
            self.assertIn(str(plan.dst), names)
            self.assertNotIn(str(self.part), names)
        self.assertEqual(self.other.read_bytes(), self.bytes_before[self.other])

    def test_undo_restores_everything(self):
        with self.store.begin("rename", "t") as session:
            plan = rename.plan_rename(self.part, "Новая", self.folder, self.k)
            rename.apply_rename(plan, self.k, session)
            sid = session.info.id
        report = self.store.undo(sid)
        self.assertTrue(report.ok)
        self.assertTrue(self.part.exists())
        self.assertFalse(plan.dst.exists())

    def test_failure_rolls_back_files_and_closes_docs(self):
        top_doc_count = self.k.app7.Documents.Count
        plan = rename.plan_rename(self.part, "Новая", self.folder, self.k)
        original = self.k.save_as
        calls = []

        def broken(session, doc, path):
            calls.append(path)
            if len(calls) == 2:
                raise rename.RenameError("КОМПАС отказал")
            original(session, doc, path)

        self.k.save_as = broken
        with self.assertRaises(rename.RenameError):
            with self.store.begin("rename", "t") as session:
                rename.apply_rename(plan, self.k, session)
        self.assertTrue(self.part.exists())
        self.assertFalse(plan.dst.exists())
        for path, data in self.bytes_before.items():
            self.assertEqual(path.read_bytes(), data, path.name)
        self.assertEqual(self.k.app7.Documents.Count, top_doc_count)

    def test_filename_not_settable_is_error(self):
        from mkga.core.fake import FakeComponent7
        FakeComponent7.FileName = property(lambda self: self._fn, lambda self, v: None)
        self.addCleanup(lambda: delattr(FakeComponent7, "FileName"))
        plan = rename.plan_rename(self.part, "Новая", self.folder, self.k)
        # свойство без записи: имя не меняется, мод обязан это заметить
        with self.assertRaises(Exception):
            with self.store.begin("rename", "t") as s:
                rename.apply_rename(plan, self.k, s)
        self.assertTrue(self.part.exists())

    def test_dry_run_touches_nothing(self):
        plan = rename.plan_rename(self.part, "Новая", self.folder, self.k)
        with self.store.begin("rename", "t", dry_run=True) as session:
            rename.apply_rename(plan, self.k, session)
            changes = session.changes
        self.assertTrue(changes)
        self.assertFalse(plan.dst.exists())

    def test_open_unchanged_part_is_closed_and_reopened(self):
        self.k.open_document(self.part)
        plan, _ = self.run_rename("Новая")
        paths = [d.Path for d in self.k.app7.documents]
        self.assertTrue(any(p.endswith("Новая.m3d") for p in paths))


if __name__ == "__main__":
    unittest.main()


class ModLogicTests(RenameCase):
    def setUp(self):
        super().setUp()
        import sys
        mod = Path(__file__).resolve().parent.parent / "mods" / "rename"
        if str(mod) not in sys.path:
            sys.path.insert(0, str(mod))
        from mkga.runner import ModContext
        self.ctx = ModContext(mod_dir=mod, data_dir=self.tmp / "data", mod_id="rename",
                              connect=lambda: self.k, backups=self.store)
        self.logs: list[tuple[str, str]] = []
        self.changes: list = []

    def log(self, text, tag=""):
        self.logs.append((text, tag))

    def values(self, name="Новая"):
        return {"file": str(self.part), "new_name": name, "folder": str(self.folder), "title": "", "marking": ""}

    def test_preview_writes_nothing(self):
        from mkga_rename import logic
        plan = logic.preview(self.ctx, self.values(), self.log, self.changes.extend)
        self.assertTrue(plan.ok)
        self.assertTrue(self.changes)
        self.assertTrue(self.part.exists())
        self.assertFalse(plan.dst.exists())

    def test_execute_asks_and_cancel_changes_nothing(self):
        from mkga_rename import logic
        asked = []
        self.assertIsNone(logic.execute(self.ctx, self.values(), self.log, self.changes.extend,
                                        lambda m, q: asked.append(m) or False))
        self.assertIn("Узел.a3d", asked[0])
        self.assertTrue(self.part.exists())

    def test_execute_confirmed(self):
        from mkga_rename import logic
        result = logic.execute(self.ctx, self.values(), self.log, self.changes.extend, lambda m, q: True)
        self.assertEqual(result.dst.name, "Новая.m3d")
        self.assertFalse(self.part.exists())
        self.assertEqual(len([s for s in self.store.sessions() if s.mod_id == "rename"]), 1)

    def test_active_document_is_default(self):
        from mkga_rename import logic
        self.k.app7.active = self.k.open_document(self.part)
        values = self.values()
        values["file"] = ""
        self.assertEqual(Path(logic.make_plan(self.ctx, values, self.log).src), self.part)


from tests.test_ui import display_available  # noqa: E402


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class WindowTests(ModLogicTests):
    def test_window_builds_in_both_themes(self):
        from mkga.ui.theme import DARK, LIGHT
        from mkga_rename.ui import RenameWindow
        for palette in (LIGHT, DARK):
            win = RenameWindow(self.ctx, palette=palette)
            self.addCleanup(win.close)
            win.root.update()
            win.file_var.set(str(self.part))
            self.assertEqual(win._values()["file"], str(self.part))
