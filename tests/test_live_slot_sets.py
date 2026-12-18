"""ЖИВАЯ проверка набора крепежа в пазу по центру (18.12.2026): две скруглённые стенки паза и плоскость,
винт и остальные детали набора встают на ось посередине между стенками, как в длинном, так и в коротком пазу.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_slot_sets -v

Плита 60x30x10 с пазом (центры скруглений (±a, 0), радиус 3,3). Пишет только во временную папку.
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
class LiveSlotSetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOD_DIR))
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.catalog import load_catalog
        cls.k = connect()
        cls.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-slot-"))
        cls.parts = cls.tmp / "parts"
        cls.parts.mkdir()
        store = BackupStore(cls.tmp / "store", trash=lambda p: p.unlink())
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=cls.tmp / "data", connect=lambda: cls.k,
                             mod_id="components", backups=store)
        cls.catalog = load_catalog(MOD_DIR / "data")
        cls.plates = {}
        for name, a in (("long", 10.0), ("short", 2.0)):
            path = cls.tmp / f"plate-{name}.m3d"
            with store.begin("live", f"плита {name}") as session:
                with Part.new(cls.k) as part:
                    with part.sketch("XOY") as sk:
                        sk.rect(-30, -15, 60, 30)
                    part.extrude(sk, 10)
                    with part.sketch("XOY") as sk:
                        sk.line(-a, -3.3, a, -3.3)
                        sk.arc(a, 0, 3.3, -90, 90)
                        sk.line(a, 3.3, -a, 3.3)
                        sk.arc(-a, 0, 3.3, 90, 270)
                    part.cut_extrude(sk, direction="both")
                    part.save_as(session, path)
            cls.plates[name] = path

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _faces(self, plate, top):
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        faces = list(com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_face))
        info = [(f, selection.describe(f, top)) for f in faces]
        walls = [f for f, d in info if d.get("surface") == "cylinder"]
        topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5
                    and abs(d["point"][2] - 10.0) < 1e-6)
        return walls, topf

    def _run(self, name, std_set):
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _rebuild
        from mkga_components import place, sets
        offsets = sets.offsets(self.catalog.standards, std_set)
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(self.plates[name]), True, False)
            plate.Fixed = True
            walls, topf = self._faces(plate, top)
            self.assertEqual(len(walls), 2)
            comps = place.place_set(self.k, self.ctx.session, self.catalog.standards, doc, self.parts, std_set,
                                    tuple(walls), topf)
            _rebuild(top)
            for raw, off in zip(comps, offsets):
                with self.subTest(slot=name, offset=off):
                    o = _origin(raw)
                    self.assertAlmostEqual(o[0], 0.0, places=3)
                    self.assertAlmostEqual(o[1], 0.0, places=3)
                    self.assertAlmostEqual(o[2], 10.0 + off, places=3)
            return comps
        finally:
            doc.Close(0)

    def test_set_in_the_middle_of_a_long_slot(self):
        from mkga_components import sets
        self._run("long", sets.default_sets()[1])         # шайба + гровер + винт

    def test_set_in_the_middle_of_a_short_slot(self):
        from mkga_components import sets
        self._run("short", sets.default_sets()[1])

    def test_nyloc_nut_under_the_plate_in_a_slot(self):
        from mkga_components import sets
        std_set = sets.FastenerSet("гайка под плитой", (sets.FastenerItem("din-985", "M6", None, 1.0),
                                                          sets.FastenerItem("din-912", "M6", 25.0)), seat=1)
        self._run("long", std_set)


if __name__ == "__main__":
    unittest.main()
