"""Общие виды (изометрия): есть у всех деталей, кроме простого крепежа, и не отстали от 3D-построения."""
import json
import sys
import unittest
from pathlib import Path

from tools import render_iso

sys.path.insert(0, str(render_iso.MOD_DIR))

from mkga import png  # noqa: E402
from mkga_components import layout, pictures  # noqa: E402
from mkga_components.catalog import load_catalog  # noqa: E402

CATALOG = load_catalog(render_iso.MOD_DIR / "data")
INDEX = json.loads(render_iso.INDEX.read_text(encoding="utf-8"))


class GeneralViewTests(unittest.TestCase):
    def test_every_part_but_plain_fasteners_has_a_current_picture(self):
        for std in CATALOG.standards.values():
            with self.subTest(std.id):
                if std.shape in render_iso.PLAIN:
                    self.assertNotIn(std.id, INDEX)
                    continue
                size, dims, length = render_iso.representative(std)
                body = render_iso.body_of(std.shape_obj, dims, length)
                self.assertEqual(INDEX.get(std.id), render_iso.signature(body),
                                 f"картинка устарела: python tools/render_iso.py {std.id}")
                data = (pictures.FOLDER / f"{std.id}.png").read_bytes()
                png.check_supported(png.read_header(data))

    def test_no_orphan_pictures(self):
        self.assertEqual(sorted(INDEX), sorted(p.stem for p in pictures.FOLDER.glob("*.png")))

    def test_picture_fits_its_place_and_drawing_gets_the_rest(self):
        picture = pictures.picture_for(CATALOG.standards, CATALOG.standards["din-315"])
        for width, height, unit in ((320, 240, 1.0), (440, 320, 1.0), (880, 640, 2.0), (900, 300, 1.0)):
            for side, area, (left, top, right, bottom) in pictures.places(width, height, unit):
                w, h = picture.size_for(right - left, bottom - top)
                self.assertTrue(w <= right - left and h <= bottom - top + 1, (side, w, h))
                self.assertTrue(left >= area[0] if side == "справа" else top >= area[1])

    def test_own_standard_borrows_the_picture_of_the_same_shape(self):
        from dataclasses import replace

        own = replace(CATALOG.standards["din-315"], id="my-wing-nut")
        self.assertEqual(pictures.picture_for(CATALOG.standards, own).path.name, "din-315.png")
        self.assertIsNone(pictures.picture_for(CATALOG.standards, CATALOG.standards["din-912"]))


if __name__ == "__main__":
    unittest.main()
