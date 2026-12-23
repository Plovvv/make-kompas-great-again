"""A33: переменные модели из рецепта (на фейковом КОМПАС)."""

import math
import unittest

from mkga.core import com_iface, params3d
from mkga.core.expr import RecipeError
from mkga.core.fake import make_fake_kompas
from mkga.core.recipe import evaluate, validate
from mkga.core.recipe_build import build
from mkga.core.variables import linkable_expression


def recipe(**extra):
    base = {"schema": 1, "params": {"R": 10, "L": 20, "t": 2},
            "ops": [{"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"circle": {"x": 0, "y": 0, "r": "R"}}]},
                    {"op": "extrude", "sketch": "s", "depth": "L"}]}
    base.update(extra)
    return base


class LinkableExpressionTest(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(linkable_expression("L", ["L"], {}), "L")
        self.assertEqual(linkable_expression("L/2+t", ["L"], {"t": 3}), "L/2+3.0")
        self.assertIsNone(linkable_expression("sqrt(L)", ["L"], {}))
        self.assertIsNone(linkable_expression("L**2", ["L"], {}))
        self.assertIsNone(linkable_expression("5", ["L"], {}))
        self.assertIsNone(linkable_expression(20, ["L"], {}))


class RecipeFormatTest(unittest.TestCase):
    def test_valid(self):
        data = evaluate(recipe(variables=["L"], embodiments=[{"name": "-01", "params": {"L": "L*2"}}]))
        self.assertEqual(data["variables"], ["L"])
        self.assertEqual(data["embodiments"], [{"name": "-01", "params": {"L": 40.0}}])

    def test_errors(self):
        bad = [recipe(variables=["nope"]), recipe(variables="L"), recipe(variables=["L", "L"]),
               recipe(variables=["L"], embodiments=[{"name": "a", "params": {"R": 1}}]),
               recipe(variables=["L"], embodiments=[{"name": "a", "params": {"L": 1}}, {"name": "a", "params": {"L": 2}}]),
               recipe(variables=["L"], embodiments=[{"name": "a", "params": {}}]),
               recipe(variables=["L"], embodiments=[{"name": "a", "params": {"L": 1}, "x": 1}])]
        for item in bad:
            with self.assertRaises(RecipeError, msg=str(item)):
                validate(item)


class BuildTest(unittest.TestCase):
    def test_variables_linked(self):
        k = make_fake_kompas()
        with build(recipe(variables=["L", "R"]), k) as result:
            self.assertEqual(result.variables, ("L", "R"))
            self.assertEqual(result.linked, ("операция 2: depth = L",))
            top = result.part.top
            by_name = {p.name: p for p in params3d.read_params(top)}
            self.assertTrue(by_name["L"].external)
            self.assertAlmostEqual(result.volume_mm3, math.pi * 100 * 20, delta=1)
            # человек меняет L в КОМПАС: глубина следует за ней
            params3d.apply(list(by_name.values()), [{"param": "L", "value": 30}])
            params3d.rebuild(result.part.doc)
            self.assertAlmostEqual(result.part.volume_mm3, math.pi * 100 * 30, delta=1)

    def test_without_variables_unchanged(self):
        with build(recipe(), make_fake_kompas()) as result:
            self.assertEqual(result.variables, ())
            self.assertEqual(result.linked, ())


if __name__ == "__main__":
    unittest.main()


class EmbodimentsBuildTest(unittest.TestCase):
    def test_embodiments_measured(self):
        r = recipe(variables=["L"], embodiments=[{"name": "-01", "params": {"L": 30}},
                                                 {"name": "-02", "params": {"L": "L/2"}}])
        with build(r, make_fake_kompas()) as result:
            vol = [e["volume_mm3"] for e in result.embodiments]
            self.assertAlmostEqual(vol[0], math.pi * 100 * 30, delta=1)
            self.assertAlmostEqual(vol[1], math.pi * 100 * 10, delta=1)
            self.assertEqual([e["name"] for e in result.embodiments], ["-01", "-02"])
            self.assertAlmostEqual(result.part.volume_mm3, math.pi * 100 * 20, delta=1)   # основное вернулось
            self.assertEqual(com_iface.get(result.part.doc, "IEmbodimentsManager", "EmbodimentCount"), 3)
            self.assertEqual(com_iface.get(result.part.doc, "IEmbodimentsManager", "CurrentEmbodimentIndex"), 0)

    def test_without_embodiments(self):
        with build(recipe(variables=["L"]), make_fake_kompas()) as result:
            self.assertEqual(result.embodiments, ())
