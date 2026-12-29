"""Свои материалы (M10): библиотека, обмен, справочник плотностей, применение на фейковом КОМПАС."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

from mkga.core import assembly, assembly_bulk, dnsfile, materials as M, printmass
from mkga.core.fake import make_fake_kompas
from mkga.core.safe_io import BackupStore
from tests.test_assembly import small_recipe


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "materials" / "library.json"

    def test_validate(self):
        self.assertEqual(M.validate(M.Material("  PETG  ", "1,27")).density, 1.27)
        for bad in (M.Material("", 1), M.Material("A", 0), M.Material("A", 99), M.Material("A|B", 1),
                    M.Material("A", 1, color="red"), M.Material("A", "abc")):
            with self.assertRaises(M.MaterialError):
                M.validate(bad)

    def test_save_load_and_rename(self):
        lib = M.Library(self.path)
        lib.upsert(M.Material("PETG", 1.27, "3D-печать", source="паспорт"))
        lib.upsert(M.Material("PETG-CF", 1.3))
        again = M.Library(self.path)
        self.assertEqual({m.name for m in again.items()}, {"PETG", "PETG-CF"})
        self.assertEqual(again.get("petg").density, 1.27)
        again.upsert(M.Material("PETG v2", 1.27), replace_name="PETG")
        self.assertIsNone(again.get("PETG"))
        with self.assertRaises(M.MaterialError):
            again.upsert(M.Material("petg-cf", 1.1), replace_name="PETG v2")
        self.assertTrue(again.remove("PETG v2"))
        self.assertEqual(len(M.Library(self.path).items()), 1)

    def test_corrupt_file_is_kept(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{не json", encoding="utf-8")
        lib = M.Library(self.path)
        self.assertEqual(lib.items(), [])
        self.assertTrue(self.path.with_name("library.json.corrupt").exists())
        self.assertIn("повреждена", lib.load_note)

    def test_exchange_json_and_csv(self):
        items = [M.Material("PLA", 1.24, "3D-печать", source="TDS", note="a;b"), M.Material("Сталь 40Х", 7.82, "Металлы")]
        got, problems = M.parse_exchange(M.to_json(items))
        self.assertEqual((got, problems), (items, []))
        text = M.to_csv(items).decode("utf-8")
        self.assertIn("1,24", text)
        got, problems = M.parse_exchange(text)
        self.assertEqual([(m.name, m.density, m.note) for m in got], [(m.name, m.density, m.note) for m in items])
        with self.assertRaises(M.MaterialError):
            M.parse_exchange(json.dumps({"format": "other"}))
        got, problems = M.parse_exchange("name;density\nA;1\nB;нет\n")
        self.assertEqual(len(got), 1)
        self.assertEqual(len(problems), 1)

    def test_import_plan(self):
        lib = M.Library(self.path)
        lib.upsert(M.Material("PLA", 1.24))
        lib.upsert(M.Material("ABS", 1.04))
        plan = lib.plan_import([M.Material("PLA", 1.24), M.Material("ABS", 1.05), M.Material("PC", 1.2),
                                M.Material("pc", 1.2)])
        self.assertEqual((len(plan.add), len(plan.same), len(plan.conflicts), len(plan.problems)), (1, 1, 1, 1))
        self.assertEqual(lib.apply_import(plan), 1)
        self.assertEqual(lib.get("ABS").density, 1.04)           # спорные без overwrite не трогаем
        self.assertEqual(lib.apply_import(plan, overwrite=True), 2)
        self.assertEqual(lib.get("ABS").density, 1.05)

    def test_seed_has_sources(self):
        self.assertTrue(M.SEED)
        for m in M.SEED:
            self.assertTrue(m.source, m.name)
        self.assertEqual(len({m.key for m in M.SEED}), len(M.SEED))


def dns_sample() -> bytes:
    """Маленький образец в формате GRAPHIC.DNS (данные выдуманы, файл АСКОН не копируется)."""
    lines = ["{ Металлы", "  { Стали", "    Сталь тестовая ГОСТ 0 = 7.8|0", "  }", "}", "{ Припои", "  Припой  = 8.5|0",
             "}", "", ""]
    return b"\xff\xfe" + "\r\n".join(lines).encode("utf-16-le")


class DnsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "GRAPHIC.DNS"
        self.path.write_bytes(dns_sample())
        self.store = BackupStore(Path(tmp.name) / "backups")
        self.items = [M.Material("PETG", 1.27, "3D-печать"), M.Material("Дуб", 0.7, "Дерево"),
                      M.Material("Сплав", 2.7, "Металлы"), M.Material("Мой {x}", 1.0)]

    def apply(self, items, **kw):
        kw.setdefault("running", lambda: False)
        return dnsfile.apply(self.path, items, store=self.store, **kw)

    def test_add_update_remove_keeps_other_bytes(self):
        self.assertEqual(self.apply(self.items).count, 3)
        text = self.path.read_bytes()[2:].decode("utf-16-le")
        self.assertIn("{ Свои материалы MKGA\r\n  { Металлы\r\n    Сплав = 2.7|0\r\n  }", text)
        self.assertIn("    PETG = 1.27|1\r\n", text)
        self.assertIn("    Дуб = 0.7|13\r\n", text)
        self.assertTrue(text.endswith("  }\r\n}\r\n\r\n"))
        self.assertEqual(dnsfile.our_names(self.path), ["Сплав", "PETG", "Дуб"])
        self.assertFalse(self.apply(self.items).changed)
        self.apply(self.items[:1])
        self.assertEqual(dnsfile.our_names(self.path), ["PETG"])
        self.apply([])
        self.assertEqual(self.path.read_bytes(), dns_sample())

    def test_session_can_undo(self):
        self.apply(self.items)
        self.assertTrue(self.store.undo(self.store.sessions()[0].id).ok)
        self.assertEqual(self.path.read_bytes(), dns_sample())

    def test_refusals_leave_file_and_history_alone(self):
        def denied(path, data):
            raise dnsfile.DnsError("нет прав")

        for kw in ({"running": lambda: True}, {"put": denied}):
            with self.assertRaises(dnsfile.DnsError):
                self.apply(self.items, **kw)
        self.assertEqual(self.path.read_bytes(), dns_sample())
        self.assertEqual(self.store.sessions(), [])
        self.path.write_bytes("{ Металлы\r\n".encode("cp1251"))
        with self.assertRaises(dnsfile.DnsError):
            self.apply(self.items)

    def test_half_written_file_is_restored(self):
        def broken(path, data):
            path.write_bytes(data[:20] if data != dns_sample() else data)

        with self.assertRaises(dnsfile.DnsError):
            self.apply(self.items, put=broken)
        self.assertEqual(self.path.read_bytes(), dns_sample())


class PrintMassTests(unittest.TestCase):
    def test_estimate(self):
        settings = printmass.PrintSettings(infill=15, wall=0.8, top_bottom=0.8)
        # куб 20 мм: оболочка 2400 мм² × 0,8 = 1920, внутри 6080 × 15 % = 912
        e = printmass.estimate(8000, 800, 1600, 1.25, settings)
        self.assertAlmostEqual(e.material_mm3, 1920 + 912)
        self.assertAlmostEqual(e.solid_g, 10.0)
        self.assertAlmostEqual(e.printed_g, 3.54)
        self.assertAlmostEqual(e.effective_density, 1.25 * 2832 / 8000)
        # тонкая деталь: оболочка не больше объёма
        self.assertAlmostEqual(printmass.estimate(100, 1000, 0, 1.25, settings).printed_g, 0.125)
        full = printmass.estimate(8000, 800, 1600, 1.25, printmass.PrintSettings(infill=100))
        self.assertAlmostEqual(full.printed_g, full.solid_g)
        for bad in (printmass.PrintSettings(infill=101), printmass.PrintSettings(wall=-1),
                    printmass.PrintSettings(axis="W")):
            with self.assertRaises(printmass.PrintError):
                printmass.estimate(8000, 800, 1600, 1.25, bad)
        with self.assertRaises(printmass.PrintError):
            printmass.estimate(8000, 0, 0, 1.25, settings)

    def test_split_areas_by_axis_and_open_part(self):
        from mkga.core.fake import FakePlanarFace
        from mkga.core.model3d import Part

        class Face(FakePlanarFace):
            def __init__(self, normal, area):
                super().__init__((0.0, 0.0, 0.0), normal)
                self.area = area

            def GetArea(self, *args):
                return self.area

        kompas = make_fake_kompas((25, 0, 5, 0))
        with Part.new(kompas) as part:
            part.top.fake_volume_mm3 = 8000.0
            faces = [Face((0, 0, 1), 400), Face((0, 0, -1), 400), Face((1, 0, 0), 1600)]
            part.faces = lambda: faces
            self.assertEqual(printmass.split_areas(part, "Z"), (800, 1600))
            self.assertEqual(printmass.split_areas(part, "X"), (1600, 800))
            with mock.patch.object(Part, "faces", lambda self: faces):
                report = M.apply_to_open_part(kompas, part.doc, M.Material("PETG", 1.25),
                                              printmass.PrintSettings())
            self.assertAlmostEqual(report["mass_after_g"], 3.54)
            self.assertEqual(part.top.Material, "PETG")

    def test_assembly_density_per_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kompas = make_fake_kompas((25, 0, 5, 0))
            folder = tmp / "p"
            folder.mkdir()
            store = BackupStore(tmp / "backups", trash=lambda p: p.unlink())
            with store.begin("test", "сборка") as session:
                result = assembly.build(small_recipe(), kompas, folder, session, "Сборка")
            chosen = list(assembly_bulk.walk(kompas, result.path).parts.values())
            seen = []

            def density(part):
                seen.append(part)
                return 0.5

            done, _skipped = assembly_bulk.build_material_copies(kompas, tmp / "work", chosen, "PETG", density)
            self.assertEqual(len(seen), len(done))
            self.assertEqual(len(done), len(chosen))


class OpenAssemblyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.kompas = make_fake_kompas((25, 0, 5, 0))
        folder = self.tmp / "p"
        folder.mkdir()
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        with self.store.begin("test", "сборка") as session:
            self.result = assembly.build(small_recipe(), self.kompas, folder, session, "Сборка")
        self.files = [i.path for i in assembly_bulk.walk(self.kompas, self.result.path).parts.values()]

    def _docs(self):
        docs = self.kompas.app7.Documents
        return [docs.Item(i) for i in range(docs.Count)]

    def test_closed_for_writing_and_reopened(self):
        doc = self.kompas.open_document(self.result.path)
        items = assembly_bulk.open_assemblies_using(self.kompas, self.files)
        self.assertEqual([(i.path.name, i.changed) for i in items], [(self.result.path.name, False)])
        with self.assertRaises(RuntimeError):
            with assembly_bulk.closed_while_writing(self.kompas, items):
                self.assertNotIn(doc, self._docs())
                raise RuntimeError("запись не удалась")
        self.assertEqual(len(self._docs()), 1)                      # открыта снова и после ошибки
        self.assertEqual(assembly_bulk.open_assemblies_using(self.kompas, [self.tmp / "чужая.m3d"]), [])

    def test_unsaved_changes_block_writing_until_saved(self):
        doc = self.kompas.open_document(self.result.path)
        doc.Changed = True
        items = assembly_bulk.open_assemblies_using(self.kompas, self.files)
        with self.assertRaises(Exception):
            with assembly_bulk.closed_while_writing(self.kompas, items):
                self.fail("писать нельзя")
        self.assertIn(doc, self._docs())
        with self.store.begin("test", "сохранение") as session:
            assembly_bulk.save_open_assembly(session, items[0], self.files)
        self.assertFalse(doc.Changed)
        with assembly_bulk.closed_while_writing(self.kompas, items):
            pass


class ApplyTests(unittest.TestCase):
    def test_walk_reads_open_assembly(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kompas = make_fake_kompas((25, 0, 5, 0))
            folder = tmp / "p"
            folder.mkdir()
            store = BackupStore(tmp / "backups", trash=lambda p: p.unlink())
            with store.begin("test", "сборка") as session:
                result = assembly.build(small_recipe(), kompas, folder, session, "Сборка")
            closed = assembly_bulk.walk(kompas, result.path)
            kompas.open_document(result.path)
            opened = assembly_bulk.walk(kompas, result.path)
            self.assertEqual(opened.errors, [])
            self.assertTrue(opened.parts)
            self.assertEqual(sorted(opened.parts), sorted(closed.parts))

    def test_open_part_and_assembly(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kompas = make_fake_kompas((25, 0, 5, 0))
            folder = tmp / "p"
            folder.mkdir()
            store = BackupStore(tmp / "backups", trash=lambda p: p.unlink())
            with store.begin("test", "сборка") as session:
                result = assembly.build(small_recipe(), kompas, folder, session, "Сборка")
            found = assembly_bulk.walk(kompas, result.path)
            chosen = list(found.parts.values())
            self.assertTrue(chosen)
            done, skipped = assembly_bulk.build_material_copies(kompas, tmp / "work", chosen, "PETG", 1.27)
            self.assertEqual(len(done) + len(skipped), len(chosen))
            self.assertTrue(done)
            for info, content, report, _stamp in done:
                self.assertTrue(content)
                self.assertIsNotNone(report["mass_after_g"])

    def test_open_part_in_memory(self):
        from mkga.core.model3d import Part
        kompas = make_fake_kompas((25, 0, 5, 0))
        with Part.new(kompas) as part:
            report = M.apply_to_open_part(kompas, part.doc, M.Material("PETG", 1.27))
            self.assertEqual(part.top.Material, "PETG")
            self.assertIn("old_material", report)


if __name__ == "__main__":
    unittest.main()


import sys  # noqa: E402

from tests.test_ui import display_available  # noqa: E402

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "materials"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class WindowTests(unittest.TestCase):
    def setUp(self):
        from mkga.runner import ModContext
        from mkga.ui.theme import DARK
        from mkga_materials.ui import MaterialsWindow
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=Path(self._tmp.name) / "data", mod_id="materials")
        ctx.data_dir.mkdir(parents=True, exist_ok=True)
        self.win = MaterialsWindow(ctx, palette=DARK)
        self.addCleanup(self.win.close)

    def _select(self, prefix):
        key = next(i for i in self.win.tree.get_children() if i.startswith(prefix))
        self.win._select(key)

    def test_kompas_list_add_and_remove_from_menu(self):
        """Всё на копии: настоящий файл КОМПАС тест не видит (MKGA_GRAPHIC_DNS)."""
        w = self.win
        path = Path(self._tmp.name) / "GRAPHIC.DNS"
        path.write_bytes(dns_sample())
        w.ctx.backups = BackupStore(Path(self._tmp.name) / "backups")
        with mock.patch.dict("os.environ", {dnsfile.ENV_PATH: str(path)}), \
                mock.patch("mkga.kompas_menu.is_kompas_running", return_value=False), \
                mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch.object(w, "run_in_background", lambda fn, title: fn(w.ctx)):
            w._kompas_list(remove=False)
            self.assertEqual(len(dnsfile.our_names(path)), len(M.SEED))
            self.assertIn("Убрать из списка КОМПАС…", [item.label for item in w._menu().items])
            w._kompas_list(remove=True)
        self.assertEqual(path.read_bytes(), dns_sample())

    def test_delete_button_does_not_freeze(self):
        """Вопрос «Удалить?» задаётся из главного потока: раньше окно ждало само себя и зависало (24.12.2026)."""
        w = self.win
        for answer, left in ((False, len(M.SEED)), (True, len(M.SEED) - 1)):
            self._select("petg (polylite")
            w.root.update()
            # ожидание события в главном потоке было бы вечным: пусть тест падает, а не висит
            with mock.patch.object(threading.Event, "wait", side_effect=AssertionError("главный поток ждёт сам себя")):
                with mock.patch("tkinter.messagebox.askyesno", return_value=answer) as ask:
                    w._delete()
            ask.assert_called_once()
            self.assertEqual(len(w.library.items()), left)

    def test_first_run_has_materials_and_points_to_first_step(self):
        w = self.win
        self.assertEqual(len(w.tree.get_children()), len(M.SEED))
        self.assertIn("откройте в КОМПАС", w.target_label.cget("text"))
        self.assertIn("disabled", w.apply_button.state())
        self._select("petg (polylite")
        self.assertIn("disabled", w.apply_button.state())       # материал есть, детали нет

    def test_deleted_seed_stays_deleted(self):
        from mkga_materials.ui import MaterialsWindow
        w = self.win
        w.library.remove("Алюминий 6061-T6")
        again = MaterialsWindow(w.ctx)
        self.addCleanup(again.close)
        self.assertIsNone(again.library.get("Алюминий 6061-T6"))

    def test_own_material_dialog(self):
        from mkga_materials.ui import MaterialDialog
        w = self.win
        dialog = MaterialDialog(w, None)
        dialog.vars["name"].set("Мой пластик")
        dialog.vars["density"].set("abc")
        dialog.save()                                          # ошибка в окошке, оно не закрывается
        self.assertIn("не число", dialog.error.cget("text"))
        dialog.vars["density"].set("1,15")
        dialog.save()
        self.assertEqual(w.library.get("мой пластик").density, 1.15)
        self.assertEqual(w.tree.selection(), ("мой пластик",))
        w._star()
        self.assertTrue(w.library.get("мой пластик").favorite)
        self.assertEqual(w.tree.get_children()[0], "мой пластик")
        with mock.patch("mkga_materials.ui.messagebox.askyesno", return_value=True):
            w._delete()
        self.assertIsNone(w.library.get("мой пластик"))

    def test_steps_for_part_with_print(self):
        from mkga.core.fake import FakePlanarFace
        from mkga.core.model3d import Part
        from mkga_materials.ui import read_target

        class Face(FakePlanarFace):
            def GetArea(self, *args):
                return 400.0

        faces = [Face((0, 0, 0), n) for n in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
        kompas = make_fake_kompas((25, 0, 5, 0))
        part = Part.new(kompas)
        part.top.fake_volume_mm3 = 8000.0
        w = self.win
        w.ctx.log = lambda *_a, **_kw: None
        w.ctx.kompas = lambda: kompas
        for patcher in (mock.patch("mkga_materials.ui.active_document", return_value=part.doc),
                        mock.patch.object(Part, "faces", lambda _s: faces)):
            patcher.start()
            self.addCleanup(patcher.stop)
        target = read_target(kompas)
        self.assertEqual(target.kind, "part")
        w._show_target(target)
        self._select("petg (polylite")
        self.assertEqual(w.apply_button.cget("text"), "Поставить на эту деталь")
        self.assertNotIn("disabled", w.apply_button.state())
        self.assertIn("10,0 г", w.forecast_label.cget("text"))
        w.use_print_var.set(True)
        self.assertEqual(w.side_box.winfo_manager(), "")        # сторона на столе спрятана под «Подробнее»
        w._toggle_side()
        self.assertEqual(w.side_box.winfo_manager(), "grid")
        self.assertIn("3,54 г", w.forecast_label.cget("text"))
        material = w.library.get("PETG (PolyLite PETG)")
        values = (material, w._print_settings(), target.path, target.title)
        w._apply_part(w.ctx, values)
        self.assertAlmostEqual(float(part.top.Density), 1.25 * 2832 / 8000)
        w.print_vars["infill"].set("abc")
        self.assertIn("disabled", w.apply_button.state())
        w.print_vars["infill"].set("15")
        w._apply_part(w.ctx, (material, None, "другая.m3d", "другая.m3d"))     # открыто уже другое
        self.assertAlmostEqual(float(part.top.Density), 1.25 * 2832 / 8000)

    def test_apply_to_open_assembly_with_unsaved_changes(self):
        kompas = make_fake_kompas((25, 0, 5, 0))
        folder = Path(self._tmp.name) / "p"
        folder.mkdir()
        w = self.win
        w.ctx.log = lambda *_a, **_kw: None
        w.ctx.kompas = lambda: kompas
        with w.ctx.session("сборка") as session:
            result = assembly.build(small_recipe(), kompas, folder, session, "Сборка")
        files = [i.path for i in assembly_bulk.walk(kompas, result.path).parts.values()]
        written = []
        from mkga.core.safe_io import Session
        original = Session.write_bytes
        patcher = mock.patch.object(Session, "write_bytes",
                                    lambda s, p, d: written.append(Path(p).name) or original(s, p, d))
        patcher.start()
        self.addCleanup(patcher.stop)
        doc = kompas.open_document(result.path)
        doc.Changed = True
        material = w.library.get("PETG (PolyLite PETG)")
        values = (material, None, str(result.path), "")
        asked = []
        w.ask = lambda question, *_a: asked.append(question) and False
        w._apply_assembly(w.ctx, values)                                  # отказ: ничего не сохранено и не записано
        self.assertEqual(len(asked), 1)
        self.assertIn("несохранённые изменения", asked[0])
        self.assertTrue(doc.Changed)
        self.assertEqual(written, [])
        w.ask = lambda *_a: True
        w._apply_assembly(w.ctx, values)
        self.assertEqual(sorted(written), sorted(p.name for p in files))
        opened = assembly_bulk.open_assemblies_using(kompas, files)
        self.assertEqual([o.changed for o in opened], [False])
        self.assertIsNot(opened[0].doc, doc)                              # сборку закрыли и открыли снова

    def test_assembly_button(self):
        from mkga_materials.ui import Target
        w = self.win
        w._show_target(Target("assembly", "Узел.a3d", "Узел.a3d"))
        self._select("petg (polylite")
        self.assertEqual(w.apply_button.cget("text"), "Поставить на все детали сборки")
        self.assertIn("КАЖДАЯ", w.target_hint.cget("text"))
