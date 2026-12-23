"""Инструменты ИИ: деталь «по месту» в открытой сборке (A28): `assembly_part_preview` и `assembly_part_add`.

Порядок для ИИ: `kompas_selection` (что выделено, номера с 0) -> `assembly_part_preview` (деталь по рецепту, расчёт
положения, на диск ничего) -> `assembly_part_add` (окно подтверждения, затем файл детали и рецепт рядом со сборкой,
вставка в ОТКРЫТУЮ сборку, сопряжения, проверка положения, сохранение сборки одной сессией отката).

Безопасность как у `model_edit_apply` (docs/PRINCIPLES.md, п. 1): сборка должна быть сохранена и без несохранённых
изменений; перед окном подтверждения деталь строится скрыто во временной папке; сборка человека меняется только
после «Разрешить»; сопряжения сверяются по положению (КОМПАС про их ошибку молчит), при расхождении компонент
удаляется и сборка не сохраняется.
"""

from __future__ import annotations

import base64
import shutil
from pathlib import Path
from typing import Any

from ..core import api5, constants as C, inplace, model_edit, selection
from ..core.fasten import FastenError
from ..core.inspect3d import render_image
from ..core.kompas import KompasError
from ..core.recipe import RecipeError, to_text
from ..core.recipe_build import build
from ..core.safe_io import SafeIOError
from .create_tools import (_check_targets, _close, _confirm_answer, _display_name, _name_stem, _num, _parse_recipe,
                           _preview, _snapshot_note, _stem, _temp_dir, _ToolError)
from ..recipe_cli import RECIPE_SUFFIX
from .read_tools import _connect, _readable, describe_selection
from .tools import Tool, ToolEnv, ToolResult, error_result, image_result, text_result

SAVE_FIRST = "Сначала сохраните сборку в КОМПАС (Ctrl+S) и повторите: иначе несохранённые изменения пропадут."


class _Refused(Exception):
    """Ставить деталь нельзя; текст для модели и человека."""


def _context(env: ToolEnv):
    """(КОМПАС, документ сборки, путь .a3d, описания выделенного)."""
    kompas, problem = _connect(env)
    if kompas is None:
        raise _Refused(problem)
    doc = kompas.active_document
    if doc is None:
        raise _Refused("В КОМПАС нет открытого документа: откройте сборку и выделите грани")
    if doc.DocumentType != C.ksDocumentAssembly:
        raise _Refused("Активный документ не сборка: деталь по месту ставится только в открытую сборку .a3d")
    path = api5.document_path(doc)
    if path is None or not path.is_file():
        raise _Refused("Сборка ещё ни разу не сохранена. " + SAVE_FIRST)
    changed = model_edit.is_changed(doc)
    if changed:
        raise _Refused("В открытой сборке есть несохранённые изменения. " + SAVE_FIRST)
    if changed is None:
        raise _Refused("Не удалось узнать, сохранена ли сборка: сохраните её и повторите")
    try:
        items = selection.read_selection(kompas, doc)
    except KompasError as e:
        raise _Refused(f"Не удалось прочитать выделение: {e}") from e
    if not items:
        raise _Refused("В сборке ничего не выделено: выделите грани или рёбра, к которым ставить деталь")
    return kompas, doc, path, items


def _prepare(env: ToolEnv, arguments: dict):
    try:
        recipe = _parse_recipe(arguments.get("recipe"))
        mates = inplace.parse_mates(arguments.get("mates"))
    except (RecipeError, FastenError) as e:
        raise _Refused(f"Запрос не принят: {e}") from e
    kompas, doc, path, items = _context(env)
    try:
        origin, matrix = inplace.plan_placement(items, mates)
    except FastenError as e:
        raise _Refused(f"Положение не рассчитать: {e}") from e
    stem = _stem(arguments.get("file_name") or _name_stem(recipe))
    return recipe, mates, kompas, doc, path, items, origin, matrix, stem


def _before_image(env: ToolEnv, kompas, path: Path) -> bytes | None:
    """Картинка сборки до вставки: по сохранённой копии, документ человека не трогается."""
    work = _temp_dir(env)
    try:
        with _readable(env, kompas, path) as (source, _note):
            if source == path:
                source = work / path.name
                shutil.copy2(path, source)
            from ..core.safe_io import BackupStore
            session = BackupStore(work / "backups").begin("mcp", "Картинка сборки")
            image = Path(render_image(kompas, source, work / "before.png", fmt="png", session=session)).read_bytes()
            session.commit()
            return image
    except (KompasError, OSError, SafeIOError):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _pose_lines(origin, matrix, mates, items) -> list[str]:
    lines = [f"Начало детали в сборке: ({', '.join(_num(v) for v in origin)}) мм."]
    for m in mates:
        what = "ось" if m.type == "coaxial" else "плоскость"
        extra = f" на {_num(m.value)} мм" if m.type == "distance" else ""
        at = f" через {list(m.at)}" if m.at else ""
        lines.append(f"- {m.type}: {what} детали {m.part}{at} к выделенному №{m.to}{extra}")
    return lines


