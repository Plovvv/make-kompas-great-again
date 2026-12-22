"""Инструменты ИИ: правка открытой (или сохранённой) детали с откатом (A26).

`model_info` читает деталь, `model_edit_preview` показывает результат правки на КОПИИ, `model_edit_apply`
после окна подтверждения («было/стало») применяет правку и записывает файл одной сессией отката.

Безопасность (docs/PRINCIPLES.md, п. 1):

- чтение и предпросмотр идут только по копии во временной папке MKGA: документ человека не трогается;
- деталь должна быть сохранена и без несохранённых изменений, иначе копия их не увидит, а запись затёрла бы;
- открытый в КОМПАС документ меняется только после «Разрешить», результат сверяется с предпросмотром и
  сохраняется через `Kompas.save_as` внутри сессии; закрытый файл заменяется готовой копией через сессию;
- документ человека не закрывается.
"""

from __future__ import annotations

import base64
import contextlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core import api5, constants as C, inspect3d, model_edit, params3d
from ..core.expr import RecipeError
from ..core.kompas import KompasError
from ..core.safe_io import BackupStore, SafeIOError
from .create_tools import _confirm_answer, _snapshot_note, _temp_dir
from .read_tools import BadPath, _connect, _num, _readable, _tree_line, checked_part_path
from .tools import Tool, ToolEnv, ToolResult, error_result, image_result, text_result

MAX_EDITS = 20
MAX_IMAGE_BYTES = 120_000      # как у part_params_set: весь результат ограничен 200 КБ
IMAGE_DPI = 72
SAVE_FIRST = ("Сначала сохраните деталь в КОМПАС (Ctrl+S) и повторите: правка идёт по файлу, а несохранённые "
              "изменения пропали бы.")


class _Refused(Exception):
    """Правку делать нельзя; текст для модели и человека."""


def _target(env: ToolEnv, arguments: dict) -> tuple[Any, Path, Any]:
    """(КОМПАС, путь детали, открытый документ или None). Без `path` берётся активный документ."""
    raw = arguments.get("path")
    path = None
    if raw:
        try:
            path = checked_part_path(raw)
        except BadPath as e:
            raise _Refused(str(e)) from e
    kompas, problem = _connect(env)
    if kompas is None:
        raise _Refused(problem)
    if path is None:
        doc = kompas.active_document
        if doc is None:
            raise _Refused("В КОМПАС нет открытого документа: откройте деталь или передайте path")
        if doc.DocumentType != C.ksDocumentPart:
            raise _Refused("Активный документ не деталь: правка работает с деталями .m3d")
        path = api5.document_path(doc)
        if path is None or not path.is_file():
            raise _Refused("Деталь ещё ни разу не сохранена. " + SAVE_FIRST)
    if path.suffix.lower() != ".m3d":
        raise _Refused(f"Правка работает только с деталью .m3d, а не {path.name}")
    return kompas, path, model_edit.find_open(kompas, path)


def _check_saved(doc) -> None:
    changed = model_edit.is_changed(doc)
    if changed:
        raise _Refused("В открытой детали есть несохранённые изменения. " + SAVE_FIRST)
    if changed is None:
        raise _Refused("Не удалось узнать, сохранена ли открытая деталь: сохраните и закройте её, потом повторите")


# --- чтение -----------------------------------------------------------------------------------------

