"""ЖИВАЯ проверка форм C07 «мелочь для профиля»: каждый типоразмер строится в КОМПАС, объём совпадает с расчётом.

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_shape_profile_hardware -v

Пропускается без MKGA_LIVE_KOMPAS=1. Нужен запущенный КОМПАС. Файлы пишутся только во временную папку
(MKGA_KEEP_DIR оставляет детали в заданной папке для снимков).
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
IDS = ("sz-sukhar-slot", "sz-nut-square-slot", "sz-slot-cover", "sz-end-cap", "sz-hinge-alu", "sz-hinge-plastic",
       "sz-handle-plastic", "sz-handle-tube")


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveProfileHardwareTests(unittest.TestCase):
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
        cls.folder = Path(os.environ.get("MKGA_KEEP_DIR") or cls._tmp.name)
        cls.folder.mkdir(parents=True, exist_ok=True)
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=Path(cls._tmp.name) / "data", connect=lambda: cls.k,
                             mod_id="components", backups=BackupStore(Path(cls._tmp.name) / "store"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        sys.path.remove(str(MOD_DIR))

    def check(self, std_id):
        from mkga_components.builder import Request, create_part
        std = self.catalog.standards[std_id]
        count = self.k.app7.Documents.Count
        for size in std.size_labels:
            with self.subTest(size=size):
                folder = Path(tempfile.mkdtemp(dir=self.folder, prefix=std_id + "-"))
                length = 100.0 if std.has_length else None
                r = create_part(self.ctx, Request(std, size, length, folder, open_after=False))
                self.assertTrue(r.path.is_file())
                self.assertAlmostEqual(r.volume_mm3, r.expected_mm3, delta=r.expected_mm3 * 2e-3)
        self.assertEqual(self.k.app7.Documents.Count, count)


def _add(std_id):
    setattr(LiveProfileHardwareTests, "test_" + std_id.replace("-", "_"), lambda self: self.check(std_id))


for _id in IDS:
    _add(_id)


if __name__ == "__main__":
    unittest.main()