def assembly_part_preview(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        recipe, mates, kompas, _doc, path, items, origin, matrix, stem = _prepare(env, arguments)
        preview = _preview(env, kompas, recipe, stem)
    except _Refused as e:
        return error_result(str(e))
    except RecipeError as e:
        return error_result(f"Рецепт не принят: {e}")
    except _ToolError as e:
        return error_result(str(e))
    bbox = preview.bbox_mm
    lines = [f"Предпросмотр: деталь «{_display_name(recipe, stem)}» в сборку «{path.name}», на диск ничего не записано.",
             f"Объём {_num(preview.volume_mm3)} мм³" + (f", габарит детали, мм: {', '.join(_num(v) for v in bbox)}"
                                                       if bbox else "") + ".",
             *_pose_lines(origin, matrix, mates, items),
             "Выделенное: " + selection.summary(items), describe_selection(items),
             "Положение проверяется по сопряжениям уже при добавлении (assembly_part_add)."]
    data = {"volume_mm3": preview.volume_mm3, "bbox_mm": list(bbox) if bbox else None,
            "origin": list(origin), "selection": items}
    return image_result("\n".join(lines), preview.image, data=data)


def assembly_part_add(env: ToolEnv, arguments: dict) -> ToolResult:
    if env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    replace = bool(arguments.get("replace", False))
    try:
        recipe, mates, kompas, doc, asm_path, items, origin, matrix, stem = _prepare(env, arguments)
        folder = asm_path.parent
        m3d, recipe_json = folder / f"{stem}.m3d", folder / f"{stem}{RECIPE_SUFFIX}"
        _check_targets([m3d, recipe_json], replace)
        canonical = to_text(recipe)
        preview = _preview(env, kompas, recipe, stem)
    except _Refused as e:
        return error_result(str(e))
    except (RecipeError, _ToolError) as e:
        return error_result(f"Не принято: {e}")

    before = _before_image(env, kompas, asm_path)
    name = _display_name(recipe, stem)
    note = "\n".join([f"Деталь «{name}» ставится в открытую сборку «{asm_path.name}».",
                      *_pose_lines(origin, matrix, mates, items)])
    proposal = {
        "schema": 1,
        "title": f"Добавить деталь «{name}» в сборку «{asm_path.stem}»",
        "tool": "assembly_part_add",
        "changes": [{"kind": "replace" if m3d.exists() else "create", "path": str(m3d)},
                    {"kind": "create", "path": str(recipe_json)},
                    {"kind": "replace", "path": str(asm_path)}],
        "image_png_base64": base64.b64encode(preview.image).decode("ascii"),
        "note": note,
        "open": False,
    }
    if before is not None:
        proposal["image_before_png_base64"] = base64.b64encode(before).decode("ascii")
    try:
        allowed, _open = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        out = error_result(f"Окно подтверждения не ответило: {e}. Сборка не изменена")
        out.log.update(decision="refused", files=[])
        return out
    if not allowed:
        out = text_result(f"Пользователь отклонил добавление детали в {asm_path}. Сборка не изменена.")
        out.log.update(decision="refused", files=[])
        return out

    snapshot_note = _snapshot_note(m3d) if replace else ""
    dirty = ("Сборка в КОМПАС могла измениться, но НЕ сохранена, файл прежний: закройте её без сохранения и "
             "откройте снова.")
    session = result = None
    try:
        _check_targets([m3d, recipe_json], replace)
        _doc_now = kompas.active_document
        if _doc_now is None or api5.document_path(_doc_now) != asm_path or model_edit.is_changed(_doc_now):
            raise _Refused("Пока ждали подтверждения, активный документ или сборка изменились: повторите")
        if selection.read_selection(kompas, _doc_now) != items:
            raise _Refused("Пока ждали подтверждения, выделение изменилось: ничего не записано, повторите")
        session = env.backups().begin("mcp", f"Добавить деталь {stem} в сборку {asm_path.stem}")
        result = build(recipe, kompas)
        result.part.save_as(session, m3d)
        session.write_text(recipe_json, canonical)
        _close(result)
        result = None
        inplace.add_in_place(kompas, doc, m3d, mates)
        kompas.save_as(session, doc, asm_path)
        session.commit()
    except _Refused as e:
        _abort(session, result)
        return error_result(str(e))
    except (RecipeError, FastenError, KompasError, SafeIOError, OSError, _ToolError) as e:
        _abort(session, result)
        return error_result(f"Деталь не добавлена: {e}. {dirty}")
    except BaseException:
        _abort(session, result)
        raise
    session_id = session.info.id
    lines = [f"Деталь «{name}» добавлена в сборку и сопряжена; сборка сохранена: {asm_path}",
             f"  деталь: {m3d}", f"  рецепт: {recipe_json}",
             "Положение сверено с сопряжениями.",
             *([snapshot_note] if snapshot_note else []),
             f"Откат: закройте сборку в КОМПАС (открытый файл Windows не даст заменить), потом хаб MKGA → "
             f"«История изменений» или `mkga undo {session_id}`."]
    data = {"files": [str(m3d), str(recipe_json), str(asm_path)], "session": session_id,
            "volume_mm3": preview.volume_mm3}
    out = image_result("\n".join(lines), preview.image, data=data)
    out.log.update(decision="allowed", files=data["files"], session=session_id)
    return out


def _abort(session, result) -> None:
    _close(result)
    if session is not None:
        try:
            session.rollback()
        except (SafeIOError, OSError):
            pass


_RECIPE = {"type": ["object", "string"],
           "description": "Рецепт новой детали (как у recipe_create) в её собственных координатах."}
_MATES = {
    "type": "array", "minItems": 1, "maxItems": 8,
    "description": "Сопряжения детали с выделенным в сборке. type: coincident, distance (с value, мм), parallel "
                   "(part XOY|XOZ|YOZ: плоскость детали, to: плоская грань) или coaxial (part OX|OY|OZ: ось детали, "
                   "to: цилиндрическая грань или круглое ребро; с at сопрягается отверстие детали). to это номер объекта в выделенном (kompas_selection, "
                   "с 0). Плоскость детали ложится на грань, нормаль плоскости детали смотрит по нормали грани: "
                   "тело, выдавленное вдоль +нормали плоскости, окажется снаружи от материала.",
    "items": {"type": "object", "properties": {
        "type": {"type": "string", "enum": ["coincident", "distance", "parallel", "coaxial"]},
        "part": {"type": "string", "enum": ["XOY", "XOZ", "YOZ", "OX", "OY", "OZ"]},
        "to": {"type": "integer", "minimum": 0},
        "value": {"type": "number"},
        "at": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
               "description": "только coaxial: отверстие детали, ось которого через точку [u, v] мм (две другие "
                              "координаты детали; при part=OZ это x, y). Без at берётся сама ось детали. Два "
                              "coaxial с at задают и поворот детали вокруг нормали (шаблон отверстий)."}},
        "required": ["type", "part", "to"], "additionalProperties": False},
}

