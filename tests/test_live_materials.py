"""Живая проверка мода «Свои материалы» (M10) на запущенном КОМПАС. НЕ ЗАПУСКАЛАСЬ (23.12.2026).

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
                sk.rectangle(0, 0, 20, 20)
            part.extrude(sk, 20)
            horizontal, other = printmass.split_areas(part, "Z")
            self.assertAlmostEqual(horizontal, 800, places=2)
            self.assertAlmostEqual(other, 1600, places=2)
            result = printmass.estimate_part(part, 1.25, printmass.PrintSettings())
            self.assertAlmostEqual(result.printed_g, 3.54, places=2)


if __name__ == "__main__":
    unittest.main()
