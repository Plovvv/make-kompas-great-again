"""Операции A25 рецепта (offset, hole, массивы, зеркало, shell, sweep, loft) на фейковом КОМПАСе.

Только фейк: живая проверка с расчётом объёма лежит в tests/test_live_features.py и требует КОМПАС.
Здесь проверяются ошибки проверки/вычисления, стабильная запись to_text, объём и габарит на фейке и то, что
скрытые вызовы (Planes3D, FeaturePatterns, Shells, Evolutions, Lofts) получили нужные параметры.
"""

import json
import math
import unittest

from mkga.core import constants as C
from mkga.core import features3d as F
from mkga.core.fake import make_fake_kompas
from mkga.core.recipe import RecipeError, build, evaluate, parse, to_text

PI = math.pi
BOX = 80 * 60 * 10
BORE = PI * 16 * 10                      # отверстие Ø8 насквозь в плите 80×60×10


def plate(w=80, h=60, t=10):
    return [
        {"op": "sketch", "id": "plate", "plane": "XOY",
         "shapes": [{"rect": {"x": -w / 2, "y": -h / 2, "w": w, "h": h}}]},
        {"op": "extrude", "sketch": "plate", "depth": t},
    ]


def side_hole():
    return [
        {"op": "sketch", "id": "c", "plane": "XOY",
         "shapes": [{"circle": {"x": -20, "y": 0, "r": 4}}]},
        {"op": "cut_extrude", "id": "h", "sketch": "c", "direction": "both"},
    ]


def recipe(*ops, **extra):
    data = {"schema": 1, "ops": list(ops)}
    data.update(extra)
    return data


def parse_recipe(*ops, **extra):
    return parse(json.dumps(recipe(*ops, **extra), ensure_ascii=False))


class RecipeCase(unittest.TestCase):
    def assert_error(self, ops, fragment=None, *, at_evaluate=False, **extra):
        with self.assertRaises(RecipeError) as cm:
            data = parse_recipe(*ops, **extra)
            if at_evaluate:
                evaluate(data)
        if fragment:
            self.assertIn(fragment, str(cm.exception))
        return str(cm.exception)

    def build_ok(self, ops, volume=None, bbox=None, tol=1e-6):
        expect = {}
        if volume is not None:
            expect["volume_mm3"] = volume
            expect["volume_tol"] = tol
        if bbox is not None:
            expect["bbox_mm"] = list(bbox)
            expect["bbox_tol_mm"] = 1e-6
        kompas = make_fake_kompas()
        result = build(recipe(*ops, **({"expect": expect} if expect else {})), kompas)
        self.addCleanup(result.close)
        if volume is not None:
            self.assertAlmostEqual(result.volume_mm3, volume, delta=abs(volume) * tol)
        if bbox is not None:
            self.assertEqual(result.bbox_mm, tuple(float(v) for v in bbox))
        return result, kompas


# --- проверка ошибок ------------------------------------------------------------------------------

