"""Инструменты ИИ `assembly_export_preview` и `assembly_export` на фейковом КОМПАС."""

from __future__ import annotations

import unittest

from mkga.mcp.tools import ToolEnv, all_tools, call_tool
from tests.test_export import Base


class ExportToolTests(Base):
    def setUp(self):
        super().setUp()
        self.proposals: list[dict] = []
        self.allow = True

        def confirm(proposal):
            self.proposals.append(proposal)
            return self.allow

        self.env = ToolEnv(kompas=lambda: self.k, confirm=confirm, store=self.store, work_dir=self.tmp / "work",
                           output_dir=self.tmp / "docs", log=lambda text: None)
        self.tools = all_tools()

    def call(self, tool, **arguments):
        return call_tool(self.env, self.tools, tool, {"path": str(self.project.top), "folder": str(self.out),
                                                      **arguments})

    def test_preview_writes_nothing(self):
        out = self.call("assembly_export_preview", formats=["step", "pdf"])
        self.assertFalse(out.is_error, out.text())
        self.assertIn("файлов 6", out.text())
        self.assertFalse(self.out.exists())
        self.assertEqual(self.proposals, [])

    def test_refused_then_allowed_then_existing_kept(self):
        before = self.project.hashes()
        self.allow = False
        out = self.call("assembly_export", formats=["step"])
        self.assertIn("отклонил", out.text())
        self.assertFalse(self.out.exists())
        self.allow = True
        out = self.call("assembly_export", formats=["step"])
        self.assertFalse(out.is_error, out.text())
        self.assertEqual(len(list(self.out.glob("*.stp"))), 3)
        self.assertEqual(len(self.proposals[-1]["changes"]), 3)
        self.assertEqual(self.project.hashes(), before)
        asked = len(self.proposals)
        out = self.call("assembly_export", formats=["step"])
        self.assertIn("уже есть", out.text())
        self.assertEqual(len(self.proposals), asked)
        self.assertTrue(self.store.undo(self.store.sessions()[0].id).ok)

    def test_name_filter(self):
        out = self.call("assembly_export_preview", formats=["step"], name="винт")
        self.assertFalse(out.is_error, out.text())
        self.assertIn("файлов 1", out.text())

    def test_bad_arguments(self):
        for kwargs in ({"formats": []}, {"formats": ["doc"]}, {"formats": ["dxf"], "name": "плита"},
                       {"formats": ["step"], "folder": "relative"}):
            self.assertTrue(self.call("assembly_export", **kwargs).is_error, kwargs)


del Base                      # чтобы его тесты не запускались второй раз

if __name__ == "__main__":
    unittest.main()
