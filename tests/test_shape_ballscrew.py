"""Проверки новых форм C04 «гайка ШВП» и «опора ШВП BK/BF» без КОМПАС.

Форма `ballscrew_nut` лежит в `shape_ballscrew.py`, опоры `screw_support_bk` и `screw_support_bf` в `shape_screw_support.py`. Пока оркестратор не добавил модуль в
`shapes.EXTRA_MODULES`, тест регистрирует его сам (как это делает `shapes._load_extra`), затем загружает каталог.
Объём сверяется независимым расчётом: у гайки площадь фланца с лысками интегрируется по x, у опоры объём
интегрируется по высоте сечениями.
"""

import json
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
DATA_FILES = ("hiwin-fsi-ballscrew-nut.json", "hiwin-din69051-ballscrew-nut.json",
              "tbi-bk-support-unit.json", "tbi-bf-support-unit.json")
STANDARD_IDS = ("hiwin-fsi-ballscrew-nut", "hiwin-din69051-ballscrew-nut",
                "tbi-bk-support-unit", "tbi-bf-support-unit")
CATEGORIES = [{"id": "transmission", "name": "Подшипники и передачи",
               "subcategories": [{"id": "nuts", "name": "Гайки ходовые"},
                                 {"id": "supports", "name": "Опоры валов"}]}]


def setUpModule():
    sys.path.insert(0, str(MOD_DIR))


def tearDownModule():
    sys.path.remove(str(MOD_DIR))
    for name in [n for n in sys.modules if n.startswith("mkga_components")]:
        del sys.modules[name]


def register_extra():
    """Подключить формы модуля так же, как shapes._load_extra (пока его нет в EXTRA_MODULES)."""
    import importlib
    from mkga_components import drawing, shapes
    for name in ("shape_ballscrew", "shape_screw_support"):
        module = importlib.import_module(f"mkga_components.{name}")
        for shape_id, shape in module.SHAPES.items():
            if shape_id not in shapes.SHAPES:
                shapes.SHAPES[shape_id] = shape
        drawing.DRAWERS.update(module.DRAWERS)
        drawing.LEGENDS.update(module.LEGENDS)


def make_catalog(tmp: Path):
    """Каталог из настоящих файлов задания: временная встроенная папка, чтобы чужие таблицы не влияли."""
    from mkga_components.catalog import load_catalog
    register_extra()
    builtin = tmp / "builtin"
    (builtin / "standards").mkdir(parents=True)
    (builtin / "categories.json").write_text(json.dumps(CATEGORIES, ensure_ascii=False), encoding="utf-8")
    for name in DATA_FILES:
        shutil.copyfile(DATA_DIR / name, builtin / "standards" / name)
    return load_catalog(builtin)


def make_ctx(tmp: Path):
    from mkga.core.fake import make_fake_kompas
    from mkga.core.safe_io import BackupStore
    from mkga.runner import ModContext
    kompas = make_fake_kompas()
    ctx = ModContext(mod_dir=MOD_DIR, data_dir=tmp / "data", connect=lambda: kompas, mod_id="components",
                     backups=BackupStore(tmp / "store"))
    return ctx, kompas


# --- независимый объём ---------------------------------------------------------------------------------------
def _simpson(f, a: float, b: float, n: int = 2000) -> float:
    if b <= a:
        return 0.0
    if n % 2:
        n += 1
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        total += (4.0 if i % 2 else 2.0) * f(a + i * h)
    return total * h / 3.0


def _flange_area(dims) -> float:
    """Площадь фланца: полный круг или круг с двумя срезами, площадь считается интегралом по x."""
    radius = dims["D1"] / 2.0
    if "B" in dims and dims["B"] < dims["D1"]:
        return 4.0 * _simpson(lambda x: math.sqrt(radius * radius - x * x), 0.0, dims["B"] / 2.0)
    return math.pi * radius * radius