TOOLS: list[Tool] = [
    Tool(
        name="assembly_part_preview",
        description="Деталь по месту в открытой сборке, предпросмотр: построить деталь по рецепту скрытно, рассчитать "
                    "её положение по сопряжениям с выделенными гранями открытой сборки, показать картинку и расчёт. "
                    "Сначала kompas_selection (номера выделенного). Сборка должна быть сохранена. На диск и в сборку "
                    "ничего не пишется.",
        input_schema={"type": "object", "properties": {"recipe": _RECIPE, "mates": _MATES,
                                                       "file_name": {"type": "string", "maxLength": 200}},
                      "required": ["recipe", "mates"], "additionalProperties": False},
        handler=assembly_part_preview,
        writes=False,
    ),
    Tool(
        name="assembly_part_add",
        description="Деталь по месту: после окна подтверждения («было/стало») записать деталь и её рецепт рядом со "
                    "сборкой, вставить в ОТКРЫТУЮ сборку, сопрячь с выделенным, проверить положение и сохранить "
                    "сборку одной сессией отката. При расхождении положения деталь из сборки убирается. Сначала "
                    "assembly_part_preview.",
        input_schema={"type": "object", "properties": {"recipe": _RECIPE, "mates": _MATES,
                                                       "file_name": {"type": "string", "maxLength": 200},
                                                       "replace": {"type": "boolean"}},
                      "required": ["recipe", "mates"], "additionalProperties": False},
        handler=assembly_part_add,
        writes=True,
    ),
]
