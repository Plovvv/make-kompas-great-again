"""Действия над всей сборкой (A32) на фейковом КОМПАС: состав с фильтром, масса, материал всем деталям.

КОМПАС не нужен. Живая проверка: tests/test_live_assembly_bulk.py (нужен КОМПАС).
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga.core import assembly, assembly_bulk
from mkga.core.fake import make_fake_kompas
from mkga.core.model3d import Part
from mkga.core.safe_io import BackupStore
from mkga.mcp.tools import DATA_MARKER, ToolEnv, all_tools, call_tool
from tests.test_assembly import small_recipe

_OLD_HOME = None
_HOME = None


def setUpModule():
    global _OLD_HOME, _HOME
    _OLD_HOME = os.environ.get("MKGA_HOME")
    _HOME = Path(tempfile.mkdtemp(prefix="mkga-bulk-"))
    os.environ["MKGA_HOME"] = str(_HOME)


def tearDownModule():
    if _OLD_HOME is None:
        os.environ.pop("MKGA_HOME", None)
    else:
        os.environ["MKGA_HOME"] = _OLD_HOME
    shutil.rmtree(_HOME, ignore_errors=True)


def data_of(result) -> dict:
    return json.loads(result.text().split(DATA_MARKER, 1)[1])


class BulkTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.folder = self.tmp / "проект"
        self.folder.mkdir()
        self.kompas = make_fake_kompas((25, 0, 5, 0))
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        with self.store.begin("test", "сборка") as session:
            self.result = assembly.build(small_recipe(), self.kompas, self.folder, session, "Сборка")
        self.proposals: list[dict] = []
        self.allow = True

        def confirm(proposal):
            self.proposals.append(proposal)
            return self.allow

        self.env = ToolEnv(kompas=lambda: self.kompas, confirm=confirm, store=self.store,
                           work_dir=self.tmp / "work", output_dir=self.tmp / "out", log=lambda text: None)
        self.tools = all_tools()
        for name in ("verify_volume", "verify_planar_area"):
            patcher = mock.patch.object(Part, name, lambda self_, expected, tol=1e-6: expected)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.asm = str(self.result.path)

    def tearDown(self):
        self._tmp.cleanup()

    def call(self, name, arguments):
        return call_tool(self.env, self.tools, name, arguments)

    def test_registered(self):
        names = {t.name: t.writes for t in self.tools}
        self.assertFalse(names["assembly_parts"])
        self.assertFalse(names["assembly_mass"])
        self.assertFalse(names["assembly_material_preview"])
        self.assertTrue(names["assembly_material_apply"])
        self.assertNotIn("assembly_material_apply", [t.name for t in all_tools(read_only=True)])

    def test_walk_counts_quantities(self):
        found = assembly_bulk.walk(self.kompas, self.result.path)
        self.assertEqual(sorted(i.quantity for i in found.parts.values()), [1, 2])
        self.assertEqual(found.errors, [])

    def test_parts_filter_by_name(self):
        out = self.call("assembly_parts", {"path": self.asm, "name": "штифт"})
        self.assertFalse(out.is_error, out.text())
        parts = data_of(out)["parts"]
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0]["quantity"], 2)

    def test_bad_regex_and_section(self):
        self.assertTrue(self.call("assembly_parts", {"path": self.asm, "name": "("}).is_error)
        self.assertTrue(self.call("assembly_parts", {"path": self.asm, "section": "Что-то"}).is_error)
        self.assertEqual(assembly_bulk.parse_section("Стандартные изделия"), 25)

    def test_mass_total_matches_parts(self):
        out = self.call("assembly_mass", {"path": self.asm})
        data = data_of(out)
        parts = data_of(self.call("assembly_parts", {"path": self.asm}))["parts"]
        expected = sum(p["mass_g"] * p["quantity"] for p in parts)
        self.assertAlmostEqual(data["total_g"], expected)

    def test_material_preview_changes_nothing(self):
        before = {p: p.read_bytes() for p in self.folder.glob("*.m3d")}
        out = self.call("assembly_material_preview", {"path": self.asm, "name": "штифт",
                                                      "set_material": "Сталь 12Х18Н10Т", "density_g_cm3": 7.9})
        self.assertFalse(out.is_error, out.text())
        self.assertIn("Сталь 12Х18Н10Т", out.text())
        self.assertEqual({p: p.read_bytes() for p in self.folder.glob("*.m3d")}, before)
        self.assertEqual(self.kompas.app7.Documents.Count, 0)
        self.assertEqual(self.proposals, [])

    def test_material_apply_refused_and_allowed(self):
        args = {"path": self.asm, "name": "штифт", "set_material": "Сталь 12Х18Н10Т", "density_g_cm3": 7.9}
        before = {p: p.read_bytes() for p in self.folder.glob("*.m3d")}
        self.allow = False
        out = self.call("assembly_material_apply", args)
        self.assertFalse(out.is_error, out.text())
        self.assertEqual(len(self.store.sessions()), 1)
        self.assertEqual({p: p.read_bytes() for p in self.folder.glob("*.m3d")}, before)
        self.allow = True
        out = self.call("assembly_material_apply", args)
        self.assertFalse(out.is_error, out.text())
        self.assertEqual(len(self.proposals[-1]["changes"]), 1)
        self.assertEqual(len(self.store.sessions()), 2)       # сборка и материал; фейк пишет одинаковые байты
        self.assertIn("mkga undo", out.text())
        self.assertEqual(self.kompas.app7.Documents.Count, 0)

    def test_material_needs_density_and_filter_match(self):
        self.assertTrue(self.call("assembly_material_preview", {"path": self.asm, "set_material": "X",
                                                                "density_g_cm3": 0}).is_error)
        out = self.call("assembly_material_preview", {"path": self.asm, "name": "нет такой",
                                                      "set_material": "X", "density_g_cm3": 7.8})
        self.assertTrue(out.is_error)

    def test_part_open_in_kompas_is_skipped(self):
        pin = next(self.folder.glob("Штифт*.m3d"))
        self.kompas.app7.Documents.Open(str(pin), True, False)
        out = self.call("assembly_material_preview", {"path": self.asm, "name": "штифт",
                                                      "set_material": "X", "density_g_cm3": 7.8})
        self.assertTrue(out.is_error)
        self.assertIn("Не прочитано", out.text())


if __name__ == "__main__":
    unittest.main()
