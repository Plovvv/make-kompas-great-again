"""ЖИВАЯ проверка мода «Обозреватель проекта» (M08). Прошла на v25 26.12.2026 (3 из 3).

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_explorer -v

Нужен запущенный КОМПАС. Деталь и чертёж строятся во временной папке. Проверяется: свойства, прочитанные из файла,
совпадают с тем, что записал КОМПАС; «Прочитать через КОМПАС» даёт то же и ничего не меняет; открытые документы
человека не трогаются.
"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "mods" / "explorer"))


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveExplorerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga.core import constants as C
        from mkga.core import drawing2d
        from mkga.core.docinfo import read_info
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore

        cls.k = connect()
        cls._tmp = tempfile.TemporaryDirectory(prefix="mkga-live-explorer-", ignore_cleanup_errors=True)
        cls.root = Path(cls._tmp.name).resolve()
        cls.store = BackupStore(cls.root / "backups", trash=lambda p: p.unlink())
        cls.count = cls.k.app7.Documents.Count
        cls.part_path, cls.drawing_path = cls.root / "brusok.m3d", cls.root / "brusok.cdw"
        with cls.store.begin("explorer", "живая проверка") as session:
            part = Part.new(cls.k)
            outline = part.sketch("XOY")
            with outline:
                outline.rect(-10, -5, 20, 10)
            part.extrude(outline, 4)
            part.set_title("Брусок проверочный")
            part.set_properties(marking="ПРВ.001")
            cls.mass_kg = part.mass_g / 1000
            part.save_as(session, cls.part_path)
            part.close()
            doc = cls.k.new_document(C.ksDocumentDrawing, False)
            try:
                drawing2d._fill_stamp(doc, drawing2d.read_model(cls.k, cls.part_path), {}, 1.0, "brusok", [])
                cls.k.save_as(session, doc, cls.drawing_path)
            finally:
                cls.k.close_document(doc)
        cls.hashes = cls._hashes()
        cls.part_info = read_info(cls.part_path)
        cls.drawing_info = read_info(cls.drawing_path)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def _hashes(cls) -> dict:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (cls.part_path, cls.drawing_path)}

    def test_part_from_file(self):
        info = self.part_info
        self.assertEqual((info.problem, info.name, info.designation), ("", "Брусок проверочный", "ПРВ.001"))
        self.assertEqual(info.version, f"v{self.k.version[0]}")
        self.assertAlmostEqual(info.mass_kg, self.mass_kg, places=5)

    def test_drawing_from_file(self):
        info = self.drawing_info
        self.assertEqual((info.problem, info.name, info.designation, info.sheets),
                         ("", "Брусок проверочный", "ПРВ.001", 1))
        self.assertTrue(info.sheet_format.startswith("A"))

    def test_through_kompas(self):
        from mkga_explorer.kompas_read import read_with_kompas

        for info in (self.part_info, self.drawing_info):
            again = read_with_kompas(self.k, info)
            self.assertEqual((again.name, again.designation), (info.name, info.designation))
        self.assertEqual(self.drawing_info.sheet_format,
                         read_with_kompas(self.k, self.drawing_info).sheet_format)
        self.assertEqual(self._hashes(), self.hashes)
        self.assertEqual(self.k.app7.Documents.Count, self.count)


if __name__ == "__main__":
    unittest.main()
