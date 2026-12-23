"""Типовые технические требования и подбор листа чертежа (A29): без КОМПАС."""

import unittest

from mkga.core import drawing2d as d2
from mkga.core import drawing_layout as dl
from mkga.core import drawing_notes as dn


class NotesTest(unittest.TestCase):
    def test_order_and_wording(self):
        lines = dn.compose(dn.check_notes({"bend_radius": 3, "bend_angle": 90, "bend_angle_tolerance": 1,
                                           "through_holes": True, "fillet_radius": 2.5, "general_tolerances": True, "reference_sizes": True}))
        self.assertEqual(lines, ["*Размеры для справок.", dn.GENERAL_TOLERANCES, "Неуказанные радиусы скруглений 2,5 мм.",
                                 dn.THROUGH_HOLES, "Радиусы гибки всех сгибов 3 мм, углы 90°±1°."])

    def test_bend_angle_only_when_given(self):
        self.assertEqual(dn.compose(dn.check_notes({"bend_radius": 2})), ["Радиусы гибки всех сгибов 2 мм."])
        self.assertEqual(dn.compose(dn.check_notes({"bend_radius": 2, "bend_angle": 90})),
                         ["Радиусы гибки всех сгибов 2 мм, углы 90°."])
        for bad in ({"bend_angle": 90}, {"bend_radius": 2, "bend_angle_tolerance": 1}):
            with self.subTest(bad=bad), self.assertRaises(dl.LayoutError):
                dn.check_notes(bad)

    def test_nothing_is_invented(self):
        self.assertEqual(dn.compose(dn.check_notes(None)), [])
        self.assertEqual(dn.compose(dn.check_notes({"general_tolerances": False})), [])

    def test_bad_notes_are_refused(self):
        for bad in ("text", {"colour": True}, {"fillet_radius": 0}, {"fillet_radius": True},
                    {"bend_radius": 500}, {"through_holes": "yes"}):
            with self.subTest(bad=bad), self.assertRaises(dl.LayoutError):
                dn.check_notes(bad)

    def test_detail_is_checked(self):
        ok = d2.check_detail({"center": [1, 2, 3], "radius": 10, "scale": "2:1"})
        self.assertEqual((ok["view"], ok["scale"], ok["radius"]), ("front", 2.0, 10.0))
        self.assertIsNone(d2.check_detail(None))
        for bad in ({"center": [1, 2], "radius": 5, "scale": "2:1"}, {"center": [1, 2, 3], "radius": 0, "scale": "2:1"},
                    {"center": [1, 2, 3], "radius": 5, "scale": "1:8"}, {"center": [1, 2, 3], "radius": 5},
                    {"view": "iso", "center": [1, 2, 3], "radius": 5, "scale": "2:1"}, "а"):
            with self.subTest(bad=bad), self.assertRaises(dl.LayoutError):
                d2.check_detail(bad)

    def test_detail_gets_its_own_free_spot_and_scale(self):
        sizes = {"front": (100, 60), "left": (20, 60)}
        fixed = {"detail": (40.0, 40.0)}
        plan = dl.layout(sizes, "A3", 0.5, gap=26.0, fixed=fixed)
        detail, front = plan.boxes["detail"], plan.boxes["front"]
        self.assertEqual((detail.w, detail.h), (40.0, 40.0))
        self.assertFalse(dl._overlap(detail, front, 0.0))

    def test_detail_view_is_built_from_mark_and_bound_view(self):
        calls = []

        class Obj:
            def __init__(self, name): object.__setattr__(self, "_n", name)
            def __setattr__(self, key, value):
                calls.append((self._n, key, value))
                object.__setattr__(self, key, value)
            def Update(self): calls.append((self._n, "Update")); return True

        mark = Obj("mark"); mark.TextUp = Obj("text")
        view = Obj("detail")
        base = Obj("base")
        base.RemoteElements = type("R", (), {"Add": lambda self: mark})()
        views = type("V", (), {"Add": lambda self, kind: calls.append(("Add", kind)) or view})()
        doc = type("D", (), {"ViewsAndLayersManager": type("M", (), {"Views": views})()})()
        item = d2._View("front", base, ((1, 0), (0, 1), (0, 0)), (0, 0, 100, 60))
        d2._add_detail(doc, item, "А", (10.0, 5.0), 4.0, 4.0, dl.Box(100, 100, 32, 32))
        self.assertIn(("Add", 6), calls)
        self.assertIn(("mark", "Radius", 4.0), calls)
        self.assertIn(("detail", "BaseObject", mark), calls)
        self.assertIn(("detail", "Scale", 4.0), calls)
        self.assertIn(("detail", "X", 116.0 - 10.0 * 4.0), calls)         # центр круга выносного элемента в центре места


    def test_wide_flat_plate_gets_its_thickness_view_below(self):
        self.assertEqual(d2.flat_views((320, 130, 8), 2, None, [], None, False), ("front", "top"))
        self.assertEqual(d2.flat_views((300, 300, 8), 2, None, [], None, False), ("front", "left"))

    def test_general_roughness_is_checked_and_optional(self):
        self.assertIsNone(d2.check_roughness(None))
        self.assertEqual(d2.check_roughness("10"), "Ra 10")
        self.assertEqual(d2.check_roughness("Ra 6,3"), "Ra 6,3")
        for bad in (10, "грубо", "Ra", "Ra 1; DROP"):
            with self.subTest(bad=bad), self.assertRaises(dl.LayoutError):
                d2.check_roughness(bad)

    def test_general_roughness_goes_to_spec_rough(self):
        spec = type("S", (), {"Text": "", "Update": lambda self: True})()
        doc = type("D", (), {"SpecRough": spec})()
        warnings = []
        d2._general_roughness(doc, "Ra 10", warnings)
        self.assertEqual((spec.Text, warnings), ("Ra 10", []))

    def test_placeholders_are_refused(self):
        for text in ("ТТ на листах...", "Заполнить позже", "Размеры уточнить…", "TODO"):
            with self.subTest(text=text), self.assertRaises(dl.LayoutError):
                d2.check_requirements([text])
        self.assertEqual(d2.check_requirements(["Острые кромки притупить."]), ["Острые кромки притупить."])


