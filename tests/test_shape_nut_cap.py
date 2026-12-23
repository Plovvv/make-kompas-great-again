"""Колпачковые гайки DIN 1587 и DIN 986: таблицы, объём, построение и чертёж."""

import math
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
DATA_DIR = MOD_DIR / "data" / "standards"
STANDARDS = ("din-1587", "din-986")


def setUpModule():
    sys.path.insert(0, str(MOD_DIR))


def tearDownModule():
    sys.path.remove(str(MOD_DIR))
    for name in [n for n in sys.modules if n.startswith("mkga_components")]:
        del sys.modules[name]


class NutCapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mkga_components.catalog import load_catalog
        cls._tmp = tempfile.TemporaryDirectory()
        data = Path(cls._tmp.name) / "data"
        (data / "standards").mkdir(parents=True)
        shutil.copyfile(MOD_DIR / "data" / "categories.json", data / "categories.json")
        for name in STANDARDS:
            shutil.copyfile(DATA_DIR / f"{name}.json", data / "standards" / f"{name}.json")
        cls.catalog = load_catalog(data)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def rows(self):
        for name in STANDARDS:
            std = self.catalog.standards[name]
            for size in std.size_labels:
                yield std, size, std.dims(size)

    def test_every_row_passes_the_check_and_keeps_total_height(self):
        from tests.csg_eval import record
        self.assertFalse(self.catalog.problems)
        for std, size, dims in self.rows():
            with self.subTest(standard=std.id, size=size):
                self.assertEqual(std.shape, "nut_cap")
                std.shape_obj.check(dims, None)
                lo, hi = record(std.shape_obj, dims).bbox()
                self.assertAlmostEqual(hi[1] - lo[1], dims["h"], places=6)

    def test_bore_is_blind_and_the_cap_is_closed(self):
        from mkga_components import shape_nut_cap as cap
        from tests.csg_eval import record
        for std, size, dims in self.rows():
            with self.subTest(standard=std.id, size=size):
                body = record(std.shape_obj, dims)
                bottom, top = -dims["m"] / 2.0, dims["h"] - dims["m"] / 2.0
                end = bottom + cap.bore_depth(dims)
                self.assertFalse(body.inside(0.01, bottom + 0.1, 0.01))
                self.assertFalse(body.inside(0.01, end - 0.05, 0.01))
                self.assertTrue(body.inside(0.01, end + 0.05, 0.01))
                self.assertTrue(body.inside(0.01, top - 0.05, 0.01))
                self.assertEqual(len(body.threads), 1)

    def test_volume_is_independent_hex_plus_hemisphere_minus_bore(self):
        # M10: h - m = dw/2, купол это ровно полусфера без пояска
        from mkga_components.shapes import hex_chamfer_volume, internal_minor_diameter
        std = self.catalog.standards["din-1587"]
        dims = std.dims("M10")
        bore = internal_minor_diameter(10, 1.5)
        expected = (math.sqrt(3) / 2 * 17 ** 2 * 10 + 2 / 3 * math.pi * 8 ** 3
                    - math.pi * bore ** 2 / 4 * (18 - (16 - bore) / 2) - hex_chamfer_volume(17, 16))
        self.assertAlmostEqual(std.shape_obj.volume(dims, None), expected, places=6)

    def test_volume_matches_monte_carlo_of_the_recorded_build(self):
        from tests.csg_eval import record
        for name, size in (("din-1587", "M8"), ("din-986", "M6")):
            std = self.catalog.standards[name]
            dims = std.dims(size)
            expected = std.shape_obj.volume(dims, None)
            got = record(std.shape_obj, dims).volume(300_000, seed=11)
            self.assertAlmostEqual(got, expected, delta=expected * 0.012)

    def test_bad_sizes_are_rejected(self):
        from mkga_components.shapes import ShapeError
        std = self.catalog.standards["din-1587"]
        dims = std.dims("M8")
        for change in ({"h": dims["m"]}, {"dw": dims["s"] + 1}, {"dw": 6.0}):
            with self.subTest(change=change), self.assertRaisesRegex(ShapeError, "[а-яА-Я]"):
                std.shape_obj.check({**dims, **change}, None)

    def test_drawings_and_legends_work_for_every_row(self):
        from mkga_components import drawing
        for std, size, dims in self.rows():
            with self.subTest(standard=std.id, size=size):
                d = drawing.draw(std.shape, dims, None)
                self.assertTrue(d.prims and d.width > 0 and d.height > 0 and all(math.isfinite(v) for v in d.bounds))
                ET.fromstring(drawing.to_svg(d))
                self.assertTrue(all(len(meaning) <= 28 for _, meaning, _ in drawing.legend(std.shape, dims, None)))

    def test_part_is_created_on_the_fake_kompas(self):
        from mkga.core.model3d import Part
        from mkga_components.builder import Request, create_part
        from tests.test_components import make_ctx
        root = Path(self._tmp.name) / "fake"
        folder = root / "parts"
        folder.mkdir(parents=True)
        ctx, _ = make_ctx(root)
        # на фейке нет расчёта массы и площади граней: подменяем только эти проверки
        with mock.patch.object(Part, "verify_volume", lambda self, expected, rel_tol=1e-6: expected), \
                mock.patch.object(Part, "verify_planar_area", lambda self, expected, rel_tol=1e-6: expected):
            for name in STANDARDS:
                std = self.catalog.standards[name]
                r = create_part(ctx, Request(std, "M8", None, folder, open_after=False))
                self.assertTrue(r.path.is_file())
                self.assertIn(std.number, r.path.name)

if __name__ == "__main__":
    unittest.main()
