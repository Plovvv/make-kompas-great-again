"""Живая проверка мода «Свои материалы» (M10) на запущенном КОМПАС. Пройдена на v25 24.12.2026 (кроме самого нового теста до его прогона).

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_materials -v

Своя временная сборка (тест не запускался) «брусок + 2 штифта» (как в test_live_assembly_bulk), документы пользователя не трогаются.
Проверяется: материал из библиотеки на 3 деталях сборки через `build_material_copies` и сессию, масса после равна
объём × плотность (допуск 2e-3), откат сессией возвращает прежний материал; материал открытой детали в памяти.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path


def _square(sketch, side: float) -> None:
    corners = ((0, 0), (side, 0), (side, side), (0, side), (0, 0))
    for (x1, y1), (x2, y2) in zip(corners, corners[1:]):
        sketch.line(x1, y1, x2, y2)


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS") == "1", "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveMaterialsTests(unittest.TestCase):
    def setUp(self):
        from mkga.core import assembly
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from tests.test_assembly import small_recipe
        self.k = connect()
        self.count = self.k.app7.Documents.Count
        self.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-mat-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        folder = self.tmp / "проект"
        folder.mkdir()
        os.environ.setdefault(assembly.UNVERIFIED_ENV, "1")
        with self.store.begin("live", "сборка") as session:
            self.result = assembly.build(small_recipe(), self.k, folder, session, "Плита", allow_unverified=True)

    def tearDown(self):
        self.assertEqual(self.k.app7.Documents.Count, self.count)

    def test_assembly_parts_and_rollback(self):
        from mkga.core import assembly_bulk as bulk
        from mkga.core import materials as M
        petg = next(m for m in M.SEED if m.name.startswith("PETG"))
        found = bulk.walk(self.k, self.result.path)
        chosen = list(found.parts.values())
        before = {i.path: (i.material, i.density_g_cm3) for i in chosen}
        done, skipped = bulk.build_material_copies(self.k, self.tmp / "work", chosen, petg.name, petg.density)
        self.assertEqual(len(done), len(chosen), skipped)
        with self.store.begin("live", "материал") as session:
            for info, data, report, _stamp in done:
                session.write_bytes(info.path, data)
                self.assertGreater(report["mass_after_g"], 0)
        sid = self.store.sessions()[0].id
        after = bulk.walk(self.k, self.result.path)
        for info in after.parts.values():
            self.assertEqual(info.material, petg.name)
            self.assertAlmostEqual(info.density_g_cm3, petg.density, places=3)
        self.store.undo(sid)
        restored = bulk.walk(self.k, self.result.path)
        for info in restored.parts.values():
            self.assertEqual((info.material, info.density_g_cm3), before[info.path])

    def test_apply_to_open_part_in_memory(self):
        """Материал открытой детали ставится в памяти: масса = объём × плотность."""
        import math
        from mkga.core import materials as M
        from mkga.core.model3d import Part
        petg = next(m for m in M.SEED if m.name.startswith("PETG"))
        with Part.new(self.k) as part:
            with part.sketch("XOY") as sk:
                sk.circle(0, 0, 10)
            part.extrude(sk, 20)
            volume = math.pi * 10 ** 2 * 20
            report = M.apply_to_open_part(self.k, part.doc, petg)
            self.assertGreater(report["mass_before_g"], 0)
            expected = volume * petg.density / 1000.0
            self.assertAlmostEqual(report["mass_after_g"] / expected, 1.0, delta=2e-3)
            self.assertAlmostEqual(part.density, petg.density, places=3)

    def test_print_estimate_on_cube(self):
        """Куб 20 мм: площади граней и оценка 3D-печати (НЕ ЗАПУСКАЛАСЬ, 24.12.2026)."""
        from mkga.core import printmass
        from mkga.core.model3d import Part
        with Part.new(self.k) as part:
            with part.sketch("XOY") as sk:
                _square(sk, 20)
            part.extrude(sk, 20)
            horizontal, other = printmass.split_areas(part, "Z")
            self.assertAlmostEqual(horizontal, 800, places=2)
            self.assertAlmostEqual(other, 1600, places=2)
            result = printmass.estimate_part(part, 1.25, printmass.PrintSettings())
            self.assertAlmostEqual(result.printed_g, 3.54, places=2)

    def test_printed_and_back_to_solid(self):
        """Оценка печати пишется эффективной плотностью; повторная установка без печати возвращает обычную массу."""
        from mkga.core import materials as M
        from mkga.core import printmass
        from mkga.core.model3d import Part
        petg = next(m for m in M.SEED if m.name.startswith("PETG (PolyLite"))
        with Part.new(self.k) as part:
            with part.sketch("XOY") as sk:
                _square(sk, 20)
            part.extrude(sk, 20)
            solid = M.apply_to_open_part(self.k, part.doc, petg)["mass_after_g"]
            printed = M.apply_to_open_part(self.k, part.doc, petg, printmass.PrintSettings())["mass_after_g"]
            self.assertAlmostEqual(solid, 10.0, places=1)
            self.assertAlmostEqual(printed, 3.54, places=2)
            self.assertAlmostEqual(part.volume_mm3, 8000.0, delta=1.0)
            back = M.apply_to_open_part(self.k, part.doc, petg)["mass_after_g"]
            self.assertAlmostEqual(back, solid, places=3)

    def test_assembly_printed_parts_on_copies(self):
        """Своя плотность у каждой детали сборки; файлы сборки не меняются (только копии)."""
        from mkga.core import assembly_bulk as bulk
        from mkga.core import printmass
        found = bulk.walk(self.k, self.result.path)
        chosen = list(found.parts.values())
        stamps = {i.path: i.path.read_bytes() for i in chosen}
        settings = printmass.PrintSettings()
        estimates = []

        def density(part):
            estimates.append(printmass.estimate_part(part, 1.25, settings))
            return estimates[-1].effective_density

        done, skipped = bulk.build_material_copies(self.k, self.tmp / "work", chosen, "PETG", density)
        self.assertEqual(len(done), len(chosen), skipped)
        for (_info, _data, report, _stamp), estimate in zip(done, estimates):
            print(estimate.text(), report["mass_after_g"])
            self.assertAlmostEqual(report["mass_after_g"] / estimate.printed_g, 1.0, delta=2e-3)
        for path, data in stamps.items():
            self.assertEqual(path.read_bytes(), data)

    def test_window_reads_what_is_open(self):
        """Шаг 1 окна: открытая деталь (материал, масса, грани) и открытая сборка распознаются."""
        import sys
        from mkga.core.model3d import Part
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mods" / "materials"))
        from mkga_materials.ui import read_target
        with Part.new(self.k) as part:
            with part.sketch("XOY") as sk:
                _square(sk, 20)
            part.extrude(sk, 20)
            target = read_target(self.k)
            self.assertEqual(target.kind, "part", target)
            self.assertAlmostEqual(target.volume_mm3, 8000.0, delta=1.0)
            self.assertAlmostEqual(target.areas["Z"][0], 800, places=2)

    def test_assembly_open_in_kompas(self):
        """Окно ставит материал деталям ОТКРЫТОЙ сборки: копии готовятся, файлы записываются, откат работает."""
        import sys
        from mkga.core import assembly_bulk as bulk
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mods" / "materials"))
        from mkga_materials.ui import read_target
        doc = self.k.open_document(self.result.path)
        try:
            target = read_target(self.k)
            self.assertEqual(target.kind, "assembly", target)
            found = bulk.walk(self.k, target.path)
            chosen = bulk.select(found.parts.values())
            self.assertTrue(chosen, (found.errors, [i.error for i in found.parts.values()]))
            done, skipped = bulk.build_material_copies(self.k, self.tmp / "work", chosen, "PETG", 1.27)
            self.assertEqual(len(done), len(chosen), skipped)
            with self.store.begin("live", "материал при открытой сборке") as session:
                for info, data, _report, _stamp in done:
                    session.write_bytes(info.path, data)
        finally:
            doc.Close(0)          # свой временный документ: закрыть без сохранения
        for info in bulk.walk(self.k, self.result.path).parts.values():
            self.assertEqual(info.material, "PETG")

    def test_window_with_open_modified_assembly(self):
        """Окно: отказ сохранить ничего не меняет; согласие сохраняет, пишет детали и переоткрывает сборку."""
        import sys
        from mkga.core import assembly_bulk as bulk
        from mkga.runner import ModContext
        root = Path(__file__).resolve().parent.parent / "mods" / "materials"
        sys.path.insert(0, str(root))
        from mkga_materials.ui import MaterialsWindow
        ctx = ModContext(mod_dir=root, data_dir=self.tmp / "data", mod_id="materials")
        ctx.data_dir.mkdir()
        ctx.backups = self.store          # историю пользователя не трогаем
        win = MaterialsWindow(ctx)
        self.addCleanup(win.close)
        win.ctx.kompas = lambda: self.k
        material = win.library.get("PETG (PolyLite PETG)")
        files = [i.path for i in bulk.walk(self.k, self.result.path).parts.values()]
        doc = self.k.open_document(self.result.path)
        try:
            doc.TopPart.Name = "изменено тестом"
            doc.TopPart.Update()
            print("Changed после правки:", bool(doc.Changed))
            self.assertTrue(doc.Changed)
            stamps = {p: p.read_bytes() for p in (*files, self.result.path)}
            values = (material, None, str(self.result.path), "")
            win.ask = lambda *_a: False
            win._apply_assembly(win.ctx, values)
            for p, data in stamps.items():
                self.assertEqual(p.read_bytes(), data, p.name)
            self.assertTrue(doc.Changed)
            asked = []
            win.ask = lambda *a: asked.append(a[0]) or True
            win._apply_assembly(win.ctx, values)
            print(asked)
            opened = bulk.open_assemblies_using(self.k, files)
            self.assertEqual([o.changed for o in opened], [False], "сборка открыта снова и без изменений")
            reopened = opened[0].doc
            mass = float(reopened.TopPart.Mass)
            print("масса открытой сборки:", mass)
            for info in bulk.walk(self.k, self.result.path).parts.values():
                self.assertEqual(info.material, material.name)
        finally:
            for item in bulk.open_assemblies_using(self.k, files):
                item.doc.Close(0)          # свои временные документы


if __name__ == "__main__":
    unittest.main()