class AutoFormatTest(unittest.TestCase):
    FOUR = ("front", "top", "left", "iso")

    def test_small_part_gets_a4(self):
        sheet, scale = dl.auto_format((40, 25, 20), self.FOUR)
        self.assertEqual(sheet, "A4")
        self.assertGreaterEqual(scale, 1.0)

    def test_big_part_gets_bigger_sheet_and_scale_is_in_gost_series(self):
        sheets = [dl.auto_format((d, d * 0.8, d * 0.6), self.FOUR) for d in (50, 200, 600, 1500)]
        self.assertEqual([s for s, _ in sheets], sorted((s for s, _ in sheets), key=list(dl.FORMATS).index))
        for sheet, scale in sheets:
            self.assertIn(scale, dl.SCALES)
        self.assertNotEqual(sheets[0][0], sheets[-1][0])

    def test_scale_is_not_smaller_than_limit_when_a_sheet_allows_it(self):
        for dims in ((80, 40, 30), (300, 200, 100), (600, 400, 300)):
            with self.subTest(dims=dims):
                sheet, scale = dl.auto_format(dims, self.FOUR)
                self.assertGreaterEqual(scale, dl.AUTO_MIN_SCALE - 1e-9)

    def test_given_scale_picks_smallest_sheet_that_fits_it(self):
        sheet, scale = dl.auto_format((200, 100, 50), ("front", "top"), scale=1.0, depth=1)
        self.assertEqual(scale, 1.0)
        smaller = list(dl.FORMATS)[:list(dl.FORMATS).index(sheet)]
        for other in smaller:
            with self.assertRaises(dl.LayoutError):
                dl.layout({"front": (200, 50), "top": (200, 100)}, other, 1.0, gap=dl._AUTO_GAP)

    def test_requirements_take_room(self):
        plain = dl.auto_format((250, 160, 100), self.FOUR)[0]
        crowded = dl.auto_format((250, 160, 100), self.FOUR, rows=11)[0]
        self.assertGreaterEqual(list(dl.FORMATS).index(crowded), list(dl.FORMATS).index(plain))

    def test_empty_or_huge_part_is_refused(self):
        with self.assertRaises(dl.LayoutError):
            dl.auto_format((0, 10, 10), self.FOUR)
        with self.assertRaises(dl.LayoutError):
            dl.auto_format((5e6, 4e6, 3e6), self.FOUR)

    def test_flat_part_detection(self):
        self.assertTrue(dl.is_flat((990, 650, 5)))
        self.assertTrue(dl.is_flat((5, 40, 25)))
        self.assertFalse(dl.is_flat((80, 40, 30)))
        self.assertTrue(dl.is_flat((40, 25, 4)))
        self.assertFalse(dl.is_flat((100, 100, 30)))


