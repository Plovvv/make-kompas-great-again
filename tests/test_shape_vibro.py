"""Формы C07: виброопоры C378-C385 (shape_vibro) и опора A954 с рёбрами (shape_swivel_ribbed), без КОМПАС."""

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = ROOT / "mods" / "components"
sys.path.insert(0, str(MOD_DIR))

from mkga_components import drawing, shapes  # noqa: E402
from mkga_components.catalog import load_catalog  # noqa: E402
from tests.csg_eval import record  # noqa: E402

IDS = ("soberizavod-vibro-mount", "soberizavod-swivel-foot-ribbed")
# высота и полная высота по чертежам производителя: то, что на них проставлено
DRAWING = {"C378": (43, 115), "C382": (24, 68), "C384": (30, 146)}


class VibroShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog(MOD_DIR / "data")

    def each(self):
        for std_id in IDS:
            std = self.catalog.standards[std_id]
            for size in std.size_labels:
                yield std, size, std.sizes[size]

    def test_tables_load_without_problems(self):
        self.assertEqual([p for p in self.catalog.problems if any(i in str(p) for i in IDS)], [])
        self.assertEqual(len(self.catalog.standards[IDS[0]].size_labels), 8)

    def test_every_size_builds_and_draws(self):
        for std, size, dims in self.each():
            with self.subTest(size=size):
                std.shape_obj.check(dims, None)
                body = record(std.shape_obj, dims)
                self.assertTrue(body.ops and body.threads)
                drawing.draw(std.shape, dims, None)
                drawing.legend(std.shape, dims, None)

    def test_heights_match_the_drawings(self):
        for std, size, dims in self.each():
            for article, (h, total) in DRAWING.items():
                if article in size:
                    self.assertEqual((dims["H"], dims["L"]), (h, total))
            top = max(record(std.shape_obj, dims).bbox()[1][1], 0.0)
            self.assertAlmostEqual(top, dims["L"], delta=0.2, msg=size)

    def test_volume_matches_an_independent_count(self):
        for std, size, dims in self.each():
            if not any(a in size for a in ("C382", "C384", "A954")):
                continue
            with self.subTest(size=size):
                expected = std.shape_obj.volume(dims, None)
                counted = record(std.shape_obj, dims).volume(150_000, seed=7)
                self.assertAlmostEqual(counted / expected, 1.0, delta=0.02)

    def test_changed_dimension_is_refused(self):
        for std, size, dims in self.each():
            with self.subTest(size=size):
                with self.assertRaises(shapes.ShapeError):
                    std.shape_obj.check(dict(dims, L=dims["L"] + 5), None)

    def test_square_head_area(self):
        from mkga_components.shape_vibro import _head_area
        self.assertAlmostEqual(_head_area(10, 10), 100.0)
        step = 0.005
        inside = sum(min(5.0, math.sqrt(6.36 ** 2 - x * x)) * step for x in (step * (i + 0.5) for i in range(1000)))
        self.assertAlmostEqual(_head_area(10, 6.36), 4 * inside, places=3)


if __name__ == "__main__":
    unittest.main()