def _support_volume(shape_id: str, dims) -> float:
    """Опора сечениями по высоте z: ширина корпуса, вертикальные отверстия, отверстия вдоль оси и их пересечения."""
    B, H, H1, B1, L, h, d, P, E, d2, X, Y, Z = (dims[k] for k in
                                                "B H H1 B1 L h d P E d2 X Y Z".split())
    cham = min(0.12 * B1, 0.6 * (H - H1))
    count = 4 if shape_id == "screw_support_bk" else 2

    def chord(z: float, centre: float, radius: float) -> float:
        return math.sqrt(max(radius * radius - (z - centre) ** 2, 0.0))

    def area(z: float) -> float:
        width = B if z < H1 else B1 - 2.0 * max(0.0, z - (H - cham))
        hole = (Y if H1 - Z < z else X) / 2.0 if z < H1 else 0.0
        value = width * L - count * math.pi * hole ** 2 - 2.0 * chord(z, h, d / 2.0) * L
        for centre in (h, h - E):
            half = chord(z, centre, d2 / 2.0)
            value -= 2 * 2.0 * half * L
            if half and hole:                       # полоса отверстия вдоль оси внутри вертикального круга
                value += count * 2.0 * (half * math.sqrt(hole ** 2 - half ** 2) + hole ** 2 * math.asin(half / hole))
        return value

    breaks = sorted({0.0, H1 - Z, H1, H - cham, H, h - d / 2.0, h + d / 2.0,
                     h - d2 / 2.0, h + d2 / 2.0, h - E - d2 / 2.0, h - E + d2 / 2.0})
    body = sum(_simpson(lambda z, a=a, b=b: area(min(max(z, a + 1e-9), b - 1e-9)), a, b, 20000)
               for a, b in zip(breaks, breaks[1:]))
    bore = math.pi * d * d / 4.0
    if shape_id == "screw_support_bk":
        pockets = 4 * math.pi * (0.07 * B1) ** 2 * min(3.0, L / 8.0)
        collar = (math.pi * (0.28 * B1) ** 2 - bore) * dims["L1"]
        flats = 0.5 * B1
        nut = 8 * (flats / 2.0) ** 2 * math.tan(math.pi / 8.0) - bore
        return body - pockets + collar + nut * dims["T"]
    outer = 0.62 * B1
    rings = math.pi * ((0.44 * outer) ** 2 - (0.36 * outer) ** 2 + (outer / 2) ** 2 - (outer / 2 - 0.6) ** 2)
    return body - rings * min(1.5, L / 10.0)


def independent_volume(shape_id: str, dims) -> float:
    if shape_id == "ballscrew_nut":
        r = dims["d"] / 2.0
        body = math.pi * ((dims["D"] / 2.0) ** 2 - r * r) * (dims["L"] - dims["T"])
        flange = (_flange_area(dims) - math.pi * r * r) * dims["T"]
        holes = dims["n"] * math.pi * (dims["D3"] / 2.0) ** 2 * dims["T"]
        if "D4" in dims:
            holes += dims["n"] * math.pi * ((dims["D4"] / 2.0) ** 2 - (dims["D3"] / 2.0) ** 2) * dims["L4"]
        return body + flange - holes
    if shape_id in ("screw_support_bk", "screw_support_bf"):
        return _support_volume(shape_id, dims)
    raise KeyError(shape_id)


CASES = (
    ("hiwin-fsi-ballscrew-nut", "SFU1605 (R16-5T3)"),
    ("hiwin-fsi-ballscrew-nut", "R25-10T4-FSI"),
    ("hiwin-din69051-ballscrew-nut", "R12-05K4-FSCDIN"),
    ("hiwin-din69051-ballscrew-nut", "R20-05K4-FSCDIN"),
    ("hiwin-din69051-ballscrew-nut", "R25-10K4-FSCDIN"),
    ("tbi-bk-support-unit", "BK10"),
    ("tbi-bk-support-unit", "BK40"),
    ("tbi-bf-support-unit", "BF12"),
    ("tbi-bf-support-unit", "BF40"),
)


class BallscrewCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.catalog = make_catalog(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_all_tables_load_without_problems(self):
        self.assertEqual(self.catalog.problems, [])
        expected = {"hiwin-fsi-ballscrew-nut": 10, "hiwin-din69051-ballscrew-nut": 7,
                    "tbi-bk-support-unit": 9, "tbi-bf-support-unit": 9}
        for std_id, count in expected.items():
            self.assertIn(std_id, self.catalog.standards)
            self.assertEqual(len(self.catalog.standards[std_id].sizes), count)

    def test_metadata_and_sections(self):
        fsi = self.catalog.standards["hiwin-fsi-ballscrew-nut"]
        self.assertEqual((fsi.category, fsi.subcategory, fsi.number, fsi.kind_name, fsi.full_name,
                          fsi.section, fsi.shape),
                         ("transmission", "nuts", "HIWIN FSI", "Гайка ШВП",
                          "Гайка шарико-винтовой передачи фланцевая", "other", "ballscrew_nut"))
        self.assertIn("SFU1605", fsi.aliases)
        self.assertFalse(fsi.verified)
        self.assertTrue(fsi.source.strip())
        self.assertFalse(fsi.has_length)

        din = self.catalog.standards["hiwin-din69051-ballscrew-nut"]
        self.assertEqual((din.category, din.subcategory, din.section, din.shape),
                         ("transmission", "nuts", "other", "ballscrew_nut"))
        self.assertIn("DIN 69051", din.aliases)
        self.assertTrue(all("B" in row for row in din.sizes.values()))
        self.assertFalse(din.verified)

        for std_id in ("tbi-bk-support-unit", "tbi-bf-support-unit"):
            std = self.catalog.standards[std_id]
            self.assertEqual((std.category, std.subcategory, std.section, std.shape),
                             ("transmission", "supports", "other", "screw_support_" + std_id.split("-")[1]), std_id)
            self.assertFalse(std.verified)
            self.assertFalse(std.has_length)

    def test_shapes_declare_the_contract_properties(self):
        from mkga_components.shapes import SHAPES
        self.assertFalse(SHAPES["ballscrew_nut"].has_length)
        self.assertEqual(SHAPES["ballscrew_nut"].threaded, "")
        self.assertEqual(SHAPES["ballscrew_nut"].required, ("d", "D", "D1", "T", "L"))
        for shape_id in ("screw_support_bk", "screw_support_bf"):
            self.assertFalse(SHAPES[shape_id].has_length)
            self.assertEqual(SHAPES[shape_id].threaded, "")
        self.assertEqual(SHAPES["screw_support_bk"].required,
                         SHAPES["screw_support_bf"].required + ("C1", "C2", "L1", "T"))

    def test_checks_accept_every_row(self):
        for std_id in STANDARD_IDS:
            std = self.catalog.standards[std_id]
            for size in std.size_labels:
                with self.subTest(standard=std_id, size=size):
                    std.shape_obj.check(std.dims(size), None)

    def test_checks_reject_bad_sizes_with_russian_text(self):
        from mkga_components.shapes import SHAPES, ShapeError
        nut = dict(d=16, D=30, D1=54, T=12, L=46)
        nut_flat = dict(d=20, D=36, D1=58, T=10, L=40, B=44)
        support = dict(B=60, H=39, H1=32.5, B1=34, L=20, h=22, d=8, P=46, E=15, d2=5.5, X=6.6, Y=10.8, Z=5)
        bad = [
            ("ballscrew_nut", dict(nut, D=16)),
            ("ballscrew_nut", dict(nut, D1=30)),
            ("ballscrew_nut", dict(nut, T=46)),
            ("ballscrew_nut", dict(nut, d=0)),
            ("ballscrew_nut", dict(nut_flat, B=35)),
            ("ballscrew_nut", dict(nut_flat, B=0)),
            ("ballscrew_nut", {"d": 16, "D": 30, "D1": 54, "T": 12}),
            ("screw_support_bf", dict(support, B1=61)),
            ("screw_support_bf", dict(support, H1=39)),
            ("screw_support_bf", dict(support, d=34)),
            ("screw_support_bf", dict(support, h=3)),
            ("screw_support_bf", dict(support, h=35)),
            ("screw_support_bf", dict(support, Y=13)),
            ("screw_support_bf", dict(support, P=50)),
            ("screw_support_bf", dict(support, E=30)),
            ("screw_support_bf", dict(support, d2=0)),
            ("screw_support_bf", {"B": 60, "H": 39, "L": 25}),
            ("screw_support_bk", support),
        ]
        for shape_id, dims in bad:
            with self.subTest(shape=shape_id, dims=dims), self.assertRaises(ShapeError) as ctx:
                SHAPES[shape_id].check(dims, None)
            self.assertRegex(str(ctx.exception), "[А-Яа-я]")

    def test_volumes_match_independent_calculation(self):
        for std_id, size in CASES:
            std = self.catalog.standards[std_id]
            dims = std.dims(size)
            expected = std.shape_obj.volume(dims, None)
            got = independent_volume(std.shape, dims)
            with self.subTest(standard=std_id, size=size):
                self.assertGreater(expected, 0.0)
                self.assertAlmostEqual(got, expected, delta=expected * 1e-7)

    def test_drawings_and_legends_work_for_every_row(self):
        from mkga_components import drawing
        for std_id in STANDARD_IDS:
            std = self.catalog.standards[std_id]
            for size in std.size_labels:
                dims = std.dims(size)
                with self.subTest(standard=std_id, size=size):
                    d = drawing.draw(std.shape, dims, None)
                    self.assertTrue(d.prims)
                    self.assertTrue(d.width > 0 and d.height > 0 and all(math.isfinite(v) for v in d.bounds))
                    ET.fromstring(drawing.to_svg(d))
                    rows = drawing.legend(std.shape, dims, None)
                    self.assertTrue(rows)
                    self.assertTrue(all(_value for _letter, _meaning, _value in rows))
                    self.assertTrue(all(len(meaning) <= 28 for _letter, meaning, _value in rows))
                    letters = {letter for letter, _meaning, _value in rows}
                    for key in set(std.shape_obj.required) - {"C2", "L1", "T"}:   # не помещаются в таблицу
                        self.assertIn(key, letters)


class BallscrewBuilderTests(unittest.TestCase):
    def setUp(self):
        from mkga.core.model3d import Part
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.folder = self.tmp / "parts"
        self.folder.mkdir()
        self.ctx, self.kompas = make_ctx(self.tmp)
        self.catalog = make_catalog(self.tmp)
        patcher = mock.patch.object(Part, "verify_volume", lambda self_, expected, tol=1e-6: expected)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_every_case_builds_on_the_fake_with_expected_names(self):
        from mkga.core.model3d import Part
        from mkga_components.builder import Request, create_part
        threads_seen: list[int] = []
        original_close = Part.close

        def spy(self_):
            threads_seen.append(len([item for item in self_.top.created if item.kind == "thread"]))
            original_close(self_)

        with mock.patch.object(Part, "close", spy):
            for std_id, size in CASES:
                std = self.catalog.standards[std_id]
                folder = self.folder / std_id
                folder.mkdir(exist_ok=True)
                with self.subTest(standard=std_id, size=size):
                    r = create_part(self.ctx, Request(std, size, None, folder, open_after=False))
                    names = std.names(size, None)
                    self.assertTrue(r.path.is_file())
                    self.assertEqual(r.path.name, f"{names.file_stem}.m3d")
                    self.assertEqual(r.title, names.title)
                    self.assertAlmostEqual(r.expected_mm3, std.shape_obj.volume(std.dims(size), None))

        self.assertEqual(threads_seen, [0] * len(CASES))

    def test_fsi_name_keeps_the_sfu_mapping(self):
        std = self.catalog.standards["hiwin-fsi-ballscrew-nut"]
        names = std.names("SFU1605 (R16-5T3)", None)
        self.assertEqual(names.file_stem, "Гайка ШВП HIWIN FSI - SFU1605 (R16-5T3)")
        self.assertEqual(names.title.replace("\xa0", " "), "Гайка шарико-винтовой передачи фланцевая HIWIN FSI - SFU1605 (R16-5T3)")


if __name__ == "__main__":
    unittest.main()
