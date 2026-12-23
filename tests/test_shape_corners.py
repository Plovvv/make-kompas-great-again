"""Угловые соединители СОБЕРИЗАВОД (C07): таблицы, объём, чертёж и создание на фейковом КОМПАСе."""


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
DATA_FILES = ("sob-corner-cast.json", "sob-corner-inner.json", "sob-corner-cube.json", "bracket-sheet-50.json")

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
        shutil.copyfile(DATA_DIR / name, builtin / "standards" / name)
    return load_catalog(builtin)


class CornerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.catalog = make_catalog(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def rows(self):
        for name in DATA_FILES:
            std = self.catalog.standards[name[:-5]]
            for size in std.size_labels:
                yield std, size

    def test_tables_load_and_every_row_passes_the_shape_check(self):
        self.assertFalse(getattr(self.catalog, "problems", []))
        for std, size in self.rows():
            with self.subTest(standard=std.id, size=size):
                self.assertTrue(std.source)
                std.shape_obj.check(std.dims(size), None)

    def test_volume_matches_monte_carlo_of_the_recorded_build(self):
        from tests.csg_eval import record
        for std, size in self.rows():
            if std.id == "bracket-sheet-50":
                continue
            with self.subTest(standard=std.id, size=size):
                expected = std.shape_obj.volume(std.dims(size), None)
                got = record(std.shape_obj, std.dims(size)).volume(100_000, seed=11)
                self.assertAlmostEqual(got, expected, delta=expected * 0.02)

    def test_impossible_dimensions_are_rejected_in_russian(self):
        from mkga_components.shapes import ShapeError
        cases = {"sob-corner-cast": ({"w": 40}, {"x1": 1}, {"h": 20}),
                 "sob-corner-inner": ({"d": 30}, {"xa": 1}, {"xh": 100}),
                 "sob-corner-cube": ({"h": 10}, {"u": 37}, {"d": 20})}
        for std_id, changes in cases.items():
            std = self.catalog.standards[std_id]
            dims = std.dims(std.size_labels[0])
            for change in changes:
                with self.subTest(standard=std_id, change=change), self.assertRaisesRegex(ShapeError, "[а-яА-Я]"):
                    std.shape_obj.check({**dims, **change}, None)

    def test_drawings_and_legends_work_for_every_row(self):
        from mkga_components import drawing
        for std, size in self.rows():
            dims = std.dims(size)
            with self.subTest(standard=std.id, size=size):
                d = drawing.draw(std.shape, dims, None)
                self.assertTrue(d.prims and d.width > 0 and d.height > 0)
                ET.fromstring(drawing.to_svg(d))
                rows = drawing.legend(std.shape, dims, None)
                self.assertTrue(rows and all(len(meaning) <= 28 for _letter, meaning, _value in rows))


class CornerBuilderTests(unittest.TestCase):
    def setUp(self):
        from mkga.core.fake import make_fake_kompas
        from mkga.core.model3d import Part
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        kompas = make_fake_kompas()
        self.ctx = ModContext(mod_dir=MOD_DIR, data_dir=tmp / "data", connect=lambda: kompas, mod_id="components",
                              backups=BackupStore(tmp / "store"))
        self.catalog = make_catalog(tmp)
        self.folder = tmp / "parts"
        self.folder.mkdir()
        patcher = mock.patch.object(Part, "verify_volume", lambda self_, expected, tol=1e-6: expected)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_row_of_every_table_builds_on_the_fake(self):
        from mkga_components.builder import Request, create_part
        for name in DATA_FILES:
            std = self.catalog.standards[name[:-5]]
            size = std.size_labels[0]
            folder = self.folder / std.id
            folder.mkdir()
            with self.subTest(standard=std.id, size=size):
                r = create_part(self.ctx, Request(std, size, None, folder, open_after=False))
                self.assertTrue(r.path.is_file())
                names = std.names(size, variant=std.variant_names[0] if std.variants else None)
                self.assertEqual(r.path.name, names.file_stem + ".m3d")
                self.assertEqual(r.title, names.title)
                self.assertAlmostEqual(r.expected_mm3, std.shape_obj.volume(std.dims(size), None))


if __name__ == "__main__":
    unittest.main()
