"""Инструмент ИИ `material_list`: чтение библиотеки «Свои материалы» без записи на диск."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga.core import materials as M
from mkga.mcp import material_tools
from mkga.mcp.tools import ToolEnv, all_tools, call_tool


class MaterialListTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"MKGA_HOME": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env = ToolEnv(kompas=lambda: self.fail("КОМПАС не нужен"), work_dir=Path(tmp.name) / "mcp")
        self.path = material_tools.library_path()

    def call(self, **arguments):
        return call_tool(self.env, all_tools(read_only=True), "material_list", arguments)

    def test_without_library_gives_seed_and_creates_nothing(self):
        out = self.call(query="petg")
        self.assertFalse(out.is_error)
        self.assertIn("ещё не открывали", out.text())
        self.assertIn("PETG (Eastar 6763)", out.text())
        self.assertFalse(self.path.exists())

    def test_reads_user_library_favorites_first(self):
        lib = M.Library(self.path)
        lib.upsert(M.Material("Мой пластик", 1.3, "3D-печать"))
        lib.upsert(M.Material("Моя латунь", 8.5, "Металлы", favorite=True))
        text = self.call().text()
        self.assertLess(text.index("Моя латунь"), text.index("Мой пластик"))
        only = self.call(group="металлы").text()
        self.assertNotIn("Мой пластик", only)
        self.assertIn("не выдумывай", self.call(query="титан").text())

    def test_broken_library_is_reported_and_left_in_place(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{ не json", encoding="utf-8")
        self.assertTrue(self.call().is_error)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{ не json")


if __name__ == "__main__":
    unittest.main()
