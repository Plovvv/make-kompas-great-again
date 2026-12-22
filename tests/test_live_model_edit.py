"""Живая проверка правки готовой детали (A26): нужен запущенный КОМПАС и `MKGA_LIVE_KOMPAS=1`.

Всё делается во временной папке: деталь «пластина» строится по рецепту, открывается в КОМПАС отдельным документом,
правится инструментом `model_edit_apply` (окно подтверждения заменено на «да»), проверяется объём и откат.
Документы человека не открываются, не сохраняются и не закрываются.
"""

from __future__ import annotations

import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"

PLATE = {"schema": 1, "name": "Пластина", "ops": [
    {"op": "sketch", "id": "s", "plane": "XOY",
     "shapes": [{"rect": {"x": -20, "y": -15, "w": 40, "h": 30}}, {"circle": {"x": 0, "y": 0, "r": 3}}]},
    {"op": "extrude", "sketch": "s", "depth": 5}]}

#: (1200 - 16π)·8 минус фаска 1 мм по верхнему прямоугольному контуру: c²(a+b) - 4c³/3.
EXPECTED = (1200 - math.pi * 16) * 8 - (70 - 4 / 3)


@unittest.skipUnless(LIVE, "нужен живой КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveModelEditTests(unittest.TestCase):
    def setUp(self):
        from mkga.core.kompas import connect
        from mkga.core.recipe_build import build
        from mkga.core.safe_io import BackupStore
        from mkga.mcp.tools import ToolEnv, all_tools, call_tool

        self.tmp = Path(tempfile.mkdtemp(prefix="mkga-a26-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kompas = connect()
        self.store = BackupStore(self.tmp / "backups")
        self.proposals = []
        env = ToolEnv(kompas=lambda: self.kompas, confirm=lambda p: self.proposals.append(p) or True,
                      store=self.store, work_dir=self.tmp / "work", output_dir=self.tmp / "out")
        tools = all_tools()
        self.call = lambda name, args: call_tool(env, tools, name, args)

        self.path = self.tmp / "Пластина.m3d"
        result = build(PLATE, self.kompas)
        try:
            with self.store.begin("test", "Пластина") as session:
                result.part.save_as(session, self.path)
        finally:
            result.close()
        self.original = self.path.read_bytes()

    def open_doc(self, visible):
        doc = self.kompas.open_document(self.path, visible=visible)

        def close():
            try:
                doc.Close(0)                  # свой тестовый документ, без сохранения
            except Exception:
                pass                          # уже закрыт
        self.addCleanup(close)
        self.close_doc = close
        return doc

    def edit(self, info):
        thickness = next(p["key"] for p in info if p["value"] == 5.0)
        return {"path": str(self.path),
                "changes": [{"param": thickness, "value": 8}],
                "circles": [{"sketch": "Эскиз:1", "index": 0, "r": 4}],
                "ops": [{"op": "chamfer", "distance": 1, "edges": {"kind": "line", "max": "z"}}],
                "rename": [{"feature": "Элемент выдавливания:1", "name": "Фаска по контуру"}],
                "expect": {"volume_mm3": EXPECTED}}

    def info(self):
        import json

        from mkga.mcp.tools import DATA_MARKER
        result = self.call("model_info", {"path": str(self.path)})
        self.assertFalse(result.is_error, result.text())
        print(result.text())
        return json.loads(result.text().split(DATA_MARKER, 1)[1])

    def apply_and_check(self):
        from mkga.core import inspect3d
        info = self.info()
        preview = self.call("model_edit_preview", self.edit(info["params"]))
        self.assertFalse(preview.is_error, preview.text())
        self.assertEqual(self.path.read_bytes(), self.original)
        result = self.call("model_edit_apply", self.edit(info["params"]))
        self.assertFalse(result.is_error, result.text())
        print(result.text().split("Данные документа")[0])
        self.assertIn("image_before_png_base64", self.proposals[-1])
        return result, inspect3d

    def test_closed_file_edit_and_undo(self):
        _result, inspect3d = self.apply_and_check()
        summary = inspect3d.summarize(self.kompas, self.path)
        self.assertAlmostEqual(summary["volume_mm3"], EXPECTED, delta=EXPECTED * 1e-6)
        names = [item["name"] for item in summary["tree"]]
        self.assertIn("Фаска по контуру", names)
        sessions = [s for s in self.store.sessions() if s.title.startswith("Изменить деталь")]
        self.assertTrue(self.store.undo(sessions[0].id).ok)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_open_document_is_changed_saved_and_undone(self):
        doc = self.open_doc(visible=True)
        self.kompas.app7.ActiveDocument
        self.assertFalse(bool(doc.Changed))
        no_path = self.call("model_info", {})
        self.assertFalse(no_path.is_error, no_path.text())
        _result, _inspect = self.apply_and_check()
        from mkga.core.model3d import Part
        self.assertAlmostEqual(Part(self.kompas, doc, owned=False).volume_mm3, EXPECTED, delta=EXPECTED * 1e-6)
        self.assertFalse(bool(doc.Changed))
        self.assertNotEqual(self.path.read_bytes(), self.original)
        self.close_doc()                      # откат пишет в файл: пока он открыт в КОМПАС, Windows не даёт
        sessions = [s for s in self.store.sessions() if s.title.startswith("Изменить деталь")]
        self.assertTrue(self.store.undo(sessions[0].id).ok)
        self.assertEqual(self.path.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
