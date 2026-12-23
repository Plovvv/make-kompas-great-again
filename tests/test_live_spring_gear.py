"""ЖИВАЯ проверка: пружина и зубчатое колесо рецептом, правка размеров готовой детали (16.12.2026).

    $env:MKGA_LIVE_KOMPAS = "1"; python -m unittest tests.test_live_spring_gear -v

Пропускается без MKGA_LIVE_KOMPAS=1. Нужен запущенный КОМПАС (проверялось на ОТДЕЛЬНОМ экземпляре, не на
рабочем). Детали строятся в скрытых документах; файлы пишутся только во временную папку теста через сессию
отката; число открытых документов до и после одинаково. Ожидания считаются по формулам, а не берутся из
`expect`: пружина V = pi*d^2/4 * pi*D*n, колесо V = (площадь контура `gear.area`) * b.
"""

import json
import math
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"
ROOT = Path(__file__).resolve().parent.parent


def spring(D=20.0, d=2.0, p=5.0, n=6.0, hand="right"):
    return {"schema": 1, "name": "Пружина", "params": {"D": D, "d": d, "p": p, "n": n},
            "ops": [{"op": "spring", "diameter": "D", "wire": "d", "pitch": "p", "turns": "n", "hand": hand}]}


def wheel(z=24, m=2.0, b=15.0, bore=12.0):
    shapes = [{"gear": {"z": z, "module": m}}]
    if bore:
        shapes.append({"circle": {"x": 0, "y": 0, "r": bore / 2}})
    return {"schema": 1, "name": "Колесо", "ops": [
        {"op": "sketch", "id": "w", "plane": "XOY", "shapes": shapes},
        {"op": "extrude", "sketch": "w", "depth": b}]}


@unittest.skipUnless(LIVE, "живая проверка: задайте MKGA_LIVE_KOMPAS=1 и запустите КОМПАС")
class LiveSpringGearTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga.core.kompas import connect
        cls.k = connect()

    def setUp(self):
        self.count = self.k.app7.Documents.Count
        self.tmp = Path(tempfile.mkdtemp(prefix="mkga-live-spring-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(self.k.app7.Documents.Count, self.count)   # тест не оставил документов

    def build(self, recipe):
        from mkga.core.recipe import parse
        from mkga.core.recipe_build import build
        return build(parse(json.dumps(recipe)), self.k)

    def test_spring_volume_and_bbox(self):
        for D, d, p, n, hand in ((20, 2, 5, 6, "right"), (20, 2, 5, 6.5, "left"), (30, 4, 4.2, 10, "right")):
            with self.subTest(D=D, d=d, p=p, n=n, hand=hand), self.build(spring(D, d, p, n, hand)) as result:
                expected = math.pi * d ** 2 / 4 * math.pi * D * n
                self.assertAlmostEqual(result.volume_mm3 / expected, 1.0, delta=1e-9)
                box = result.bbox_mm
                for got, want in zip(box, (-(D + d) / 2, -(D + d) / 2, -d / 2, (D + d) / 2, (D + d) / 2, n * p + d / 2)):
                    self.assertAlmostEqual(got, want, delta=0.02)

    def test_gear_volume_speed_and_tip_radius(self):
        from mkga.core import gear
        for z, m, b, bore in ((24, 2.0, 15.0, 12.0), (41, 6.0, 34.0, 0.0), (120, 1.0, 10.0, 20.0)):
            with self.subTest(z=z, m=m):
                started = time.monotonic()
                with self.build(wheel(z, m, b, bore)) as result:
                    seconds = time.monotonic() - started
                    expected = (gear.area(z, m) - math.pi * bore ** 2 / 4) * b
                    self.assertAlmostEqual(result.volume_mm3 / expected, 1.0, delta=1e-9)
                    self.assertAlmostEqual(result.bbox_mm[3], gear.radii(z, m)["ra"], delta=0.01)
                    self.assertLess(seconds, 10.0)

    def test_edit_params_of_saved_part(self):
        from mkga.core import params3d
        from mkga.core.safe_io import BackupStore
        store = BackupStore(self.tmp / "backups")
        src = self.tmp / "Пружина.m3d"
        with self.build(spring()) as result:
            session = store.begin("test", "пружина")
            result.part.save_as(session, src)
            session.commit()
        params = params3d.read_part_params(self.k, src)
        turns = [p for p in params if p.scope == "feature" and p.note.startswith("Число витков") and p.editable]
        self.assertTrue(turns, [p.as_dict() for p in params])
        out = self.tmp / "out.m3d"
        session = store.begin("test", "правка")
        edited = params3d.edit_part_params(self.k, src, [{"param": turns[0].key, "value": 8}], session, out)
        session.commit()
        self.assertAlmostEqual(edited.volume_after / (math.pi * math.pi * 20 * 8), 1.0, delta=1e-9)
        self.assertTrue(out.exists())
        # Плохое значение: элементы не строятся, ничего не сохраняется.
        bad = self.tmp / "bad.m3d"
        with self.assertRaises(params3d.ParamError):
            params3d.edit_part_params(self.k, src, [{"param": turns[0].key, "value": -1}],
                                      store.begin("test", "плохо"), bad)
        self.assertFalse(bad.exists())

    def test_edit_width_of_large_gear(self):
        """Крупное колесо (z=120): правка ширины сохранённой детали, объём сходится (PR 54, не проверялось живьём)."""
        from mkga.core import gear, params3d
        from mkga.core.safe_io import BackupStore
        z, m, b = 120, 1.0, 10.0
        recipe = wheel(z, m, b, 20.0)
        recipe["params"] = {"b": b}
        recipe["ops"][1]["depth"] = "b"
        store = BackupStore(self.tmp / "backups")
        src = self.tmp / "Колесо.m3d"
        with self.build(recipe) as result:
            session = store.begin("test", "колесо")
            result.part.save_as(session, src)
            session.commit()
        params = params3d.read_part_params(self.k, src)
        width = [p for p in params if p.editable and p.scope in ("feature", "part")]
        self.assertTrue(width, [p.as_dict() for p in params])
        out = self.tmp / "out.m3d"
        session = store.begin("test", "правка")
        started = time.monotonic()
        edited = params3d.edit_part_params(self.k, src, [{"param": width[0].key, "value": 14}], session, out)
        session.commit()
        self.assertLess(time.monotonic() - started, 20.0)
        expected = (gear.area(z, m) - math.pi * 20.0 ** 2 / 4) * 14
        self.assertAlmostEqual(edited.volume_after / expected, 1.0, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
