"""Живая проверка чертежа по модели (A29). Нужны запущенный КОМПАС и MKGA_LIVE_KOMPAS=1.

Свои деталь и чертёж во временной папке; чужие документы не открываются и не закрываются.
Картинка листа сохраняется в папку из MKGA_LIVE_OUT (для просмотра глазами).
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from mkga.core import api5, drawing2d
from mkga.core import drawing_layout as dl
from mkga.core.safe_io import BackupStore


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS"), "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveDrawingTest(unittest.TestCase):
    def test_plate_drawing(self):
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part

        kompas = connect()
        out = Path(os.environ.get("MKGA_LIVE_OUT") or tempfile.mkdtemp(prefix="mkga-a29-"))
        out.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="mkga-a29-work-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        session = BackupStore(work / "backups").begin("test", "A29")
        part_path = work / "plate.m3d"
        with Part.new(kompas) as part:
            with part.sketch("XOY") as sk:
                sk.rect(-40, -20, 80, 40)
            part.extrude(sk, 10)
            with part.sketch("XOY", 10) as boss:
                boss.circle(20, 0, 10)
            part.extrude(boss, 25)
            with part.sketch("XOY", 10) as hole:
                hole.circle(-20, 0, 6)
            part.cut_extrude(hole, None, direction="reverse")
            part.set_title("Плита пробная")
            part.save_as(session, part_path)

        for name, spec in (("a3", {}), ("a4_1to2", {"format": "A4", "scale": "1:2"}),
                           ("a3_2to1", {"scale": "2:1", "views": ["front", "top"]}),
                           ("a3_section", {"section": True, "requirements": [
                               "Острые кромки притупить.", "Неуказанные предельные отклонения по ГОСТ 30893.1."]}),
                           ("a4_section_1to2", {"format": "A4", "scale": "1:2", "section": {"view": "front"},
                                                "requirements": ["Острые кромки притупить."], "views": ["front", "top"]})):
            with self.subTest(name):
                target = out / f"{name}.cdw"
                with drawing2d.build(kompas, part_path, spec) as (doc, report):
                    target.unlink(missing_ok=True)
                    kompas.save_as(session, doc, target)
                print(name, dl.scale_label(report.scale), "размеров", report.dimensions, report.warnings)
                (out / f"{name}.png").write_bytes(api5.render_drawing(kompas, target, dpi=100))
                self.assertEqual([w for w in report.warnings if "основной надписи" not in w and "слишком тесные" not in w],
                                 [])    # у пробной детали нет обозначения; толщина 10 мм в 1:2 тесная по расчёту, это ждали
                self.assertGreater(report.dimensions, 3)
                if spec.get("section"):
                    self.assertIn("section", report.views)
        session.commit()

    def test_flat_plate_on_xoz_gets_main_view_from_its_face(self):
        """Тонкая ось Y: главным должен стать вид «Сверху» модели (лицо листа), сбоку тонкий вид."""
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part

        kompas = connect()
        out = Path(os.environ.get("MKGA_LIVE_OUT") or tempfile.mkdtemp(prefix="mkga-a29-"))
        out.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="mkga-a29-work-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        session = BackupStore(work / "backups").begin("test", "A29 main view")
        part_path = work / "sheet.m3d"
        with Part.new(kompas) as part:
            with part.sketch("XOZ") as sk:
                sk.rect(-60, -30, 120, 60)
            part.extrude(sk, 4)
            part.set_title("Лист пробный")
            part.save_as(session, part_path)
        target = out / "flat_xoz.cdw"
        with drawing2d.build(kompas, part_path, {"notes": {"general_tolerances": True}}) as (doc, report):
            target.unlink(missing_ok=True)
            kompas.save_as(session, doc, target)
        print("flat_xoz", report.sheet_format, dl.scale_label(report.scale), report.views, report.warnings, report.notes)
        (out / "flat_xoz.png").write_bytes(api5.render_drawing(kompas, target, dpi=100))
        self.assertEqual(report.views, ["front", "left"])
        self.assertTrue(any("Сверху" in n for n in report.notes), report.notes)
        self.assertGreater(report.dimensions, 2)
        session.commit()

    def test_sheet_body_gets_material_fraction(self):
        """Листовое тело: толщина из модели, материал дробью в графе 3 (глазами по картинке)."""
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part

        kompas = connect()
        out = Path(os.environ.get("MKGA_LIVE_OUT") or tempfile.mkdtemp(prefix="mkga-a29-"))
        out.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="mkga-a29-work-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        session = BackupStore(work / "backups").begin("test", "A29 sheet material")
        part_path = work / "sheet_metal.m3d"
        with Part.new(kompas) as part:
            with part.sketch("XOY") as sk:
                sk.rect(-60, -30, 120, 60)
            part.sheet_body(sk, 4.0, 2.0)
            part.set_properties(material="Ст3сп ГОСТ 380-2005", density=7.85)
            part.set_title("Пластина пробная")
            part.save_as(session, part_path)
        target = out / "sheet_material.cdw"
        with drawing2d.build(kompas, part_path, {"stamp": {"sheet": {"rolled": "hot"}}}) as (doc, report):
            target.unlink(missing_ok=True)
            kompas.save_as(session, doc, target)
        (out / "sheet_material.png").write_bytes(api5.render_drawing(kompas, target, dpi=200))
        self.assertEqual(report.material, "Лист $d4 ГОСТ 19903-2015;Ст3сп ГОСТ 380-2005$", report.warnings)
        session.commit()


if __name__ == "__main__":
    unittest.main()
