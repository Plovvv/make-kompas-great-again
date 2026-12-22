"""Тесты форм «circlip_ext» (DIN 471) и «circlip_int» (DIN 472) без КОМПАСа.

Проверяются таблицы, формула объёма (независимой площадью контура и записью построения через tests/csg_eval.py),
форма проушин, чертёж и сборка на фейковом КОМПАСе.
Живая проверка: tests/test_live_shape_circlip.py.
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
CASES = (("din-471", "circlip_ext", True), ("din-472", "circlip_int", False))


def setUpModule():
    sys.path.insert(0, str(MOD_DIR))
    # drawing загружается первым: он сам обходит EXTRA_MODULES и не должен попасть в незавершённый импорт другого модуля.
    import mkga_components.drawing  # noqa: F401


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


def _polar(r, deg):
    a = math.radians(deg)
    return r * math.cos(a), r * math.sin(a)


def _arc(r, a0, a1, steps):
    return [_polar(r, a0 + (a1 - a0) * i / steps) for i in range(steps + 1)]


def independent_area(dims, outward):
    """Независимая площадь контура: шнуровка по густо набранным дугам (без формулы формы)."""
    d1, b, s = dims["d1"], dims["b"], dims["s"]
    gap = dims.get("gap", s)
    r_i = d1 / 2.0
    r_o = r_i + b
    phi = math.degrees(math.asin(gap / (2.0 * r_i)))
    beta = 2.0 * phi
    ext = 0.9 * b
    r_lug = r_o + ext if outward else r_i - ext
    a, c, d, e = phi, phi + beta, 360.0 - phi - beta, 360.0 - phi
    n = lambda deg: max(8, int(round(1800.0 * abs(deg) / 360.0)))
    if outward:
        parts = [_arc(r_lug, a, c, n(beta)), [_polar(r_lug, c), _polar(r_o, c)],
                 _arc(r_o, c, d, n(d - c)), [_polar(r_o, d), _polar(r_lug, d)],
                 _arc(r_lug, d, e, n(beta)), [_polar(r_lug, e), _polar(r_i, e)],
                 _arc(r_i, e, a, n(e - a)), [_polar(r_i, a), _polar(r_lug, a)]]
    else:
        parts = [_arc(r_o, a, e, n(e - a)), [_polar(r_o, e), _polar(r_lug, e)],
                 _arc(r_lug, e, d, n(beta)), [_polar(r_lug, d), _polar(r_i, d)],
                 _arc(r_i, d, c, n(d - c)), [_polar(r_i, c), _polar(r_lug, c)],
                 _arc(r_lug, c, a, n(beta)), [_polar(r_lug, a), _polar(r_o, a)]]
    pts = []
    for seg in parts:
        if pts and math.hypot(pts[-1][0] - seg[0][0], pts[-1][1] - seg[0][1]) < 1e-9:
            seg = seg[1:]
        pts.extend(seg)
    if math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 1e-9:
        pts.pop()
    acc = 0.0
    for i, (x1, y1) in enumerate(pts):
        x2, y2 = pts[(i + 1) % len(pts)]
        acc += x1 * y2 - x2 * y1
    area = abs(acc) / 2.0 - 2.0 * math.pi * (0.275 * b) ** 2
    return area * s


def recorded_volume(body, points=600_000, seed=11):
    """Объём записи построения через независимый Монте-Карло (tests/csg_eval.py)."""
    method = getattr(body, "volume_np", None)
    if method is not None:
        got = method(points, seed=seed)
        return (got[0] if isinstance(got, tuple) else got), 0.006
    try:
        from tools.csg_preview import volume_np
        got, _err = volume_np(body, points, seed=seed)
        return got, 0.006
    except ImportError:
        return body.volume(40_000, seed=seed), 0.03


class CirclipShapeTests(unittest.TestCase):
    def test_catalog_loads_din471_and_din472_with_new_shapes(self):
        c = catalog()
        self.assertFalse([p for p in c.problems if any(x in p for x in ("din-471", "din-472"))])
        ext, inner = c.standards["din-471"], c.standards["din-472"]
        self.assertEqual((ext.shape, inner.shape), ("circlip_ext", "circlip_int"))
        self.assertEqual((ext.category, ext.subcategory, ext.number, ext.kind_name, ext.full_name),
                         ("pins", "rings", "DIN 471", "Кольцо", "Кольцо стопорное пружинное наружное для валов"))
        self.assertEqual((inner.category, inner.subcategory, inner.number, inner.kind_name, inner.full_name),
                         ("pins", "rings", "DIN 472", "Кольцо", "Кольцо стопорное пружинное внутреннее для отверстий"))
        for std in (ext, inner):
            self.assertFalse(std.verified)
            self.assertTrue(std.source.strip())
            self.assertIn("проушин", std.notes)
            self.assertIn("Условные", std.notes)
            self.assertIn("d1", std.notes)
        self.assertIn("внутренний диаметр", inner.notes)

    def test_every_size_passes_check_and_has_positive_volume(self):
        for std_id, shape_id, _outward in CASES:
            std = catalog().standards[std_id]
            for size in std.size_labels:
                dims = std.dims(size)
                with self.subTest(standard=std_id, size=size):
                    std.shape_obj.check(dims, None)
                    self.assertGreater(std.shape_obj.volume(dims, None), 0.0)

    def test_check_rejects_impossible_sizes(self):
        from mkga_components.shapes import SHAPES, ShapeError
        for shape_id, dims in (("circlip_ext", dict(d1=10, b=1, s=1, gap=1)),
                               ("circlip_int", dict(d1=10, b=1, s=1, gap=1))):
            SHAPES[shape_id].check(dims, None)
            SHAPES[shape_id].check({k: v for k, v in dims.items() if k != "gap"}, None)   # gap по умолчанию s
            bad = [dict(dims, d1=0), dict(dims, b=0), dict(dims, s=0), dict(dims, gap=0), dict(dims, gap=-1),
                   dict(dims, gap=dims["d1"]), dict(dims, gap=0.01), dict(dims, d1=10, b=5, s=1, gap=0.01)]
            for item in bad:
                with self.subTest(shape=shape_id, dims=item), self.assertRaises(ShapeError):
                    SHAPES[shape_id].check(item, None)
            for key in ("d1", "b", "s"):
                broken = dict(dims)
                del broken[key]
                with self.subTest(shape=shape_id, missing=key), self.assertRaises(ShapeError):
                    SHAPES[shape_id].check(broken, None)
        with self.subTest(case="внутренняя проушина не помещается"):
            with self.assertRaises(ShapeError):
                SHAPES["circlip_int"].check(dict(d1=10, b=10, s=1, gap=1), None)

    def test_volume_matches_independent_contour_and_recorded_build(self):
        from tests.csg_eval import record
        for std_id, _shape_id, outward in CASES:
            std = catalog().standards[std_id]
            for size in (std.size_labels[0], std.size_labels[-1]):
                dims = std.dims(size)
                expected = std.shape_obj.volume(dims, None)
                with self.subTest(standard=std_id, size=size):
                    self.assertAlmostEqual(expected, independent_area(dims, outward), delta=expected * 1e-4)
                    body = record(std.shape_obj, dims)
                    got, tol = recorded_volume(body)
                    self.assertAlmostEqual(got, expected, delta=expected * tol)

    def test_build_has_lugs_with_holes_and_correct_d1_meaning(self):
        from tests.csg_eval import record

        def inside(body, dims, u, v):
            return body.inside(u, -dims["s"] / 2.0, -v)

        for std_id, _shape_id, outward in CASES:
            std = catalog().standards[std_id]
            dims = std.dims(std.size_labels[len(std.size_labels) // 2])
            d1, b, gap = dims["d1"], dims["b"], dims.get("gap", dims["s"])
            r_i, r_o = d1 / 2.0, d1 / 2.0 + b
            phi = math.asin(gap / (2.0 * r_i))
            beta = 2.0 * phi
            r_lug = r_o + 0.9 * b if outward else r_i - 0.9 * b
            r_c = r_o + 0.45 * b if outward else r_i - 0.45 * b
            mid = math.degrees(phi + beta / 2.0)
            body = record(std.shape_obj, dims)
            hole = _polar(r_c, mid)
            if outward:
                tip = _polar(r_lug - 0.02 * b, mid)
                beyond = _polar(r_lug + 0.05 * b, mid)
            else:
                tip = _polar(r_lug + 0.02 * b, mid)
                beyond = _polar(r_lug - 0.02 * b, mid)
            with self.subTest(standard=std_id):
                self.assertFalse(inside(body, dims, *hole))                 # отверстие проушины пустое
                self.assertTrue(inside(body, dims, *tip))                   # материал у вершины проушины
                self.assertFalse(inside(body, dims, *beyond))               # за вершиной проушины пусто
                self.assertFalse(inside(body, dims, (r_i + r_o) / 2.0, 0.0))    # разрыв при +X пустой
                self.assertTrue(inside(body, dims, -(r_i + r_o) / 2.0, 0.0))    # кольцо напротив разрыва
                self.assertFalse(inside(body, dims, -r_i + 0.05 * b, 0.0))      # d1 — внутренний диаметр
                self.assertTrue(inside(body, dims, -r_i - 0.05 * b, 0.0))
                self.assertTrue(inside(body, dims, -r_o + 0.05 * b, 0.0))
                self.assertFalse(inside(body, dims, -r_o - 0.05 * b, 0.0))

    def test_drawing_legend_and_labels_work_for_every_size(self):
        from mkga_components import drawing
        for std_id, _shape_id, _outward in CASES:
            std = catalog().standards[std_id]
            for size in std.size_labels:
                dims = std.dims(size)
                with self.subTest(standard=std_id, size=size):
                    d = drawing.draw(std.shape, dims, None)
                    self.assertTrue(d.prims)
                    self.assertTrue(d.width > 0 and d.height > 0)
                    self.assertTrue(all(math.isfinite(v) for v in d.bounds))
                    ET.fromstring(drawing.to_svg(d))
                    rows = drawing.legend(std.shape, dims, None)
                    self.assertEqual([row[0] for row in rows], ["d1", "b", "s", "gap"])
                    self.assertTrue(all(value for _letter, _meaning, value in rows))
        std = catalog().standards["din-471"]
        dims = std.dims("Ø10")
        texts = [p.text for p in drawing.draw(std.shape, dims, None).prims if isinstance(p, drawing.Text)]
        for label in ("d1 9,3", "b 1,8", "s 1", "gap 1,5"):
            self.assertIn(label, texts)


class CirclipBuilderTests(unittest.TestCase):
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

    def test_every_size_builds_on_the_fake(self):
        from mkga_components.builder import Request, create_part
        for std_id, _shape_id, _outward in CASES:
            std = self.c.standards[std_id]
            for size in std.size_labels:
                folder = self.folder / std_id / size
                folder.mkdir(parents=True)
                with self.subTest(standard=std_id, size=size):
                    r = create_part(self.ctx, Request(std, size, None, folder, open_after=False))
                    self.assertTrue(r.path.is_file())
                    self.assertAlmostEqual(r.expected_mm3, std.shape_obj.volume(std.dims(size), None))

    def test_names_properties_section_and_no_threads(self):
        from mkga.core.model3d import Part
        from mkga_components.builder import Request, create_part
        for std_id, size, path_name, title in (
                ("din-471", "Ø10", "Кольцо DIN 471 - Ø10.m3d",
                 "Кольцо стопорное пружинное наружное для валов DIN 471 - Ø10"),
                ("din-472", "Ø12", "Кольцо DIN 472 - Ø12.m3d",
                 "Кольцо стопорное пружинное внутреннее для отверстий DIN 472 - Ø12")):
            folder = self.folder / std_id
            folder.mkdir()
            seen = {}
            original_close = Part.close

            def spy(self_, seen=seen):
                seen["doc"] = self_.doc
                seen["threads"] = [s for s in self_.top.created if s.kind == "thread"]
                original_close(self_)

            with self.subTest(standard=std_id), mock.patch.object(Part, "close", spy):
                r = create_part(self.ctx, Request(self.c.standards[std_id], size, None, folder, open_after=False))
            self.assertEqual(r.path.name, path_name)
            self.assertEqual(r.title.replace("\xa0", " "), title)
            doc = seen["doc"]
            self.assertEqual(doc.properties[5], r.title)
            self.assertEqual(doc.properties[14], "Стандартное изделие")
            self.assertEqual(doc.spec_sections, [25])
            self.assertIn('id="SPCSection" value="25"', doc.properties_xml)
            self.assertEqual(seen["threads"], [])


if __name__ == "__main__":
    unittest.main()
