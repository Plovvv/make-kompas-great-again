"""Экспорт сборки (M05): состав, чертежи, имена, план и выполнение на фейковом КОМПАС."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

from mkga.core import com_iface, embodiments, export
from mkga.core import constants as C
from mkga.core.export_com import KompasExporter
from mkga.core.fake import FakeDocument, make_fake_kompas
from mkga.core.model3d import Part
from mkga.core.safe_io import BackupStore
from tests.test_ui import display_available

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "export"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))


def save_doc(k, path: Path, doc_type: int, title: str = "", marking: str = "", sheet: bool = False,
             parts=()) -> Path:
    doc = FakeDocument(path.name, path)
    doc.DocumentType = doc_type
    doc._app = k.app7
    top = doc.TopPart
    top.Name, top.Marking = title, marking
    top.fake_bbox_mm = (0.0, 0.0, 0.0, 20.0, 10.0, 2.0)
    if sheet:
        top.SheetMetalBodies.Add()
    for child, count in parts:
        for _ in range(count):
            assert top.Parts.AddFromFile(str(child), True, False) is not None
    doc.SaveAs(str(path))
    return path


class Project:
    """«Плита + 4 винта + листовая деталь + подсборка» (подсборка стоит дважды, в ней ещё один винт)."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True)
        self.k = make_fake_kompas((25, 0, 5, 0))
        part = C.ksDocumentPart
        asm = C.ksDocumentAssembly
        self.plate = save_doc(self.k, folder / "plate.m3d", part, "Плита", "АБВ.001")
        self.screw = save_doc(self.k, folder / "screw.m3d", part, "Винт M5 x 16")
        self.sheet = save_doc(self.k, folder / "sheet.m3d", part, "Кожух", "АБВ.002-01", sheet=True)
        self.sub = save_doc(self.k, folder / "sub.a3d", asm, "Узел", "АБВ.100", parts=[(self.screw, 1)])
        self.top = save_doc(self.k, folder / "top.a3d", asm, "Станок", "АБВ.000",
                            parts=[(self.plate, 1), (self.screw, 4), (self.sheet, 1), (self.sub, 2)])
        for name in ("plate.cdw", "АБВ.002-01 Кожух.cdw", "АБВ.000 СБ.cdw"):
            (folder / name).write_bytes(b"DRAWING")
        dll = folder.parent / "bin"
        dll.mkdir()
        (dll / "Pdf2d.dll").write_bytes(b"x")
        self.k.api5.image.api.system_path = str(dll)

    def hashes(self) -> dict:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(self.folder.iterdir())
                if p.is_file()}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.project = Project(self.tmp / "проект")
        self.k = self.project.k
        self.out = self.tmp / "экспорт"
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())

    def listing(self) -> export.Listing:
        return export.read_items(self.k, self.project.top)

    def item(self, listing, name: str) -> export.Item:
        return next(i for i in listing.items if i.path.name == name)

    def everything(self, listing) -> dict:
        return {str(i.path): [f for f in export.FORMATS if i.available(f)] for i in listing.items}


