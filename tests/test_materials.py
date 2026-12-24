"""Свои материалы (M10): библиотека, обмен, справочник плотностей, применение на фейковом КОМПАС."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga.core import assembly, assembly_bulk, materials as M, printmass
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


class DnsTests(unittest.TestCase):
    SAMPLE = "Сталь = 7.85 | | 1\nАлюминий = 2.7\n"

    def test_roundtrip(self):
        items = [M.Material("PETG", 1.27, hatch="3")]
        text = M.dns_insert_block(self.SAMPLE, items)
        self.assertIn("PETG = 1.27 | | 3", text)
        self.assertEqual(M.dns_remove_block(text), self.SAMPLE)
        # повторная вставка заменяет раздел, а не дублирует
        again = M.dns_insert_block(text, [M.Material("PLA", 1.24)])
        self.assertEqual(again.count(M.DNS_BEGIN), 1)
        self.assertNotIn("PETG", again)
        self.assertEqual(M.dns_names(self.SAMPLE), {"сталь", "алюминий"})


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


class ApplyTests(unittest.TestCase):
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

    def test_seed_save_search(self):
        w = self.win
        w._add_seed()
        self.assertEqual(len(w.tree.get_children()), len(M.SEED))
        w.vars["name"].set("Мой пластик")
        w.vars["density"].set("1,15")
        w.vars["group"].set("Пластики")
        w._save()
        self.assertEqual(w.library.get("мой пластик").density, 1.15)
        w.search_var.set("пластик")
        w.root.update()
        self.assertIn("мой пластик", w.tree.get_children())
        w.vars["density"].set("abc")
        w._save()                                          # ошибка в журнал, библиотека цела
        self.assertEqual(w.library.get("мой пластик").density, 1.15)

    def test_print_estimate_and_apply(self):
        from mkga.core.fake import FakePlanarFace
        from mkga.core.model3d import Part

        class Face(FakePlanarFace):
            def GetArea(self, *args):
                return 400.0

        faces = [Face((0, 0, 0), n) for n in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
        kompas = make_fake_kompas((25, 0, 5, 0))
        part = Part.new(kompas)
        part.top.fake_volume_mm3 = 8000.0
        w = self.win
        lines = []
        w.ctx.log = lambda text, **_kw: lines.append(text)
        w.ctx.kompas = lambda: kompas
        material = M.Material("PETG", 1.25)
        path = "mkga_materials.ui.document_path"
        active = mock.patch("mkga_materials.ui.active_document", return_value=part.doc)
        active.start()
        self.addCleanup(active.stop)
        with mock.patch(path, return_value="деталь.m3d"), mock.patch.object(Part, "faces", lambda _s: faces):
            w._estimate_open(w.ctx, (material, w._print_settings()))
            self.assertIn("3,54", lines[-1])
            self.assertFalse(part.top.Material == "PETG")
            w.use_print_var.set(True)
            w._apply_open(w.ctx, (material, *w._printing_for_apply()))
        self.assertAlmostEqual(float(part.top.Density), 1.25 * 2832 / 8000)
        w.print_vars["infill"].set("abc")
        self.assertEqual(w._printing_for_apply(), (None, False))