class BuildSelectionTest(unittest.TestCase):
    """build() до создания документа: лист подбирается сам, плоской детали изометрия не нужна, заглушки отклоняются."""

    class _Stop(Exception):
        pass

    def start(self, spec, bbox=(0, 0, 0, 990, 650, 5)):
        from pathlib import Path
        from unittest import mock
        stop = self._Stop
        kompas = type("K", (), {"new_document": lambda self, *a: (_ for _ in ()).throw(stop())})()
        with mock.patch.object(d2, "read_model", lambda k, p: d2.ModelData(bbox=bbox)), \
                mock.patch.object(d2.dl, "auto_format", wraps=dl.auto_format) as spy:
            try:
                with d2.build(kompas, Path("part.m3d"), spec):
                    pass
            except stop:
                pass
        return spy

    def test_plate_gets_face_and_edge_views_and_notes_rows(self):
        spy = self.start({"notes": {"general_tolerances": True}, "requirements": ["Притупить острые кромки."]})
        args, kwargs = spy.call_args
        self.assertEqual(args[1], ("front", "left"))
        self.assertEqual(len(kwargs["requirements"]), 2)
        self.assertEqual(kwargs["depth"], 2)

    def test_report_keeps_decisions_apart_from_warnings(self):
        r = d2.Report("A4", 1.0, ["front"], 3, [], ["лист подобран автоматически: A4"])
        self.assertEqual((r.warnings, len(r.notes)), ([], 1))

    def test_explicit_views_keep_iso(self):
        spy = self.start({"views": ["front", "iso"]})
        self.assertEqual(spy.call_args[0][1], ("front", "iso"))

    def test_explicit_format_skips_auto(self):
        self.assertFalse(self.start({"format": "A3"}).called)

    def test_placeholder_stops_before_kompas(self):
        with self.assertRaises(dl.LayoutError):
            self.start({"requirements": ["ТТ на листах..."]})


class MainViewTest(unittest.TestCase):
    def test_flat_part_looks_at_its_face(self):
        self.assertEqual(d2.main_orientation((990, 650, 5)), "front")      # тонкая ось Z: «Спереди» уже лицом
        self.assertEqual(d2.main_orientation((990, 5, 650)), "top")        # тонкая Y: лицо в проекции «Сверху»
        self.assertEqual(d2.main_orientation((5, 990, 650)), "left")

    def test_solid_part_keeps_front_and_request_wins(self):
        self.assertEqual(d2.main_orientation((80, 40, 30)), "front")
        self.assertEqual(d2.main_orientation((990, 5, 650), "front"), "front")
        self.assertEqual(d2.check_main_view(None), "auto")
        with self.assertRaises(dl.LayoutError):
            d2.check_main_view("iso")

    def test_orientation_names_exist(self):
        self.assertEqual({v[0] for v in d2.ORIENTATIONS.values()}, {"#Спереди", "#Сверху", "#Слева"})


class StampWarningTest(unittest.TestCase):
    class _Cell:
        Str = ""

    class _Stamp:
        def __init__(self):
            self.cells = {}

        def Text(self, number):
            return self.cells.setdefault(number, StampWarningTest._Cell())

        def Update(self):
            return True

    def run_stamp(self, model, stamp=None):
        block = self._Stamp()
        sheets = type("S", (), {"Item": lambda self, i: type("I", (), {"Stamp": block})()})()
        doc = type("D", (), {"LayoutSheets": sheets})()
        warnings: list = []
        d2._fill_stamp(doc, model, stamp or {}, 0.5, "file", warnings)
        return warnings, block

    def test_empty_fields_are_reported(self):
        warnings, block = self.run_stamp(d2.ModelData(bbox=(0, 0, 0, 1, 1, 1)))
        text = " ".join(warnings)
        for word in ("обозначение", "материал", "масса"):
            self.assertIn(word, text)
        self.assertNotIn("наименование", text)           # имя берётся из имени файла
        self.assertEqual(block.cells[6].Str, "1:2")

    def test_full_stamp_has_no_warnings(self):
        model = d2.ModelData(bbox=(0, 0, 0, 1, 1, 1), title="Планка", marking="AB.001", material="Сталь 3", mass_g=120)
        warnings, _block = self.run_stamp(model)
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
