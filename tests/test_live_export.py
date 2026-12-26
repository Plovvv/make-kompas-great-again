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


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveEmbodimentTests(unittest.TestCase):
    """Выбранное исполнение попадает в STEP; открытие STEP обратно сверяет объём."""

    @classmethod
    def setUpClass(cls):
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore

        cls.k = connect()
        cls._tmp = tempfile.TemporaryDirectory(prefix="mkga-live-emb-", ignore_cleanup_errors=True)
        cls.root = Path(cls._tmp.name).resolve()
        cls.store = BackupStore(cls.root / "backups", trash=lambda p: p.unlink())
        cls.count = cls.k.app7.Documents.Count

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def volumes(self, source: Path) -> list[float]:
        from mkga.core import export
        from mkga.core.export_com import KompasExporter
        from mkga.core.model3d import Part

        before = source.read_bytes()
        item = export.Item(source, "part", quantity=1)
        export.read_part_info(self.k, item)
        self.assertEqual(item.embodiments, 2)
        self.assertTrue(all(item.embodiment_markings), item.embodiment_markings)
        key = str(source)
        jobs = export.make_plan([item], {key: ["step"]}, self.root / f"out-{source.stem}",
                                executions={key: export.ALL_EMBODIMENTS})
        with self.store.begin("export", "исполнения") as session:
            report = export.run_jobs(jobs, KompasExporter(self.k), session)
        self.assertEqual([(j.target.name, why) for j, why in report.failed], [])
        found = []
        for job in jobs:
            doc = self.k.open_document(job.target, visible=False, allow_import=True)
            try:
                found.append(Part(self.k, doc, owned=False).volume_mm3)
            finally:
                doc.Close(0)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(self.k.app7.Documents.Count, self.count)
        return found

    def test_recipe_table(self):
        import math

        import export_sample

        first, second = self.volumes(export_sample.table_embodiments(self.k, self.store, self.root))
        self.assertAlmostEqual(first, math.pi * 100 * 20, delta=0.5)
        self.assertAlmostEqual(second, math.pi * 100 * 35, delta=0.5)

    def test_kompas_embodiment(self):
        import math

        import export_sample

        first, second = self.volumes(export_sample.native_embodiments(self.k, self.store, self.root))
        self.assertAlmostEqual(first, 4000.0, delta=0.5)
        self.assertAlmostEqual(second, 4000.0 + math.pi * 25 * 10, delta=0.5)


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveAgentExportTests(unittest.TestCase):
    """Инструмент агента `assembly_export`: сборка целиком в папку и откат."""

    def test_export_and_undo(self):
        import export_sample

        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.mcp.tools import ToolEnv, all_tools, call_tool

        k = connect()
        with tempfile.TemporaryDirectory(prefix="mkga-live-agent-", ignore_cleanup_errors=True) as tmp:
            root = Path(tmp).resolve()
            store = BackupStore(root / "backups", trash=lambda p: p.unlink())
            count = k.app7.Documents.Count
            sample = export_sample.build(k, store, root / "sample")
            env = ToolEnv(kompas=lambda: k, confirm=lambda proposal: True, store=store, work_dir=root / "work",
                          output_dir=root / "docs", log=lambda text: None)
            out = call_tool(env, all_tools(), "assembly_export",
                            {"path": str(sample["top"]), "formats": ["step", "dxf", "pdf"], "folder": str(root / "out")})
            self.assertFalse(out.is_error, out.text())
            self.assertNotIn("не получилось", out.text())
            made = sorted(p.suffix for p in (root / "out").iterdir())
            self.assertIn(".stp", made)
            self.assertIn(".dxf", made)
            self.assertIn(".pdf", made)
            self.assertTrue(store.undo(store.sessions()[0].id).ok)
            self.assertEqual(list((root / "out").iterdir()), [])
            self.assertEqual(k.app7.Documents.Count, count)


if __name__ == "__main__":
    unittest.main()