class ReadTests(Base):
    def test_quantities_sheet_and_drawings(self):
        before = self.project.hashes()
        open_before = self.k.app7.Documents.Count
        listing = self.listing()
        self.assertEqual(self.item(listing, "screw.m3d").quantity, 6)       # 4 в сборке и по одному в 2 подсборках
        self.assertEqual(self.item(listing, "sub.a3d").quantity, 2)
        self.assertEqual(self.item(listing, "plate.m3d").marking, "АБВ.001")
        self.assertTrue(self.item(listing, "sheet.m3d").sheet)
        self.assertFalse(self.item(listing, "plate.m3d").sheet)
        self.assertEqual(self.item(listing, "plate.m3d").drawing.name, "plate.cdw")
        self.assertEqual(self.item(listing, "sheet.m3d").drawing.name, "АБВ.002-01 Кожух.cdw")
        self.assertEqual(self.item(listing, "top.a3d").drawing.name, "АБВ.000 СБ.cdw")
        self.assertIsNone(self.item(listing, "screw.m3d").drawing)
        self.assertEqual(self.project.hashes(), before)
        self.assertEqual(self.k.app7.Documents.Count, open_before)

    def test_open_documents_are_read_and_left_open(self):
        top = self.k.app7.Documents.Open(str(self.project.top), True, False)
        part = self.k.app7.Documents.Open(str(self.project.plate), True, False)
        listing = self.listing()
        self.assertEqual(self.item(listing, "plate.m3d").title, "Плита")
        self.assertIsNone(top.closed_with)
        self.assertIsNone(part.closed_with)

    def test_missing_part_is_reported(self):
        self.project.screw.unlink()
        listing = self.listing()
        screw = self.item(listing, "screw.m3d")
        self.assertFalse(screw.available("step"))
        self.assertTrue(any("screw.m3d" in w for w in listing.warnings))

    def test_drawing_by_marking_is_exact(self):
        folder = self.tmp / "чертежи"
        folder.mkdir()
        for name in ("АБВ.001 Плита.cdw", "АБВ.001СБ.cdw", "АБВ.001-01.cdw", "АБВ.0015.cdw"):
            (folder / name).write_bytes(b"x")
        found = [p.name for p in export.find_drawings(folder / "m.m3d", "АБВ.001")]
        self.assertEqual(sorted(found), ["АБВ.001 Плита.cdw", "АБВ.001СБ.cdw"])

    def test_cancel_and_wrong_file(self):
        with self.assertRaises(export.ExportError):
            export.read_items(self.k, self.project.top, cancelled=lambda: True)
        with self.assertRaises(export.ExportError):
            export.read_items(self.k, self.project.plate)


class NameTests(unittest.TestCase):
    def item(self, title="", marking="", quantity=2):
        return export.Item(Path("/x/model.m3d"), "part", title=title, marking=marking, quantity=quantity)

    def test_template(self):
        self.assertEqual(export.file_name(self.item("Плита", "АБВ.001")), "АБВ.001 Плита - 2 шт")
        self.assertEqual(export.file_name(self.item()), "model - 2 шт")
        self.assertEqual(export.file_name(self.item("A/B:C", ""), "{наименование}"), "A_B_C")
        self.assertEqual(export.file_name(self.item("П", "АБВ.001-02"), "{наименование} ({исполнение})"), "П (02)")
        self.assertEqual(export.file_name(self.item("П", "АБВ.001"), "{наименование} ({исполнение})"), "П")
        self.assertEqual(export.safe_name("con"), "_con")
        self.assertEqual(export.safe_name(" . "), "без имени")
        self.assertEqual(len(export.safe_name("я" * 500)), export.MAX_NAME)

    def test_bad_templates(self):
        for bad in ("", "{имя}", "{наименование", "a/b"):
            self.assertIsNotNone(export.check_template(bad), bad)
        self.assertIsNone(export.check_template(export.DEFAULT_TEMPLATE))


class PlanTests(Base):
    def test_plan_names_skip_and_overwrite(self):
        listing = self.listing()
        jobs = export.make_plan(listing.items, self.everything(listing), self.out, "деталь")
        names = [j.target.name for j in jobs if j.fmt == "step"]
        self.assertEqual(names, ["деталь.stp", "деталь (2).stp", "деталь (3).stp"])
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        (self.out / "деталь.stp").write_bytes(b"mine")
        jobs = export.make_plan(listing.items, self.everything(listing), self.out, "деталь")
        self.assertEqual(next(j for j in jobs if j.fmt == "step").status, "skip")
        jobs = export.make_plan(listing.items, self.everything(listing), self.out, "деталь", overwrite=True)
        self.assertEqual(next(j for j in jobs if j.fmt == "step").status, "overwrite")

    def test_formats_only_where_possible(self):
        listing = self.listing()
        every = {str(i.path): export.FORMATS for i in listing.items}
        jobs = export.make_plan(listing.items, every, self.out, subfolders=True)
        self.assertEqual([j.item.path.name for j in jobs if j.fmt == "dxf"], ["sheet.m3d"])
        self.assertEqual(sum(j.fmt == "step" for j in jobs), 3)          # сборки в STEP не идут
        self.assertEqual(sum(j.fmt == "pdf" for j in jobs), 3)
        self.assertEqual(jobs[0].target.parent.name, jobs[0].fmt.upper())

    def test_plan_refusals(self):
        listing = self.listing()
        for folder in ("", "relative"):
            with self.assertRaises(export.ExportError):
                export.make_plan(listing.items, {}, folder)
        with self.assertRaises(export.ExportError):
            export.make_plan(listing.items, {}, self.project.plate)


