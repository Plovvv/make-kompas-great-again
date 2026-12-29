"""Живая проверка A31: рецепты из STEP строятся в КОМПАС, объём и габарит совпадают с файлом.

Только новые скрытые документы, на диск ничего не пишется (кроме своей временной папки во втором тесте).
Запуск: MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_step -v
"""

import os
import unittest
from pathlib import Path

from mkga.core import step_recipe
from mkga.core.kompas import connect
from mkga.core.recipe_build import build

DATA = Path(__file__).parent / "data" / "a31"
GOOD = ("plate", "angle", "shaft", "flange", "half_ring", "rounded_end", "tube_holes", "filleted_box",
        "box_fillet_top", "box_fillet_all", "box_chamfer_all", "rounded_plate_top_fillet", "slot_chamfer",
        "plate_countersink", "boss_fillet_both", "blind_drill", "shaft_groove", "shaft_dome", "cross_drilled_shaft",
        "shaft_cross_two", "tube_cross_wall", "bevel_two", "bevel_roof", "bevel_holes", "gusset", "two_gussets", "bevel_fillet",
        "blind_cross_hole",
        "blind_cross_shallow", "blind_cross_drill", "blind_cross_offset", "tube_blind_wall")


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS") == "1", "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveStepTest(unittest.TestCase):
    def test_samples_build(self):
        kompas = connect()
        for name in GOOD:
            with self.subTest(name):
                result = step_recipe.convert(DATA / f"{name}.step")
                with build(result.recipe, kompas) as built:     # build сам сверяет expect: объём и габарит
                    print(f"{name}: {result.method}, файл {result.volume_mm3:.3f}, КОМПАС {built.volume_mm3:.3f}")


if __name__ == "__main__":
    unittest.main()
