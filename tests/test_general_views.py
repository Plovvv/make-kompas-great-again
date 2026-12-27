"""Общие виды (изометрия): есть у всех деталей, кроме простого крепежа, и не отстали от 3D-построения."""
import json
import sys
import unittest
from pathlib import Path

from tools import render_iso

sys.path.insert(0, str(render_iso.MOD_DIR))

from mkga import png  # noqa: E402
from mkga_components import pictures  # noqa: E402

INDEX = json.loads(render_iso.INDEX.read_text(encoding="utf-8"))
SIZES = json.loads(render_iso.SIZES.read_text(encoding="utf-8"))


class GeneralViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # тесты окна перезагружают модули мода: формы берутся из тех, что загружены сейчас
        import importlib

        importlib.import_module("mkga_components.drawing")
        cls.catalog = importlib.import_module("mkga_components.catalog").load_catalog(render_iso.MOD_DIR / "data")

    def test_every_part_but_plain_fasteners_has_a_current_picture(self):
        for std in self.catalog.standards.values():
            with self.subTest(std.id):
                if std.shape in render_iso.PLAIN:
                    self.assertNotIn(std.id, INDEX)
                    continue
                built = list(render_iso.bodies(std))
                self.assertEqual(INDEX.get(std.id), render_iso.stamp(built),
                                 f"картинка устарела: python tools/render_iso.py {std.id}")
                self.assertLessEqual(set(SIZES.get(std.id, {})), set(std.sizes))
                for size in std.sizes:
                    picture = pictures.picture_for(self.catalog.standards, std, size)
                    self.assertEqual(picture.path.name, render_iso.file_name(std.id, SIZES.get(std.id, {}).get(size, 0)))
                    png.check_supported(png.read_header(picture.path.read_bytes()))

    def test_no_orphan_pictures(self):
        used = {render_iso.file_name(i, n) for i in INDEX for n in {0, *SIZES.get(i, {}).values()}}
        self.assertEqual(sorted(used), sorted(p.name for p in pictures.FOLDER.glob("*.png")))

    def test_profile_sizes_of_different_shape_have_different_pictures(self):
        std = self.catalog.standards["profile-20"]
        paths = {s: pictures.picture_for(self.catalog.standards, std, s).path for s in ("20х20", "20х40", "20х40L")}
        self.assertEqual(len(set(paths.values())), 3, paths)

    def test_picture_fits_its_place_and_drawing_gets_the_rest(self):
        picture = pictures.picture_for(self.catalog.standards, self.catalog.standards["din-315"])
        for width, height, unit in ((320, 240, 1.0), (440, 320, 1.0), (880, 640, 2.0), (900, 300, 1.0)):
            for side, area, (left, top, right, bottom) in pictures.places(width, height, unit):
                w, h = picture.size_for(right - left, bottom - top)
                self.assertTrue(w <= right - left and h <= bottom - top + 1, (side, w, h))
                self.assertTrue(left >= area[0] if side == "справа" else top >= area[1])

    def test_own_standard_borrows_the_picture_of_the_same_shape(self):
        from dataclasses import replace

        own = replace(self.catalog.standards["din-315"], id="my-wing-nut")
        self.assertEqual(pictures.picture_for(self.catalog.standards, own).path.name, "din-315.png")
        self.assertIsNone(pictures.picture_for(self.catalog.standards, self.catalog.standards["din-912"]))


if __name__ == "__main__":
    unittest.main()
