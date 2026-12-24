"""M07 «Показать только выбранное»: ядро видимости и окно мода на фейковом КОМПАС."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mkga.core import constants as C
from mkga.core import visibility as V
from mkga.core.fake import FakeDocument, FakeSelectedFace, make_fake_kompas
from mkga.core.kompas import KompasError
from mkga.runner import ModContext
from tests.test_ui import display_available

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "mods" / "visibility"


def assembly(folder: Path, names: list[str]):
    """Фейковая сборка: по компоненту на имя (одинаковые имена стоят в разных местах)."""
    doc = FakeDocument("Узел.a3d", folder / "Узел.a3d")
    doc.DocumentType = C.ksDocumentAssembly
    kompas = make_fake_kompas(documents=[doc])
    parts = doc.TopPart.Parts
    for n, name in enumerate(names):
        path = folder / f"{name}.m3d"
        path.write_bytes(b"x")
        comp = parts.AddFromFile(str(path))
        comp.placement.origin = (10.0 * n, 0.0, 0.0)
    doc.Changed = False
    return kompas, doc, parts.items


def hidden(items) -> list[bool]:
    return [c.Hidden for c in items]


class _Spec:
    """Спецификация сборки: перечисленные компоненты в разделе «Стандартные изделия»."""

    def __init__(self, *parts):
        class Coll:
            def __init__(self, items):
                self.items, self.Count = items, len(items)

            def Item(self, i):
                return self.items[i]

        objects = [type("O", (), {"Section": 25, "Geometry": p})() for p in parts]
        self.Count = 1
        self._description = type("D", (), {"BaseObjects": Coll(objects)})()

    def Item(self, _i):
        return self._description


class CoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.data = self.folder / "data"
        self.snapshots = V.Snapshots(self.data)

    def make(self, names=("плита", "болт", "болт", "болт", "крышка")):
        return assembly(self.folder, list(names))

    def act(self, kompas, mode, **kw):
        return V.apply(V.read(kompas), mode, self.snapshots, **kw)

    def test_keep_only_and_restore_keeps_previously_hidden(self):
        kompas, doc, items = self.make()
        items[3].Hidden = True                     # человек скрыл сам, до мода
        doc.Changed = False
        doc.select_objects(items[0])
        result = self.act(kompas, V.MODE_ONLY)
        self.assertEqual(hidden(items), [False, True, True, True, True])
        self.assertEqual((result.hidden, result.total, result.became_changed), (3, 5, True))
        self.assertEqual(doc.saved_to, [])         # файл не сохраняется
        result = V.restore(V.read(kompas), V.Snapshots(self.data))    # новый объект: окно перезапущено
        self.assertEqual(hidden(items), [False, False, False, True, False])
        self.assertEqual((result.shown, result.missing, result.failed), (3, 0, []))
        self.assertIsNone(V.Snapshots(self.data).get(V.read(kompas).key))

    def test_two_presses_restore_to_state_before_first(self):
        kompas, doc, items = self.make()
        doc.select_objects(items[1])
        self.act(kompas, V.MODE_HIDE)
        doc.select_objects(items[0])
        self.act(kompas, V.MODE_ONLY)
        self.assertEqual(hidden(items), [False, True, True, True, True])
        V.restore(V.read(kompas), self.snapshots)
        self.assertEqual(hidden(items), [False] * 5)

    def test_stale_snapshot_is_replaced_when_view_already_back(self):
        kompas, doc, items = self.make()
        doc.select_objects(items[0])
        self.act(kompas, V.MODE_HIDE)
        items[0].Hidden = False                    # вернули руками
        items[4].Hidden = False
        doc.select_objects(items[1])
        self.act(kompas, V.MODE_HIDE)
        V.restore(V.read(kompas), self.snapshots)
        self.assertEqual(hidden(items), [False] * 5)

    def test_component_added_after_snapshot_is_remembered(self):
        kompas, doc, items = self.make()
        doc.select_objects(items[0])
        self.act(kompas, V.MODE_HIDE)
        path = self.folder / "шайба.m3d"
        path.write_bytes(b"x")
        added = doc.TopPart.Parts.AddFromFile(str(path))
        added.Hidden = True
        doc.select_objects(items[1])
        self.act(kompas, V.MODE_ONLY)
        self.assertFalse(items[1].Hidden)
        V.restore(V.read(kompas), self.snapshots)
        self.assertEqual(hidden(items), [False] * 5 + [True])

    def test_missing_component_keeps_snapshot(self):
        kompas, doc, items = self.make()
        doc.select_objects(items[0])
        self.act(kompas, V.MODE_ONLY)
        items.pop(2)
        result = V.restore(V.read(kompas), self.snapshots)
        self.assertEqual(result.missing, 1)
        self.assertEqual(hidden(items), [False] * 4)
        self.assertIsNotNone(self.snapshots.get(V.read(kompas).key))

    def test_identical_components_matched_by_place_after_reorder(self):
        kompas, doc, items = self.make()
        items[2].Hidden = True
        second = items[2]
        doc.select_objects(items[0])
        self.act(kompas, V.MODE_ONLY)
        items.reverse()
        V.restore(V.read(kompas), self.snapshots)
        self.assertEqual([c for c in items if c.Hidden], [second])

    def test_face_selection_and_subassembly_owner(self):
        kompas, doc, items = self.make()
        face = FakeSelectedFace("plane")
        face.Part = items[4]
        inner = type("Inner", (), {"Parent": items[1]})()      # деталь внутри подсборки items[1]
        deep = FakeSelectedFace("plane")
        deep.Part = inner
        doc.select_objects(face, deep)
        self.assertEqual(V.read(kompas).selected, {1, 4})

    def test_nothing_selected_and_not_assembly(self):
        kompas, doc, _items = self.make()
        with self.assertRaises(KompasError):
            self.act(kompas, V.MODE_ONLY)
        doc.DocumentType = C.ksDocumentPart
        with self.assertRaises(V.NoAssembly):
            V.read(kompas)

    def test_fasteners_keep_and_hide(self):
        kompas, doc, items = self.make()
        doc.SpecificationDescriptions = _Spec(items[1])      # файл болта: все три болта крепёж
        doc.select_objects(items[0])
        view = V.read(kompas)
        found = V.fasteners(kompas, view, {}, open_files=False)
        self.assertEqual(found, {1, 2, 3})
        self.assertEqual(V.plan(view, V.MODE_ONLY, V.FASTENERS_KEEP, found), {4: True})
        self.assertEqual(V.plan(view, V.MODE_HIDE, V.FASTENERS_HIDE, found), {0: True, 1: True, 2: True, 3: True})
        doc.select_objects(items[1])
        view = V.read(kompas)
        self.assertEqual(V.plan(view, V.MODE_ONLY, V.FASTENERS_HIDE, found), {0: True, 2: True, 3: True, 4: True})
        self.assertEqual(V.plan(view, V.MODE_HIDE, V.FASTENERS_KEEP, found), {0: True} if 0 in view.selected else {})

    def test_redraw_is_switched_back_on_after_error(self):
        calls = []
        user32 = type("U", (), {"SendMessageW": lambda _s, h, m, w, l: calls.append(w),
                                "RedrawWindow": lambda _s, *a: calls.append("redraw")})()
        win32 = type("W", (), {"find_kompas": lambda _s: 7})
        with mock.patch.object(V, "os", SimpleNamespace(name="nt")), mock.patch.object(V.dock, "Win32", win32), \
                mock.patch.object(V.ctypes, "windll", SimpleNamespace(user32=user32), create=True):
            with self.assertRaises(RuntimeError), V.quiet_window(V.QUIET_FROM):
                raise RuntimeError("КОМПАС отказал")
            self.assertEqual(calls, [0, 1, "redraw"])
            calls.clear()
            with V.quiet_window(V.QUIET_FROM - 1):
                pass
            self.assertEqual(calls, [])

    def test_preview_counts(self):
        kompas, doc, items = self.make()
        doc.select_objects(items[0])
        p = V.preview(V.read(kompas), V.FASTENERS_SAME, set(), False)
        self.assertEqual((p.total, p.selected, p.hide_only, p.hide_selected), (5, 1, 4, 1))


@unittest.skipUnless(display_available(), "нет дисплея")
class WindowTest(unittest.TestCase):
    def test_buttons_hide_and_restore(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        kompas, doc, items = assembly(folder, ["плита", "болт", "крышка"])
        doc.select_objects(items[0])
        sys.path.insert(0, str(MOD))
        self.addCleanup(sys.path.remove, str(MOD))
        from mkga_visibility.ui import VisibilityWindow

        ctx = ModContext(mod_dir=MOD, data_dir=folder / "data", connect=lambda: kompas, mod_id="visibility")
        win = VisibilityWindow(ctx)
        self.addCleanup(win.close)

        def settle():
            for _ in range(500):
                win.root.update()
                if not win._busy and not win._polling and win._queue.empty():
                    return
                win.root.after(10)
            self.fail("окно не успокоилось")

        win.poll()
        settle()
        self.assertEqual(win.only_var.get(), "Будет скрыто 2 из 3")
        win.only_button.invoke()
        settle()
        self.assertEqual(hidden(items), [False, True, True])
        win.back_button.invoke()
        settle()
        self.assertEqual(hidden(items), [False] * 3)


if __name__ == "__main__":
    unittest.main()
