"""Живая проверка переменных модели из рецепта (A33): нужен запущенный КОМПАС и `MKGA_LIVE_KOMPAS=1`.

Деталь строится скрыто, ничего не сохраняется, документы человека не затрагиваются.
"""

from __future__ import annotations

import math
import os
import unittest

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"

RECIPE = {"schema": 1, "params": {"R": 10, "L": 20, "T": 4}, "variables": ["L", "T"],
          "ops": [{"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"circle": {"x": 0, "y": 0, "r": "R"}}]},
                  {"op": "extrude", "sketch": "s", "depth": "L"},
                  {"op": "sketch", "id": "s2", "plane": "XOY",
                   "shapes": [{"circle": {"x": 0, "y": 0, "r": 15}}]},
                  {"op": "extrude", "sketch": "s2", "depth": "T/2+1"}]}


@unittest.skipUnless(LIVE, "нужен живой КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveVariablesTests(unittest.TestCase):
    def test_variables_drive_model(self):
        from mkga.core import params3d
        from mkga.core.kompas import connect
        from mkga.core.recipe_build import build

        k = connect()
        with build(RECIPE, k) as result:
            self.assertEqual(result.variables, ("L", "T"))
            self.assertTrue(result.linked, "глубины не связаны с переменными")
            print("linked:", result.linked)

            def volume(length, tt):
                return math.pi * 100 * length + math.pi * 125 * (tt / 2 + 1)

            self.assertAlmostEqual(result.volume_mm3, volume(20, 4), delta=volume(20, 4) * 1e-6)
            params = params3d.read_params(result.part.top)
            for value in (30.0, 12.0):
                params3d.apply(params, [{"param": "L", "value": value}])
                params3d.rebuild(result.part.doc)
                self.assertEqual(params3d.broken_features(result.part.top), [])
                self.assertAlmostEqual(result.part.volume_mm3, volume(value, 4), delta=volume(value, 4) * 1e-6,
                                       msg=f"L={value}")
                params = params3d.read_params(result.part.top)

    def test_embodiments(self):
        from mkga.core.kompas import connect
        from mkga.core.recipe_build import build

        recipe = dict(RECIPE, embodiments=[{"name": "-01", "params": {"L": 30}},
                                           {"name": "-02", "params": {"L": 12, "T": 8}},
                                           {"name": "-03", "params": {"L": "L*2"}}])

        def volume(length, tt):
            return math.pi * 100 * length + math.pi * 125 * (tt / 2 + 1)

        k = connect()
        with build(recipe, k) as result:
            density = result.part.density
            expected = [(30, 4), (12, 8), (40, 4)]
            self.assertEqual(len(result.embodiments), 3)
            for item, (length, tt) in zip(result.embodiments, expected):
                want = volume(length, tt)
                print(item)
                self.assertAlmostEqual(item["volume_mm3"], want, delta=want * 1e-6, msg=item["name"])
                self.assertAlmostEqual(item["mass_g"], want * density / 1000, delta=want * density / 1000 * 1e-5)
            self.assertAlmostEqual(result.part.volume_mm3, volume(20, 4), delta=volume(20, 4) * 1e-6)


if __name__ == "__main__":
    unittest.main()
