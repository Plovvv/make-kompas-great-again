"""Живой тест угловых соединителей СОБЕРИЗАВОД: каждая строка новых таблиц строится с точным объёмом."""


import os
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_shape_corners import make_catalog

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"

LIVE_CASES = (
    ("sob-corner-cast", "20x20 паз 6 (T01)"),
    ("sob-corner-cast", "30x30 паз 8 (A17)"),
    ("sob-corner-cast", "40x40 паз 10 (E42)"),
    ("sob-corner-cast", "45x45 паз 10 (X06)"),
    ("sob-corner-cast", "50x50 паз 10 (T06)"),
    ("sob-corner-cast", "60x60 паз 8 (A10)"),
    ("sob-corner-inner", "M5 паз 6 (H19 6-A)"),
    ("sob-corner-inner", "M6 паз 8 (E29 8-A)"),
    ("sob-corner-inner", "M6 паз 8 (E14 8-B)"),
    ("sob-corner-inner", "M8 паз 10 (E24 10-A)"),
    ("sob-corner-cube", "40x40 паз 10 (E47)"),
    ("bracket-sheet-50", "50x50L"),
)


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveCornerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOD_DIR))
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext

        cls.k = connect()
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(cls._tmp.name)
        cls.catalog = make_catalog(root)
        cls.folder = root / "parts"
        cls.folder.mkdir()
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=root / "data", connect=lambda: cls.k, mod_id="components",
                             backups=BackupStore(root / "store"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        sys.path.remove(str(MOD_DIR))

    def setUp(self):
        self.count = self.k.app7.Documents.Count
        self.folder = Path(tempfile.mkdtemp(dir=self.__class__.folder))

    def tearDown(self):
        self.assertEqual(self.k.app7.Documents.Count, self.count)     # тест не оставил документов

    def create(self, std_id, size):
        from mkga_components.builder import Request, create_part
        std = self.catalog.standards[std_id]
        return create_part(self.ctx, Request(std, size, None, self.folder, open_after=False))

    def test_every_shape_builds_with_exact_volume_and_saves_the_part(self):
        for std_id, size in LIVE_CASES:
            std = self.catalog.standards[std_id]
            with self.subTest(standard=std_id, size=size):
                r = self.create(std_id, size)
                self.assertTrue(r.path.is_file())
                # без выбранного варианта builder берёт первый цвет таблицы, и он входит в имя (как у каталога)
                names = std.names(size, variant=std.variant_names[0] if std.variants else None)
                self.assertEqual(r.path.name, f"{names.file_stem}.m3d")
                self.assertEqual(r.title, names.title)
                self.assertAlmostEqual(r.volume_mm3, r.expected_mm3, delta=r.expected_mm3 * std.shape_obj.volume_tol)


if __name__ == "__main__":
    unittest.main()
