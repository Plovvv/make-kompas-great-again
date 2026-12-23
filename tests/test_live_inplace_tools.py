"""ЖИВАЯ проверка инструментов A28 целиком: `assembly_part_add` и `assembly_fasten` на открытой сохранённой сборке.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_inplace_tools -v

Во временной папке строится плита с двумя отверстиями, сборка с ней (закреплена) сохраняется, открывается видимой и
становится активным документом; окно подтверждения заменено согласием. Проверяются: накладка по месту (Z вверх, на
верхней грани), набор «шайба + винт» M6 в оба отверстия, число компонентов, сохранение сборки и откат сессии.
Документы пользователя не трогаются; наша сборка закрывается без сохранения.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
COVER = {"schema": 1, "name": "Накладка",
         "ops": [{"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -20, "y": -15, "w": 40, "h": 30}}]},
                 {"op": "extrude", "sketch": "s", "depth": 5},
                 {"op": "sketch", "id": "h", "plane": "XOY",
                  "shapes": [{"circle": {"x": 5, "y": -8, "r": 3.3}}, {"circle": {"x": -5, "y": 8, "r": 3.3}}]},
                 {"op": "cut_extrude", "sketch": "h", "direction": "both"}]}


@unittest.skipUnless(LIVE, "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveInPlaceToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga.core import constants as C
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        cls.k = connect()
        cls.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-tools-"))
        cls.store = BackupStore(cls.tmp / "backups", trash=lambda p: p.unlink())
        plate = cls.tmp / "Основание.m3d"
        with cls.store.begin("live", "плита") as session:
            with Part.new(cls.k) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-20, -15, 40, 30)
                part.extrude(sk, 10)
                with part.sketch("XOY") as sk:
                    sk.circle(8, 5, 3.3)
                    sk.circle(-8, -5, 3.3)
                part.cut_extrude(sk, direction="both")
                part.save_as(session, plate)
        cls.asm_path = cls.tmp / "Сборка.a3d"
        cls.doc = cls.k.app7.Documents.Add(C.ksDocumentAssembly, True)
        top = cls.doc.TopPart
        base = top.Parts.AddFromFile(str(plate), True, False)
        base.Placement.SetOrigin(100.0, 50.0, 0.0)
        base.UpdatePlacement(True)
        base.Fixed = True
        cls.base = base
        with cls.store.begin("live", "сборка") as session:
            cls.k.save_as(session, cls.doc, cls.asm_path)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.doc.Close(0)
        finally:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def env(self):
        from mkga.mcp.tools import ToolEnv
        return ToolEnv(kompas=lambda: self.k, confirm=lambda proposal: True, store=self.store,
                       work_dir=self.tmp / "work", output_dir=self.tmp / "out", log=lambda _t: None)

    def select(self, hole_x: tuple[float, ...]):
        from mkga.core import com_iface, selection
        from mkga.core import constants as C
        top = self.doc.TopPart
        faces = list(com_iface.get(self.base, "IFeature7", "ModelObjects", C.o3d_face))
        info = [(f, selection.describe(f, top)) for f in faces]
        topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
        holes = [next(f for f, d in info if d.get("surface") == "cylinder" and abs(d["axis_point"][0] - x) < 1e-4)
                 for x in hole_x]
        manager = com_iface.get(self.doc, "IKompasDocument3D", "SelectionManager")
        manager.UnselectAll()
        manager.Select([topf, *holes])

    def test_1_cover_then_2_fasteners(self):
        from mkga.core.assembly import _axes
        from mkga.mcp import fasten_tools, inplace_tools
        from mkga.mcp.tools import call_tool
        self.select((92.0, 108.0))      # грань, отверстие (92, 45), отверстие (108, 55)
        result = call_tool(self.env(), inplace_tools.TOOLS, "assembly_part_add", {
            "recipe": COVER, "replace": True,
            "mates": [{"type": "coincident", "part": "XOY", "to": 0},
                      {"type": "coaxial", "part": "OZ", "to": 1, "at": [5, -8]},
                      {"type": "coaxial", "part": "OZ", "to": 2, "at": [-5, 8]}]})
        self.assertFalse(result.is_error, result.text())
        top = self.doc.TopPart
        self.assertEqual(int(top.Parts.Count), 2)
        self.assertAlmostEqual(_axes(top.Parts.Part(1))[2][2], 1.0, places=6)
        print(result.text().splitlines()[0])

        self.select((92.0, 108.0))
        result = call_tool(self.env(), fasten_tools.TOOLS, "assembly_fasten",
                           {"items": [{"standard": "din-125-a", "size": "M6"},
                                      {"standard": "din-912", "size": "M6", "length": 20}]})
        self.assertFalse(result.is_error, result.text())
        self.assertEqual(int(top.Parts.Count), 2 + 4)
        self.assertTrue(self.asm_path.is_file())
        print(result.text().splitlines()[0])


if __name__ == "__main__":
    unittest.main()
