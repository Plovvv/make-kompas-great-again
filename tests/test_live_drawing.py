"""Живая проверка чертежа по модели (A29). Нужны запущенный КОМПАС и MKGA_LIVE_KOMPAS=1.

Свои деталь и чертёж во временной папке; чужие документы не открываются и не закрываются.
Картинка листа сохраняется в папку из MKGA_LIVE_OUT (для просмотра глазами).
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from mkga.core import api5, com_iface, drawing2d, unfold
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
                self.assertEqual([w for w in report.warnings if "основной надписи" not in w], [])    # у пробной детали нет обозначения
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


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS"), "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveUnfoldDrawingTest(unittest.TestCase):
    """Вид развёртки листовой детали (A25): своя деталь, размер развёртки сверяется с расчётом."""

    def test_unfold_view(self):
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part

        kompas = connect()
        out = Path(os.environ.get("MKGA_LIVE_OUT") or tempfile.mkdtemp(prefix="mkga-a25-"))
        out.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="mkga-a25-work-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        session = BackupStore(work / "backups").begin("test", "A25 unfold")
        # расчёт: 80 + 20 прямая часть + дуга нейтрального слоя (3 + 0,4*2) * pi/2 = 105,969 на 60
        expected = 100 + (3 + 0.4 * 2) * 3.141592653589793 / 2
        for case in ("not_prepared", "prepared"):
            with self.subTest(case):
                part_path = work / f"bent_{case}.m3d"
                with Part.new(kompas) as part:
                    with part.sketch("XOY") as sk:
                        sk.rect(-40, -30, 80, 60)
                    part.sheet_body(sk, 2.0, 3.0)
                    edge = [e for e in part.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6
                            and abs(e.end[0] - 40) < 1e-6 and e.length > 59][0]
                    part.sheet_flange(edge, 90.0, 20.0, 3.0, up=True)
                    part.save_as(session, part_path)
                if case == "prepared":       # неподвижная грань и Unfold=True записываются в модель (как после подтверждения)
                    unfold.prepare_part(kompas, part_path, BackupStore(work / f"backups-{case}").begin("test", "A25"))
                model = drawing2d.read_model(kompas, part_path, unfold=True)
                flat = sorted((abs(model.flat[3] - model.flat[0]), abs(model.flat[4] - model.flat[1])), reverse=True)
                self.assertAlmostEqual(flat[0], expected, delta=0.5)
                self.assertAlmostEqual(flat[1], 60.0, delta=0.1)
                target = out / f"unfold_{case}.cdw"
                with drawing2d.build(kompas, part_path, {"unfold": True, "dimensions": True}) as (doc, report):
                    view = doc.ViewsAndLayersManager.Views.View(0)
                    state = com_iface.get(view, "IAssociationView", "Unfold")
                    lines = com_iface.get(view, "IDrawingContainer", "LineSegments").Count
                    target.unlink(missing_ok=True)
                    kompas.save_as(session, doc, target)
                print("unfold", case, "Unfold у вида:", state, "отрезков:", lines, report.sheet_format,
                      dl.scale_label(report.scale), report.views, report.dimensions, report.warnings)
                (out / f"unfold_{case}.png").write_bytes(api5.render_drawing(kompas, target, dpi=100))
                if case == "prepared":
                    self.assertTrue(state)         # ответ на подсказку: с параметрами в модели вид разворачивается
                self.assertIn("front", report.views)
                self.assertGreaterEqual(report.dimensions, 2)        # длина и ширина развёртки
                self.assertEqual([w for w in report.warnings if "показывает" in w or "не построился" in w], [])
