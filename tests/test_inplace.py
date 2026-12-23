"""A28: деталь по месту в открытой сборке (`mkga.core.inplace`) без КОМПАС: расчёт, проверка положения, фейк."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mkga.core import constants as C
from mkga.core import inplace
from mkga.core.fake import FakeDocument, FakeSelectedFace, make_fake_kompas
from mkga.core.fasten import FastenError


def plane(point, normal):
    return {"kind": "face", "surface": "plane", "point": point, "normal": normal}


def hole(point, direction=(0, 0, 1), r=3.3):
    return {"kind": "face", "surface": "cylinder", "radius": r, "hole": True, "axis_point": point,
            "axis_dir": direction}


def mates(*spec):
    out = []
    for t, p, i, v in spec:
        m = dict(type=t, part=p, to=i)
        if isinstance(v, (list, tuple)):
            m["at"] = list(v)
        elif v is not None:
            m["value"] = v
        out.append(m)
    return inplace.parse_mates(out)


def col(m, c):
    return tuple(m[r][c] for r in range(3))


class ParseTests(unittest.TestCase):
    def test_good_and_bad(self):
        ok = mates(("coincident", "XOY", 0, None), ("distance", "XOZ", 1, 2.5), ("coaxial", "OZ", 2, None))
        self.assertEqual([m.type for m in ok], ["coincident", "distance", "coaxial"])
        self.assertEqual(ok[1].value, 2.5)
        for bad in ([], None, [{"type": "tangent", "part": "XOY", "to": 0}],
                    [{"type": "coaxial", "part": "XOY", "to": 0}],
                    [{"type": "coincident", "part": "OZ", "to": 0}],
                    [{"type": "coincident", "part": "XOY", "to": -1}],
                    [{"type": "coincident", "part": "XOY", "to": 0, "value": 1}],
                    [{"type": "distance", "part": "XOY", "to": 0}],
                    [{"type": "coincident", "part": "XOY", "to": 0, "x": 1}]):
            with self.subTest(bad=bad), self.assertRaises(FastenError):
                inplace.parse_mates(bad)


class PlacementTests(unittest.TestCase):
    def test_plane_on_face_with_offset_and_hole_axis(self):
        items = [plane((1, 2, 10), (0, 0, 1)), hole((8, 5, 0), (0, 0, 1))]
        origin, m = inplace.plan_placement(items, mates(("distance", "XOY", 0, 3.0), ("coaxial", "OZ", 1, None)))
        self.assertEqual(origin, (8.0, 5.0, 13.0))
        self.assertEqual(col(m, 2), (0.0, 0.0, 1.0))          # ось Z детали по нормали грани

    def test_each_plane_puts_its_normal_along_the_face_normal(self):
        for part, axis in (("XOY", 2), ("XOZ", 1), ("YOZ", 0)):
            with self.subTest(part=part):
                _o, m = inplace.plan_placement([plane((0, 0, 0), (1, 0, 0))], mates(("coincident", part, 0, None)))
                self.assertEqual(col(m, axis), (1.0, 0.0, 0.0))
                x, y, z = (col(m, c) for c in range(3))
                cross = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
                self.assertEqual(tuple(round(c, 9) for c in cross), z)      # правая тройка

    def test_coaxial_only(self):
        origin, m = inplace.plan_placement([hole((4, 4, 0), (0, 1, 0))], mates(("coaxial", "OX", 0, None)))
        self.assertEqual(origin, (4.0, 4.0, 0.0))
        self.assertEqual(col(m, 0), (0.0, 1.0, 0.0))

    def test_wrong_kind_is_explained(self):
        with self.assertRaises(FastenError):
            inplace.plan_placement([hole((0, 0, 0))], mates(("coincident", "XOY", 0, None)))
        with self.assertRaises(FastenError):
            inplace.plan_placement([plane((0, 0, 0), (0, 0, 1))], mates(("coaxial", "OZ", 0, None)))
        with self.assertRaises(FastenError):
            inplace.plan_placement([plane((0, 0, 0), (0, 0, 1))], mates(("coincident", "XOY", 3, None)))


class PatternTests(unittest.TestCase):
    def test_two_holes_fix_the_rotation(self):
        # отверстия выделенного: (10, 0) и (10, 20) на грани z = 5; у детали (0, 0) и (20, 0): деталь повёрнута на 90°
        items = [plane((0, 0, 5), (0, 0, 1)), hole((10, 0, 0)), hole((10, 20, 0))]
        ms = mates(("coincident", "XOY", 0, None), ("coaxial", "OZ", 1, (0, 0)), ("coaxial", "OZ", 2, (20, 0)))
        origin, m = inplace.plan_placement(items, ms)
        self.assertEqual(tuple(round(v, 6) for v in origin), (10.0, 0.0, 5.0))
        self.assertEqual(tuple(round(v, 6) for v in col(m, 0)), (0.0, 1.0, 0.0))     # ось X детали по +Y мира
        axes = tuple(col(m, c) for c in range(3))
        self.assertEqual(inplace.check_pose(items, ms, origin, axes), [])

    def test_wrong_pitch_is_explained(self):
        items = [plane((0, 0, 5), (0, 0, 1)), hole((0, 0, 0)), hole((30, 0, 0))]
        ms = mates(("coincident", "XOY", 0, None), ("coaxial", "OZ", 1, (0, 0)), ("coaxial", "OZ", 2, (20, 0)))
        with self.assertRaises(FastenError) as ctx:
            inplace.plan_placement(items, ms)
        self.assertIn("шаблоны отверстий не совпадают", str(ctx.exception))

    def test_at_needs_a_plane_mate_and_the_normal_axis(self):
        with self.assertRaises(FastenError):
            inplace.plan_placement([hole((0, 0, 0))], mates(("coaxial", "OZ", 0, (1, 1))))
        with self.assertRaises(FastenError):
            inplace.plan_placement([plane((0, 0, 0), (0, 0, 1)), hole((0, 0, 0))],
                                   mates(("coincident", "XOY", 0, None), ("coaxial", "OX", 1, (1, 1))))


class PoseTests(unittest.TestCase):
    def test_check_pose(self):
        items = [plane((0, 0, 10), (0, 0, 1)), hole((8, 5, 0))]
        ms = mates(("distance", "XOY", 0, 3.0), ("coaxial", "OZ", 1, None))
        axes = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        self.assertEqual(inplace.check_pose(items, ms, (8, 5, 13), axes), [])
        self.assertEqual(len(inplace.check_pose(items, ms, (8, 5, 12), axes)), 1)     # не та высота
        self.assertEqual(len(inplace.check_pose(items, ms, (8.5, 5, 13), axes)), 1)   # мимо оси
        self.assertTrue(inplace.check_pose(items, ms, (8, 5, 13), ((1, 0, 0), (0, -1, 0), (0, 0, -1))))   # против нормали
        flipped = ((1, 0, 0), (0, 0, 1), (0, 1, 0))
        self.assertTrue(inplace.check_pose(items, ms, (8, 5, 13), flipped))           # плоскость не параллельна


class FakeAddTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.part = Path(self._tmp.name) / "Плита.m3d"
        self.part.write_bytes(b"x")
        self.doc = FakeDocument("Сборка.a3d")
        self.doc.DocumentType = C.ksDocumentAssembly
        self.kompas = make_fake_kompas(documents=[self.doc])

    def test_inserts_places_and_mates(self):
        face = FakeSelectedFace("plane", point=(0, 0, 10), normal=(0, 0, 1), area=100)
        pin = FakeSelectedFace("cylinder", point=(8, 5, 0), radius=3, hole=True)
        self.doc.select_objects(face, pin)
        ms = mates(("coincident", "XOY", 0, None), ("coaxial", "OZ", 1, None))
        raw = inplace.add_in_place(self.kompas, self.doc, self.part, ms)
        top = self.doc.TopPart
        self.assertEqual(top.Parts.Count, 1)
        self.assertEqual(len(top.MateConstraints.items), 2)
        self.assertIs(top.MateConstraints.items[0].BaseObject1, face)
        self.assertIsNotNone(raw)

    def test_nothing_selected_is_explained(self):
        with self.assertRaises(FastenError):
            inplace.add_in_place(self.kompas, self.doc, self.part, mates(("coincident", "XOY", 0, None)))
        self.assertEqual(self.doc.TopPart.Parts.Count, 0)


if __name__ == "__main__":
    unittest.main()


class ToolTests(unittest.TestCase):
    RECIPE = {"schema": 1, "name": "Плита",
              "ops": [{"op": "sketch", "id": "s", "plane": "XOY",
                       "shapes": [{"rect": {"x": -20, "y": -20, "w": 40, "h": 40}}]},
                      {"op": "extrude", "sketch": "s", "depth": 5}]}

    def setUp(self):
        from mkga.core.safe_io import BackupStore
        from mkga.mcp.tools import ToolEnv
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.asm = self.tmp / "Сборка.a3d"
        self.asm.write_bytes(b"asm")
        self.doc = FakeDocument("Сборка.a3d", self.asm)
        self.doc.DocumentType = C.ksDocumentAssembly
        self.kompas = make_fake_kompas(documents=[self.doc])
        self.proposals = []
        self.allow = True

        def confirm(proposal):
            self.proposals.append(proposal)
            return self.allow

        self.env = ToolEnv(kompas=lambda: self.kompas, confirm=confirm,
                           store=BackupStore(self.tmp / "backups", trash=lambda p: p.unlink()),
                           work_dir=self.tmp / "work", output_dir=self.tmp / "out", log=lambda _t: None)

    def call(self, name, **arguments):
        from mkga.mcp import inplace_tools
        from mkga.mcp.tools import call_tool
        return call_tool(self.env, inplace_tools.TOOLS, name, arguments)

    def args(self):
        return {"recipe": self.RECIPE, "mates": [{"type": "coincident", "part": "XOY", "to": 0}]}

    def test_registry(self):
        from mkga.mcp import inplace_tools
        from mkga.mcp.tools import all_tools
        self.assertEqual([(t.name, t.writes) for t in inplace_tools.TOOLS],
                         [("assembly_part_preview", False), ("assembly_part_add", True)])
        self.assertTrue({"assembly_part_preview", "assembly_part_add"} <= {t.name for t in all_tools()})

    def test_refuses_without_selection_or_with_unsaved_assembly(self):
        result = self.call("assembly_part_preview", **self.args())
        self.assertTrue(result.is_error)
        self.assertIn("ничего не выделено", result.text())
        self.doc.Changed = True
        self.doc.select_objects(FakeSelectedFace("plane", point=(0, 0, 0), normal=(0, 0, 1), area=1))
        result = self.call("assembly_part_add", **self.args())
        self.assertTrue(result.is_error)
        self.assertIn("несохранённые", result.text())
        self.assertEqual(self.asm.read_bytes(), b"asm")

    def test_bad_mates_are_refused_before_kompas(self):
        result = self.call("assembly_part_add", recipe=self.RECIPE, mates=[{"type": "glue", "part": "XOY", "to": 0}])
        self.assertTrue(result.is_error)

    def test_part_is_not_a_assembly(self):
        part = FakeDocument("Деталь.m3d", self.tmp / "Деталь.m3d")
        part.DocumentType = C.ksDocumentPart
        self.kompas = make_fake_kompas(documents=[part])
        result = self.call("assembly_part_preview", **self.args())
        self.assertIn("не сборка", result.text())
