"""Мод «Для старой версии» (M06) без КОМПАСа: состав комплекта, отказы, копия и откат."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from mkga.core import oldversion
from mkga.core.kompas import KompasError
from mkga.core.safe_io import BackupStore
from tests.test_export import display_available

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "oldversion"
sys.path.insert(0, str(MOD_DIR))


def _kompas_file(path: Path, refs=(), *, drawing: bool = False, version: str = "25.0.5.2780") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("FileInfo", f"[FileInfo]\r\nAppFullVersion={version}\r\n".encode("utf-16"))
        if refs and drawing:
            body = "".join(f'<property id="fullFileName" value="{r}"/>' for r in refs)
            zf.writestr("MetaProductInfo", f"<product>{body}</product>".encode("utf-16-be"))
        elif refs:
            body = "".join(f"<source><path>{r}</path></source>" for r in refs)
            zf.writestr("Sources", body.encode("utf-16"))
    return path


def _sample(root: Path) -> Path:
    _kompas_file(root / "parts" / "plate.m3d")
    _kompas_file(root / "screw.m3d")
    _kompas_file(root / "sub.a3d", ["screw.m3d"])
    top = _kompas_file(root / "top.a3d", ["parts\\plate.m3d", "screw.m3d", "sub.a3d"])
    _kompas_file(root / "plate.cdw", ["parts\\plate.m3d"], drawing=True)
    _kompas_file(root / "other.cdw", ["unrelated.m3d"], drawing=True)
    return top


def _hashes(folder: Path) -> dict:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


class FakeBackend:
    """Вместо КОМПАС: «пересохранение» меняет версию в FileInfo."""

    def __init__(self, *, opened=(), fail: str = "", after=None, foreign=()):
        self.opened, self.fail, self.after, self.foreign = list(opened), fail, after, list(foreign)
        self.converted: list[tuple[str, int]] = []

    def open_names(self):
        return self.opened

    def convert(self, path, code):
        if path.name == self.fail:
            raise KompasError("КОМПАС отказался")
        self.converted.append((path.name, code))
        if path.suffix == ".cdw":
            path.with_name(path.name + ".bak").write_bytes(b"old")
        _kompas_file(path, version="16.1")
        before = {"mass_g": 10.0, "features": 2}
        return {"before": before, "after": self.after or before}

    def missing_links(self, path):
        return self.foreign


class CollectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "set"

    def test_assembly_takes_parts_subassemblies_and_their_drawings(self):
        plan = oldversion.collect(_sample(self.root))
        names = [p.name for p in plan.files]
        self.assertEqual(sorted(names), ["plate.cdw", "plate.m3d", "screw.m3d", "sub.a3d", "top.a3d"])
        self.assertLess(names.index("screw.m3d"), names.index("sub.a3d"))
        self.assertLess(names.index("sub.a3d"), names.index("top.a3d"))
        self.assertEqual(names[-1], "plate.cdw")
        plan.check()

    def test_missing_link_is_reported(self):
        top = _kompas_file(self.root / "top.a3d", ["gone.m3d"])
        with self.assertRaisesRegex(oldversion.OldVersionError, "gone.m3d"):
            oldversion.collect(top).check()

    def test_same_name_in_two_folders_is_refused(self):
        _kompas_file(self.root / "a" / "bolt.m3d")
        _kompas_file(self.root / "b" / "bolt.m3d")
        top = _kompas_file(self.root / "top.a3d", ["a\\bolt.m3d", "b\\bolt.m3d"])
        with self.assertRaisesRegex(oldversion.OldVersionError, "bolt.m3d"):
            oldversion.collect(top).check()

    def test_wrong_file_type(self):
        with self.assertRaises(oldversion.OldVersionError):
            oldversion.collect(self.root / "x.stp")


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.top = _sample(self.tmp / "set")
        self.plan = oldversion.collect(self.top)
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        self.out = self.tmp / "out"

    def run_copy(self, backend, **kw):
        with self.store.begin("oldversion", "тест") as session:
            return oldversion.run(self.plan, self.out, "24", backend, session, **kw)

    def test_copy_in_one_folder_and_originals_untouched(self):
        before = _hashes(self.tmp / "set")
        backend = FakeBackend()
        report = self.run_copy(backend)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["plate.cdw", "plate.m3d", "screw.m3d", "sub.a3d", "top.a3d"])
        self.assertEqual({code for _n, code in backend.converted}, {30})
        self.assertEqual(report.warnings, [])
        self.assertEqual(_hashes(self.tmp / "set"), before)

    def test_failure_leaves_nothing(self):
        with self.assertRaisesRegex(oldversion.OldVersionError, "sub.a3d"):
            self.run_copy(FakeBackend(fail="sub.a3d"))
        self.assertEqual([p for p in self.out.rglob("*") if p.is_file()], [])

    def test_file_not_rewritten_is_an_error(self):
        backend = FakeBackend()
        backend.convert = lambda path, code: {}
        with self.assertRaisesRegex(oldversion.OldVersionError, "не записал"):
            self.run_copy(backend)

    def test_open_document_stops_before_copying(self):
        with self.assertRaisesRegex(oldversion.OldVersionError, "screw.m3d"):
            self.run_copy(FakeBackend(opened=["Screw.m3d"]))
        self.assertFalse(self.out.exists())

    def test_cancel(self):
        with self.assertRaisesRegex(oldversion.OldVersionError, "Отменено"):
            self.run_copy(FakeBackend(), cancelled=lambda: True)

    def test_changes_are_warned(self):
        report = self.run_copy(FakeBackend(after={"mass_g": 5.0, "features": 1}, foreign=["C:\\x.m3d"]))
        text = "\n".join(report.warnings)
        self.assertIn("масса изменилась", text)
        self.assertIn("дерево построения", text)
        self.assertIn("не из копии", text)

    def test_folder_must_be_empty(self):
        self.out.mkdir()
        (self.out / "x.txt").write_text("x")
        with self.assertRaisesRegex(oldversion.OldVersionError, "пустой"):
            self.run_copy(FakeBackend())


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class WindowTests(unittest.TestCase):
    def test_plan_is_shown(self):
        from mkga.runner import ModContext
        from mkga_oldversion.ui import OldVersionWindow

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        top = _sample(root / "set")
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=root / "data", mod_id="oldversion")
        ctx.data_dir.mkdir()
        win = OldVersionWindow(ctx)
        self.addCleanup(win.close)
        win.show_plan(oldversion.collect(top))
        win.root.update()
        self.assertEqual(len(win.changes_tree.get_children()), 5)
        self.assertEqual(Path(win.folder_var.get()), root / "set" / "top для v24")
        win.version_var.set("23")
        win._reset()
        self.assertEqual(win.changes_tree.get_children(), ())


if __name__ == "__main__":
    unittest.main()
