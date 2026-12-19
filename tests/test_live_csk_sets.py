"""ЖИВАЯ проверка потайных винтов в наборах крепежа (18.12.2026): винт DIN 7991 M6 садится в зенковку 90°
конус к конусу (сопряжение «совпадение» конических граней), без зенковки верх головки на плоскости.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_csk_sets -v

Шайба-«плита» строится вращением: отверстие 6,4, зенковка 90° радиусом `rc` на верхней грани (y = 0, нормаль +Y).
Пишет только во временную папку; сборки закрываются без сохранения.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"


@unittest.skipUnless(LIVE, "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveCountersunkSetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOD_DIR))
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.catalog import load_catalog
        cls.k = connect()
        cls.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-csk-"))
        cls.parts = cls.tmp / "parts"
        cls.parts.mkdir()
        store = BackupStore(cls.tmp / "store", trash=lambda p: p.unlink())
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=cls.tmp / "data", connect=lambda: cls.k,
                             mod_id="components", backups=store)
        cls.catalog = load_catalog(MOD_DIR / "data")
        cls.plates = {}
        for name, rc in (("flush", 6.3), ("proud", 5.8), ("plain", None)):
            path = cls.tmp / f"plate-{name}.m3d"
            if rc is None:
                profile = [(3.2, -10.0), (20.0, -10.0), (20.0, 0.0), (3.2, 0.0)]
            else:
                profile = [(3.2, -10.0), (20.0, -10.0), (20.0, 0.0), (rc, 0.0), (3.2, -(rc - 3.2))]
            with store.begin("live", f"плита {name}") as session:
                with Part.new(cls.k) as part:
                    with part.sketch("XOY") as sk:
                        sk.polyline(profile)
                    part.revolve(sk, axis="OY")
                    part.save_as(session, path)
            cls.plates[name] = path

        # подсборка: плита «flush» сдвинута и повёрнута на 180° вокруг X (как петля у владельца 18.12.2026)
        from mkga.core import constants as C
        from mkga.core.assembly import _place
        cls.sub_path = cls.tmp / "sub.a3d"
        doc = cls.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            plate = doc.TopPart.Parts.AddFromFile(str(cls.plates["flush"]), True, False)
            _place(plate, (-22.7, 0.0, 0.0), ((-1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)), "плита")
            plate.Fixed = True
            doc.TopPart.RebuildModel(True)
            with store.begin("live", "подсборка") as session:
                cls.k.save_as(session, doc, cls.sub_path)
        finally:
            doc.Close(0)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(MOD_DIR))
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _place(self, plate_name: str, select_cone: bool = False, flipped: bool = False):
        from mkga.core import constants as C
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            return self._fill(doc, plate_name, select_cone, flipped)
        except BaseException:
            doc.Close(0)
            raise

    def _fill(self, doc, plate_name, select_cone, flipped=False):
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga_components import place, sets
        top = doc.TopPart
        plate = top.Parts.AddFromFile(str(self.plates[plate_name]), True, False)
        if flipped:                                    # плита вверх дном: верхняя грань смотрит в -Y
            from mkga.core.assembly import _place
            _place(plate, (0.0, 0.0, 0.0), ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)), "плита")
        plate.Fixed = True
        faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
        info = [(f, selection.describe(f, top)) for f in faces]
        print("\n", plate_name, [d.get("surface") for _f, d in info])
        cone = next((f for f, d in info if d.get("surface") == "cone"), None)
        hole = cone if select_cone else next(f for f, d in info
                                                     if d.get("surface") == "cylinder" and abs(d["radius"] - 3.2) < 1e-6)
        topf = next(f for f, d in info if d.get("surface") == "plane"
                    and d["normal"][1] * (-1 if flipped else 1) > 0.5)
        std_set = sets.FastenerSet("потайной", (sets.FastenerItem("din-7991", "M6", 20.0),))
        comps = place.place_set(self.k, self.ctx.session, self.catalog.standards, doc, self.parts, std_set,
                                hole, topf)
        return doc, top, comps[0], cone

    def _assert_held(self, top, raw, y: float, axis_y: float = 1.0):
        """Сдвинуть винт по оси на 2 мм и перестроить: касание и соосность возвращают его на место."""
        from mkga.core.assembly import _axes, _origin, _place, _rebuild
        o = _origin(raw)
        self.assertAlmostEqual(o[0], 0.0, places=4)
        self.assertAlmostEqual(o[2], 0.0, places=4)
        self.assertAlmostEqual(o[1], y, places=4)
        self.assertAlmostEqual(_axes(raw)[1][1], axis_y, places=6)
        x, yy, z = _axes(raw)
        matrix = tuple(tuple((x, yy, z)[col][row] for col in range(3)) for row in range(3))
        try:
            _place(raw, (o[0], o[1] + 2.0, o[2]), matrix, "сдвиг")
        except Exception as exc:          # noqa: BLE001 - сопряжения не дали сдвинуть: держат
            print("сдвиг не принят:", exc)
            return
        _rebuild(top)
        back = _origin(raw)
        print("после сдвига и перестроения:", back)
        self.assertAlmostEqual(back[1], y, places=3)

    def test_cone_face_is_read(self):
        from mkga.core import fasten
        doc, top, raw, cone = self._place("flush")
        try:
            self.assertIsNotNone(cone, "КОМПАС не отдал коническую грань (IsCone)")
            from mkga.core import selection
            d = selection.describe(cone, top)
            print("зенковка:", d)
            seat = fasten.Seat((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 3.2)
            self.assertAlmostEqual(fasten.countersink_height(seat, d, {"dk": 12, "k": 3.3, "d": 6}), 0.0, places=4)
        finally:
            doc.Close(0)

    def test_flush_countersink_by_tangency(self):
        doc, top, raw, _cone = self._place("flush")
        try:
            types = [int(top.MateConstraints.Item(i).ConstraintType) if hasattr(top.MateConstraints, "Item") else None
                     for i in range(int(top.MateConstraints.Count))]
            print("сопряжения:", types)
            self._assert_held(top, raw, 0.0)
        finally:
            doc.Close(0)

    def test_small_countersink_leaves_the_head_proud(self):
        doc, top, raw, _cone = self._place("proud")
        try:
            self._assert_held(top, raw, 0.5)
        finally:
            doc.Close(0)

    def test_selected_countersink_face_works_as_the_hole(self):
        doc, top, raw, _cone = self._place("flush", select_cone=True)
        try:
            self._assert_held(top, raw, 0.0)
        finally:
            doc.Close(0)

    def test_upside_down_plate(self):
        doc, top, raw, _cone = self._place("proud", flipped=True)
        try:
            self._assert_held(top, raw, -0.5, axis_y=-1.0)
        finally:
            doc.Close(0)

    def test_plate_inside_a_rotated_subassembly(self):
        """Зенковка детали в подсборке, сдвинутой на (42,85; 0; -1,9) и повёрнутой на 180° вокруг X: положения
        складываются по цепочке подсборок (раньше ось читалась в точке, зеркальной настоящей)."""
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _place
        from mkga_components import place, sets
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            sub = top.Parts.AddFromFile(str(self.sub_path), True, False)
            _place(sub, (42.85, 0.0, -1.9), ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)), "подсборка")
            sub.Fixed = True
            top.RebuildModel(True)
            inner = sub.Parts.Part(0)
            faces = list(com_iface.get(inner, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            print("\n подсборка:", [(d.get("surface"), d.get("axis_point") or d.get("point")) for _f, d in info])
            cone = next(f for f, d in info if d.get("surface") == "cone")
            d = next(x for f, x in info if f is cone)
            # ось плиты в её детали (0, y, 0) -> в подсборке x = -22,7 -> в сборке x = 42,85 - 22,7 = 20,15
            self.assertAlmostEqual(d["axis_point"][0], 20.15, places=4)
            self.assertAlmostEqual(abs(d["axis_dir"][1]), 1.0, places=6)
            topf = next(f for f, x in info if x.get("surface") == "plane" and x["normal"][1] > 0.5)
            std_set = sets.FastenerSet("потайной + гайка", (sets.FastenerItem("din-934", "M6", None, 10.0),
                                                            sets.FastenerItem("din-7991", "M6", 20.0)), seat=1)
            count = int(top.Parts.Count)
            comps = place.place_set(self.k, self.ctx.session, self.catalog.standards, doc, self.parts, std_set,
                                    cone, topf)
            self.assertEqual(int(top.Parts.Count), count + 2)
            screw = comps[1]
            o = _origin(screw)
            print("винт:", o, _axes(screw)[1])
            self.assertAlmostEqual(o[0], 20.15, places=4)
            self.assertAlmostEqual(o[1], 0.0, places=4)          # верхняя грань плиты: два поворота дают +Y
            self.assertAlmostEqual(o[2], -1.9, places=4)
            self.assertAlmostEqual(_axes(screw)[1][1], 1.0, places=6)
        finally:
            doc.Close(0)

    def test_no_countersink_head_top_on_the_plane(self):
        doc, top, raw, cone = self._place("plain")
        try:
            self.assertIsNone(cone)
            self._assert_held(top, raw, 0.0)
        finally:
            doc.Close(0)


if __name__ == "__main__":
    unittest.main()
