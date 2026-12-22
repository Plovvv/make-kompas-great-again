"""ЖИВАЯ проверка быстроразъёмов KK130, мини-фитингов KJ и гребёнок KM (C07): объём в КОМПАС против расчёта.

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_shape_coupler -v

Пропускается без MKGA_LIVE_KOMPAS=1. Нужен запущенный КОМПАС. Файлы пишутся только во временную папку.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path


LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"

LIVE_CASES = (
    ("smc-kk130-plug-male", "R1/4"), ("smc-kk130-plug-female", "Rc1/4"),
    ("smc-kk130-socket-male", "R1/4"), ("smc-kk130-socket-female", "Rc1/2"),
    ("smc-kj-male", "2 M3"), ("smc-kj-female", "4 M5"), ("smc-kj-union", "6-3.2"),
    ("smc-kj-male-elbow", "4 R1/8"), ("smc-kj-male-branch-tee", "2 M3"), ("smc-kj-union-y", "4-2"),
    ("smc-km13-manifold", "6-4"), ("smc-km16-manifold", "6-6"),
    ("smc-kq2u-union-y", "6"), ("pisco-py-union-y", "8"),
)


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveCouplerAndMiniFittingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOD_DIR))
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.catalog import load_catalog

        cls.k = connect()
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(cls._tmp.name)
        cls.catalog = load_catalog(MOD_DIR / "data")
        cls.folder = root / "parts"
        cls.folder.mkdir()
        cls.ctx = ModContext(mod_dir=MOD_DIR, data_dir=root / "data", connect=lambda: cls.k, mod_id="components",
                             backups=BackupStore(root / "store"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        sys.path.remove(str(MOD_DIR))

    def test_every_case_builds_with_exact_volume_and_saves_the_part(self):
        from mkga_components.builder import Request, create_part
        for std_id, size in LIVE_CASES:
            std = self.catalog.standards[std_id]
            with self.subTest(standard=std_id, size=size):
                count = self.k.app7.Documents.Count
                folder = Path(tempfile.mkdtemp(dir=self.folder))
                r = create_part(self.ctx, Request(std, size, None, folder, open_after=False))
                self.assertTrue(r.path.is_file())
                self.assertAlmostEqual(r.volume_mm3, r.expected_mm3, delta=r.expected_mm3 * std.shape_obj.volume_tol)
                self.assertEqual(self.k.app7.Documents.Count, count)


if __name__ == "__main__":
    unittest.main()
