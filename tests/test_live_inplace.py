"""ЖИВАЯ проверка детали по месту (A28, `mkga.core.inplace`).

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_inplace -v

Строит плиту-основание 40x30x10 с двумя отверстиями (закреплена в новой скрытой сборке) и накладку 40x30x5 с двумя
отверстиями, повёрнутыми на 90° относительно основания. Выделяются верхняя грань и оба отверстия основания, накладка
ставится через `inplace.add_in_place` (плоскость XOY на грань, две соосности с `at`). Проверяются положение после
перестроения и работа проверки положения. Сборка закрывается без сохранения.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"


@unittest.skipUnless(LIVE, "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveInPlaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        cls.k = connect()
        cls.folder = Path(tempfile.mkdtemp(prefix="mkga-live-inplace-"))
        store = BackupStore(cls.folder / "backups", trash=lambda p: p.unlink())
        cls.base_path, cls.cover_path = cls.folder / "base.m3d", cls.folder / "cover.m3d"
        with store.begin("live", "детали") as session:
            with Part.new(cls.k) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-20, -15, 40, 30)
                part.extrude(sk, 10)
                with part.sketch("XOY") as sk:
                    sk.circle(8, 5, 3.3)
                    sk.circle(-8, -5, 3.3)
                part.cut_extrude(sk, direction="both")
                part.save_as(session, cls.base_path)
            with Part.new(cls.k) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-20, -15, 40, 30)
                part.extrude(sk, 5)
                with part.sketch("XOY") as sk:
                    sk.circle(5, -8, 3.3)       # шаблон основания, повёрнутый на 90°
                    sk.circle(-5, 8, 3.3)
                part.cut_extrude(sk, direction="both")
                part.save_as(session, cls.cover_path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def _select(self, doc, raws):
        from mkga.core import com_iface
        manager = com_iface.get(doc, "IKompasDocument3D", "SelectionManager")
        manager.UnselectAll()
        manager.Select(raws)

    def test_cover_goes_on_top_and_holds_after_rebuild(self):
        from mkga.core import com_iface, inplace, selection
        from mkga.core import constants as C
        from mkga.core.assembly import _axes, _origin, _rebuild
        count = self.k.app7.Documents.Count
        doc = self.k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            base = top.Parts.AddFromFile(str(self.base_path), True, False)
            base.Placement.SetOrigin(100.0, 50.0, 0.0)
            base.UpdatePlacement(True)
            base.Fixed = True
            faces = list(com_iface.get(base, "IFeature7", "ModelObjects", C.o3d_face))
            info = [(f, selection.describe(f, top)) for f in faces]
            topf = next(f for f, d in info if d.get("surface") == "plane" and d["normal"][2] > 0.5)
            ha = next(f for f, d in info if d.get("surface") == "cylinder" and abs(d["axis_point"][0] - 108.0) < 1e-4)
            hb = next(f for f, d in info if d.get("surface") == "cylinder" and abs(d["axis_point"][0] - 92.0) < 1e-4)
            self._select(doc, [topf, hb, ha])        # 0 грань, 1 отверстие (92, 45), 2 отверстие (108, 55)
            # у накладки отверстия (5, -8) и (-5, 8): первое садится на (92, 45), второе на (108, 55)
            mates = inplace.parse_mates([
                {"type": "coincident", "part": "XOY", "to": 0},
                {"type": "coaxial", "part": "OZ", "to": 1, "at": [5, -8]},
                {"type": "coaxial", "part": "OZ", "to": 2, "at": [-5, 8]},
            ])
            raws = selection.selected_raw(doc)
            self.assertEqual(len(raws), 3)
            cover = inplace.add_in_place(self.k, doc, self.cover_path, mates)
            _rebuild(top)
            items = [selection.describe(r, top) for r in selection.selected_raw(doc)]
            self.assertEqual(inplace.check_pose(items, mates, _origin(cover), _axes(cover)), [])
            self.assertAlmostEqual(_origin(cover)[2], 10.0, places=3)         # на верхней грани
            self.assertEqual(int(top.Parts.Count), 2)
            self.assertGreaterEqual(int(top.MateConstraints.Count), 3)
            self.assertAlmostEqual(_axes(cover)[2][2], 1.0, places=6)         # Z накладки вверх: тело над гранью
            print("накладка:", _origin(cover), _axes(cover))
        finally:
            doc.Close(0)
        self.assertEqual(self.k.app7.Documents.Count, count)


if __name__ == "__main__":
    unittest.main()
