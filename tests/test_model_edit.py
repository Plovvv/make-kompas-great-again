"""Правка готовой детали (A26) на фейковом КОМПАСе: `model_info`, `model_edit_preview`, `model_edit_apply`.

КОМПАС не нужен. Проверяется логика: чтение дерева, размеров и окружностей; предпросмотр на копии ничего не меняет;
без окна подтверждения и при отказе файл и оригинал не тронуты; после «Разрешить» правка (размеры, окружности,
новые операции fillet/hole, переименование) сохраняется в открытом документе и в закрытом файле одной сессией
отката; отказы (несохранённые изменения, новая деталь, не деталь, пустая правка, несуществующий эскиз).
Живая проверка на КОМПАС v25 не выполнялась.
"""

from __future__ import annotations

import base64
import json
import math
import tempfile
import unittest
from pathlib import Path

from mkga.core import constants as C
from mkga.core.fake import FakeDocument, FakeVariable, make_fake_kompas
from mkga.core.model3d import Part
from mkga.core.safe_io import BackupStore
from mkga.mcp import edit_tools
from mkga.mcp.tools import DATA_MARKER, ToolEnv, call_tool

PLATE_VOLUME = 80 * 60 * 10 - math.pi * 3 ** 2 * 10
SENTINEL = b"ORIGINAL-PLATE"


class _DepthSetter:
    """Переменная `t` управляет глубиной выдавливания и на копии построения (deepcopy)."""

    def __init__(self, extrusion):
        self.extrusion = extrusion

    def __call__(self, _variable, value):
        self.extrusion.sides = [(True, C.etBlind, float(value))]


def data_of(result) -> dict:
    return json.loads(result.text().split(DATA_MARKER, 1)[1])


def full_edit(path: Path) -> dict:
    """Размер + новые fillet и hole + переименование (нового отверстия по id и старого эскиза)."""
    return {
        "path": str(path),
        "changes": [{"param": "t", "value": 12}],
        "ops": [{"op": "fillet", "edges": {"parallel": "z"}, "radius": 2},
                {"op": "hole", "id": "h", "plane": "XOY", "diameter": 8, "at": [[20, 0]]}],
        "rename": [{"feature": "h", "name": "Отверстие под винт"},
                   {"feature": "Эскиз:1", "name": "Плита"}],
    }


class ModelEditTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.kompas = make_fake_kompas(version=(25, 0, 5, 0))
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        self.path = self.tmp / "Плита.m3d"
        with Part.new(self.kompas) as part:
            with part.sketch("XOY") as plate:
                plate.rect(-40, -30, 80, 60)
            extrusion = part.extrude(plate, 10)
            with part.sketch("XOY") as hole:
                hole.circle(0, 0, 3)
            part.cut_extrude(hole, direction="both")
            part.top.variables = [FakeVariable("t", 10, "толщина", on_change=_DepthSetter(extrusion))]
            with self.store.begin("test", "сохранить плиту") as session:
                part.save_as(session, self.path)
        self.original = next(iter(self.kompas.app7.saved.values()))
        self.path.write_bytes(SENTINEL)               # чтобы отличать байты файла до и после записи
        self.proposals: list[dict] = []
        self.allow = True

        def confirm(proposal: dict) -> bool:
            self.proposals.append(proposal)
            return self.allow

        self.confirm = confirm
        self.env = self.make_env()

    def tearDown(self):
        self._tmp.cleanup()

    def make_env(self, **overrides) -> ToolEnv:
        options = dict(kompas=lambda: self.kompas, confirm=self.confirm, store=self.store,
                       work_dir=self.tmp / "work", output_dir=self.tmp / "out", log=lambda _text: None)
        options.update(overrides)
        return ToolEnv(**options)

    def call(self, name: str, arguments: dict, env: ToolEnv | None = None):
        return call_tool(env or self.env, edit_tools.TOOLS, name, arguments)

    def assert_untouched(self, *, sessions: int = 1) -> None:
        self.assertEqual(self.path.read_bytes(), SENTINEL)
        self.assertAlmostEqual(self.original.volume_mm3, PLATE_VOLUME, places=6)
        self.assertEqual(self.original.variables[0].Value, 10.0)
        self.assertEqual(self.original.sketches[1].shapes[0].Radius, 3.0)
        self.assertEqual([f.Name for f in self.original.model_items][:1], ["Эскиз:1"])
        self.assertEqual(len(self.store.sessions()), sessions)

    # --- реестр -----------------------------------------------------------------------------
    def test_tool_names_and_write_flags(self):
        self.assertEqual([tool.name for tool in edit_tools.TOOLS],
                         ["model_info", "model_edit_preview", "model_edit_apply"])
        self.assertEqual([tool.writes for tool in edit_tools.TOOLS], [False, False, True])
        for tool in edit_tools.TOOLS:
            self.assertIs(tool.input_schema["additionalProperties"], False)

    # --- model_info -------------------------------------------------------------------------
    def test_model_info_reads_tree_params_circles_and_summary(self):
        result = self.call("model_info", {"path": str(self.path)})

        self.assertFalse(result.is_error, result.text())
        data = data_of(result)
        self.assertEqual((data["file"], data["open"], data["unsaved"]), ("Плита.m3d", False, False))
        self.assertEqual(data["path"], str(self.path.resolve()))
        self.assertAlmostEqual(data["summary"]["volume_mm3"], PLATE_VOLUME, places=6)
        self.assertEqual(data["summary"]["bbox_mm"], [-40.0, -30.0, 0.0, 40.0, 30.0, 10.0])
        self.assertEqual([item["kind"] for item in data["summary"]["tree"]],
                         ["sketch", "extrusion", "sketch", "extrusion"])
        editable = {item["key"]: item for item in data["params"] if item["editable"]}
        self.assertEqual(editable["t"]["value"], 10.0)
        self.assertEqual(data["circles"], [{"sketch": "Эскиз:2", "index": 0, "x": 0.0, "y": 0.0, "r": 3.0}])
        self.assertIn("«t» = 10", result.text())
        self.assertIn("Эскиз:2 #0", result.text())
        self.assertEqual(self.kompas.app7.Documents.Count, 0)
        self.assert_untouched()

        doc = self.kompas.app7.Documents.Open(str(self.path), True, False)
        try:
            opened = self.call("model_info", {"path": str(self.path)})
            self.assertFalse(opened.is_error, opened.text())
            self.assertTrue(data_of(opened)["open"])
            self.assertTrue(data_of(opened)["unsaved"] is False)
            self.assertIn(doc, self.kompas.app7.Documents._docs)
        finally:
            doc.Close(0)
        self.assert_untouched()

    # --- предпросмотр -----------------------------------------------------------------------
    def test_preview_does_not_change_file_or_original(self):
        result = self.call("model_edit_preview", full_edit(self.path))

        self.assertFalse(result.is_error, result.text())
        self.assertEqual([item["type"] for item in result.content], ["text", "image"])
        image = base64.b64decode(next(c["data"] for c in result.content if c["type"] == "image"))
        self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
        data = data_of(result)
        self.assertEqual(data["changed"], [{"param": "t", "old": 10.0, "new": 12.0, "unit": ""}])
        self.assertEqual(len(data["added"]), 3)        # скругление, эскиз и элемент выдавливания отверстия
        self.assertEqual(data["renamed"], [{"old": "Элемент выдавливания:3", "new": "Отверстие под винт"},
                                           {"old": "Эскиз:1", "new": "Плита"}])
        self.assertAlmostEqual(data["volume_before_mm3"], PLATE_VOLUME, places=6)
        self.assertGreater(data["volume_after_mm3"], data["volume_before_mm3"])
        self.assertIn("предпросмотр на копии", result.text())
        self.assertEqual(self.proposals, [])
        self.assert_untouched()
        self.assertEqual(self.kompas.app7.Documents.Count, 0)

    # --- запись: без окна и при отказе -------------------------------------------------------
    def test_apply_without_confirmation_or_on_refusal_changes_nothing(self):
        result = self.call("model_edit_apply", full_edit(self.path), env=self.make_env(confirm=None))
        self.assertTrue(result.is_error)
        self.assertIn("Окно подтверждения недоступно", result.text())
        self.assertEqual(self.proposals, [])
        self.assert_untouched()

        self.allow = False
        result = self.call("model_edit_apply", full_edit(self.path))
        self.assertFalse(result.is_error, result.text())
        self.assertIn("отклонил", result.text())
        self.assertEqual(len(self.proposals), 1)
        proposal = self.proposals[0]
        self.assertEqual(proposal["tool"], "model_edit_apply")
        before = base64.b64decode(proposal["image_before_png_base64"])
        self.assertEqual(before[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(base64.b64decode(proposal["image_png_base64"])[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(proposal["changes"], [{"kind": "replace", "path": str(self.path.resolve())}])
        self.assertTrue(proposal["note"])
        self.assert_untouched()

    # --- запись: открытый документ -----------------------------------------------------------
    def test_apply_open_document_edit_ops_rename_saves_and_undoes(self):
        doc = self.kompas.app7.Documents.Open(str(self.path), True, False)
        self.assertIs(doc._top, self.original)
        arguments = full_edit(self.path)

        result = self.call("model_edit_apply", arguments)

        self.assertFalse(result.is_error, result.text())
        data = data_of(result)
        self.assertEqual(data["changed"], [{"param": "t", "old": 10.0, "new": 12.0, "unit": ""}])
        self.assertIn("Отверстие под винт", data["added"])
        self.assertEqual(data["renamed"][-1], {"old": "Эскиз:1", "new": "Плита"})
        expected = (80 * 60 * 12 - math.pi * 3 ** 2 * 12 - math.pi * 4 ** 2 * 12
                    - 4 * (1 - math.pi / 4) * 2 ** 2 * 12)
        self.assertAlmostEqual(data["volume_after_mm3"], expected, places=6)
        self.assertEqual(self.path.read_bytes(), FakeDocument.CONTENT)     # файл сохранён
        self.assertIn("Деталь в КОМПАС уже изменена и сохранена", result.text())
        self.assertIn(doc, self.kompas.app7.Documents._docs)               # документ не закрыт
        self.assertIsNone(doc.closed_with)
        names = [feature.Name for feature in self.original.model_items]
        self.assertIn("Плита", names)
        self.assertIn("Отверстие под винт", names)
        self.assertIn("Скругление:1", names)
        self.assertEqual(self.original.variables[0].Value, 12.0)
        self.assertEqual(len(self.proposals), 1)
        self.assertTrue(self.proposals[0]["image_before_png_base64"])
        self.assertEqual([s.status for s in self.store.sessions()], ["committed", "committed"])

        session_id = data["session"]
        self.assertIn(f"mkga undo {session_id}", result.text())
        report = self.env.backups().undo(session_id)
        self.assertTrue(report.ok, report)
        self.assertEqual(self.path.read_bytes(), SENTINEL)                 # откат вернул прежний файл
        doc.Close(0)

    # --- запись: закрытый файл ---------------------------------------------------------------
    def test_apply_closed_file_changes_circle_and_undoes(self):
        result = self.call("model_edit_apply", {"path": str(self.path),
                                                "circles": [{"sketch": "Эскиз:2", "index": 0, "r": 5}]})

        self.assertFalse(result.is_error, result.text())
        data = data_of(result)
        self.assertEqual(data["circles"], [{"sketch": "Эскиз:2", "index": 0,
                                            "old": {"x": 0.0, "y": 0.0, "r": 3.0},
                                            "new": {"x": 0.0, "y": 0.0, "r": 5.0}}])
        self.assertAlmostEqual(data["volume_after_mm3"], 80 * 60 * 10 - math.pi * 25 * 10, places=6)
        self.assertEqual(self.path.read_bytes(), FakeDocument.CONTENT)
        self.assertEqual(self.kompas.app7.Documents.Count, 0)
        self.assertAlmostEqual(self.original.volume_mm3, PLATE_VOLUME, places=6)   # оригинал не тронут
        self.assertEqual(self.original.sketches[1].shapes[0].Radius, 3.0)
        self.assertEqual(len(self.store.sessions()), 2)

        report = self.env.backups().undo(data["session"])
        self.assertTrue(report.ok, report)
        self.assertEqual(self.path.read_bytes(), SENTINEL)

    # --- отказы ------------------------------------------------------------------------------
    def test_open_document_with_unsaved_changes_is_refused(self):
        doc = self.kompas.app7.Documents.Open(str(self.path), True, False)
        doc.Changed = True
        for name in ("model_edit_preview", "model_edit_apply"):
            with self.subTest(tool=name):
                result = self.call(name, full_edit(self.path))
                self.assertTrue(result.is_error)
                self.assertIn("несохранённые изменения", result.text())
        self.assertEqual(self.proposals, [])
        self.assertIsNone(doc.closed_with)
        self.assert_untouched()
        doc.Close(0)

    def test_unsaved_new_part_and_not_a_part_are_refused(self):
        unsaved = make_fake_kompas(documents=[FakeDocument("")])
        result = self.call("model_edit_preview", {"changes": [{"param": "t", "value": 12}]},
                           env=self.make_env(kompas=lambda: unsaved))
        self.assertTrue(result.is_error)
        self.assertIn("ни разу не сохранена", result.text())

        other = FakeDocument("Узел.a3d", self.tmp / "Узел.a3d")
        other.DocumentType = C.ksDocumentAssembly
        with_assembly = make_fake_kompas(documents=[other])
        result = self.call("model_info", {}, env=self.make_env(kompas=lambda: with_assembly))
        self.assertTrue(result.is_error)
        self.assertIn("не деталь", result.text())

        assembly = FakeDocument("Сборка.a3d")
        assembly.DocumentType = C.ksDocumentAssembly
        asm_path = self.tmp / "Сборка.a3d"
        asm_path.write_bytes(b"fake-assembly")
        result = self.call("model_edit_preview", {"path": str(asm_path),
                                                  "changes": [{"param": "t", "value": 12}]})
        self.assertTrue(result.is_error)
        self.assertIn(".m3d", result.text())
        self.assertEqual(self.proposals, [])
        self.assert_untouched()

    def test_empty_edit_and_missing_sketch_are_refused(self):
        result = self.call("model_edit_preview", {"path": str(self.path)})
        self.assertTrue(result.is_error)
        self.assertIn("пустая правка", result.text())
        result = self.call("model_edit_apply", {"path": str(self.path)})
        self.assertTrue(result.is_error)
        self.assertIn("пустая правка", result.text())
        result = self.call("model_edit_preview", {"path": str(self.path),
                                                  "circles": [{"sketch": "Нет такого", "index": 0, "r": 5}]})
        self.assertTrue(result.is_error)
        self.assertIn("нет эскиза", result.text())
        self.assertEqual(self.proposals, [])
        self.assert_untouched()

    # --- фейк: копия независима, Changed и окружности существующего эскиза -------------------
    def test_fake_copy_is_independent_and_view_edits_change_volume(self):
        self.assertIs(FakeDocument("x.m3d").Changed, False)
        copy_dir = self.tmp / "копия"
        copy_dir.mkdir()
        copy_path = copy_dir / self.path.name
        copy_path.write_bytes(self.path.read_bytes())
        copy = self.kompas.app7.Documents.Open(str(copy_path), True, False)
        try:
            self.assertIsNot(copy._top, self.original)
            sketch = next(s for s in copy._top.sketches if s.Name == "Эскиз:2")
            view = sketch.BeginEdit().ViewsAndLayersManager.Views.ActiveView
            self.assertEqual(view.Circles.Count, 1)
            circle = view.Circles.Item(0)
            self.assertAlmostEqual(circle.Radius, 3.0)
            circle.Xc, circle.Yc, circle.Radius = 10.0, -5.0, 4.0
            circle.Update()
            sketch.EndEdit()
            sketch.Update()
            self.assertAlmostEqual(copy._top.volume_mm3, 80 * 60 * 10 - math.pi * 16 * 10, places=6)
            self.assertAlmostEqual(self.original.volume_mm3, PLATE_VOLUME, places=6)
            self.assertEqual(self.original.sketches[1].shapes[0].Radius, 3.0)
        finally:
            copy.Close(0)


if __name__ == "__main__":
    unittest.main()
