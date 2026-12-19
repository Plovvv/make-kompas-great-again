"""Операция рецепта `spring` (витая пружина) и `Part.spring` на фейковом КОМПАС; КОМПАС не нужен."""

from __future__ import annotations

import json
import math
import unittest

from mkga.core.model3d import ModelError, Part
from mkga.core.recipe import RecipeError, evaluate, parse, to_text, validate
from mkga.core.recipe_build import build
from tests.test_recipe import fake_for_build


def spring_recipe(**op):
    body = {"op": "spring", "diameter": "D", "wire": "d", "pitch": "p", "turns": "n"}
    body.update(op)
    return {"schema": 1, "name": "Пружина", "params": {"D": 20, "d": 2, "p": 5, "n": 6}, "ops": [body],
            "expect": {"volume_mm3": "pi*d**2/4*pi*D*n", "volume_tol": 1e-9,
                       "bbox_mm": ["-(D+d)/2", "-(D+d)/2", "-d/2", "(D+d)/2", "(D+d)/2", "n*p+d/2"],
                       "bbox_tol_mm": 1e-6}}


class SpringRecipeTests(unittest.TestCase):
    def test_defaults_and_round_trip(self):
        data = evaluate(validate(spring_recipe()))
        self.assertEqual(data["ops"][0], {"op": "spring", "diameter": 20.0, "wire": 2.0, "pitch": 5.0,
                                          "turns": 6.0, "hand": "right"})
        recipe = parse(json.dumps(spring_recipe(hand="left")))
        self.assertEqual(parse(to_text(recipe)), recipe)

    def test_build_on_fake_matches_formula_and_live_value(self):
        k, documents = fake_for_build()
        with build(parse(json.dumps(spring_recipe())), k) as result:
            # 1184,3525 мм³: столько же дал живой КОМПАС v25 (16.12.2026) для D=20, d=2, p=5, n=6
            self.assertAlmostEqual(result.volume_mm3, 1184.3525281, places=6)
        self.assertEqual(documents[0].saved_to, [])

    def test_left_hand_and_fractional_turns(self):
        recipe = spring_recipe(hand="left")
        recipe["params"]["n"] = 6.5
        k, _documents = fake_for_build()
        with build(parse(json.dumps(recipe)), k) as result:
            self.assertAlmostEqual(result.volume_mm3, math.pi * math.pi * 20 * 6.5, places=6)
            spiral = result.part.top.spirals[0]
            self.assertFalse(spiral.TurnDirection)

    def test_bad_springs_are_refused_before_kompas(self):
        cases = {
            "шаг меньше проволоки": {"pitch": 1.5},
            "проволока толще диаметра": {"wire": 25},
            "ноль витков": {"turns": 0},
            "навивка": {"hand": "up"},
            "лишнее поле": {"length": 3},
        }
        for title, change in cases.items():
            with self.subTest(title=title), self.assertRaises(RecipeError):
                recipe = spring_recipe(**change)
                recipe.pop("expect")
                evaluate(validate(recipe))

    def test_spring_must_be_the_first_body(self):
        recipe = spring_recipe()
        recipe.pop("expect")
        recipe["ops"] = [{"op": "sketch", "id": "s", "plane": "XOY", "shapes": [{"circle": {"x": 0, "y": 0, "r": 3}}]},
                         {"op": "extrude", "sketch": "s", "depth": 2}] + recipe["ops"]
        with self.assertRaises(RecipeError):
            validate(recipe)

    def test_cut_after_spring_is_allowed(self):
        recipe = spring_recipe()
        recipe.pop("expect")
        recipe["ops"] += [{"op": "sketch", "id": "g", "plane": "XOY",
                           "shapes": [{"rect": {"x": -20, "y": -20, "w": 40, "h": 40}}]},
                          {"op": "cut_extrude", "sketch": "g", "depth": 1, "direction": "reverse"}]
        validate(recipe)

    def test_part_spring_checks(self):
        k, _ = fake_for_build()
        with Part.new(k) as part:
            for args in ((20, 2, 1, 6), (2, 2, 5, 6), (20, 2, 5, 0)):
                with self.subTest(args=args), self.assertRaises(ModelError):
                    part.spring(*args)
            part.spring(20, 2, 5, 6)
            with self.assertRaises(ModelError):
                part.spring(20, 2, 5, 6)              # второе тело пружиной не строится


if __name__ == "__main__":
    unittest.main()
