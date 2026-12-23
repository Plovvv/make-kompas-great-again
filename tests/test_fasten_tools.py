"""A28 п. 3: инструменты `assembly_fasten_preview` и `assembly_fasten` на фейковом КОМПАС (живая проверка: tests/test_live_fasten_tool.py)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga.core import constants as C
from mkga.core.fake import FakeDocument, FakeSelectedFace, make_fake_kompas
from mkga.core.model3d import Part
from mkga.core.safe_io import BackupStore
from mkga.mcp import fasten_tools
from mkga.mcp.tools import ToolEnv, call_tool

ITEMS = [{"standard": "din-125-a", "size": "M6"}, {"standard": "din-912", "size": "M6", "length": 20}]


class FastenToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.asm = self.tmp / "Сборка.a3d"
        self.asm.write_bytes(b"asm")
        self.doc = FakeDocument("Сборка.a3d", self.asm)
        self.doc.DocumentType = C.ksDocumentAssembly
        self.kompas = make_fake_kompas(documents=[self.doc])
        for name in ("verify_volume", "verify_planar_area"):
            patcher = mock.patch.object(Part, name, lambda self_, expected, tol=1e-6: expected)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.proposals, self.allow = [], True

        def confirm(proposal):
            self.proposals.append(proposal)
            return self.allow

        self.env = ToolEnv(kompas=lambda: self.kompas, confirm=confirm,
                           store=BackupStore(self.tmp / "backups", trash=lambda p: p.unlink()),
                           work_dir=self.tmp / "work", output_dir=self.tmp / "out", log=lambda _t: None)

    def call(self, name, **arguments):
        return call_tool(self.env, fasten_tools.TOOLS, name, arguments)

    def select(self, holes=1):
        objs = [FakeSelectedFace("plane", point=(0, 0, 10), normal=(0, 0, 1), area=100)]
        objs += [FakeSelectedFace("cylinder", point=(8.0 + 12 * i, 5.0, -40.0), radius=3.3, hole=True)
                 for i in range(holes)]
        self.doc.select_objects(*objs)

    def test_registry(self):
        self.assertEqual([(t.name, t.writes) for t in fasten_tools.TOOLS],
                         [("assembly_fasten_preview", False), ("assembly_fasten", True)])

    def test_preview_describes_the_stack_and_writes_nothing(self):
        self.select(2)
        result = self.call("assembly_fasten_preview", items=ITEMS)
        self.assertFalse(result.is_error, result.text())
        self.assertIn("2 отверстий", result.text())
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if p.suffix == ".m3d"), [])

    def test_bad_selection_and_set_are_refused(self):
        self.doc.select_objects(FakeSelectedFace("plane", point=(0, 0, 10), normal=(0, 0, 1)))
        self.assertIn("Выделите отверстия", self.call("assembly_fasten_preview", items=ITEMS).text())
        self.select()
        self.assertTrue(self.call("assembly_fasten_preview", items=[{"standard": "nope", "size": "M6"}]).is_error)
        self.assertTrue(self.call("assembly_fasten_preview", items=[]).is_error)

    def test_refusal_changes_nothing(self):
        self.select()
        self.allow = False
        result = self.call("assembly_fasten", items=ITEMS)
        self.assertIn("отклонил", result.text())
        self.assertEqual(self.doc.TopPart.Parts.Count, 0)
        self.assertEqual(self.asm.read_bytes(), b"asm")

    def test_applies_in_every_hole_and_saves_the_assembly(self):
        self.select(2)
        result = self.call("assembly_fasten", items=ITEMS)
        self.assertFalse(result.is_error, result.text())
        self.assertEqual(self.doc.TopPart.Parts.Count, 4)
        self.assertEqual(len(self.proposals), 1)
        self.assertTrue(self.proposals[0]["changes"][-1]["path"].endswith("Сборка.a3d"))
        self.assertEqual(len(list(self.tmp.glob("*.m3d"))), 2)         # шайба и винт, один раз на оба отверстия


if __name__ == "__main__":
    unittest.main()