def model_info(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        kompas, path, doc = _target(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    try:
        with _readable(env, kompas, path) as (source, _note):
            if source == path:                       # файл закрыт: всё равно читаем только копию
                work = _temp_dir(env)
                source = work / path.name
                shutil.copy2(path, source)
            else:
                work = None
            try:
                summary = inspect3d.summarize(kompas, source)
                with params3d._opened(kompas, source, read_only=False) as copy:
                    params = params3d.read_params(copy.TopPart)
                    circles = model_edit.read_circles(copy.TopPart)
            finally:
                if work is not None:
                    shutil.rmtree(work, ignore_errors=True)
    except (KompasError, OSError) as e:
        return error_result(f"Не удалось прочитать {path.name}: {e}")

    changed = model_edit.is_changed(doc) if doc is not None else False
    lines = [f"Деталь «{path.name}»: {path}",
             "Открыта в КОМПАС." if doc is not None else "В КОМПАС не открыта."]
    if changed:
        lines.append("ЕСТЬ несохранённые изменения (здесь показано то, что в файле). " + SAVE_FIRST)
    lines.append(f"Объём {_num(summary['volume_mm3'])} мм³, габарит, мм: "
                 f"{', '.join(_num(v) for v in summary['bbox_mm'])}.")
    if summary.get("warning"):
        lines.append(summary["warning"])
    lines.append("Дерево построения:")
    lines += [_tree_line(i, item) for i, item in enumerate(summary["tree"], 1)]
    editable = [p for p in params if p.editable]
    if editable:
        lines.append("Размеры для changes (ключ в «»):")
        lines += [f"- «{p.key}» = {_num(p.value)}{p.unit}" for p in editable]
    if circles:
        lines.append("Окружности эскизов для circles (эскиз, номер, центр в координатах эскиза, радиус):")
        lines += [f"- {c['sketch']} #{c['index']}: x={_num(c['x'])} y={_num(c['y'])} r={_num(c['r'])}"
                  for c in circles[:100]]
    data = {"file": path.name, "path": str(path), "open": doc is not None, "unsaved": bool(changed),
            "params": [p.as_dict() for p in params], "circles": circles[:100], "summary": summary}
    return text_result("\n".join(lines), data)


# --- предпросмотр на копии --------------------------------------------------------------------------

@dataclass
class _Preview:
    report: model_edit.Report
    before: bytes
    after: bytes
    result: bytes          # готовый файл .m3d после правки


def _preview(env: ToolEnv, kompas, path: Path, prepared: dict) -> _Preview:
    work = _temp_dir(env)
    try:
        source, edited = work / path.name, work / "after" / path.name
        shutil.copy2(path, source)
        edited.parent.mkdir()
        store = BackupStore(work / "backups")          # служебное хранилище во временной папке
        session = store.begin("mcp", "Предпросмотр правки (MCP)")

        def picture(of: Path, name: str) -> bytes:
            return Path(inspect3d.render_image(kompas, of, work / name, fmt="png", dpi=IMAGE_DPI,
                                               session=session)).read_bytes()

        before = picture(source, "before.png")
        with params3d._opened(kompas, source, read_only=False) as doc:
            report = model_edit.apply_edit(kompas, doc, prepared)
            kompas.save_as(session, doc, edited)
        after = picture(edited, "after.png")
        session.commit()
        return _Preview(report, before, after, edited.read_bytes())
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _report_lines(path: Path, report: model_edit.Report) -> list[str]:
    lines = [f"Правка «{path.name}»:"]
    for change in report.changed:
        unit = f" {change['unit']}" if change["unit"] else ""
        lines.append(f"- «{change['param']}»: {_num(change['old'])} → {_num(change['new'])}{unit}")
    for circle in report.circles:
        old, new = circle["old"], circle["new"]
        parts = [f"{k} {_num(old[k])} → {_num(new[k])}" for k in ("r", "x", "y") if old[k] != new[k]]
        lines.append(f"- {circle['sketch']}, окружность {circle['index']}: {', '.join(parts) or 'без изменений'}")
    lines += [f"- новый элемент: {name}" for name in report.added]
    lines += [f"- имя: «{item['old']}» → «{item['new']}»" for item in report.renamed]
    lines.append(f"Объём: {_num(report.volume_before)} → {_num(report.volume_after)} мм³.")
    if report.bbox_before and report.bbox_after:
        lines.append("Габарит, мм: " + ", ".join(_num(v) for v in report.bbox_before) + " → "
                     + ", ".join(_num(v) for v in report.bbox_after) + ".")
    lines.append("Все элементы дерева построились.")
    return lines


def _data(path: Path, report: model_edit.Report) -> dict:
    return {"file": path.name, "path": str(path), "changed": report.changed, "circles": report.circles,
            "added": report.added, "renamed": report.renamed,
            "volume_before_mm3": report.volume_before, "volume_after_mm3": report.volume_after,
            "bbox_after_mm": list(report.bbox_after) if report.bbox_after else None}


def _result(lines: list[str], image: bytes, data: dict) -> ToolResult:
    if len(image) > MAX_IMAGE_BYTES:
        return text_result("\n".join(lines + ["Картинка слишком большая для ответа (она есть в окне "
                                              "подтверждения)."]), data)
    return image_result("\n".join(lines), image, data=data)


def _prepare_and_preview(env: ToolEnv, arguments: dict):
    for key in ("changes", "circles", "ops", "rename"):
        if len(arguments.get(key) or []) > (200 if key == "ops" else MAX_EDITS):
            raise _Refused(f"{key}: слишком много изменений за раз")
    prepared = model_edit.prepare(arguments)           # ошибки рецепта видны до КОМПАСа
    kompas, path, doc = _target(env, arguments)
    if doc is not None:
        _check_saved(doc)
    stat = path.stat()
    preview = _preview(env, kompas, path, prepared)
    return kompas, path, prepared, preview, (stat.st_mtime_ns, stat.st_size)


def model_edit_preview(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        _kompas, path, _prepared, preview, _stamp = _prepare_and_preview(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    except RecipeError as e:
        return error_result(f"Правка не принята: {e}")
    except (KompasError, OSError) as e:
        return error_result(f"Правка не построилась, деталь не изменена: {e}")
    lines = _report_lines(path, preview.report)
    lines.append("Это предпросмотр на копии: деталь не изменена. Для записи вызовите model_edit_apply.")
    return _result(lines, preview.after, _data(path, preview.report))


# --- запись -----------------------------------------------------------------------------------------

def model_edit_apply(env: ToolEnv, arguments: dict) -> ToolResult:
    if env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    try:
        kompas, path, prepared, preview, stamp = _prepare_and_preview(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    except RecipeError as e:
        return error_result(f"Правка не принята: {e}")
    except (KompasError, OSError) as e:
        return error_result(f"Правка не построилась, деталь не изменена: {e}")

    lines = _report_lines(path, preview.report)
    proposal = {
        "schema": 1,
        "title": f"Изменить деталь «{path.stem}»",
        "tool": "model_edit_apply",
        "changes": [{"kind": "replace", "path": str(path)}],
        "image_before_png_base64": base64.b64encode(preview.before).decode("ascii"),
        "image_png_base64": base64.b64encode(preview.after).decode("ascii"),
        "note": "\n".join(lines[1:]),
        "open": False,
    }
    try:
        allowed, _open = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        out = error_result(f"Окно подтверждения не ответило: {e}. Деталь не изменена")
        out.log.update(decision="refused", files=[])
        return out
    if not allowed:
        out = text_result(f"Пользователь отклонил изменение {path}. Деталь не изменена.")
        out.log.update(decision="refused", files=[])
        return out

    now = path.stat() if path.is_file() else None
    if now is None or (now.st_mtime_ns, now.st_size) != stamp:
        return error_result(f"Пока ждали подтверждения, файл {path.name} изменился: ничего не записано, повторите")
    doc = model_edit.find_open(kompas, path)
    snapshot_note = _snapshot_note(path)
    try:
        if doc is not None:
            _check_saved(doc)
        session = env.backups().begin("mcp", f"Изменить деталь {path.stem}")
        if doc is None:
            _write_file(session, path, preview.result)
        else:
            _write_open(kompas, session, doc, path, prepared, preview.report)
    except _Refused as e:
        return error_result(str(e))
    except (RecipeError, KompasError, SafeIOError, OSError) as e:
        return error_result(f"Не удалось изменить {path.name}: {e}")

    session_id = session.info.id
    lines.append(f"Файл записан: {path}")
    if doc is not None:
        lines.append("Деталь в КОМПАС уже изменена и сохранена.")
        lines.append(f"Откат: сначала закройте деталь в КОМПАС (открытый файл Windows не даст заменить), потом "
                     f"хаб MKGA → «История изменений» или `mkga undo {session_id}`.")
    else:
        lines.append(f"Откат: хаб MKGA → «История изменений» или команда `mkga undo {session_id}`.")
    if snapshot_note:
        lines.append(snapshot_note)
    data = _data(path, preview.report)
    data["session"] = session_id
    out = _result(lines, preview.after, data)
    out.log.update(decision="allowed", files=[str(path)], session=session_id)
    return out


def _write_file(session, path: Path, content: bytes) -> None:
    try:
        session.write_bytes(path, content)
        session.commit()
    except BaseException:
        session.rollback()
        raise


def _write_open(kompas, session, doc, path: Path, prepared: dict, expected: model_edit.Report) -> None:
    """Повторить правку в открытом документе человека и сохранить. Документ не закрывается."""
    dirty = ("Деталь в КОМПАС могла измениться, но НЕ сохранена, файл прежний: закройте её без сохранения и "
             "откройте снова.")
    try:
        report = model_edit.apply_edit(kompas, doc, prepared)
        if abs(report.volume_after - expected.volume_after) > 1e-6 * max(1.0, abs(expected.volume_after)):
            raise _Refused(f"Объём после правки {_num(report.volume_after)} мм³ не совпал с предпросмотром "
                           f"{_num(expected.volume_after)} мм³. {dirty}")
        kompas.save_as(session, doc, path)
        session.commit()
    except _Refused:
        _rollback(session)
        raise
    except BaseException as e:
        _rollback(session)
        if isinstance(e, (RecipeError, KompasError, SafeIOError, OSError)):
            raise _Refused(f"Не удалось изменить открытую деталь: {e}. {dirty}") from e
        raise


def _rollback(session) -> None:
    """Откат после неудачи; открытый в КОМПАС файл может не дать себя заменить, исходную ошибку это не прячет."""
    with contextlib.suppress(SafeIOError, OSError):
        session.rollback()


# --- реестр -----------------------------------------------------------------------------------------

_PATH = {"type": "string", "maxLength": 1000,
         "description": "Полный путь к детали .m3d; без него берётся деталь, активная в КОМПАС"}

_EDIT_PROPERTIES = {
    "path": _PATH,
    "changes": {
        "type": "array", "description": "Размеры из model_info: [{\"param\": ключ в «», \"value\": число}]",
        "items": {"type": "object", "properties": {
            "param": {"type": "string", "maxLength": 300},
            "value": {"type": "number", "minimum": -1000000, "maximum": 1000000}},
            "required": ["param", "value"], "additionalProperties": False},
    },
    "circles": {
        "type": "array", "description": "Окружности эскизов из model_info: радиус (r) или центр (x, y)",
        "items": {"type": "object", "properties": {
            "sketch": {"type": "string", "maxLength": 300}, "index": {"type": "integer", "minimum": 0},
            "r": {"type": "number", "minimum": 0.001, "maximum": 1000000},
            "x": {"type": "number", "minimum": -1000000, "maximum": 1000000},
            "y": {"type": "number", "minimum": -1000000, "maximum": 1000000}},
            "required": ["sketch", "index"], "additionalProperties": False},
    },
    "ops": {
        "type": "array", "description": "Новые операции в конец дерева, формат ops из рецепта (sketch, extrude, "
                                        "cut_extrude, hole, fillet, chamfer, pattern_*, mirror, shell и т. д.)",
        "items": {"type": "object"},
    },
    "params": {"type": "object", "description": "Параметры для выражений в ops, как в рецепте"},
    "props": {"type": "object", "description": "Свойства детали, как props рецепта (title, material, marking)"},
    "rename": {
        "type": "array", "description": "Имена операций: feature это имя из дерева, в том числе нового элемента (как в "
                                          "отчёте model_edit_preview), или id новой операции, у которой есть id",
        "items": {"type": "object", "properties": {
            "feature": {"type": "string", "maxLength": 300}, "name": {"type": "string", "maxLength": 200}},
            "required": ["feature", "name"], "additionalProperties": False},
    },
    "expect": {"type": "object", "description": "Ожидаемые volume_mm3 и/или bbox_mm ПОСЛЕ правки"},
}

_SCHEMA = {"type": "object", "properties": _EDIT_PROPERTIES, "additionalProperties": False}

TOOLS: list[Tool] = [
    Tool(
        name="model_info",
        description="Разобрать деталь, открытую в КОМПАС (или по path): дерево построения, размеры, которые можно "
                    "менять, окружности эскизов, объём и габарит. Вызывайте перед правкой. Только чтение.",
        input_schema={"type": "object", "properties": {"path": _PATH}, "additionalProperties": False},
        handler=model_info,
        writes=False,
    ),
    Tool(
        name="model_edit_preview",
        description="Показать результат правки готовой детали на копии: новые объём, габарит и картинка. "
                    "Ничего не меняет.",
        input_schema=_SCHEMA,
        handler=model_edit_preview,
        writes=False,
    ),
    Tool(
        name="model_edit_apply",
        description="Изменить готовую деталь (в том числе открытую в КОМПАС): размеры, окружности эскизов, новые "
                    "операции, имена. Человек видит окно «было/стало»; запись идёт одной сессией отката. Деталь "
                    "должна быть сохранена и без несохранённых изменений.",
        input_schema=_SCHEMA,
        handler=model_edit_apply,
        writes=True,
    ),
]
