"""ЖИВАЯ проверка форм «circlip_ext» (DIN 471) и «circlip_int» (DIN 472): деталь строится в КОМПАС, объём
совпадает с расчётом, файл сохраняется.

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_shape_circlip -v

Пропускается без MKGA_LIVE_KOMPAS=1. Нужен запущенный КОМПАС. Файлы пишутся только во временную папку.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveCirclipTests(unittest.TestCase):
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
        self.folder = Path(tempfile.mkdtemp(dir=self.__class__.folder))

    def tearDown(self):
        self.assertEqual(self.k.app7.Documents.Count, self.count)     # тест не оставил документов

    def create(self, std_id, size, length=None):
        from mkga_components.builder import Request, create_part
        std = self.catalog.standards[std_id]
        return create_part(self.ctx, Request(std, size, length, self.folder, open_after=False))

    def check_saved(self, result, threads=0):
        from mkga.core import com_iface
        import pythoncom
        from win32com.client import VARIANT
        self.assertTrue(result.path.is_file())
        doc = self.k.app7.Documents.Open(str(result.path), False, False)
        try:
            props = {int(p.Id): p for p in com_iface.get(self.k.app7, "IPropertyMng", "GetProperties", doc)}
            value = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
            from_source = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False)
            com_iface.call(doc, "IPropertyKeeper", "GetPropertyValue", props[5], value, True, from_source)
            self.assertEqual(value.value, result.title)               # Наименование
            self.assertEqual(doc.TopPart.Threads.Count, threads)
        finally:
            doc.Close(0)

    def test_din471_external_circlips(self):
        for size in ("Ø10", "Ø40", "Ø100"):
            with self.subTest(size=size):
                r = self.create("din-471", size)
                self.assertAlmostEqual(r.volume_mm3, r.expected_mm3, delta=r.expected_mm3 * 1e-6)
        self.folder = Path(tempfile.mkdtemp(dir=self.__class__.folder))   # тот же типоразмер ещё раз: новая папка
        r = self.create("din-471", "Ø10")
        self.assertEqual(r.path.name, "Кольцо DIN 471 - Ø10.m3d")
        self.assertEqual(r.title.replace("\xa0", " "), "Кольцо стопорное пружинное наружное для валов DIN 471 - Ø10")
        self.check_saved(r)

    def test_din472_internal_circlips(self):
        for size in ("Ø12", "Ø40", "Ø72"):
            with self.subTest(size=size):
                r = self.create("din-472", size)
                self.assertAlmostEqual(r.volume_mm3, r.expected_mm3, delta=r.expected_mm3 * 1e-6)
        self.folder = Path(tempfile.mkdtemp(dir=self.__class__.folder))   # тот же типоразмер ещё раз: новая папка
        r = self.create("din-472", "Ø12")
        self.assertEqual(r.path.name, "Кольцо DIN 472 - Ø12.m3d")
        self.assertEqual(r.title.replace("\xa0", " "), "Кольцо стопорное пружинное внутреннее для отверстий DIN 472 - Ø12")
        self.check_saved(r)


if __name__ == "__main__":
    unittest.main()
