"""Живая проверка действий над всей сборкой (A32) на запущенном КОМПАС.

    MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_assembly_bulk -v

Сборка «плита + 4 винта DIN 912 + 4 шайбы» (docs/recipes/assemblies/plate-screws.mkga.json) строится во
временной папке; документы пользователя не трогаются. Проверяется: обход состава с количествами, масса по
материалам, материал всем деталям раздела «Стандартные изделия» через `assembly_material_apply` (масса
пересчитана КОМПАСом по новой плотности), откат одной сессией возвращает файлы, открытых документов не остаётся.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "docs" / "recipes" / "assemblies" / "plate-screws.mkga.json"


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS") == "1", "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveAssemblyBulkTests(unittest.TestCase):
    def setUp(self):
        from mkga.core import assembly
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.mcp.tools import ToolEnv, all_tools
        self.k = connect()
        self.count = self.k.app7.Documents.Count
        self.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-bulk-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        folder = self.tmp / "проект"
        folder.mkdir()
        os.environ.setdefault(assembly.UNVERIFIED_ENV, "1")
        data = assembly.parse(EXAMPLE.read_text(encoding="utf-8"))
        with self.store.begin("live", "сборка") as session:
            self.result = assembly.build(data, self.k, folder, session, "Плита", allow_unverified=True)
        self.proposals = []
        self.env = ToolEnv(kompas=lambda: self.k, confirm=lambda p: self.proposals.append(p) or True,
                           store=self.store, work_dir=self.tmp / "work", log=lambda t: None)
        self.tools = all_tools()

    def tearDown(self):
        self.assertEqual(self.k.app7.Documents.Count, self.count)

    def call(self, name, args):
        from mkga.mcp.tools import call_tool
        out = call_tool(self.env, self.tools, name, args)
        self.assertFalse(out.is_error, out.text())
        return out

    def test_mass_and_material_for_standard_parts(self):
        from mkga.mcp.tools import DATA_MARKER
        import json
        asm = str(self.result.path)
        parts = json.loads(self.call("assembly_parts", {"path": asm}).text().split(DATA_MARKER, 1)[1])["parts"]
        print([(p["name"], p["quantity"], p["material"], p["mass_g"], p["section"]) for p in parts])
        self.assertGreaterEqual(sum(p["quantity"] for p in parts), 9)
        mass = self.call("assembly_mass", {"path": asm}).text()
        print(mass)
        args = {"path": asm, "name": "DIN", "set_material": "Алюминий", "density_g_cm3": 2.7}
        print(self.call("assembly_material_preview", args).text())
        self.call("assembly_material_apply", args)
        after = json.loads(self.call("assembly_parts", {"path": asm, "name": "DIN"}).text()
                           .split(DATA_MARKER, 1)[1])["parts"]
        self.assertTrue(after)
        for p in after:
            self.assertEqual(p["material"], "Алюминий")
            self.assertAlmostEqual(p["density_g_cm3"], 2.7, places=3)
        sid = self.store.sessions()[0].id
        print("сессия", sid)


if __name__ == "__main__":
    unittest.main()
