"""ЖИВАЯ проверка форм C07 (shape_motion, муфты, натяжные ролики) и новых контуров профиля: деталь строится в КОМПАС,
объём совпадает с расчётом, файл сохраняется.

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_shape_motion -v

Пропускается без MKGA_LIVE_KOMPAS=1. Нужен запущенный КОМПАС. Файлы пишутся только во временную папку.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"

# стандарт: типоразмеры (первый и последний, если не заданы)
PARTS = ("soberizavod-spacer", "soberizavod-thread-bushing", "soberizavod-idler", "soberizavod-coupling-clamp",
         "soberizavod-coupling-spiral", "soberizavod-coupling-rigid", "roller-double", "roller-plate")
# сечения: по одному на каждый вид контура (пазы по шаблону серии 60, обведённый контур SL, R90, вырезанный угол)
PROFILES = (("profile-60", "60х60L"), ("profile-40", "40х40SL"), ("profile-40", "80х80.22R90L"), ("profile-45", "45х60SL"),
            ("profile-45", "90х135"), ("profile-30", "30х60 D7,2"))


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveMotionPartsTests(unittest.TestCase):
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

    def setUp(self):
        self.count = self.k.app7.Documents.Count

    def tearDown(self):
        self.assertEqual(self.k.app7.Documents.Count, self.count)

    def create(self, std_id, size, length=None):
        from mkga_components.builder import Request, create_part, plan
        std = self.catalog.standards[std_id]
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        req = Request(std, size, length, folder, open_after=False)
        return create_part(self.ctx, req), plan(req), std

    def check(self, std_id, size, length=None):
        r, names, std = self.create(std_id, size, length)
        self.assertEqual(r.path.name, f"{names.file_stem}.m3d")
        self.assertEqual(r.title, names.title)
        self.assertAlmostEqual(r.volume_mm3, r.expected_mm3, delta=r.expected_mm3 * std.shape_obj.volume_tol)

    def test_motion_parts_build_with_the_exact_volume(self):
        for std_id in PARTS:
            std = self.catalog.standards[std_id]
            for size in dict.fromkeys((std.size_labels[0], std.size_labels[-1])):
                with self.subTest(standard=std_id, size=size):
                    self.check(std_id, size)

    def test_new_profile_contours_build_with_the_exact_volume(self):
        for std_id, size in PROFILES:
            std = self.catalog.standards[std_id]
            length = std.lengths_for(size)[0] if std.has_length else None
            with self.subTest(standard=std_id, size=size):
                self.check(std_id, size, length)


if __name__ == "__main__":
    unittest.main()
