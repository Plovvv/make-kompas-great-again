"""Тесты форм зубчатых шайб DIN 6797, DIN 6798 A/J без КОМПАС.

Проверяются таблицы, формула объёма (сверка с независимым Монте-Карло через tests/csg_eval.py), чертёж и сборка на
фейковом КОМПАСе. Живая проверка: tests/test_live_shape_washer_tooth.py.
"""

import math
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
DATA = MOD_DIR / "data"

STD_SHAPES = (("din-6797", "washer_tooth_ext"), ("din-6798-a", "washer_tooth_ser"), ("din-6798-j", "washer_tooth_int"))


def setUpModule():
    sys.path.insert(0, str(MOD_DIR))


def tearDownModule():
    sys.path.remove(str(MOD_DIR))
    for name in [n for n in sys.modules if n.startswith("mkga_components")]:
        del sys.modules[name]


def catalog():
    from mkga_components.catalog import load_catalog
    return load_catalog(DATA)


def make_ctx(tmp: Path):
    from mkga.core.fake import make_fake_kompas
    from mkga.core.safe_io import BackupStore
    from mkga.runner import ModContext
    kompas = make_fake_kompas()
    ctx = ModContext(mod_dir=MOD_DIR, data_dir=tmp / "data", connect=lambda: kompas, mod_id="components",
                     backups=BackupStore(tmp / "store"))
    return ctx, kompas


def offered(std):
    for size in std.size_labels:
        for length in (std.lengths_for(size) or [None]):
            yield size, length


class ToothWasherCatalogTests(unittest.TestCase):
    def test_catalog_loads_the_standards_without_problems(self):
        c = catalog()
        self.assertFalse([p for p in c.problems if any(x in p for x in ("din-6797", "din-6798"))])
        for std_id, shape_id in STD_SHAPES:
            std = c.standards[std_id]
            with self.subTest(standard=std_id):
                self.assertEqual((std.category, std.subcategory, std.section, std.shape),
                                 ("washers", "lock", "standard", shape_id))
                self.assertEqual(std.kind_name, "Шайба")
                self.assertFalse(std.verified)
                self.assertTrue(std.source.strip())
                self.assertTrue(std.notes.strip())

    def test_every_offered_size_passes_check(self):
        for std_id, _shape in STD_SHAPES:
            std = catalog().standards[std_id]
            for size, length in offered(std):
                with self.subTest(standard=std_id, size=size):
                    std.shape_obj.check(std.dims(size), length)
                    self.assertGreater(std.shape_obj.volume(std.dims(size), length), 0)

    def test_volume_matches_monte_carlo_of_the_recorded_build(self):
        from tests.csg_eval import record
        for std_id, _shape in STD_SHAPES:
            std = catalog().standards[std_id]
            for size in (std.size_labels[0], std.size_labels[-1]):
                dims = std.dims(size)
                with self.subTest(standard=std_id, size=size):
                    expected = std.shape_obj.volume(dims, None)
                    got = record(std.shape_obj, dims).volume(200_000, seed=11)
                    self.assertAlmostEqual(got, expected, delta=expected * 0.012)

    def test_check_rejects_impossible_sizes(self):
        from mkga_components.shapes import ShapeError
        for std_id, _shape in STD_SHAPES:
            std = catalog().standards[std_id]
            dims = std.dims(std.size_labels[0])
            for bad in (dict(dims, d2=dims["d1"]), dict(dims, d2=dims["d1"] - 1), dict(dims, h=0), dict(dims, d1=0)):
                with self.subTest(standard=std_id, dims=bad), self.assertRaises(ShapeError):
                    std.shape_obj.check(bad, None)

    def test_drawing_and_legend_work_for_every_size(self):
        from mkga_components import drawing
        for std_id, _shape in STD_SHAPES:
            std = catalog().standards[std_id]
            for size, length in offered(std):
                with self.subTest(standard=std_id, size=size):
                    d = drawing.draw(std.shape, std.dims(size), length)
                    self.assertTrue(d.prims)
                    self.assertTrue(d.width > 0 and d.height > 0)
                    self.assertTrue(all(math.isfinite(v) for v in d.bounds))
                    ET.fromstring(drawing.to_svg(d))
                    rows = drawing.legend(std.shape, std.dims(size), length)
                    self.assertEqual([row[0] for row in rows], ["d1", "d2", "h"])
                    self.assertTrue(all(value for _letter, _meaning, value in rows))


class ToothWasherBuilderTests(unittest.TestCase):
    def setUp(self):
        from mkga.core.model3d import Part
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.folder = self.tmp / "parts"
        self.folder.mkdir()
        self.ctx, self.kompas = make_ctx(self.tmp)
        for name in ("verify_volume", "verify_planar_area"):
            patcher = mock.patch.object(Part, name, lambda self_, expected, tol=1e-6: expected)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        self.c = catalog()

    def test_every_offered_size_builds_on_the_fake(self):
        from mkga_components.builder import Request, create_part
        for std_id, _shape in STD_SHAPES:
            std = self.c.standards[std_id]
            for size, length in offered(std):
                with self.subTest(standard=std_id, size=size, length=length):
                    r = create_part(self.ctx, Request(std, size, length, self.folder, open_after=False))
                    self.assertTrue(r.path.is_file())
                    self.assertGreater(r.expected_mm3, 0)

    def test_names_properties_and_no_threads(self):
        from mkga.core.model3d import Part
        from mkga_components.builder import Request, create_part
        seen = {}
        original_close = Part.close

        def spy(self_):
            seen["doc"] = self_.doc
            seen["threads"] = [s for s in self_.top.created if s.kind == "thread"]
            original_close(self_)

        with mock.patch.object(Part, "close", spy):
            r = create_part(self.ctx, Request(self.c.standards["din-6797"], "M8", None, self.folder, open_after=False))
        self.assertEqual(r.path.name, "Шайба DIN 6797 - M8.m3d")
        self.assertEqual(r.title.replace("\xa0", " "), "Шайба стопорная зубчатая с наружными зубьями DIN 6797 - M8")
        doc = seen["doc"]
        self.assertEqual(doc.properties[5], r.title)
        self.assertEqual(doc.properties[14], "Стандартное изделие")
        self.assertEqual(doc.spec_sections, [25])
        self.assertEqual(seen["threads"], [])


if __name__ == "__main__":
    unittest.main()
