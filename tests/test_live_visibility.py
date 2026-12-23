"""ЖИВАЯ проверка M07 «Показать только выбранное». НЕ ВЫПОЛНЯЛАСЬ: написана без КОМПАС 23.12.2026.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_visibility -v

Своя временная сборка из 55 компонентов: выделены 4, «оставить только выделенное» быстрее 2 с, «вернуть как было»
восстанавливает видимость, включая заранее скрытый компонент, файл на диске не меняется. Перед этим полезно
`python tools/probe_visibility.py`.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fixture_tools():
    spec = importlib.util.spec_from_file_location("probe_visibility", ROOT / "tools" / "probe_visibility.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS") == "1", "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveVisibilityTests(unittest.TestCase):
    def test_keep_only_and_restore(self):
        from mkga.core import visibility as V
        from mkga.core.kompas import connect
        tools = fixture_tools()
        k = connect()
        folder = Path(tempfile.mkdtemp(prefix="mkga-live-vis-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        count = k.app7.Documents.Count
        doc, path = tools.build_fixture(k, folder, 52)          # 52 плиты + 2 крепежа + подсборка = 55
        try:
            stamp = path.read_bytes()
            parts = doc.TopPart.Parts
            parts.Part(10).Hidden = True                        # «скрыл человек» до мода
            parts.Part(10).Update()
            before = [bool(parts.Part(i).Hidden) for i in range(parts.Count)]
            chosen = [parts.Part(0), parts.Part(1), parts.Part(2), parts.Part(52 + 2).Parts.Part(0)]
            tools.select(doc, chosen)
            view = V.read(k)
            self.assertEqual(view.key, str(path.resolve()).casefold())    # работаем только со своей сборкой
            self.assertEqual(view.selected, {0, 1, 2, 54})
            start = time.perf_counter()
            result = V.apply(view, V.MODE_ONLY, V.Snapshots(folder / "data"))
            self.assertLess(time.perf_counter() - start, 2.0)
            self.assertEqual(result.failed, [])
            self.assertEqual([i for i in range(parts.Count) if not parts.Part(i).Hidden], [0, 1, 2, 54])
            found = V.fasteners(k, V.read(k), {})
            self.assertEqual(found, {52, 53})
            result = V.restore(V.read(k), V.Snapshots(folder / "data"))   # как после перезапуска окна
            self.assertEqual((result.failed, result.missing), ([], 0))
            self.assertEqual([bool(parts.Part(i).Hidden) for i in range(parts.Count)], before)
            self.assertEqual(path.read_bytes(), stamp)
        finally:
            doc.Close(0)
        self.assertEqual(k.app7.Documents.Count, count)


if __name__ == "__main__":
    unittest.main()