class ValidationTests(RecipeCase):
    def test_ids_are_unique_valid_and_only_on_supported_ops(self):
        self.assert_error(plate() + [{"op": "hole", "id": "1bad", "plane": "XOY", "diameter": 8, "at": [[0, 0]]}],
                          "латинским идентификатором")
        self.assert_error(plate() + [{"op": "hole", "id": "a" * 65, "plane": "XOY", "diameter": 8, "at": [[0, 0]]}],
                          "латинским идентификатором")
        self.assert_error(plate() + [{"op": "extrude", "id": "plate", "sketch": "plate", "depth": 1}], "уже занят")
        self.assert_error([
            {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"circle": {"x": 0, "y": 0, "r": 1}}]},
            {"op": "extrude", "id": "e", "sketch": "s", "depth": 1},
            {"op": "extrude", "id": "e", "sketch": "s", "depth": 1},
        ], "уже занят")
        self.assert_error(plate() + side_hole() +
                          [{"op": "pattern_circular", "id": "p", "ops": ["h"], "count": 2}], "неизвестные поля id")
        self.assert_error(plate() + [{"op": "shell", "id": "sh", "thickness": 1, "open": {"max": "z"}}],
                          "неизвестные поля id")

    def test_hole_field_errors(self):
        hole = {"op": "hole", "plane": "XOY", "diameter": 8, "at": [[0, 0]]}
        self.assert_error([hole], "не из чего")
        self.assert_error(plate() + [{k: v for k, v in hole.items() if k != "plane"}], "plane")
        self.assert_error(plate() + [dict(hole, plane="XYZ")], "plane 'XYZ'")
        self.assert_error(plate() + [{k: v for k, v in hole.items() if k != "diameter"}], "diameter")
        self.assert_error(plate() + [dict(hole, diameter=0)], "больше нуля")
        self.assert_error(plate() + [{"op": "hole", "plane": "XOY", "diameter": 8}], "ровно одно из at, circle, grid")
        self.assert_error(plate() + [dict(hole, circle={"count": 2, "radius": 10})], "ровно одно из at, circle, grid")
        self.assert_error(plate() + [dict(hole, at=[])], "at должен быть списком точек")
        self.assert_error(plate() + [dict(hole, at=[[0, 0, 0]])], "парой")
        self.assert_error(plate() + [dict(hole, at=[[0, 0]] * 201)], "списком точек")
        self.assert_error(plate() + [{**{k: v for k, v in hole.items() if k != "at"},
                                      "circle": {"count": 4}}], "radius")
        self.assert_error(plate() + [{**{k: v for k, v in hole.items() if k != "at"},
                                      "circle": {"count": 0, "radius": 10}}], "меньше 1")
        self.assert_error(plate() + [{**{k: v for k, v in hole.items() if k != "at"},
                                      "circle": {"count": 201, "radius": 10}}], "больше допустимого 200")
        self.assert_error(plate() + [{**{k: v for k, v in hole.items() if k != "at"},
                                      "grid": {"nx": 2, "ny": 2, "dx": 10}}], "dy")
        self.assert_error(plate() + [dict(hole, direction="both")], "допустимы normal, reverse")
        self.assert_error(plate() + [dict(hole, thread="yes")], "true или false")
        self.assert_error(plate() + [dict(hole, depth=0)], "больше нуля")
        self.assert_error(plate() + [dict(hole, offset=[])], "ожидается число или выражение")
        self.assert_error(plate() + [dict(hole, counterbore={"diameter": 14})], "depth")
        self.assert_error(plate() + [dict(hole, countersink={})], "diameter")
        self.assert_error(plate() + [dict(hole, counterbore={"diameter": 14, "depth": 3},
                                          countersink={"diameter": 12})], "вместе не строятся")
        self.assert_error(plate() + [dict(hole, unknown=1)], "неизвестные поля")

    def test_hole_value_errors_are_caught_by_evaluate(self):
        hole = {"op": "hole", "plane": "XOY", "diameter": 8, "at": [[0, 0]]}
        self.assert_error(plate() + [dict(hole, at=[[0, 0], [5, 0]])], "пересекаются", at_evaluate=True)
        self.assert_error(plate() + [dict(hole, at=[[0, 0], [10, 0]], countersink={"diameter": 12})],
                          "пересекаются", at_evaluate=True)
        self.assert_error(plate() + [dict(hole, counterbore={"diameter": 8, "depth": 3})],
                          "должен быть больше", at_evaluate=True)
        self.assert_error(plate() + [dict(hole, countersink={"diameter": 8})],
                          "должен быть больше", at_evaluate=True)
        self.assert_error(plate() + [dict(hole, depth=6, counterbore={"diameter": 14, "depth": 6})],
                          "меньше глубины", at_evaluate=True)
        self.assert_error(plate() + [{"op": "hole", "plane": "XOY", "diameter": 2,
                                      "grid": {"nx": 15, "ny": 15, "dx": 1, "dy": 1}}],
                          "не больше 200", at_evaluate=True)

    def test_pattern_and_mirror_errors(self):
        base = plate() + side_hole()
        pc = {"op": "pattern_circular", "ops": ["h"], "count": 4}
        self.assert_error([pc], "не из чего")
        self.assert_error(base + [{k: v for k, v in pc.items() if k != "ops"}], "ops")
        self.assert_error(base + [dict(pc, ops=[])], "непустым списком")
        self.assert_error(base + [dict(pc, ops="h")], "непустым списком")
        self.assert_error(base + [dict(pc, ops=["nope"])], "не является id операции")
        self.assert_error(base + [dict(pc, ops=["h", "h"])], "повторы")
        self.assert_error(plate() + [pc] + side_hole(), "объявленным раньше")
        self.assert_error(base + [dict(pc, count=1)], "меньше 2")
        self.assert_error(base + [dict(pc, count=201)], "больше допустимого 200")
        self.assert_error(base + [dict(pc, axis="ZX")], "OX, OY, OZ")
        self.assert_error(base + [dict(pc, angle=0)], "больше нуля")
        self.assert_error(base + [dict(pc, angle=361)], "больше допустимого 360")

        pl = {"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 3, "step": 10}
        self.assert_error(base + [{k: v for k, v in pl.items() if k != "axis"}], "axis")
        self.assert_error(base + [{k: v for k, v in pl.items() if k != "step"}], "step")
        self.assert_error(base + [dict(pl, count=0)], "меньше 1")
        self.assert_error(base + [dict(pl, step=0)], "не может быть нулевым", at_evaluate=True)
        self.assert_error(base + [dict(pl, axis2="OY")], "тремя полями")
        self.assert_error(base + [dict(pl, axis="OX", axis2="OX", count2=2, step2=10)],
                          "должна отличаться")
        self.assert_error(base + [dict(pl, axis2="OY", count2=2, step2=0)], "не может быть нулевым", at_evaluate=True)
        self.assert_error(base + [dict(pl, count=15, axis2="OY", count2=15, step2=10)],
                          "экземпляров 225", at_evaluate=True)
        self.assert_error(base + [dict(pl, count=1)], "экземпляров 1", at_evaluate=True)

        mirror = {"op": "mirror", "ops": ["h"], "plane": "YOZ"}
        self.assert_error([mirror], "не из чего")
        self.assert_error(base + [{k: v for k, v in mirror.items() if k != "plane"}], "plane")
        self.assert_error(base + [dict(mirror, plane="XYZ")], "plane 'XYZ'")
        self.assert_error(base + [dict(mirror, ops=["nope"])], "не является id операции")

    def test_shell_sweep_loft_and_offset_errors(self):
        sh = {"op": "shell", "thickness": 2, "open": {"max": "z"}}
        self.assert_error([sh], "не из чего")
        self.assert_error(plate() + [{k: v for k, v in sh.items() if k != "thickness"}], "thickness")
        self.assert_error(plate() + [dict(sh, thickness=0)], "больше нуля")
        self.assert_error(plate() + [{k: v for k, v in sh.items() if k != "open"}], "open")
        self.assert_error(plate() + [dict(sh, open={})], "open: грань")
        self.assert_error(plate() + [dict(sh, open=[])], "от 1 до 6")
        self.assert_error(plate() + [dict(sh, open=[{"max": "z"}] * 7)], "от 1 до 6")
        self.assert_error(plate() + [dict(sh, open={"max": "q"})], "open: грань")
        self.assert_error(plate() + [dict(sh, open={"max": "z", "min": "x"})], "open: грань")

        profile = {"op": "sketch", "id": "p", "plane": "XOY",
                   "shapes": [{"circle": {"x": 0, "y": 0, "r": 3}}]}
        path = {"op": "sketch", "id": "t", "plane": "XOZ",
                "shapes": [{"line": {"x1": 0, "y1": 0, "x2": 0, "y2": -20}}]}
        sw = {"op": "sweep", "sketch": "p", "path": "t"}
        self.assert_error([path, {k: v for k, v in sw.items() if k != "sketch"}], "sketch")
        self.assert_error([profile, {k: v for k, v in sw.items() if k != "path"}], "path")
        self.assert_error([profile, path, dict(sw, path="p")], "разные эскизы")
        self.assert_error([profile, path, dict(sw, path="nope")], "не объявлен раньше")
        self.assert_error([profile, path, dict(sw, cut=True)], "не из чего")
        self.assert_error([profile, path, dict(sw, cut="yes")], "true или false")

        loft = {"op": "loft", "sketches": ["a", "b"]}
        self.assert_error([profile, {"op": "loft"}], "sketches")
        self.assert_error([profile, path, dict(loft, sketches=[1, 2])], "от 2 до 20")
        self.assert_error([profile, path, dict(loft, sketches=["p"])], "от 2 до 20")
        self.assert_error([profile, path, dict(loft, sketches=[f"s{i}" for i in range(21)])], "от 2 до 20")
        self.assert_error([profile, path, dict(loft, sketches=["p", "p"])], "sketches")
        self.assert_error([profile, path, dict(loft, sketches=["p", "nope"])], "sketches")
        self.assert_error([profile, path, dict(loft, sketches=["p", "t"], cut=True)], "не из чего")
        self.assert_error([profile, path, dict(loft, sketches=["p", "t"], cut="yes")], "true или false")

        self.assert_error([{"op": "sketch", "id": "s", "plane": "XOY", "offset": [], "shapes": []}],
                          "ожидается число или выражение")

    def test_valid_sweep_cut_is_built_with_body(self):
        # Отдельная проверка: после тела sweep с cut=true допустим (ошибка выше была из-за отсутствия path).
        profile = {"op": "sketch", "id": "p", "plane": "XOY", "offset": 10,
                   "shapes": [{"circle": {"x": 0, "y": 0, "r": 4}}]}
        path = {"op": "sketch", "id": "t", "plane": "XOZ",
                "shapes": [{"line": {"x1": 0, "y1": 0, "x2": 0, "y2": -10}}]}
        self.build_ok(plate() + [profile, path, {"op": "sweep", "sketch": "p", "path": "t", "cut": True}],
                      BOX - PI * 16 * 10)


# --- стабильная запись ----------------------------------------------------------------------------

class CanonicalTests(unittest.TestCase):
    def test_round_trip_and_key_order_for_new_ops(self):
        data = recipe(
            {"op": "sketch", "shapes": [{"circle": {"y": 0, "x": 0, "r": 10}}], "offset": "t",
             "plane": "XOY", "id": "s"},
            {"op": "extrude", "depth": 10, "sketch": "s", "id": "e"},
            {"op": "hole", "thread": False, "countersink": {"diameter": 12}, "offset": 10,
             "diameter": 8, "plane": "XOY", "at": [[0, 0]], "id": "h"},
            {"op": "hole", "grid": {"cy": 0, "cx": 0, "dy": 10, "dx": 20, "ny": 2, "nx": 2},
             "counterbore": {"depth": 3, "diameter": 14}, "depth": 6, "diameter": 6,
             "offset": 10, "plane": "XOY"},
            {"op": "pattern_linear", "step2": 10, "count2": 2, "axis2": "OY", "step": 15,
             "count": 3, "axis": "OX", "ops": ["h"]},
            {"op": "shell", "open": [{"min": "x"}, {"max": "z"}], "thickness": 2},
            {"op": "sketch", "id": "p", "plane": "XOY", "shapes": [{"circle": {"x": 0, "y": 0, "r": 3}}]},
            {"op": "sketch", "id": "t", "plane": "XOZ",
             "shapes": [{"line": {"x1": 0, "y1": 0, "x2": 0, "y2": -20}}]},
            {"op": "sweep", "cut": False, "path": "t", "sketch": "p", "id": "w"},
            {"op": "loft", "cut": False, "sketches": ["p", "t"], "id": "l"},
        )
        text = to_text(parse(json.dumps(data, ensure_ascii=False)))
        again = to_text(parse(text))
        self.assertEqual(text, again)
        parsed = json.loads(text)
        self.assertEqual(list(parsed["ops"][2]),
                         ["op", "id", "plane", "offset", "diameter", "at", "countersink", "thread"])
        self.assertEqual(list(parsed["ops"][3]["grid"]), ["nx", "ny", "dx", "dy", "cx", "cy"])
        self.assertEqual(list(parsed["ops"][3]["counterbore"]), ["diameter", "depth"])
        self.assertEqual(list(parsed["ops"][4]),
                         ["op", "ops", "axis", "count", "step", "axis2", "count2", "step2"])
        self.assertEqual(parsed["ops"][5]["open"], [{"min": "x"}, {"max": "z"}])
        self.assertEqual(parsed["ops"][0]["offset"], "t")
        self.assertEqual(list(parsed["ops"][8]), ["op", "id", "sketch", "path", "cut"])


# --- построение на фейке --------------------------------------------------------------------------

class BuildTests(RecipeCase):
    def test_offset_plane_records_planes3d_and_builds(self):
        for offset, z0, z1, direction, plane_code in (
                (10, 10, 14, True, C.o3d_planeXOY), (-10, -10, -6, False, C.o3d_planeXOY)):
            ops = [{"op": "sketch", "id": "s", "plane": "XOY", "offset": offset,
                    "shapes": [{"circle": {"x": 0, "y": 0, "r": 10}}]},
                   {"op": "extrude", "sketch": "s", "depth": 4}]
            result, _ = self.build_ok(ops, PI * 100 * 4, (-10, -10, z0, 10, 10, z1))
            top = result.part.top
            self.assertEqual(len(top.Planes3D.items), 1)
            plane = top.Planes3D.items[0]
            self.assertEqual(plane.kind, "plane")
            self.assertEqual(plane.BasePlane, ("default-object", plane_code))
            self.assertEqual(plane.Offset, 10.0)
            self.assertIs(plane.Direction, direction)

        # Смещение вдоль нормали XOZ (+Y): эскиз и выдавливание сдвигаются на +Y.
        ops = [{"op": "sketch", "id": "s", "plane": "XOZ", "offset": 5,
                "shapes": [{"circle": {"x": 0, "y": 0, "r": 10}}]},
               {"op": "extrude", "sketch": "s", "depth": 4}]
        self.build_ok(ops, PI * 100 * 4, (-10, 5, -10, 10, 9, 10))

    def test_hole_through_and_circle(self):
        result, _ = self.build_ok(
            plate() + [{"op": "hole", "plane": "XOY", "diameter": 8,
                        "circle": {"count": 4, "radius": 20}}], BOX - 4 * BORE)
        # through без offset: вырез сквозной, без смещённых плоскостей
        self.assertEqual(result.part.top.Planes3D.items, [])

    def test_hole_through_at_with_offset(self):
        result, _ = self.build_ok(
            plate() + [{"op": "hole", "plane": "XOY", "offset": 10, "diameter": 8, "at": [[0, 0]]}],
            BOX - BORE)
        top = result.part.top
        self.assertEqual(len(top.Planes3D.items), 1)
        self.assertEqual(top.Planes3D.items[0].Offset, 10.0)
        self.assertTrue(top.Planes3D.items[0].Direction)

    def test_hole_counterbore(self):
        self.build_ok(
            plate() + [{"op": "hole", "plane": "XOY", "offset": 10, "diameter": 8, "at": [[0, 0]],
                        "depth": 6, "counterbore": {"diameter": 14, "depth": 3}}],
            BOX - PI * 16 * 6 - PI * (49 - 16) * 3)

    def test_hole_countersink_grid(self):
        result, _ = self.build_ok(
            plate() + [{"op": "hole", "plane": "XOY", "offset": 10, "diameter": 8,
                        "grid": {"nx": 2, "ny": 1, "dx": 30, "dy": 10},
                        "countersink": {"diameter": 12}}],
            BOX - 2 * (BORE + 2 * PI * (4 + 2 / 3) * 2))
        top = result.part.top
        # сетка nx=2 центрируется в (0, 0): центры отверстий x = ±15
        holes = sorted((x, y) for sketch in top.sketches for x, y, r in sketch.circles() if r == 4)
        self.assertEqual(holes, [(-15.0, 0.0), (15.0, 0.0)])
        self.assertEqual(len(top.Chamfers.items), 1)
        chamfer = top.Chamfers.items[0]
        self.assertEqual((chamfer.Distance1, chamfer.Distance2), (2.0, 2.0))
        edges = list(chamfer.BaseObjects)
        self.assertEqual(len(edges), 2)
        self.assertTrue(all(item.edge.raw == "hole" for item in edges))

    def test_pattern_circular_and_partial_angle(self):
        result, _ = self.build_ok(
            plate() + side_hole() + [{"op": "pattern_circular", "ops": ["h"], "count": 4}],
            BOX - 4 * BORE)
        top = result.part.top
        pattern, = top.FeaturePatterns.items
        self.assertEqual(pattern.kind, "pattern")
        self.assertEqual(pattern.args, (F.O3D_CIRCULAR_PATTERN,))
        self.assertEqual(tuple(pattern.Axis), ("default-object", C.o3d_axisOZ))
        self.assertEqual((pattern.Count1, pattern.Count2), (1, 4))
        self.assertEqual(pattern.Step2, 270.0)         # до последней копии: 3 шага по 90
        self.assertIn("Update", pattern.calls)
        self.assertEqual(pattern.InitialObjects.OperationResult, 2)

        result, _ = self.build_ok(
            plate() + side_hole() +
            [{"op": "pattern_circular", "ops": ["h"], "count": 3, "angle": 180, "axis": "OY"}],
            BOX - 3 * BORE)
        pattern = result.part.top.FeaturePatterns.items[0]
        self.assertEqual(tuple(pattern.Axis), ("default-object", C.o3d_axisOY))
        self.assertEqual(pattern.Step2, 180.0)         # от первой копии до последней
        self.assertEqual(pattern.Count2, 3)

    def test_pattern_linear_axes_second_direction_and_multiple_ops(self):
        result, _ = self.build_ok(
            plate() + side_hole() +
            [{"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 3, "step": 15}],
            BOX - 3 * BORE)
        pattern, = result.part.top.FeaturePatterns.items
        self.assertEqual(pattern.args, (F.O3D_LINEAR_PATTERN,))
        self.assertEqual(tuple(pattern.Axis1), ("default-object", C.o3d_axisOX))
        self.assertEqual((pattern.Count1, pattern.Step1, pattern.Direction1), (3, 15.0, True))
        self.assertIsNone(getattr(pattern, "Axis2", None))

        result, _ = self.build_ok(
            plate() + side_hole() +
            [{"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 2, "step": 40,
              "axis2": "OY", "count2": 2, "step2": 15}],
            BOX - 4 * BORE)
        pattern, = result.part.top.FeaturePatterns.items
        self.assertEqual(tuple(pattern.Axis2), ("default-object", C.o3d_axisOY))
        self.assertEqual((pattern.Count1, pattern.Step1), (2, 40.0))
        self.assertEqual((pattern.Count2, pattern.Step2, pattern.Direction2), (2, 15.0, True))

        result, _ = self.build_ok(
            plate() + side_hole() +
            [{"op": "pattern_linear", "ops": ["h"], "axis": "OY", "count": 2, "step": -10}],
            BOX - 2 * BORE)
        pattern, = result.part.top.FeaturePatterns.items
        self.assertEqual((pattern.Step1, pattern.Direction1), (10.0, False))

        ops = plate() + side_hole()
        ops.append({"op": "cut_extrude", "id": "h2", "sketch": "c", "direction": "both"})
        # вторая операция с тем же эскизом вырезает то же место: берём другой id эскиза
        ops.insert(-1, {"op": "sketch", "id": "c2", "plane": "XOY",
                        "shapes": [{"circle": {"x": 20, "y": 0, "r": 4}}]})
        ops[-1]["sketch"] = "c2"
        result, _ = self.build_ok(
            ops + [{"op": "pattern_linear", "ops": ["h", "h2"], "axis": "OY", "count": 2, "step": 10}],
            BOX - 4 * BORE)
        pattern = result.part.top.FeaturePatterns.items[0]
        self.assertEqual([item.OperationResult for item in pattern.InitialObjects], [2, 2])

    def test_mirror(self):
        result, _ = self.build_ok(
            plate() + side_hole() + [{"op": "mirror", "ops": ["h"], "plane": "YOZ"}],
            BOX - 2 * BORE)
        pattern, = result.part.top.FeaturePatterns.items
        self.assertEqual(pattern.args, (F.O3D_MIRROR,))
        self.assertEqual(tuple(pattern.Plane), ("default-object", C.o3d_planeYOZ))
        self.assertEqual(pattern.InitialObjects.OperationResult, 2)

    def test_shell_single_and_multiple_open_faces(self):
        result, _ = self.build_ok(
            plate() + [{"op": "shell", "thickness": 2, "open": {"max": "z"}}],
            BOX - 76 * 56 * 8)
        shell, = result.part.top.Shells.items
        self.assertEqual(shell.kind, "shell")
        self.assertEqual(shell.Thickness, 2.0)
        self.assertEqual(shell.ThinType, C.dtReverse)
        self.assertEqual(shell.DeletedFaces.normal, (0.0, 0.0, 1.0))
        self.assertEqual(shell.DeletedFaces.point[2], 10.0)
        self.assertIn("Update", shell.calls)

        result, _ = self.build_ok(
            plate() + [{"op": "shell", "thickness": 2, "open": [{"max": "z"}, {"min": "x"}]}],
            BOX - 78 * 56 * 8)
        shell, = result.part.top.Shells.items
        self.assertEqual({face.normal for face in shell.DeletedFaces},
                         {(0.0, 0.0, 1.0), (-1.0, 0.0, 0.0)})

    def test_sweep(self):
        profile = {"op": "sketch", "id": "p", "plane": "XOY",
                   "shapes": [{"circle": {"x": 0, "y": 0, "r": 3}}]}
        path = {"op": "sketch", "id": "t", "plane": "XOZ",
                "shapes": [{"line": {"x1": 0, "y1": 0, "x2": 0, "y2": -20}}]}
        result, _ = self.build_ok(
            [profile, path, {"op": "sweep", "sketch": "p", "path": "t", "id": "w"}],
            PI * 9 * 20)
        top = result.part.top
        sweep, = top.Evolutions.items
        self.assertEqual(sweep.kind, "evolution")
        self.assertEqual(sweep.args, (F.O3D_BASE_EVOLUTION_,))
        self.assertIs(sweep.Sketch, top.sketches[0])
        self.assertIs(sweep.Edges, top.sketches[1])
        self.assertEqual(sweep.SketchShiftType, 1)
        self.assertIn("Update", sweep.calls)

    def test_loft_add_and_cut(self):
        a = {"op": "sketch", "id": "a", "plane": "XOY",
             "shapes": [{"circle": {"x": 0, "y": 0, "r": 10}}]}
        b = {"op": "sketch", "id": "b", "plane": "XOY", "offset": 30,
             "shapes": [{"circle": {"x": 0, "y": 0, "r": 5}}]}
        result, _ = self.build_ok(
            [a, b, {"op": "loft", "sketches": ["a", "b"], "id": "l"}],
            PI * 30 / 3 * (100 + 25 + 50), (-10, -10, 0, 10, 10, 30))
        top = result.part.top
        loft, = top.Lofts.items
        self.assertEqual(loft.kind, "loft")
        self.assertEqual(loft.args, (F.O3D_BASE_LOFT,))
        self.assertEqual(len(loft.Sketchs), 2)
        self.assertIs(loft.Sketchs[0], top.sketches[0])
        self.assertIs(loft.Sketchs[1], top.sketches[1])
        self.assertEqual(len(top.Planes3D.items), 1)

        # Вырез по сечениям: два одинаковых круга в начале и конце плиты; усечённый объём = 10/3*3*pi*16.
        s1 = {"op": "sketch", "id": "c1", "plane": "XOY",
              "shapes": [{"circle": {"x": 0, "y": 0, "r": 4}}]}
        s2 = {"op": "sketch", "id": "c2", "plane": "XOY", "offset": 10,
              "shapes": [{"circle": {"x": 0, "y": 0, "r": 4}}]}
        result, _ = self.build_ok(
            plate() + [s1, s2, {"op": "loft", "sketches": ["c1", "c2"], "cut": True}],
            BOX - 160 * PI)
        loft = result.part.top.Lofts.items[0]
        self.assertEqual(loft.args, (F.O3D_CUT_LOFT,))

    def test_documents_are_closed_after_build(self):
        result, kompas = self.build_ok(
            plate() + [{"op": "hole", "plane": "XOY", "diameter": 8, "at": [[0, 0]]}], BOX - BORE)
        result.close()
        self.assertEqual(kompas.app7.Documents.Count, 0)

    def test_rib_triangle_on_plate(self):
        # XOZ: y эскиза это -Z; треугольник 40×20 над плитой, толщина ребра 4
        rib = {"op": "rib", "plane": "XOZ", "thickness": 4, "points": [[-20, -10], [20, -10], [-20, -30]]}
        self.build_ok(plate() + [rib], BOX + 0.5 * 40 * 20 * 4)

    def test_rib_errors(self):
        rib = {"op": "rib", "plane": "XOZ", "thickness": 4, "points": [[0, 0], [1, 0], [0, 1]]}
        self.assert_error([rib], "не из чего")
        self.assert_error(plate() + [dict(rib, points=[[0, 0], [1, 0]])], "points")
        self.assert_error(plate() + [dict(rib, thickness=0)], "thickness")
        self.assert_error(plate() + [{k: v for k, v in rib.items() if k != "points"}], "points")

    def test_sheet_body(self):
        sk = {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -30, "w": 80, "h": 60}}]}
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        result, _ = self.build_ok([sk, sheet], 80 * 60 * 2)
        body, = result.part.top.SheetMetalBodies.items
        self.assertEqual((body.Thickness, body.Radius), (2.0, 3.0))
        result, _ = self.build_ok([sk, dict(sheet, thickness=1.5)] , 80 * 60 * 1.5)
        self.assertEqual(result.part.top.SheetMetalBodies.items[0].Radius, 3.0)
        result, _ = self.build_ok([sk, {"op": "sheet", "sketch": "s", "thickness": 1.5}], 80 * 60 * 1.5)
        self.assertEqual(result.part.top.SheetMetalBodies.items[0].Radius, 1.5)

    def test_sheet_errors(self):
        sk = {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": 0, "y": 0, "w": 10, "h": 10}}]}
        self.assert_error([sk, {"op": "sheet", "sketch": "q", "thickness": 2}], "q")
        self.assert_error([sk, {"op": "sheet", "sketch": "s"}], "thickness")
        self.assert_error([sk, {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 0}], "radius")
        self.assert_error([sk, {"op": "extrude", "sketch": "s", "depth": 5},
                           {"op": "sheet", "sketch": "s", "thickness": 2}], "первой")

    def test_sheet_bend(self):
        sk = {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -30, "w": 80, "h": 60}}]}
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        bend = {"op": "sheet_bend", "edges": {"kind": "line", "at": {"x": 40}, "max": "z"}, "angle": 90, "length": 20,
                "radius": 3}
        flat = 80 * 60 * 2
        self.build_ok([sk, sheet, bend], flat + 60 * (2 * 20 + PI / 2 * (25 - 9) / 2))
        self.assert_error([sk, sheet, dict(bend, angle=200)], "angle")
        self.assert_error([bend], "не из чего")

    def test_sheet_line_bend(self):
        sk = {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -30, "w": 80, "h": 60}}]}
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        bend = {"op": "sheet_line_bend", "line": [[10, -30], [10, 30]], "fixed": [20, 0], "angle": 90, "radius": 3}
        volume = 9600 + PI / 2 * 60 * (8 - 3.8 * 2)
        result, _ = self.build_ok([sk, sheet, bend, {"op": "unfold"}], volume)
        self.assertEqual(result.flat_mm, (80.0, 60.0))
        made, = result.part.top.SheetMetalLineBends.items
        self.assertEqual((made.BendLeftSideFixed, made.Direction, made.Radius), (True, False, 3.0))
        result, _ = self.build_ok([sk, sheet, dict(bend, fixed=[0, 0], direction="down")], volume)
        made, = result.part.top.SheetMetalLineBends.items
        self.assertEqual((made.BendLeftSideFixed, made.Direction), (False, True))
        self.assert_error([sk, sheet, dict(bend, fixed=[10, 0])], "на самой линии", at_evaluate=True)
        self.assert_error([sk, sheet, dict(bend, angle=180)], "angle")
        self.assert_error([sk, sheet, dict(bend, line=[[10, 0], [10, 0]])], "совпадают", at_evaluate=True)
        self.assert_error([sk, sheet, {k: v for k, v in bend.items() if k != "fixed"}], "fixed")
        with self.assertRaisesRegex(RecipeError, "XOY"):
            build(recipe(dict(sk, plane="XOZ"), sheet, bend), make_fake_kompas())

    def test_unfold(self):
        sk = {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -30, "w": 80, "h": 60}}]}
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        bend = {"op": "sheet_bend", "edges": {"kind": "line", "at": {"x": 40}, "max": "z"}, "angle": 90, "length": 20,
                "radius": 3}
        result, _ = self.build_ok([sk, sheet, bend, {"op": "unfold"}],
                                  80 * 60 * 2 + 60 * (2 * 20 + PI / 2 * (25 - 9) / 2))
        self.assertEqual(result.flat_mm, (105.969, 60.0))       # 100 + (3 + 0,4*2)*pi/2
        params = result.part.top.SheetMetalBendUnfoldParameters
        self.assertFalse(params.Unfold)                         # деталь остаётся согнутой
        self.assertTrue(params.FixedFaces)
        self.assert_error([sk, sheet, {"op": "unfold"}, bend], "последняя")
        self.assert_error(plate() + [{"op": "unfold"}], "листовой")


if __name__ == "__main__":
    unittest.main()
