"""A31: простая деталь из STEP в рецепт. КОМПАС не нужен.

Образцы `tests/data/a31/*.step` сделаны нами в Open CASCADE (не из чужих файлов). Ожидаемые объёмы посчитаны
самим Open CASCADE, независимо от разбора MKGA; положение рецептов тогда же сверено по центру масс и инерции.
"""

import math
import tempfile
import unittest
from pathlib import Path

from mkga.core import step_recipe
from mkga.core.fake import make_fake_kompas
from mkga.core.recipe import parse, to_text
from mkga.core.recipe_build import build
from mkga.core.stepfile import StepError, read_solid
from mkga.mcp.tools import ToolEnv, all_tools, call_tool

DATA = Path(__file__).parent / "data" / "a31"

#: имя -> (объём Open CASCADE, мм³; способ; операции без эскизов; габарит)
GOOD = {
    "plate": (29145.926, "выдавливание вдоль Z", ["extrude"] + ["cut_extrude"] * 4, (-40, -25, 0, 40, 25, 8)),
    "angle": (24727.726, "выдавливание вдоль Z", ["extrude", "cut_extrude", "cut_extrude"], (0, 0, 0, 50, 40, 60)),
    "shaft": (31707.047, "вращение вокруг OZ", ["revolve"], (-15, -15, 0, 15, 15, 75)),
    "flange": (50927.311, "вращение вокруг OX", ["revolve", "cut_extrude"], (0, -40, -40, 24, 40, 40)),
    "half_ring": (None, "выдавливание вдоль Z", ["extrude"], None),
    "rounded_end": (None, "выдавливание вдоль Z", ["extrude", "cut_extrude"], (0, -10, 0, 40, 10, 8)),
    "tube_holes": (22085.841, "выдавливание вдоль Z", ["extrude"] + ["cut_extrude"] * 5,
                   (0, 0, 0, 40, 20, 100)),
    # скругления и фаски на рёбрах призмы
    "filleted_box": (5917.227, "выдавливание вдоль Z", ["extrude", "fillet"], None),
    "box_fillet_top": (46974.926, "выдавливание вдоль Z", ["extrude", "fillet"], (0, 0, 0, 60, 40, 20)),
    "box_fillet_all": (46437.569, "выдавливание вдоль Z", ["extrude", "fillet"], (0, 0, 0, 60, 40, 20)),
    "box_chamfer_all": (45984.0, "выдавливание вдоль Z", ["extrude", "chamfer"], (0, 0, 0, 60, 40, 20)),
    "rounded_plate_top_fillet": (39241.633, "выдавливание вдоль Z", ["extrude", "fillet"], None),
    "slot_chamfer": (39541.333, "выдавливание вдоль Y", ["extrude", "chamfer"], None),
    "plate_countersink": (38351.449, "выдавливание вдоль Z", ["extrude", "cut_extrude", "chamfer"], None),
    "boss_fillet_both": (44498.564, "выдавливание вдоль Z", ["extrude", "extrude", "fillet"], None),
    # конус сверла, торы и сферы, поперечные отверстия
    "blind_drill": (39356.544, "выдавливание вдоль Y", ["extrude", "cut_extrude", "loft"], (0, 0, 0, 50, 40, 20)),
    "shaft_groove": (33242.295, "вращение вокруг OZ", ["revolve"], None),
    "shaft_dome": (8377.58, "вращение вокруг OZ", ["revolve"], (-10, -10, 0, 10, 10, 30)),
    "cross_drilled_shaft": (12007.259, "вращение вокруг OZ", ["revolve", "cut_extrude"], None),
    "shaft_cross_two": (38643.847, "вращение вокруг OZ", ["revolve", "cut_extrude", "cut_extrude"], None),
    "tube_cross_wall": (26972.265, "вращение вокруг OZ", ["revolve", "cut_extrude"], None),
    # скосы с неравными катетами
    "bevel_two": (45040.0, "выдавливание вдоль Y", ["extrude", "cut_extrude"], (0, 0, 0, 60, 40, 20)),
    "bevel_roof": (45141.333, "выдавливание вдоль Z", ["extrude"] + ["cut_extrude"] * 4, (0, 0, 0, 60, 40, 20)),
    "bevel_holes": (43655.398, "выдавливание вдоль Z", ["extrude"] + ["cut_extrude"] * 3, (0, 0, 0, 60, 40, 20)),
    "gusset": (17840.0, "выдавливание вдоль Y", ["extrude", "cut_extrude"], (0, 0, 0, 60, 40, 25)),
    "two_gussets": (27418.628, "выдавливание вдоль Y", ["extrude"] * 4 + ["cut_extrude"], (0, 0, 0, 60, 60, 25)),
    "bevel_fillet": (46045.487, "выдавливание вдоль Y", ["extrude", "cut_extrude", "fillet"], (0, 0, 0, 60, 40, 20)),
    # глухие отверстия поперёк вала и в стенке трубы
    "blind_cross_hole": (41664.282, "вращение вокруг OZ", ["revolve", "cut_extrude"], (-15, -15, 0, 15, 15, 60)),
    "blind_cross_shallow": (41878.320, "вращение вокруг OZ", ["revolve", "cut_extrude"], None),
    "blind_cross_drill": (41724.543, "вращение вокруг OZ", ["revolve", "cut_extrude", "loft"], None),
    "blind_cross_offset": (41678.949, "вращение вокруг OZ", ["revolve", "cut_extrude", "cut_extrude"], None),
    "tube_blind_wall": (56201.861, "вращение вокруг OZ", ["revolve", "cut_extrude"], None),
}


