"""Запись материала листовой детали (сортамент и марка дробью): без КОМПАС."""

import unittest

from mkga.core import drawing2d as d2
from mkga.core import drawing_layout as dl
from mkga.core import sheet_material as sm
from mkga.mcp import confirm, drawing_tools as dt


class PlanTest(unittest.TestCase):
    def test_both_rollings_fit_so_nothing_is_guessed(self):
        plan = sm.plan("Ст3сп ГОСТ 380-2005", 4)
        self.assertEqual((plan.numerator, plan.text), ("", ""))
        self.assertEqual(plan.numerators, ["4 ГОСТ 19903-2015", "4 ГОСТ 19904-90"])
        self.assertEqual(plan.denominators, ["Ст3сп ГОСТ 380-2005", "Ст3сп ГОСТ 14637-2024"])
        self.assertTrue(plan.warnings)

    def test_answer_of_the_human_gives_the_fraction(self):
        plan = sm.plan("Ст3сп ГОСТ 380-2005", 4, "hot")
        self.assertEqual(plan.text, "Лист $d4 ГОСТ 19903-2015;Ст3сп ГОСТ 380-2005$")

    def test_single_possible_rolling_and_grade_standard(self):
        plan = sm.plan("Ст3пс", 12.0)
        self.assertEqual(plan.text, "Лист $d12 ГОСТ 19903-2015;Ст3пс ГОСТ 380-2005$")
        self.assertEqual(sm.plan("Сталь 10 ГОСТ 1050-2013", 1.5, "cold").numerator, "1,5 ГОСТ 19904-90")
        self.assertEqual(sm.plan("Ст3сп ГОСТ 380-2005", 2, "cold").denominators[1], "Ст3сп ГОСТ 16523-97")

    def test_nothing_is_invented(self):
        for material in ("", "АМг3 ГОСТ 4784-2019", "Сталь 45"):
            with self.subTest(material=material):
                plan = sm.plan(material, 8)
                self.assertEqual(plan.text, "")
                self.assertTrue(plan.warnings)
        self.assertIsNone(sm.plan("Лист $d4 ГОСТ 19903-2015;Ст3 ГОСТ 14637-89$", 4))

    def test_bad_input(self):
        for rolled, thickness in (("warm", 4), ("cold", 8), (None, 0)):
            with self.subTest(rolled=rolled, thickness=thickness), self.assertRaises(sm.SheetError):
                sm.plan("Ст3сп ГОСТ 380-2005", thickness, rolled)

    def test_control_characters_are_removed(self):
        self.assertEqual(sm.compose("4$;", "Ст3;$d"), "Лист $d4;Ст3 d$")
        self.assertEqual(sm.compose("", "Ст3"), "Ст3")


def model(thickness=0.0, dims=(200, 100, 12), material="Ст3сп ГОСТ 380-2005"):
    return d2.ModelData(bbox=(0, 0, 0, *dims), material=material, sheet_thickness=thickness)


class RecordTest(unittest.TestCase):
    def run_record(self, part, stamp=None):
        warnings, notes = [], []
        return d2.sheet_record(part, stamp or {}, warnings, notes), warnings, notes

    def test_sheet_body_is_recorded_by_itself(self):
        plan, _w, _n = self.run_record(model(thickness=12))
        self.assertEqual(plan.numerator, "12 ГОСТ 19903-2015")

    def test_flat_extrusion_is_only_suggested(self):
        plan, _w, notes = self.run_record(model(dims=(200, 100, 4)))
        self.assertIsNone(plan)
        self.assertIn("4 мм", notes[0])
        plan, _w, _n = self.run_record(model(dims=(200, 100, 4)), {"sheet": {"rolled": "hot"}})
        self.assertEqual(plan.numerator, "4 ГОСТ 19903-2015")

    def test_given_material_wins(self):
        plan, warnings, notes = self.run_record(model(thickness=4), {"material": "Фанера"})
        self.assertEqual((plan, warnings, notes), (None, [], []))

    def test_bad_sheet_argument(self):
        for stamp in ({"sheet": {"thickness": True}}, {"sheet": {"colour": 1}}, {"sheet": "hot"},
                      {"sheet": {"rolled": "hot"}}):
            part = model(dims=(100, 90, 80))
            with self.subTest(stamp=stamp), self.assertRaises(dl.LayoutError):
                self.run_record(part, stamp)


class ConfirmFieldsTest(unittest.TestCase):
    def report(self):
        plan = sm.plan("Ст3сп ГОСТ 380-2005", 4)
        return d2.Report("A4", 1.0, ["front"], 0, [], [], "Ст3сп ГОСТ 380-2005", plan)

    def test_edit_of_the_human_becomes_the_stamp_text(self):
        fields = dt._sheet_fields(self.report())
        self.assertEqual([f["value"] for f in fields], ["", "Ст3сп ГОСТ 380-2005"])
        self.assertIsNone(dt._edited_material(fields, {f["key"]: f["value"] for f in fields}))
        self.assertIsNone(dt._edited_material(fields, None))
        self.assertEqual(dt._edited_material(fields, {"sheet_top": "4 ГОСТ 19904-90"}),
                         "Лист $d4 ГОСТ 19904-90;Ст3сп ГОСТ 380-2005$")

    def test_fields_and_values_pass_through_the_proposal_file(self):
        import json
        import tempfile
        from pathlib import Path
        proposal = {"schema": 1, "title": "t", "tool": "drawing_create",
                    "changes": [{"kind": "create", "path": "a.cdw"}], "fields": dt._sheet_fields(self.report())}
        with tempfile.TemporaryDirectory() as tmp:
            path = confirm.write_proposal(proposal, Path(tmp))
            confirm._store_decision(path, confirm.Decision(True, None, {"sheet_top": "x"}))
            self.assertEqual(confirm._decision_from_file(path).values, {"sheet_top": "x"})
            json.loads(path.read_text(encoding="utf-8"))
        proposal["fields"] = [{"key": "a", "label": "b", "value": 1}]
        with self.assertRaises(confirm.ProposalError):
            confirm.validate_proposal(proposal)


if __name__ == "__main__":
    unittest.main()
