"""Контур зубчатого колеса (`mkga.core.gear`) и фигура `gear` рецепта; КОМПАС не нужен."""

from __future__ import annotations

import json
import math
import unittest

from mkga.core import gear
from mkga.core.recipe import RecipeError, evaluate, parse, to_text, validate
from mkga.core.recipe_build import build
from tests.test_recipe import fake_for_build


def _shoelace(points):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1])) / 2


def _self_intersects(points) -> bool:
    """Есть ли пересечение несоседних рёбер (с допуском: коллинеарные рёбра через центр не в счёт)."""
    n = len(points)

    def orient(p, q, r):
        value = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(value) < 1e-9 else (1 if value > 0 else -1)

    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = points[j], points[(j + 1) % n]
            if orient(a, b, c) * orient(a, b, d) < 0 and orient(c, d, a) * orient(c, d, b) < 0:
                return True
    return False


def gear_recipe(z=24, m=2, b=20):
    return {
        "schema": 1, "name": f"Колесо z={z} m={m}",
        "params": {"z": z, "m": m, "b": b},
        "ops": [{"op": "sketch", "id": "g", "plane": "XOY", "shapes": [{"gear": {"z": "z", "module": "m"}}]},
                {"op": "extrude", "sketch": "g", "depth": "b"}],
        "expect": {"volume_mm3": "gear_area(z, m)*b", "volume_tol": 1e-6},
    }


class OutlineTests(unittest.TestCase):
    def test_radii(self):
        r = gear.radii(20, 2)
        self.assertAlmostEqual(r["r"], 20)
        self.assertAlmostEqual(r["ra"], 22)
        self.assertAlmostEqual(r["rf"], 17.5)
        self.assertAlmostEqual(r["rb"], 20 * math.cos(math.radians(20)))
        self.assertAlmostEqual(gear.radii(20, 2, shift=0.5)["ra"], 23)

    def test_outline_is_simple_and_counter_clockwise(self):
        for z, m, x in ((7, 1, 0), (12, 1, 0), (17, 2, 0), (24, 2, 0.4), (41, 6, 0), (60, 0.5, -0.3)):
            with self.subTest(z=z, x=x):
                points = gear.outline(z, m, shift=x)
                self.assertFalse(_self_intersects(points))
                self.assertGreater(_shoelace(points), 0)

    def test_radii_bound_the_outline(self):
        z, m = 30, 3
        rad = gear.radii(z, m)
        dist = [math.hypot(x, y) for x, y in gear.outline(z, m)]
        self.assertAlmostEqual(max(dist), rad["ra"], places=9)
        self.assertAlmostEqual(min(dist), rad["rf"], places=9)

    def test_first_tooth_axis_and_centre(self):
        z, m = 20, 2
        points = gear.outline(z, m, cx=5, cy=-3, angle_deg=90)
        top = max(points, key=lambda p: p[1])
        self.assertAlmostEqual(top[0], 5, places=9)          # вершина зуба на оси, повёрнутой на 90°
        self.assertAlmostEqual(top[1], -3 + gear.radii(z, m)["ra"], places=9)

    def test_area_matches_outline_and_is_between_circles(self):
        for z in (8, 24, 100):
            with self.subTest(z=z):
                rad = gear.radii(z, 1.5)
                area = gear.area(z, 1.5)
                self.assertAlmostEqual(area, _shoelace(gear.outline(z, 1.5)), places=6)
                self.assertGreater(area, math.pi * rad["rf"] ** 2)
                self.assertLess(area, math.pi * rad["ra"] ** 2)
                # зубья и впадины делят кольцо примерно пополам: площадь близка к кругу делительного радиуса
                self.assertAlmostEqual(area / (math.pi * rad["r"] ** 2), 1, delta=0.08)

    def test_tooth_thickness_on_pitch_circle(self):
        z, m = 30, 2
        points = gear.outline(z, m)
        # хорда толщины зуба на делительной окружности ≈ π·m/2 (без смещения)
        r = gear.radii(z, m)["r"]
        flank = [p for p in points[: len(points) // z] if p[1] < 0]           # правая сторона первого зуба
        below = max((p for p in flank if math.hypot(*p) <= r), key=lambda p: math.hypot(*p))
        above = min((p for p in flank if math.hypot(*p) >= r), key=lambda p: math.hypot(*p))
        t = (r - math.hypot(*below)) / (math.hypot(*above) - math.hypot(*below))
        y = below[1] + t * (above[1] - below[1])
        self.assertAlmostEqual(-2 * y, math.pi * m / 2, delta=0.02)

    def test_errors(self):
        with self.assertRaises(gear.GearError):
            gear.outline(5, 1)
        with self.assertRaises(gear.GearError):
            gear.outline(24.5, 1)
        with self.assertRaises(gear.GearError):
            gear.outline(24, 0)
        with self.assertRaises(gear.GearError):
            gear.outline(6, 1, shift=1.0)            # заострённый зуб


class RecipeGearTests(unittest.TestCase):
    def test_validate_and_evaluate_defaults(self):
        data = evaluate(validate(gear_recipe()))
        shape = data["ops"][0]["shapes"][0]["gear"]
        self.assertEqual(shape, {"z": 24, "module": 2.0, "cx": 0.0, "cy": 0.0, "pressure_angle": 20.0,
                                 "shift": 0.0, "angle_deg": 0.0})
        self.assertAlmostEqual(data["expect"]["volume_mm3"], gear.area(24, 2) * 20)

    def test_round_trip_text(self):
        recipe = parse(json.dumps(gear_recipe()))
        self.assertEqual(parse(to_text(recipe)), recipe)

    def test_bad_fields(self):
        cases = {
            "z дробное": {"z": 24.5, "module": 2},
            "z мало": {"z": 3, "module": 2},
            "нет модуля": {"z": 24},
            "неизвестное поле": {"z": 24, "module": 2, "teeth": 3},
            "угол профиля": {"z": 24, "module": 2, "pressure_angle": 45},
            "заострён": {"z": 6, "module": 1, "shift": 1},
        }
        for title, body in cases.items():
            with self.subTest(title=title):
                recipe = gear_recipe()
                recipe["ops"][0]["shapes"] = [{"gear": body}]
                recipe.pop("expect")
                with self.assertRaises(RecipeError):
                    evaluate(validate(recipe))

    def test_build_on_fake(self):
        k, documents = fake_for_build()
        with build(parse(json.dumps(gear_recipe(z=24, m=2, b=20))), k) as result:
            self.assertAlmostEqual(result.volume_mm3, gear.area(24, 2) * 20, places=3)
            self.assertAlmostEqual(result.bbox_mm[3], 26, places=6)      # вершина первого зуба на +X: ra = 26
        self.assertEqual(documents[0].saved_to, [])


if __name__ == "__main__":
    unittest.main()
