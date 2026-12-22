"""ЖИВАЯ проверка опор ШВП BK и BF, поворотной Т-гайки и крепёжных уголков со скруглёнными углами: все
типоразмеры строятся в КОМПАС, объём совпадает с расчётом, файл сохраняется.

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_shape_screw_support -v

Пропускается без MKGA_LIVE_KOMPAS=1. Нужен запущенный КОМПАС. Файлы пишутся только во временную папку.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
STANDARDS = ("tbi-bk-support-unit", "tbi-bf-support-unit", "t-nut-profile",
             "bracket-sheet-20", "bracket-sheet-30", "bracket-sheet-40", "bracket-sheet-60")


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveScrewSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOD_DIR))
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.catalog import load_catalog

        cls.k = connect()
        cls.catalog = load_catalog(MOD_DIR / "data")
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.folder = Path(cls._tmp.name)
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=cls.folder / "data", connect=lambda: cls.k, mod_id="components",
                             backups=BackupStore(cls.folder / "store"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        sys.path.remove(str(MOD_DIR))

    def test_every_size_builds_with_the_calculated_volume(self):
        from mkga_components.builder import Request, create_part
        count = self.k.app7.Documents.Count
        for std_id in STANDARDS:
            std = self.catalog.standards[std_id]
            folder = Path(tempfile.mkdtemp(dir=self.folder))
            for size in std.size_labels:
                with self.subTest(standard=std_id, size=size):
                    r = create_part(self.ctx, Request(std, size, None, folder, open_after=False))
                    self.assertTrue(r.path.is_file())
                    self.assertAlmostEqual(r.volume_mm3, r.expected_mm3,
                                           delta=r.expected_mm3 * std.shape_obj.volume_tol)
        self.assertEqual(self.k.app7.Documents.Count, count)     # тест не оставил документов


if __name__ == "__main__":
    unittest.main()
