"""Быстроразъёмы SMC KK130, мини-фитинги KJ и гребёнки KM13/KM16 без КОМПАС (C07).

Объём сверяется с Монте-Карло по записанным операциям построения (tests/csg_eval.py), а не формулой модуля.
Все строки таблиц проходят проверку формы и дают чертёж и легенду; по строке каждой таблицы деталь строится на
фейковом КОМПАС через builder.create_part.
"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MOD_DIR = Path(__file__).resolve().parent.parent / "mods" / "components"
DATA_DIR = MOD_DIR / "data" / "standards"
DATA_FILES = ("smc-kk130-plug-male.json", "smc-kk130-plug-female.json", "smc-kk130-socket-male.json",
              "smc-kk130-socket-female.json", "smc-kj-male.json", "smc-kj-female.json", "smc-kj-union.json",
              "smc-kj-male-elbow.json", "smc-kj-male-branch-tee.json", "smc-kj-union-elbow.json",
              "smc-kj-union-tee.json", "smc-kj-union-y.json", "smc-km13-manifold.json", "smc-km16-manifold.json")
VOLUME_CASES = (("smc-kk130-plug-male", "R1/4"), ("smc-kk130-plug-female", "Rc1/4"),
                ("smc-kk130-socket-male", "R3/8"), ("smc-kk130-socket-female", "Rc1/2"), ("smc-kj-female", "4 M5"),
                ("smc-km13-manifold", "8-4"))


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


class CouplerAndMiniFittingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.catalog = make_catalog(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def standards(self):
        return [self.catalog.standards[name[:-5]] for name in DATA_FILES]

    def test_tables_load_and_every_row_passes_the_shape_check(self):
        from mkga_components import drawing
        self.assertFalse(getattr(self.catalog, "problems", []))
        for std in self.standards():
            self.assertFalse(std.verified)
            self.assertTrue(std.source)
            for size in std.size_labels:
                with self.subTest(standard=std.id, size=size):
                    dims = std.dims(size)
                    std.shape_obj.check(dims, None)
                    self.assertGreater(std.shape_obj.volume(dims, None), 0.0)
                    self.assertTrue(drawing.draw(std.shape_obj.id, dims, None).prims)
                    self.assertTrue(drawing.legend(std.shape_obj.id, dims, None))

    def test_volume_matches_the_recorded_construction(self):
        from tests.csg_eval import record
        for std_id, size in VOLUME_CASES:
            std = self.catalog.standards[std_id]
            with self.subTest(standard=std_id, size=size):
                expected = std.shape_obj.volume(std.dims(size), None)
                measured = record(std.shape_obj, std.dims(size)).volume(200_000)
                measured = measured[0] if isinstance(measured, tuple) else measured
                self.assertAlmostEqual(measured, expected, delta=expected * 0.015)

    def test_checks_reject_impossible_sizes(self):
        from mkga_components.shapes import SHAPES, ShapeError
        dims = {std.shape_obj.id: std.dims(std.size_labels[0]) for std in self.standards()}
        bad = (("coupler_plug_male", {"c": 12}), ("coupler_plug_female", {"fl": 40}),
               ("coupler_socket_male", {"ls": 40}), ("coupler_socket_female", {"fl": 30}))
        for shape_id, change in bad:
            with self.subTest(shape=shape_id, change=change), self.assertRaises(ShapeError):
                SHAPES[shape_id].check(dict(dims[shape_id], **change), None)

    def test_one_row_of_each_table_is_created_on_the_fake_kompas(self):
        from mkga.core.fake import make_fake_kompas
        from mkga.core.safe_io import BackupStore
        from mkga.runner import ModContext
        from mkga_components import builder

        root = Path(tempfile.mkdtemp(dir=self._tmp.name))
        k = make_fake_kompas()
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=root / "data", connect=lambda: k, mod_id="components",
                         backups=BackupStore(root / "store"))
        with mock.patch("mkga.core.model3d.Part.verify_volume", lambda self_, expected, tol=1e-6: expected):
            for std in self.standards():
                size = std.size_labels[0]
                folder = root / std.id
                folder.mkdir()
                with self.subTest(standard=std.id, size=size):
                    r = builder.create_part(ctx, builder.Request(std, size, None, folder, open_after=False))
                    self.assertTrue(r.path.is_file())


if __name__ == "__main__":
    unittest.main()
