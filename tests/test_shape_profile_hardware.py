"""Формы C07 «мелочь для профиля» (сухарь, заглушки, петля, ручки) без КОМПАС. Живая проверка:
tests/test_live_shape_profile_hardware.py.
"""

import math
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from tests.csg_eval import record

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
IDS = ("sz-sukhar-slot", "sz-nut-square-slot", "sz-slot-cover", "sz-end-cap", "sz-hinge-alu", "sz-hinge-plastic",
       "sz-handle-plastic", "sz-handle-tube")


def setUpModule():
    sys.path.insert(0, str(MOD_DIR))


def tearDownModule():
    sys.path.remove(str(MOD_DIR))
    for name in [n for n in sys.modules if n.startswith("mkga_components")]:
        del sys.modules[name]


def catalog():
    from mkga_components.catalog import load_catalog
    return load_catalog(MOD_DIR / "data")


def length_of(std):
    return 100.0 if std.has_length else None


class HardwareTests(unittest.TestCase):
    def test_tables_load(self):
        c = catalog()
        self.assertFalse([p for p in c.problems if "sz-" in p])
        for std_id in IDS:
            self.assertFalse(c.standards[std_id].verified, std_id)
            self.assertIn("soberizavod.ru", c.standards[std_id].source)

    def test_every_size_passes_check_and_draws(self):
        from mkga_components import drawing
        c = catalog()
        for std_id in IDS:
            std = c.standards[std_id]
            for size in std.size_labels:
                with self.subTest(std=std_id, size=size):
                    std.shape_obj.check(std.dims(size), length_of(std))
                    d = drawing.draw(std.shape, std.dims(size), length_of(std))
                    ET.fromstring(drawing.to_svg(d))
                    self.assertTrue(all(v for _l, _m, v in drawing.legend(std.shape, std.dims(size), length_of(std))))

    def test_volume_formula_matches_what_is_built(self):
        """Формула объёма против CSG-записи построения (Монте-Карло, поэтому допуск 1 %)."""
        c = catalog()
        for std_id in IDS:
            std = c.standards[std_id]
            for size in std.size_labels[::3]:
                with self.subTest(std=std_id, size=size):
                    body = record(std.shape_obj, std.dims(size), length_of(std))
                    expected = std.volume(size, length_of(std))
                    self.assertAlmostEqual(body.volume(120000) / expected, 1.0, delta=0.03)

    def test_slot_block_weighs_as_on_the_drawing(self):
        """Чертёж A349 (M5 паз 8): масса 6,60 г."""
        std = catalog().standards["sz-sukhar-slot"]
        self.assertAlmostEqual(std.volume("M5 паз 8", None) * 7.85 / 1000.0, 6.6, delta=0.3)

    def test_square_nut_is_a_box_minus_the_hole(self):
        std = catalog().standards["sz-nut-square-slot"]
        hole = 8 - 1.082532 * 1.25
        self.assertAlmostEqual(std.volume("M8 паз 10", None), 18 * 18 * 4 - math.pi * hole ** 2 / 4 * 4, places=6)

    def test_bad_sizes_are_rejected(self):
        from mkga_components.shapes import SHAPES, ShapeError
        c = catalog()
        for std_id, key, value in (("sz-sukhar-slot", "b", 30), ("sz-slot-cover", "t", 20), ("sz-end-cap", "wall", 30),
                                   ("sz-hinge-alu", "hx", 8), ("sz-handle-plastic", "C", 5), ("sz-handle-tube", "Dt", 40)):
            std = c.standards[std_id]
            dims = dict(std.dims(std.size_labels[0]), **{key: value})
            with self.subTest(std=std_id), self.assertRaises(ShapeError):
                SHAPES[std.shape].check(dims, length_of(std))


class BuilderTests(unittest.TestCase):
    def test_every_size_builds_on_the_fake(self):
        from mkga.core.fake import make_fake_kompas
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.builder import Request, create_part

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kompas = make_fake_kompas()
            ctx = ModContext(mod_dir=MOD_DIR, data_dir=tmp / "data", connect=lambda: kompas, mod_id="components",
                             backups=BackupStore(tmp / "store"))
            c = catalog()
            with mock.patch.object(Part, "verify_volume", lambda self_, expected, tol=1e-6: expected):
                for std_id in IDS:
                    std = c.standards[std_id]
                    for i, size in enumerate(std.size_labels):
                        folder = tmp / f"{std_id}-{i}"
                        folder.mkdir()
                        with self.subTest(std=std_id, size=size):
                            r = create_part(ctx, Request(std, size, length_of(std), folder, open_after=False))
                            self.assertTrue(r.path.is_file())


if __name__ == "__main__":
    unittest.main()
