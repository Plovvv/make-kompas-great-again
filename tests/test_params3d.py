"""Размеры готовой детали: `mkga.core.params3d` и инструменты `part_params`/`part_params_set` на фейке.

Деталь собирается рецептом с пружиной (`spring`), потом на фейке ей добавляются переменные как у пружины из
библиотеки КОМПАС: переменная детали `n` (витки) и переменная спирали «Число витков» с выражением `n`. Запись
`n` меняет фейковую спираль, поэтому объём после пересборки меняется так, как на живом КОМПАС.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from mkga.core import params3d
from mkga.core.fake import FakeVariable, make_fake_kompas
from mkga.core.recipe import parse
from mkga.core.recipe_build import build
from mkga.core.safe_io import BackupStore
from mkga.mcp import param_tools
from mkga.mcp.tools import DATA_MARKER, ToolEnv, call_tool

SPRING = {"schema": 1, "name": "Пружина", "params": {"D": 20, "d": 2, "p": 5, "n": 6},
          "ops": [{"op": "spring", "diameter": "D", "wire": "d", "pitch": "p", "turns": "n"}]}


def spring_volume(turns: float, diameter: float = 20, wire: float = 2) -> float:
    return math.pi * wire ** 2 / 4 * math.pi * diameter * turns


def data_of(result) -> dict:
    text = result.content[0]["text"]
    return json.loads(text.split(DATA_MARKER, 1)[1])


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._home = os.environ.get("MKGA_HOME")
        os.environ["MKGA_HOME"] = str(self.tmp / "home")
        self.kompas = make_fake_kompas()
        self.store = BackupStore(self.tmp / "backups", trash=lambda p: p.unlink())
        self.path = self.tmp / "Пружина.m3d"
        with build(parse(json.dumps(SPRING)), self.kompas) as result:
            session = self.store.begin("test", "деталь")
            result.part.save_as(session, self.path)
            session.commit()
            self.top = result.part.top
        spiral = self.top.spirals[0]

        def turns_changed(_variable, value):
            spiral.TurnsCount = value

        self.top.variables = [FakeVariable("n", 6, "число витков", on_change=turns_changed),
                              FakeVariable("D1", 20, "средний диаметр"),
                              FakeVariable("half", 10, expression="D1/2"),
                              FakeVariable("Direction", 1, variable_type=1)]
        spiral.fake_variables = [FakeVariable("v12", 6, parameter_note="Число витков ", expression="n"),
                                 FakeVariable("v13", 5, parameter_note="Шаг")]
        self.spiral = spiral

    def tearDown(self):
        if self._home is None:
            os.environ.pop("MKGA_HOME", None)
        else:
            os.environ["MKGA_HOME"] = self._home
        self._tmp.cleanup()


class CoreTests(_Base):
    def test_read_params_keys_and_flags(self):
        params = {p.key: p for p in params3d.read_part_params(self.kompas, self.path)}
        self.assertIn("n", params)
        self.assertTrue(params["n"].editable)
        self.assertTrue(params["half"].driven)
        self.assertFalse(params["Direction"].editable)                  # признак
        key = "Спираль цилиндрическая:1 / Число витков"                  # пробел в конце подписи убран
        self.assertIn(key, params)
        self.assertTrue(params[key].driven)
        self.assertTrue(params["Спираль цилиндрическая:1 / Шаг"].editable)
        self.assertEqual(self.kompas.app7.Documents.Count, 0)             # документ закрыт

    def test_find_by_name_case_insensitive_and_unknown(self):
        params = params3d.read_part_params(self.kompas, self.path)
        self.assertEqual(params3d.find(params, "N").key, "n")
        with self.assertRaises(params3d.ParamError):
            params3d.find(params, "нет такого")

    def test_edit_changes_volume_and_saves_elsewhere(self):
        original = self.path.read_bytes()
        target = self.tmp / "out.m3d"
        session = self.store.begin("test", "правка")
        result = params3d.edit_part_params(self.kompas, self.path, [{"param": "n", "value": 8}], session, target)
        session.commit()
        self.assertEqual(result.changed, [{"param": "n", "old": 6.0, "new": 8.0, "unit": ""}])
        self.assertAlmostEqual(result.volume_before, spring_volume(6))
        self.assertAlmostEqual(result.volume_after, spring_volume(8))
        self.assertAlmostEqual(result.bbox_after[5], 8 * 5 + 1)
        self.assertTrue(target.exists())
        self.assertEqual(self.path.read_bytes(), original)                # исходный файл не тронут
        self.assertEqual(self.kompas.app7.Documents.Count, 0)

    def test_driven_flag_and_double_changes_are_refused_before_writing(self):
        cases = ([{"param": "half", "value": 3}], [{"param": "Direction", "value": 0}],
                 [{"param": "n", "value": 7}, {"param": "N", "value": 8}],
                 [{"param": "n", "value": float("nan")}], [{"param": "n"}], [])
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(params3d.ParamError):
                session = self.store.begin("test", "правка")
                params3d.edit_part_params(self.kompas, self.path, changes, session, self.tmp / "x.m3d")
            self.assertEqual(self.top.variables[0].Value, 6.0)        # ничего не записано
        self.assertEqual(self.kompas.app7.Documents.Count, 0)

    def test_broken_feature_is_an_error_and_nothing_is_saved(self):
        self.top.on_rebuild = lambda: setattr(self.spiral, "Valid", False)
        session = self.store.begin("test", "правка")
        with self.assertRaises(params3d.ParamError) as cm:
            params3d.edit_part_params(self.kompas, self.path, [{"param": "n", "value": -1}], session,
                                      self.tmp / "bad.m3d")
        self.assertIn("Спираль цилиндрическая:1", str(cm.exception))
        self.assertFalse((self.tmp / "bad.m3d").exists())
        self.assertEqual(self.kompas.app7.Documents.Count, 0)


class ToolTests(_Base):
    def setUp(self):
        super().setUp()
        self.proposals: list[dict] = []
        self.allow = True

        def confirm(proposal):
            self.proposals.append(proposal)
            return self.allow

        self.env = ToolEnv(kompas=lambda: self.kompas, confirm=confirm, store=self.store,
                           work_dir=self.tmp / "work", output_dir=self.tmp / "out", log=lambda text: None)

    def call(self, name, arguments):
        return call_tool(self.env, param_tools.TOOLS, name, arguments)

    def test_part_params_lists_keys(self):
        result = self.call("part_params", {"path": str(self.path)})
        self.assertFalse(result.is_error, result.text())
        self.assertIn("«n» = 6", result.text())
        keys = [p["key"] for p in data_of(result)["params"]]
        self.assertIn("Спираль цилиндрическая:1 / Шаг", keys)

    def test_rejects_assembly_and_relative_paths(self):
        asm = self.tmp / "Сборка.a3d"
        asm.write_bytes(b"x")
        for path in (str(asm), "Пружина.m3d"):
            with self.subTest(path=path):
                self.assertTrue(self.call("part_params", {"path": path}).is_error)

    def test_preview_does_not_ask_or_write(self):
        original = self.path.read_bytes()
        result = self.call("part_params_set", {"path": str(self.path), "preview": True,
                                               "changes": [{"param": "n", "value": 8}]})
        self.assertFalse(result.is_error, result.text())
        self.assertIn("предпросмотр", result.text())
        self.assertEqual(self.proposals, [])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(self.store.sessions()), 1)                  # новых сессий нет
        self.assertFalse(any((self.tmp / "work" / "tmp").iterdir()))     # временная папка убрана

    def test_refused_confirmation_leaves_file(self):
        self.allow = False
        original = self.path.read_bytes()
        result = self.call("part_params_set", {"path": str(self.path), "changes": [{"param": "n", "value": 8}]})
        self.assertIn("отклонил", result.text())
        self.assertEqual(len(self.proposals), 1)
        (change,) = self.proposals[0]["changes"]
        self.assertEqual(change["kind"], "replace")
        self.assertEqual(Path(change["path"]).resolve(), self.path.resolve())   # TEMP на CI в форме 8.3
        self.assertEqual(self.path.read_bytes(), original)

    def test_allowed_change_is_written_in_one_undoable_session(self):
        result = self.call("part_params_set", {"path": str(self.path), "changes": [{"param": "n", "value": 8}]})
        self.assertFalse(result.is_error, result.text())
        session_id = data_of(result)["session"]
        self.assertIn(f"mkga undo {session_id}", result.text())
        self.assertIn(session_id, [info.id for info in self.store.sessions()])
        self.assertAlmostEqual(data_of(result)["volume_after_mm3"], spring_volume(8))

    def test_file_open_in_kompas_is_not_edited(self):
        self.kompas.app7.Documents.Open(str(self.path), True, False)
        result = self.call("part_params_set", {"path": str(self.path), "changes": [{"param": "n", "value": 8}]})
        self.assertTrue(result.is_error)
        self.assertIn("открыт в КОМПАС", result.text())
        self.assertEqual(self.proposals, [])

    def test_big_picture_is_left_out_but_file_is_written(self):
        from unittest import mock
        with mock.patch.object(param_tools, "MAX_IMAGE_BYTES", 10):
            preview = self.call("part_params_set", {"path": str(self.path), "preview": True,
                                                    "changes": [{"param": "n", "value": 8}]})
            self.assertFalse(preview.is_error, preview.text())
            self.assertNotIn("image", [c["type"] for c in preview.content])
            result = self.call("part_params_set", {"path": str(self.path), "changes": [{"param": "n", "value": 8}]})
        self.assertFalse(result.is_error, result.text())
        self.assertIn("mkga undo", result.text())

    def test_param_error_is_reported(self):
        result = self.call("part_params_set", {"path": str(self.path), "changes": [{"param": "half", "value": 3}]})
        self.assertTrue(result.is_error)
        self.assertIn("D1/2", result.text())


if __name__ == "__main__":
    unittest.main()
