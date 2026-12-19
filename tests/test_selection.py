"""A27 (пп. 1-2): чтение выделения на фейковом КОМПАСе и инструмент `kompas_selection`.

Проверяется без КОМПАСа: фейковые выделяемые грани и рёбра, менеджер выделения документа, ядро
`mkga.core.selection` на фейке и MCP-инструмент `kompas_selection` (реестр, сообщения об ошибках).
Живая проверка ядра на v25 — `tests/test_live_selection.py`.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mkga.core import constants as C
from mkga.core import selection
from mkga.core.fake import (FakeDocument, FakeSelectedEdge, FakeSelectedFace,
                            make_fake_kompas)
from mkga.core.kompas import KompasNotAvailable
from mkga.mcp import read_tools
from mkga.mcp.tools import DATA_MARKER, ToolEnv, all_tools, call_tool


def no_kompas():
    raise KompasNotAvailable("КОМПАС не запущен. Откройте КОМПАС-3D и повторите.")


class SelectionToolTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.work = self.folder / "work"

    def make_env(self, kompas=no_kompas) -> ToolEnv:
        return ToolEnv(kompas=kompas, work_dir=self.work, output_dir=self.folder / "out",
                       log=lambda _text: None)

    def call(self, name, arguments, env=None):
        return call_tool(env or self.make_env(), all_tools(), name, arguments)


class FakeSelectionTests(unittest.TestCase):
    """Ядро `mkga.core.selection` на фейковом КОМПАСе."""

    def make_kompas(self):
        doc = FakeDocument("Деталь.m3d")
        doc.DocumentType = C.ksDocumentPart
        return make_fake_kompas(documents=[doc]), doc

    def test_reads_planar_and_cylinder_and_edge(self):
        kompas, doc = self.make_kompas()
        planar = FakeSelectedFace("plane", point=(0, 0, 10), normal=(0, 0, 1), area=100)
        hole = FakeSelectedFace("cylinder", point=(8, 5, 0), radius=3, hole=True)
        edge = FakeSelectedEdge("circle", start=(8, 5, 0), end=(8, 5, 0),
                                length=2 * 3.141592653589793 * 3, radius=3)
        doc.select_objects(planar, hole, edge)

        items = selection.read_selection(kompas, doc)

        self.assertEqual([item["kind"] for item in items], ["face", "face", "edge"])
        face_planar, face_hole, edge_item = items
        self.assertEqual(face_planar["surface"], "plane")
        self.assertEqual(face_planar["point"], (0.0, 0.0, 10.0))
        self.assertEqual(face_planar["normal"], (0.0, 0.0, 1.0))
        self.assertEqual(face_planar["area_mm2"], 100.0)
        self.assertEqual(face_hole["surface"], "cylinder")
        self.assertTrue(face_hole["hole"])
        self.assertAlmostEqual(face_hole["radius"], 3.0, places=9)
        self.assertEqual(face_hole["axis_point"], (8.0, 5.0, 0.0))
        self.assertAlmostEqual(abs(face_hole["axis_dir"][2]), 1.0, places=9)
        self.assertEqual(edge_item["curve"], "circle")
        self.assertAlmostEqual(edge_item["radius"], 3.0, places=9)

    def test_circle_edge_gives_the_hole_axis(self):
        # соосность по ребру (замечание владельца 16.12.2026): центр и ось по трём точкам кривой
        kompas, doc = self.make_kompas()
        doc.select_objects(FakeSelectedEdge.hole_circle((8, 5, 10), 3.3))
        item = selection.read_selection(kompas, doc)[0]
        self.assertEqual(item["curve"], "circle")
        for got, want in zip(item["axis_point"], (8.0, 5.0, 10.0)):
            self.assertAlmostEqual(got, want, places=6)
        self.assertAlmostEqual(abs(item["axis_dir"][2]), 1.0, places=9)

    def test_revolved_hole_with_inward_surface_normal(self):
        # живой v25 18.12.2026: у отверстия, полученного вращением, нормаль поверхности к оси; ось не сдвигается
        kompas, doc = self.make_kompas()
        hole = FakeSelectedFace("cylinder", point=(8, 5, 0), radius=3.2, hole=True)
        hole.surface_normal_inward = True
        doc.select_objects(hole)
        item = selection.read_selection(kompas, doc)[0]
        for got, want in zip(item["axis_point"][:2], (8.0, 5.0)):
            self.assertAlmostEqual(got, want, places=6)

    def test_part_inside_a_rotated_subassembly(self):
        # живой v25 18.12.2026 (сборка петли): зенковка детали в подсборке, повёрнутой на 180° вокруг X;
        # положения складываются по цепочке Parent, иначе ось выходила в (-21.35, -7.75) вместо (21.5, 7.75)
        from mkga.core.fake import FakePlacement3D

        class Node:
            def __init__(self, ref, placement, parent=None):
                self.Reference, self.Placement, self.Parent, self.Name, self.FileName = ref, placement, parent, ref, ref

        kompas, doc = self.make_kompas()
        top = doc.TopPart
        sub = Node("sub", FakePlacement3D((42.849693249, 0.0, -1.9), ((1, 0, 0), (0, -1, 0), (0, 0, -1))), top)
        part = Node("part", FakePlacement3D((-22.699693249, 0.0, 0.0), ((-1, 0, 0), (0, -1, 0), (0, 0, 1))), sub)
        cone = FakeSelectedFace("cone", point=(-1.35, 7.75, 1.75), radius=3.75, slope=1.0, height=1.75, part=part)
        plane = FakeSelectedFace("plane", point=(-1.25, 0.0, 1.9), normal=(0.0, 0.0, 1.0), part=part)
        c, pl = selection.describe(cone, top), selection.describe(plane, top)
        self.assertAlmostEqual(c["axis_point"][0], 21.5, places=5)
        self.assertAlmostEqual(c["axis_point"][1], 7.75, places=5)
        self.assertAlmostEqual(abs(c["axis_dir"][2]), 1.0, places=9)
        self.assertEqual(pl["normal"], (0.0, 0.0, -1.0))
        self.assertAlmostEqual(pl["point"][2], -3.8, places=6)

    def test_cone_face_gives_axis_and_rings(self):
        # зенковка (18.12.2026): ось и два кольца (t, r) по нормалям поверхности вращения
        kompas, doc = self.make_kompas()
        doc.select_objects(FakeSelectedFace("cone", point=(8, 5, 10), radius=6.3, slope=1.0, height=3.0))
        item = selection.read_selection(kompas, doc)[0]
        self.assertEqual(item["surface"], "cone")
        self.assertAlmostEqual(abs(item["axis_dir"][2]), 1.0, places=9)
        self.assertAlmostEqual(item["axis_point"][0], 8.0, places=6)
        self.assertAlmostEqual(item["axis_point"][1], 5.0, places=6)
        (t1, r1), (t2, r2) = item["rings"]
        self.assertAlmostEqual((r2 - r1) / (t2 - t1) * (1 if item["axis_dir"][2] > 0 else -1), 1.0, places=6)
        z1 = item["axis_point"][2] + t1 * item["axis_dir"][2]
        self.assertAlmostEqual(r1, 6.3 + (z1 - 10.0), places=6)

    def test_summary_plural_forms(self):
        kompas, doc = self.make_kompas()
        doc.select_objects(FakeSelectedFace("plane"), FakeSelectedFace("plane"))
        self.assertEqual(selection.summary(selection.read_selection(kompas, doc)),
                         "Выделено: 2 грани")

        doc.select_objects(FakeSelectedFace("plane"), FakeSelectedFace("plane"),
                           FakeSelectedFace("plane"), FakeSelectedFace("plane"), FakeSelectedFace("plane"))
        self.assertEqual(selection.summary(selection.read_selection(kompas, doc)),
                         "Выделено: 5 граней")

        doc.select_objects(FakeSelectedEdge("line"))
        self.assertEqual(selection.summary(selection.read_selection(kompas, doc)),
                         "Выделено: 1 ребро")

    def test_empty_selection(self):
        kompas, doc = self.make_kompas()
        self.assertEqual(selection.read_selection(kompas, doc), [])
        self.assertEqual(selection.summary([]), "Ничего не выделено")


class KompasSelectionToolTests(SelectionToolTestCase):
    def test_registered_as_read_only(self):
        tool = next(tool for tool in all_tools() if tool.name == "kompas_selection")
        self.assertFalse(tool.writes)
        self.assertEqual(tool.input_schema, {"type": "object", "properties": {},
                                             "additionalProperties": False})
        self.assertGreater(len(tool.description), 80)

    def test_returns_items_and_summary(self):
        doc = FakeDocument("Деталь.m3d")
        doc.DocumentType = C.ksDocumentPart
        planar = FakeSelectedFace("plane", point=(0, 0, 10), normal=(0, 0, 1), area=100)
        hole = FakeSelectedFace("cylinder", point=(8, 5, 0), radius=3, hole=True)
        doc.select_objects(planar, hole)
        kompas = make_fake_kompas(documents=[doc])

        result = self.call("kompas_selection", {}, env=self.make_env(lambda: kompas))

        self.assertFalse(result.is_error)
        text = result.text()
        self.assertIn("Выделено: 2 грани", text)
        self.assertIn("отверстие Ø6", text)
        self.assertIn("площадь 100 мм²", text)
        # данные после DATA_MARKER
        self.assertIn(DATA_MARKER, text)
        import json
        payload = json.loads(text.split(DATA_MARKER, 1)[1])
        self.assertEqual(payload["summary"], "Выделено: 2 грани")
        self.assertEqual([item["kind"] for item in payload["items"]], ["face", "face"])

    def test_no_kompas_is_an_error(self):
        result = self.call("kompas_selection", {})
        self.assertTrue(result.is_error)
        self.assertIn("КОМПАС не запущен", result.text())

    def test_no_active_document_is_an_error(self):
        kompas = make_fake_kompas(documents=[])
        result = self.call("kompas_selection", {}, env=self.make_env(lambda: kompas))
        self.assertTrue(result.is_error)
        self.assertIn("Нет активного документа", result.text())

    def test_non_3d_document_is_an_error(self):
        doc = FakeDocument("Чертеж.cdw")
        doc.DocumentType = C.ksDocumentDrawing
        kompas = make_fake_kompas(documents=[doc])
        result = self.call("kompas_selection", {}, env=self.make_env(lambda: kompas))
        self.assertTrue(result.is_error)
        self.assertIn("чертёж", result.text())
        self.assertIn("3D", result.text())

    def test_nothing_selected(self):
        doc = FakeDocument("Деталь.m3d")
        doc.DocumentType = C.ksDocumentPart
        kompas = make_fake_kompas(documents=[doc])
        result = self.call("kompas_selection", {}, env=self.make_env(lambda: kompas))
        self.assertFalse(result.is_error)
        self.assertIn("Ничего не выделено", result.text())


class DescribeSelectionTests(unittest.TestCase):
    def test_planar_cylinder_edge_and_component(self):
        items = [
            {"kind": "face", "surface": "plane", "point": (1.0, 2.0, 3.0), "normal": (0.0, 0.0, 1.0),
             "area_mm2": 25.0},
            {"kind": "face", "surface": "cylinder", "radius": 3.0, "hole": True,
             "axis_point": (8.0, 5.0, 0.0), "axis_dir": (0.0, 0.0, 1.0)},
            {"kind": "edge", "curve": "line", "length_mm": 10.0},
            {"kind": "face", "surface": "plane", "point": (0, 0, 0), "normal": (0, 0, 1),
             "area_mm2": 1.0, "component": {"name": "plate", "file": "plate.m3d"}},
        ]
        text = read_tools.describe_selection(items)
        self.assertIn("Выделено в КОМПАС:", text)
        self.assertIn("грань плоская", text)
        self.assertIn("точка (1, 2, 3)", text)
        self.assertIn("отверстие Ø6", text)
        self.assertIn("ребро line", text)
        self.assertIn("компонент plate.m3d", text)

    def test_empty(self):
        self.assertEqual(read_tools.describe_selection([]), "")


if __name__ == "__main__":
    unittest.main()
