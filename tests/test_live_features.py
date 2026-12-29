"""Живая проверка операций A25 (отверстия, массивы, зеркало, оболочка, по траектории, по сечениям).

Запуск: MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_features -v (нужен запущенный КОМПАС).
Строит только скрытые документы, ничего не сохраняет. Объём каждой детали сверяется с расчётом.
"""

import math
import os
import tempfile
import unittest
from pathlib import Path

from mkga.core import com_iface, params3d
from mkga.core.inspect3d import read_bounds
from mkga.core.kompas import connect
from mkga.core.recipe_build import build
from mkga.core.safe_io import BackupStore

PI = math.pi
PLATE = [{"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -30, "w": 80, "h": 60}}]},
         {"op": "extrude", "sketch": "s", "depth": 10}]
BOX = 80 * 60 * 10
BORE = PI * 16 * 10                     # отверстие Ø8 насквозь
SIDE_HOLE = [{"op": "sketch", "id": "c", "plane": "XOY", "shapes": [{"circle": {"x": -20, "y": 0, "r": 4}}]},
             {"op": "cut_extrude", "id": "h", "sketch": "c", "direction": "both"}]


def circle(sketch_id, r, offset=0, plane="XOY"):
    op = {"op": "sketch", "id": sketch_id, "plane": plane, "shapes": [{"circle": {"x": 0, "y": 0, "r": r}}]}
    if offset:
        op["offset"] = offset
    return op


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS") == "1", "нужен живой КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveFeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kompas = connect()

    def check(self, ops, volume):
        recipe = {"schema": 1, "ops": ops, "expect": {"volume_mm3": volume, "volume_tol": 1e-6}}
        build(recipe, self.kompas).close()      # расхождение объёма даёт RecipeError

    def test_offset_plane_both_signs(self):
        for offset, z in ((10, (10, 15)), (-10, (-10, -5))):
            ops = [circle("a", 10, offset), {"op": "extrude", "sketch": "a", "depth": 5}]
            with build({"schema": 1, "ops": ops}, self.kompas) as result:
                self.assertAlmostEqual(result.bbox_mm[2], z[0], 3)
                self.assertAlmostEqual(result.bbox_mm[5], z[1], 3)

    def test_hole_through_and_counterbore(self):
        self.check(PLATE + [{"op": "hole", "plane": "XOY", "diameter": 8, "circle": {"count": 4, "radius": 20}}],
                   BOX - 4 * BORE)
        self.check(PLATE + [{"op": "hole", "plane": "XOY", "offset": 10, "diameter": 8, "at": [[0, 0]], "depth": 6,
                             "counterbore": {"diameter": 14, "depth": 3}}],
                   BOX - PI * 16 * 6 - PI * (49 - 16) * 3)

    def test_hole_countersink(self):
        self.check(PLATE + [{"op": "hole", "plane": "XOY", "offset": 10, "diameter": 8,
                             "grid": {"nx": 2, "ny": 1, "dx": 30, "dy": 10}, "countersink": {"diameter": 12}}],
                   BOX - 2 * (BORE + 2 * PI * (4 + 2 / 3) * 2))

    def test_rib(self):
        # XOZ: y эскиза это -Z; треугольное ребро 40×20, толщина 4, стоит на плите
        rib = {"op": "rib", "plane": "XOZ", "thickness": 4, "points": [[-20, -10], [20, -10], [-20, -30]]}
        self.check(PLATE + [rib], BOX + 0.5 * 40 * 20 * 4)
        self.check(PLATE + [dict(rib, offset=10, thickness=2)], BOX + 0.5 * 40 * 20 * 2)

    SHEET = {"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -30, "w": 80, "h": 60}}]}

    def test_sheet_body(self):
        for extra in ({"radius": 3}, {"radius": 2}, {}, {"radius": 1}):
            with self.subTest(extra=extra):
                self.check([self.SHEET, dict({"op": "sheet", "sketch": "s", "thickness": 2}, **extra)], 80 * 60 * 2)

    def test_sheet_bend(self):
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        for angle, up in ((90, "up"), (90, "down"), (45, "up"), (120, "up")):
            bend = {"op": "sheet_bend", "edges": {"kind": "line", "at": {"x": 40}, "max": "z"}, "angle": angle,
                    "length": 20, "radius": 3, "direction": up}
            with self.subTest(angle=angle, direction=up):
                self.check([self.SHEET, sheet, bend], 80 * 60 * 2 + 60 * (40 + math.radians(angle) * 8))

    def test_sheet_line_bend(self):
        """Обе стороны, оба направления и угол 45: объём по k=0,4, неподвижная сторона на месте, развёртка 80×60."""
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        for angle, up, fixed, line in ((90, "up", [30, 0], [[10, -30], [10, 30]]),
                                       (90, "down", [0, 0], [[10, -30], [10, 30]]),
                                       (90, "up", [0, 0], [[10, 30], [10, -30]]),
                                       (45, "down", [30, 0], [[10, 30], [10, -30]])):
            bend = {"op": "sheet_line_bend", "line": line, "fixed": fixed, "angle": angle, "radius": 3,
                    "direction": up}
            volume = 9600 + math.radians(angle) * 60 * (8 - 3.8 * 2)
            with self.subTest(angle=angle, direction=up, fixed=fixed, line=line):
                with build({"schema": 1, "ops": [self.SHEET, sheet, bend, {"op": "unfold"}],
                            "expect": {"volume_mm3": volume, "volume_tol": 1e-6}}, self.kompas) as result:
                    box = result.bbox_mm
                    self.assertAlmostEqual(box[3] if fixed[0] > 10 else box[0], 40 if fixed[0] > 10 else -40, 2)
                    self.assertGreater(box[5] if up == "up" else -box[2], 10)
                    self.assertEqual(result.flat_mm, (80.0, 60.0))

    def test_sheet_unfold_stays_in_saved_part(self):
        sheet = {"op": "sheet", "sketch": "s", "thickness": 2, "radius": 3}
        bend = {"op": "sheet_bend", "edges": {"kind": "line", "at": {"x": 40}, "max": "z"}, "angle": 90,
                "length": 20, "radius": 3}
        with build({"schema": 1, "ops": [self.SHEET, sheet, bend, {"op": "unfold"}]}, self.kompas) as result:
            self.assertAlmostEqual(result.flat_mm[0], 100 + (3 + 0.8) * PI / 2, 2)
            self.assertAlmostEqual(result.flat_mm[1], 60, 2)
            self.assertAlmostEqual(result.bbox_mm[3] - result.bbox_mm[0], 85, 2)     # осталась согнутой
            # параметры записаны в модель и переживают сохранение: сохранить во временную папку и открыть заново
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                session = BackupStore(Path(tmp) / "backups").begin("test", "развёртка")
                path = Path(tmp) / "unfold.m3d"
                result.part.save_as(session, path)
                session.commit()
                result.part.doc.RebuildDocument()      # иначе КОМПАС спросит «Сохранить?» при закрытии
                again = BackupStore(Path(tmp) / "backups").begin("test", "развёртка, повторно")
                result.part.save_as(again, path)       # одна сессия не пишет один файл дважды
                again.commit()
                result.close()
                with params3d._opened(self.kompas, path, read_only=True) as doc:
                    params = com_iface.get(doc.TopPart, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
                    self.assertTrue(params.IsCreated)
                    params.Unfold = True
                    bounds = read_bounds(doc.TopPart)
                    self.assertAlmostEqual(max(bounds[i + 3] - bounds[i] for i in range(3)), result.flat_mm[0], 2)
                    params.Unfold = False

    def test_pattern_circular(self):
        self.check(PLATE + SIDE_HOLE + [{"op": "pattern_circular", "ops": ["h"], "count": 4}], BOX - 4 * BORE)

    def check_places(self, pattern, expected):
        """Копии стоят там, где должны: поверх них режутся чуть меньшие отверстия в ожидаемых местах (объём они не
        меняют, только если копии на месте) и одно новое, чтобы операции было что резать. Одного объёма после
        массива мало: копии, собравшиеся в сектор, дают тот же объём."""
        probe = [{"circle": {"x": x, "y": y, "r": 3.9}} for x, y in expected] + [{"circle": {"x": 32, "y": 22, "r": 4}}]
        ops = PLATE + SIDE_HOLE + [pattern, {"op": "sketch", "id": "p", "plane": "XOY", "shapes": probe},
                                   {"op": "cut_extrude", "sketch": "p", "direction": "both"}]
        self.check(ops, BOX - (len(expected) + 1) * BORE)

    def test_pattern_circular_places(self):
        def ring(*degrees):
            return [(20 * math.cos(math.radians(a)), 20 * math.sin(math.radians(a))) for a in degrees]

        self.check_places({"op": "pattern_circular", "ops": ["h"], "count": 4}, ring(180, 270, 0, 90))
        self.check_places({"op": "pattern_circular", "ops": ["h"], "count": 6}, ring(180, 240, 300, 0, 60, 120))
        self.check_places({"op": "pattern_circular", "ops": ["h"], "count": 3, "angle": 180}, ring(180, 270, 0))

    def test_pattern_linear_places(self):
        self.check_places({"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 3, "step": 15},
                          [(-20, 0), (-5, 0), (10, 0)])
        self.check_places({"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 3, "step": 15,
                           "axis2": "OY", "count2": 2, "step2": -15},
                          [(x, y) for x in (-20, -5, 10) for y in (0, -15)])

    def test_pattern_linear(self):
        self.check(PLATE + SIDE_HOLE + [{"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 3, "step": 15}],
                   BOX - 3 * BORE)
        self.check(PLATE + SIDE_HOLE + [{"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 2, "step": 40,
                                         "axis2": "OY", "count2": 2, "step2": 15}], BOX - 4 * BORE)

    def test_pattern_directions(self):
        # неверное направление вывело бы копию за край пластины, и объём не сошёлся бы
        def hole(x, y):
            return [{"op": "sketch", "id": "c", "plane": "XOY", "shapes": [{"circle": {"x": x, "y": y, "r": 4}}]},
                    {"op": "cut_extrude", "id": "h", "sketch": "c", "direction": "both"}]

        self.check(PLATE + hole(30, 20) + [{"op": "pattern_linear", "ops": ["h"], "axis": "OX", "count": 2,
                                            "step": -15, "axis2": "OY", "count2": 2, "step2": -40}], BOX - 4 * BORE)
        low = [{"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"rect": {"x": -40, "y": -10, "w": 80, "h": 40}}]},
               {"op": "extrude", "sketch": "s", "depth": 10}]
        self.check(low + hole(20, 0) + [{"op": "pattern_circular", "ops": ["h"], "count": 2, "angle": 90}],
                   80 * 40 * 10 - 2 * BORE)

    def test_mirror(self):
        self.check(PLATE + SIDE_HOLE + [{"op": "mirror", "ops": ["h"], "plane": "YOZ"}], BOX - 2 * BORE)

    def test_shell(self):
        self.check(PLATE + [{"op": "shell", "thickness": 2, "open": {"max": "z"}}], BOX - 76 * 56 * 8)

    def test_sweep_and_loft_on_body(self):
        frustum = PI * 10 / 3 * (100 + 25 + 50)
        self.check(PLATE + [circle("a", 10), circle("b", 5, 10), {"op": "loft", "sketches": ["a", "b"], "cut": True}],
                   BOX - frustum)
        self.check(PLATE + [circle("a", 10, 10), circle("b", 5, 30), {"op": "loft", "sketches": ["a", "b"]}],
                   BOX + 2 * frustum)

        def path(y1, y2):
            return {"op": "sketch", "id": "t", "plane": "XOZ",
                    "shapes": [{"line": {"x1": 0, "y1": y1, "x2": 0, "y2": y2}}]}

        self.check(PLATE + [circle("p", 3), path(0, -10), {"op": "sweep", "sketch": "p", "path": "t", "cut": True}],
                   BOX - PI * 9 * 10)
        self.check(PLATE + [circle("p", 3, 10), path(-10, -30), {"op": "sweep", "sketch": "p", "path": "t"}],
                   BOX + PI * 9 * 20)

    def test_sweep(self):
        path = {"op": "sketch", "id": "t", "plane": "XOZ", "shapes": [{"line": {"x1": 0, "y1": 0, "x2": 0, "y2": -20}}]}
        self.check([circle("p", 3), path, {"op": "sweep", "sketch": "p", "path": "t"}], PI * 9 * 20)

    def test_loft(self):
        self.check([circle("a", 10), circle("b", 5, 30), {"op": "loft", "sketches": ["a", "b"]}],
                   PI * 30 / 3 * (100 + 25 + 50))


if __name__ == "__main__":
    unittest.main()