def kompas_fake():
    made = make_fake_kompas()
    return made[0] if isinstance(made, tuple) else made


class RecognizeTests(unittest.TestCase):
    def test_samples(self):
        for name, (volume, method, ops, box) in GOOD.items():
            with self.subTest(name):
                result = step_recipe.convert(DATA / f"{name}.step")
                self.assertEqual(result.method, method)
                self.assertEqual([op["op"] for op in result.recipe["ops"] if op["op"] != "sketch"], ops)
                if volume is not None:
                    self.assertAlmostEqual(result.volume_mm3, volume, delta=0.1)     # кривые в OCC приближённые
                if box is not None:
                    for got, want in zip(result.bbox_mm, box):
                        self.assertAlmostEqual(got, want, places=4)
                self.assertEqual(to_text(parse(to_text(result.recipe))), to_text(result.recipe))

    def test_half_ring_volume(self):
        result = step_recipe.convert(DATA / "half_ring.step")
        self.assertAlmostEqual(result.volume_mm3, math.pi * (20 ** 2 - 10 ** 2) * 10 / 2, delta=1e-3)

    def test_build_on_fake(self):
        """Построение сверяет `expect`. Фейк не считает контуры из дуг с отрезками, поэтому только эти."""
        for name in ("plate", "shaft", "flange", "tube_holes"):
            with self.subTest(name):
                recipe = step_recipe.convert(DATA / f"{name}.step").recipe
                with build(recipe, kompas_fake()) as built:
                    self.assertGreater(built.volume_mm3, 0)

    def test_refusals(self):
        with self.assertRaisesRegex(StepError, "кривые рёбра"):
            step_recipe.convert(DATA / "oblique_hole.step")

    def test_blend_selectors(self):
        """Скругления разных рёбер идут одной операцией, чтобы углы сошлись."""
        ops = step_recipe.convert(DATA / "box_fillet_top.step").recipe["ops"]
        self.assertEqual(ops[-1]["radius"], 5)
        self.assertEqual(len(ops[-1]["edges"]["any"]), 4)

    def test_units(self):
        """Единицы файла переводятся в миллиметры."""
        text = (DATA / "shaft.step").read_text(encoding="latin-1")
        self.assertIn(".MILLI.,.METRE.", text)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shaft_cm.stp"
            path.write_text(text.replace(".MILLI.,.METRE.", ".CENTI.,.METRE."), encoding="latin-1")
            self.assertAlmostEqual(step_recipe.convert(path).volume_mm3, 31707047.0, delta=10)

    def test_broken_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.step"
            good = (DATA / "plate.step").read_text(encoding="latin-1")
            for text in ("", "не STEP", good[: len(good) // 2], good.replace("MANIFOLD_SOLID_BREP", "OTHER"),
                         good.replace("PLANE(", "OTHER_SURFACE(")):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(StepError):
                    read_solid(path)
            with self.assertRaises(StepError):
                read_solid(Path(folder) / "x.m3d")


class ToolTests(unittest.TestCase):
    def call(self, path):
        with tempfile.TemporaryDirectory() as folder:
            def no_kompas():
                raise AssertionError("КОМПАС этому инструменту не нужен")

            env = ToolEnv(kompas=no_kompas, work_dir=Path(folder) / "work", output_dir=Path(folder) / "out",
                          log=lambda _text: None)
            return call_tool(env, all_tools(), "step_to_recipe", {"path": str(path)})

    def test_recipe_returned(self):
        text = self.call(DATA / "plate.step").text()
        self.assertIn("выдавливание вдоль Z", text)
        self.assertIn('"cut_extrude"', text)

    def test_refusal_says_no_import(self):
        text = self.call(DATA / "oblique_hole.step").text()
        self.assertIn("не получается", text)
        self.assertIn("импортом", text)

    def test_bad_path(self):
        self.assertIn("полный путь", self.call("plate.step").text())


if __name__ == "__main__":
    unittest.main()
