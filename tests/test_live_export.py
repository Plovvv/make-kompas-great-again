"""ЖИВАЯ проверка мода «Экспорт сборки» (M05). ЕЩЁ НЕ ЗАПУСКАЛАСЬ.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_export -v

Нужен запущенный КОМПАС. Образец (`tools/export_sample.py`) строится во временной папке. Проверяется: STEP, STL,
PDF и DXF создаются и похожи на свой формат, открытые документы не меняются, исходные файлы не меняются,
размеры развёртки в DXF. Обратное открытие STEP показывает окно импорта не на всех машинах, поэтому включается
отдельно: MKGA_LIVE_STEP_REOPEN=1.
"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))


def _hashes(folder: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import export_sample

        from mkga.core import export
        from mkga.core.export_com import KompasExporter
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore

        cls.k = connect()
        cls._tmp = tempfile.TemporaryDirectory(prefix="mkga-live-export-", ignore_cleanup_errors=True)
        cls.root = Path(cls._tmp.name).resolve()
        cls.store = BackupStore(cls.root / "backups", trash=lambda p: p.unlink())
        cls.count = cls.k.app7.Documents.Count
        cls.sample = export_sample.build(cls.k, cls.store, cls.root / "sample")
        cls.before = _hashes(cls.root / "sample")
        listing = export.read_items(cls.k, cls.sample["top"])
        cls.items = {i.path.name: i for i in listing.items}
        selection = {str(i.path): [f for f in export.FORMATS if i.available(f)] for i in listing.items}
        cls.jobs = export.make_plan(listing.items, selection, cls.root / "out")
        with cls.store.begin("export", "живая проверка") as session:
            cls.report = export.run_jobs(cls.jobs, KompasExporter(cls.k), session)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def target(self, name: str, fmt: str) -> Path:
        return next(j.target for j in self.jobs if j.item.path.name == name and j.fmt == fmt)

    def test_listing(self):
        self.assertEqual(self.items["screw.m3d"].quantity, 5)
        self.assertTrue(self.items["sheet.m3d"].sheet)
        self.assertFalse(self.items["plate.m3d"].sheet)
        self.assertEqual(self.items["plate.m3d"].drawing, self.sample["drawing"])

    def test_every_file_saved(self):
        self.assertEqual([(j.target.name, why) for j, why in self.report.failed], [])
        self.assertEqual(len(self.report.saved), len(self.jobs))

    def test_nothing_changed(self):
        self.assertEqual(_hashes(self.root / "sample"), self.before)
        self.assertEqual(self.k.app7.Documents.Count, self.count)

    def test_flat_pattern_size(self):
        import export_sample

        _count, width, height = export_sample.dxf_extents(self.target("sheet.m3d", "dxf"))
        self.assertAlmostEqual(max(width, height), export_sample.FLAT_SIZE[0], delta=0.05)
        self.assertAlmostEqual(min(width, height), export_sample.FLAT_SIZE[1], delta=0.05)

    @unittest.skipUnless(os.environ.get("MKGA_LIVE_STEP_REOPEN") == "1", "MKGA_LIVE_STEP_REOPEN=1")
    def test_step_reopens_with_same_volume(self):
        from mkga.core.model3d import Part

        doc = self.k.open_document(self.target("plate.m3d", "step"), visible=False, allow_import=True)
        try:
            self.assertAlmostEqual(Part(self.k, doc, owned=False).volume_mm3, 60 * 40 * 5, delta=0.1)
        finally:
            doc.Close(0)


if __name__ == "__main__":
    unittest.main()