class CheckTests(unittest.TestCase):
    def check(self, data: bytes, fmt: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f"
            path.write_bytes(data)
            export.check_output(path, fmt)

    def test_content(self):
        triangle = b"\0" * 80 + (1).to_bytes(4, "little") + b"\0" * 50
        self.check(b"ISO-10303-21;\n", "step")
        self.check(b"%PDF-1.4", "pdf")
        self.check(triangle, "stl")
        self.check(b"solid a\n facet normal 0 0 1\n", "stl")
        self.check(b"0\nSECTION\n", "dxf")
        for data, fmt in ((b"PK\x03\x04zip", "step"), (b"", "pdf"), (b"text", "pdf"), (b"\0" * 84, "stl"),
                          (b"text", "dxf")):
            with self.assertRaises(export.ExportError, msg=(data, fmt)):
                self.check(data, fmt)


class EmbodimentTests(Base):
    MARKINGS = ["АБВ.001", "АБВ.001-01", "АБВ.001-02"]

    def setUp(self):
        super().setUp()
        key = next(k for k in self.k.app7.saved if k.endswith("plate.m3d"))
        self.k.app7.saved[key].fake_embodiments = {"names": ["Деталь"] * 3, "current": 1,
                                                   "markings": list(self.MARKINGS)}

    def plate(self):
        return self.item(self.listing(), "plate.m3d")

    def test_listing_reads_markings_and_current(self):
        plate = self.plate()
        self.assertEqual((plate.embodiments, plate.current_embodiment), (3, 1))
        self.assertEqual(plate.embodiment_markings, self.MARKINGS)
        self.assertEqual(plate.embodiment_label(0), "основное (АБВ.001)")

    def test_all_embodiments_give_a_file_each_and_one_pdf(self):
        listing = self.listing()
        key = str(self.project.plate)
        jobs = export.make_plan(listing.items, {key: ["step", "pdf"]}, self.out,
                                executions={key: export.ALL_EMBODIMENTS})
        self.assertEqual([j.target.name for j in jobs], [
            "АБВ.001 Плита - 1 шт.stp", "АБВ.001-01 Плита - 1 шт.stp", "АБВ.001-02 Плита - 1 шт.stp",
            "АБВ.001 Плита - 1 шт.pdf"])
        jobs = export.make_plan(listing.items, {key: ["step"]}, self.out, "{наименование}",
                                executions={key: export.ALL_EMBODIMENTS})
        self.assertEqual([j.target.stem for j in jobs], ["Плита", "Плита исп. 1", "Плита исп. 2"])
        with self.assertRaises(export.ExportError):
            export.make_plan(listing.items, {key: ["step"]}, self.out, executions={key: 3})

    def test_other_embodiment_is_exported_from_a_switched_copy(self):
        listing = self.listing()
        key = str(self.project.plate)
        before = self.project.hashes()
        switched = []

        class Spy(KompasExporter):
            def embodiment_copy(self, source, index, folder):
                switched.append(index)
                return super().embodiment_copy(source, index, folder)

        jobs = export.make_plan(listing.items, {key: ["step"]}, self.out,
                                executions={key: export.ALL_EMBODIMENTS})
        with self.store.begin("export", "тест") as session:
            report = export.run_jobs(jobs, Spy(self.k), session)
        self.assertEqual(report.failed, [])
        self.assertEqual(len(report.saved), 3)
        self.assertEqual(switched, [0, 2])                  # исполнение 1 уже сохранено текущим
        self.assertEqual(self.project.hashes(), before)


class TableTests(Base):
    """Деталь из рецепта: значения исполнений лежат в таблице переменных, КОМПАС сам их не переключает."""

    def top(self):
        return self.k.app7.saved[next(k for k in self.k.app7.saved if k.endswith("plate.m3d"))]

    def follows(self, rows, current=0):
        part = Part(self.k, self.k.app7.Documents.Open(str(self.project.plate), False, True), owned=False)
        com_iface.call(part.top, "IPart7", "AddVariable", "L", 20.0, "Длина")
        table = com_iface.get(part.top, "IPart7", "VariableTable")
        com_iface.call(table, "IVariableTable", "AddColumn", "L")
        for number, value in enumerate(rows):
            com_iface.call(table, "IVariableTable", "AddRow", str(number))
            com_iface.put(table, "IVariableTable", "Cell", number, 0, value)
        return embodiments.row_follows_embodiments(part, current, 2)

    def test_recipe_table_is_recognised(self):
        self.assertTrue(self.follows([20.0, 35.0]))

    def test_size_table_is_left_alone(self):
        self.assertFalse(self.follows([10.0, 20.0]))          # строка текущего не совпадает с деталью

    def test_table_of_other_length_is_left_alone(self):
        self.assertFalse(self.follows([20.0, 35.0, 50.0]))


class QuietTests(Base):
    """`HideMessage` действует на весь КОМПАС: только на время чертежа и только без несохранённых документов."""

    def exporter(self, fail: bool = False):
        seen = []
        app = self.k.app7
        app.HideMessage = 0

        class Probe(KompasExporter):
            def _unfold_copy(self, doc):
                seen.append(app.HideMessage)
                return 2

            def _flat_drawing(self, copy, thin, target):
                seen.append(app.HideMessage)
                if fail:
                    raise export.ExportError("сбой")

            def _save_dxf(self, drawing, target):
                seen.append(app.HideMessage)

        return Probe(self.k), app, seen

    def test_quiet_only_while_drawing(self):
        exporter, app, seen = self.exporter()
        exporter.flat_dxf(self.project.sheet, self.out / "a.dxf")
        self.assertEqual(seen, [0, 2, 0])
        self.assertEqual(app.HideMessage, 0)

    def test_previous_value_returns_after_error(self):
        exporter, app, _seen = self.exporter(fail=True)
        with self.assertRaises(export.ExportError):
            exporter.flat_dxf(self.project.sheet, self.out / "a.dxf")
        self.assertEqual(app.HideMessage, 0)

    def test_unsaved_user_document_is_never_answered_for(self):
        exporter, app, seen = self.exporter()
        doc = self.k.app7.Documents.Open(str(self.project.plate), True, False)
        doc.Changed = True
        with self.assertRaises(export.ExportError) as caught:
            exporter.flat_dxf(self.project.sheet, self.out / "a.dxf")
        self.assertIn("plate.m3d", str(caught.exception))
        self.assertEqual((seen, app.HideMessage, doc.closed_with), ([], 0, None))


class RunTests(Base):
    def run_all(self, jobs, exporter=None, **kw):
        with self.store.begin("export", "тест") as session:
            report = export.run_jobs(jobs, exporter or KompasExporter(self.k), session, **kw)
        return report, session

    def test_step_stl_pdf_on_fake_and_undo(self):
        listing = self.listing()
        before = self.project.hashes()
        selection = {k: [f for f in v if f != "dxf"] for k, v in self.everything(listing).items()}
        jobs = export.make_plan(listing.items, selection, self.out)
        report, session = self.run_all(jobs)
        self.assertEqual(report.failed, [])
        self.assertEqual(len(report.saved), 3 + 3 + 3)
        self.assertEqual(sorted(p.suffix for p in self.out.iterdir()), [".pdf"] * 3 + [".stl"] * 3 + [".stp"] * 3)
        self.assertEqual(self.project.hashes(), before)
        self.assertEqual({e["format"] for e in self.k.api5.image.api.exported}, {3, 6})
        self.assertTrue(self.store.undo(session.info.id).ok)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_open_part_is_exported_from_a_copy(self):
        doc = self.k.app7.Documents.Open(str(self.project.plate), True, False)
        listing = self.listing()
        jobs = export.make_plan(listing.items, {str(self.project.plate): ["step"]}, self.out)
        report, _ = self.run_all(jobs)
        self.assertEqual(report.failed, [])
        self.assertNotEqual(Path(self.k.api5.opened[-1]), self.project.plate)
        self.assertIsNone(doc.closed_with)

    def test_one_failed_format_does_not_stop_the_rest(self):
        class Broken(KompasExporter):
            def make(self, item, fmt, target):
                if fmt == "stl":
                    target.write_bytes(b"PK\x03\x04native")
                    return
                super().make(item, fmt, target)

        listing = self.listing()
        jobs = export.make_plan(listing.items, {str(self.project.plate): ["step", "stl", "pdf"]}, self.out)
        report, _ = self.run_all(jobs, Broken(self.k))
        self.assertEqual([j.fmt for j in report.saved], ["step", "pdf"])
        self.assertEqual([j.fmt for j, _ in report.failed], ["stl"])
        self.assertFalse(any(p.suffix == ".stl" for p in self.out.iterdir()))
        self.assertIn("не получилось: 1", report.lines()[0])

    def test_cancel_and_existing_file_kept(self):
        listing = self.listing()
        jobs = export.make_plan(listing.items, self.everything(listing), self.out)
        done = []
        report, _ = self.run_all(jobs, cancelled=lambda: bool(done), on_step=lambda *a: done.append(a))
        self.assertTrue(report.cancelled)
        self.assertEqual(len(report.saved), 1)
        target = jobs[1].target
        target.write_bytes("появился после предпросмотра".encode())
        report, _ = self.run_all(jobs[1:2])
        self.assertEqual(report.saved, [])
        self.assertEqual(target.read_bytes(), "появился после предпросмотра".encode())


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class WindowTests(Base):
    def setUp(self):
        super().setUp()
        from mkga.runner import ModContext
        from mkga_export.ui import ExportWindow

        ctx = ModContext(mod_dir=MOD_DIR, data_dir=self.tmp / "data", mod_id="export")
        ctx.data_dir.mkdir(parents=True, exist_ok=True)
        self.win = ExportWindow(ctx)
        self.addCleanup(self.win.close)

    def test_listing_toggle_and_preview(self):
        w = self.win
        w._on_listing(self.listing())
        w.root.update()
        self.assertEqual(len(w.tree.get_children()), 5)
        self.assertEqual(Path(w.folder_var.get()), self.project.folder / "Экспорт")
        jobs = w.preview()
        self.assertEqual(sorted(j.fmt for j in jobs), ["pdf"] * 3 + ["step"] * 3)
        plate = next(i for i, item in w._rows.items() if item.path == self.project.plate)
        w.toggle(plate, "step")
        w.toggle(plate, "dxf")                                  # не листовая: ничего не меняет
        self.assertEqual(w.selection[str(self.project.plate)], {"pdf"})
        w.format_vars["pdf"].set(False)
        w._toggle_format("pdf")
        self.assertEqual(len(w.preview()), 2)
        self.assertEqual(len(w.changes_tree.get_children()), 2)

    def test_execution_choice(self):
        key = next(k for k in self.k.app7.saved if k.endswith("plate.m3d"))
        self.k.app7.saved[key].fake_embodiments = {"names": ["Деталь"] * 2, "current": 0,
                                                   "markings": ["АБВ.001", "АБВ.001-01"]}
        w = self.win
        w._on_listing(self.listing())
        plate = next(i for i, item in w._rows.items() if item.path == self.project.plate)
        self.assertEqual(w.tree.set(plate, "execution"), "как в файле ▾")
        w.set_execution(plate, export.ALL_EMBODIMENTS)
        self.assertEqual(w.tree.set(plate, "execution"), "все (2) ▾")
        self.assertEqual(sum(j.item.path == self.project.plate and j.fmt == "step" for j in w.preview()), 2)
        w.set_execution(plate, None)
        self.assertEqual(sum(j.item.path == self.project.plate and j.fmt == "step" for j in w.preview()), 1)

    def test_preview_without_listing(self):
        self.assertIsNone(self.win.preview())


if __name__ == "__main__":
    unittest.main()
