"""Формы C07 (shape_motion): втулки, муфты на винтах, двойной ролик, пластина кареток, и таблицы к ним. Без КОМПАС."""

import math
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
DATA_FILES = ("soberizavod-spacer.json", "soberizavod-thread-bushing.json", "soberizavod-idler.json",
              "soberizavod-coupling-clamp.json", "soberizavod-coupling-spiral.json", "soberizavod-coupling-rigid.json",
              "roller-double.json", "roller-plate.json")
NEW_SHAPES = ("sleeve", "thread_bushing", "coupling_setscrew", "roller_double", "roller_plate")


def setUpModule():
    sys.path.insert(0, str(MOD_DIR))


def tearDownModule():
    sys.path.remove(str(MOD_DIR))
    for name in [n for n in sys.modules if n.startswith("mkga_components")]:
        del sys.modules[name]


def make_catalog(tmp: Path):
    from mkga_components.catalog import load_catalog
    builtin = tmp / "builtin"
    (builtin / "standards").mkdir(parents=True)
    shutil.copyfile(MOD_DIR / "data" / "categories.json", builtin / "categories.json")
    for name in DATA_FILES:
        shutil.copyfile(MOD_DIR / "data" / "standards" / name, builtin / "standards" / name)
    return load_catalog(builtin)


class MotionPartsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.catalog = make_catalog(Path(cls._tmp.name))
        cls.standards = [cls.catalog.standards[name[:-5]] for name in DATA_FILES]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_tables_load_and_every_row_passes_the_shape_check(self):
        self.assertFalse(self.catalog.problems)
        for std in self.standards:
            self.assertFalse(std.verified)
            self.assertTrue(std.source)
            for size in std.size_labels:
                with self.subTest(standard=std.id, size=size):
                    std.shape_obj.check(std.dims(size), None)
                    self.assertGreater(std.shape_obj.volume(std.dims(size), None), 0.0)

    def test_every_table_label_in_the_whole_catalog_is_accepted_as_is(self):
        # метки с запятой («6,35/8», «30х30 D7,2») не должны превращаться в «нет типоразмера»
        from mkga_components.catalog import load_catalog
        for std in load_catalog(MOD_DIR / "data").standards.values():
            for size in std.size_labels:
                self.assertEqual(std.accepts_size(size), size, std.id)

    def test_volume_matches_monte_carlo_of_the_recorded_build(self):
        from tests.csg_eval import record
        for std in self.standards:
            if std.shape_obj.id not in NEW_SHAPES:
                continue
            size = std.size_labels[0]
            with self.subTest(standard=std.id, size=size):
                expected = std.shape_obj.volume(std.dims(size), None)
                got = record(std.shape_obj, std.dims(size)).volume(300_000, seed=11)
                self.assertAlmostEqual(got, expected, delta=expected * 0.015)

    def test_plain_ring_and_plate_volumes_by_elementary_formulas(self):
        from mkga_components.shapes import SHAPES
        ring = {"d": 6.0, "D": 10.0, "L": 8.0}
        self.assertAlmostEqual(SHAPES["sleeve"].volume(ring, None), math.pi * (25 - 9) * 8, places=6)
        plate = {"a": 40.0, "b": 30.0, "t": 3.0, "h1x": 0.0, "h1y": 0.0, "h1d": 5.0}
        self.assertAlmostEqual(SHAPES["roller_plate"].volume(plate, None), (1200 - math.pi * 6.25) * 3, delta=0.01)

    def test_invalid_dimensions_are_rejected_in_russian(self):
        from mkga_components.shapes import SHAPES, ShapeError
        bad = {
            "sleeve": {"d": 10.0, "D": 8.0, "L": 5.0},
            "thread_bushing": {"d": 8.0, "p": 1.25, "D": 8.2, "P": 1.5, "L": 15.0, "sw": 2.0, "sd": 4.0},
            "coupling_setscrew": {"D": 14.0, "L": 25.0, "d1": 13.0, "d2": 13.0},
            "roller_double": {"D": 24.0, "W": 11.0, "c": 6.0, "db": 15.6, "dw": 14.0, "t": 2.0},
            "roller_plate": {"a": 40.0, "b": 30.0, "t": 3.0},
        }
        for shape, dims in bad.items():
            with self.subTest(shape=shape), self.assertRaisesRegex(ShapeError, "[а-яА-Я]"):
                SHAPES[shape].check(dims, None)

    def test_drawing_and_legend_for_every_size(self):
        from mkga_components import drawing
        for std in self.standards:
            for size in std.size_labels:
                with self.subTest(standard=std.id, size=size):
                    ET.fromstring(drawing.to_svg(drawing.draw(std.shape_obj.id, std.dims(size), None)))
                    self.assertTrue(drawing.legend(std.shape_obj.id, std.dims(size), None))

    def test_part_is_created_on_the_fake_kompas(self):
        from mkga.core import model3d
        from mkga.core.fake import make_fake_kompas
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components.builder import Request, create_part, plan
        tmp = Path(self._tmp.name)
        kompas = make_fake_kompas()
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=tmp / "data", connect=lambda: kompas, mod_id="components",
                         backups=BackupStore(tmp / "store"))
        with mock.patch.object(model3d.Part, "verify_volume", lambda self, expected, tol=1e-6: expected):
            for std in self.standards:
                size = std.size_labels[0]
                with self.subTest(standard=std.id):
                    req = Request(std, size, None, Path(tempfile.mkdtemp(dir=tmp)), open_after=False)
                    result = create_part(ctx, req)
                    self.assertEqual(result.path.name, f"{plan(req).file_stem}.m3d")
                    self.assertEqual(result.title, plan(req).title)


if __name__ == "__main__":
    unittest.main()
