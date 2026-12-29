"""ЖИВАЯ проверка наборов крепежа (M03, шаги 2-5): набор «шайба DIN 125 + гровер DIN 127 + винт DIN 912» M6 ставится
в 2 отверстия плиты в новой скрытой сборке, затем M8 через смену диаметра (на другой плите не ставится: только
проверка имён), отмена последней расстановки удаляет компоненты (`IPart7.Delete`).

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_fastener_sets -v

Пишет только во временную папку; сборка закрывается без сохранения.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"


@unittest.skipUnless(LIVE, "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveFastenerSetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOD_DIR))
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.catalog import load_catalog
        cls.k = connect()
        cls.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-sets-"))
        cls.parts = cls.tmp / "parts"
        cls.parts.mkdir()
        store = BackupStore(cls.tmp / "store", trash=lambda p: p.unlink())
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=cls.tmp / "data", connect=lambda: cls.k,
                             mod_id="components", backups=store)
        cls.catalog = load_catalog(MOD_DIR / "data")
        cls.plate_path = cls.tmp / "plate.m3d"
        with store.begin("live", "плита") as session:
            with Part.new(cls.k) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-20, -15, 40, 30)
                part.extrude(sk, 10)
                with part.sketch("XOY") as sk:
                    sk.circle(8, 5, 3.3)
                    sk.circle(-8, -5, 3.3)
                part.cut_extrude(sk, direction="both")
                part.save_as(session, cls.plate_path)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(MOD_DIR))
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_set_into_two_holes_then_undo(self):
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _rebuild
        from mkga_components import place, sets
        count = self.k.app7.Documents.Count
        std_set = sets.default_sets()[1]        # шайба DIN 125 + гровер DIN 127 + винт DIN 912, M6x20
        resolved = sets.resolve(self.catalog.standards, std_set)
        seats = sets.seats([(s, d, l) for s, _z, d, l in resolved])
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(self.plate_path), True, False)
            plate.Fixed = True
            faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            holes = [f for f, d in info if d.get("surface") == "cylinder"]
            topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
            self.assertEqual(len(holes), 2)
            comps = place.place_many(self.k, self.ctx.session, self.catalog.standards, doc, self.parts, std_set,
                                     holes, topf)
            self.assertEqual(len(comps), 6)
            self.assertEqual(int(top.Parts.Count), 7)
            self.assertEqual(len(list(self.parts.glob("*.m3d"))), 3)      # детали созданы один раз
            _rebuild(top)
            axes = [selection.describe(h, top)["axis_point"] for h in holes]
            for n, raw in enumerate(comps):
                hole_xy, seat = axes[n // 3], seats[n % 3]
                with self.subTest(component=n):
                    o = _origin(raw)
                    self.assertAlmostEqual(o[0], hole_xy[0], places=4)
                    self.assertAlmostEqual(o[1], hole_xy[1], places=4)
                    self.assertAlmostEqual(o[2], 10.0 + seat, places=4)
                    self.assertAlmostEqual(_axes(raw)[1][2], 1.0, places=6)
            place.undo_last(doc, comps[3:])
            _rebuild(top)
            self.assertEqual(int(top.Parts.Count), 4)
            for raw in comps[:3]:
                self.assertAlmostEqual(_origin(raw)[0], axes[0][0], places=4)
            m8 = sets.with_diameter(self.catalog.standards, std_set, "M8")
            self.assertEqual([i.size for i in m8.items], ["M8", "M8", "M8"])
        finally:
            doc.Close(0)
        self.assertEqual(self.k.app7.Documents.Count, count)

    def test_speed_of_twenty_sets(self):
        """M03: двадцать наборов по три детали за один вызов; время печатается (мерка, порога нет)."""
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga.core.model3d import Part
        from mkga_components import place, sets
        std_set = sets.default_sets()[1]
        path = self.tmp / "plate20.m3d"
        with self.ctx.session("плита на 20 отверстий") as session:
            with Part.new(self.k) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-60, -50, 120, 100)
                part.extrude(sk, 10)
                with part.sketch("XOY") as sk:
                    for i in range(5):
                        for j in range(4):
                            sk.circle(-40 + 20 * i, -30 + 20 * j, 3.3)
                part.cut_extrude(sk, direction="both")
                part.save_as(session, path)
        count = self.k.app7.Documents.Count
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(path), True, False)
            plate.Fixed = True
            faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            holes = [f for f, d in info if d.get("surface") == "cylinder"]
            topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
            self.assertEqual(len(holes), 20)
            folder = self.tmp / "parts20"
            folder.mkdir(exist_ok=True)
            start = time.perf_counter()
            comps = place.place_many(self.k, self.ctx.session, self.catalog.standards, doc, folder, std_set,
                                     holes, topf)
            spent = time.perf_counter() - start
            print(f"\n20 наборов (60 деталей): {spent:.1f} с", flush=True)
            self.assertEqual(len(comps), 60)
            self.assertEqual(int(top.Parts.Count), 61)
        finally:
            doc.Close(0)
        self.assertEqual(self.k.app7.Documents.Count, count)

    def test_t_nut_under_the_wall_and_washer_on_the_plane(self):
        """Шайба на выбранной плоскости, винт на ней, т-гайка под плитой 10 мм (зазор 10): отрицательное расстояние
        в сопряжении «на расстоянии» (11.12.2026, впервые)."""
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _rebuild
        from mkga_components import place, sets
        std_set = sets.FastenerSet("т-гайка", (sets.FastenerItem("t-nut-profile", "M6 паз 8", None, 10.0),
                                               sets.FastenerItem("din-125-a", "M6"),
                                               sets.FastenerItem("din-912", "M6", 25.0)), seat=1)
        offsets = sets.offsets(self.catalog.standards, std_set)
        self.assertLess(offsets[0], 0)
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(self.plate_path), True, False)
            plate.Fixed = True
            faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            hole = next(f for f, d in info if d.get("surface") == "cylinder")
            topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
            comps = place.place_set(self.k, self.ctx.session, self.catalog.standards, doc, self.parts, std_set,
                                    hole, topf)
            _rebuild(top)
            for raw, off in zip(comps, offsets):
                with self.subTest(offset=off):
                    self.assertAlmostEqual(_origin(raw)[2], 10.0 + off, places=4)
                    self.assertAlmostEqual(_axes(raw)[1][2], 1.0, places=6)
        finally:
            doc.Close(0)


    def test_nut_on_the_bottom_face_of_the_plate(self):
        """Две грани пакета (23.12.2026, проверен на v25 23.12.2026): верх набора (шайба, винт) на верхней грани плиты 10 мм,
        гайка на нижней: её положение не зависит от толщины, расстояние до верха в сопряжении не задаётся."""
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _rebuild
        from mkga_components import place, sets
        std_set = sets.FastenerSet("гайка снизу", (sets.FastenerItem("din-934", "M6", None, 7.0),
                                                   sets.FastenerItem("din-125-a", "M6"),
                                                   sets.FastenerItem("din-912", "M6", 25.0)), seat=1)
        nut_m = self.catalog.standards["din-934"].dims("M6")["m"]
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(self.plate_path), True, False)
            plate.Fixed = True
            faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            hole = next(f for f, d in info if d.get("surface") == "cylinder")
            topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
            botf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] < -0.5)
            folder = self.tmp / "parts-nut-bottom"      # своя папка: тест двух отверстий считает файлы в self.parts
            folder.mkdir(exist_ok=True)
            comps = place.place_set(self.k, self.ctx.session, self.catalog.standards, doc, folder, std_set,
                                    hole, topf, botf)
            _rebuild(top)
            washer, screw, nut = comps
            self.assertAlmostEqual(_origin(washer)[2], 10.0 + 1.6, places=4)
            self.assertAlmostEqual(_origin(nut)[2], 0.0 - nut_m / 2.0, places=4)    # гайка прижата к низу плиты
            self.assertAlmostEqual(_axes(nut)[1][2], -1.0, places=6)
        finally:
            doc.Close(0)

    def test_nyloc_nut_under_the_wall_is_flipped(self):
        """Самоконтрящаяся гайка DIN 985 под плитой 10 мм встаёт шестигранником к плите, буртиком вниз (18.12.2026);
        сопряжения держат её перевёрнутой и после перестроения."""
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _rebuild
        from mkga_components import place, sets
        std_set = sets.FastenerSet("985 снизу", (sets.FastenerItem("din-985", "M6", None, 10.0),
                                                 sets.FastenerItem("din-125-a", "M6"),
                                                 sets.FastenerItem("din-912", "M6", 30.0)), seat=1)
        offsets = sets.offsets(self.catalog.standards, std_set)
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(self.plate_path), True, False)
            plate.Fixed = True
            faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            hole = next(f for f, d in info if d.get("surface") == "cylinder")
            topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
            folder = self.tmp / "parts-985"          # своя папка: другие тесты считают файлы в общей
            folder.mkdir(exist_ok=True)
            comps = place.place_set(self.k, self.ctx.session, self.catalog.standards, doc, folder, std_set,
                                    hole, topf)
            _rebuild(top)
            nut = comps[0]
            print("\nгайка:", _origin(nut), _axes(nut)[1], "ждём z", 10.0 + offsets[0])
            self.assertAlmostEqual(_axes(nut)[1][2], -1.0, places=6)
            self.assertAlmostEqual(_origin(nut)[2], 10.0 + offsets[0], places=4)
            for raw, off in zip(comps[1:], offsets[1:]):
                self.assertAlmostEqual(_origin(raw)[2], 10.0 + off, places=4)
                self.assertAlmostEqual(_axes(raw)[1][2], 1.0, places=6)
        finally:
            doc.Close(0)


if __name__ == "__main__":
    unittest.main()
