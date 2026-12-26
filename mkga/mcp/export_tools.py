"""Инструменты ИИ: экспорт всей сборки пачкой (A32 поверх ядра мода «Экспорт сборки», M05).

`assembly_export_preview` читает сохранённую сборку и показывает, какие файлы появятся. `assembly_export` после окна
подтверждения делает STEP, STL, DXF развёрток и PDF готовых чертежей и кладёт их в папку одной сессией отката.
Модели и чертежи только читаются; существующий файл заменяется только по `overwrite`.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..core import assembly_bulk as bulk, export
from ..core.export_com import KompasExporter
from ..core.kompas import KompasError
from ..core.safe_io import SafeIOError
from .create_tools import _confirm_answer
from .read_tools import BadPath, _connect, checked_part_path
from .tools import Tool, ToolEnv, ToolResult, error_result, text_result

MAX_SHOWN = 60
DEFAULT_FOLDER = "Экспорт"
EXPORTER = KompasExporter                      # подменяется в тестах


class _Refused(Exception):
    pass


def _plan(env: ToolEnv, arguments: dict):
    """(путь сборки, папка, план, замечания, КОМПАС)."""
    try:
        path = checked_part_path(arguments.get("path") or "")
    except BadPath as e:
        raise _Refused(str(e)) from e
    if path.suffix.lower() != ".a3d":
        raise _Refused(f"Нужна сборка .a3d, а не {path.name}")
    formats = [f for f in export.FORMATS if f in (arguments.get("formats") or [])]
    if not formats or len(set(arguments["formats"])) != len(formats):
        raise _Refused("Укажите formats: список из " + ", ".join(export.FORMATS))
    folder = str(arguments.get("folder") or "").strip() or str(path.parent / DEFAULT_FOLDER)
    if folder.startswith(("\\\\", "//")):
        raise _Refused(f"Сетевые и UNC-пути не поддерживаются: {folder}")
    kompas, problem = _connect(env)
    if kompas is None:
        raise _Refused(problem)
    try:
        listing = export.read_items(kompas, path, cancelled=env.cancelled)
        items = listing.items
        if any(arguments.get(key) not in (None, "") for key in ("name", "section", "material")):
            found = bulk.walk(kompas, path)
            chosen = bulk.select(found.parts.values(), name=arguments.get("name"),
                                 section=arguments.get("section"), material=arguments.get("material"))
            wanted = {str(info.path.resolve()).casefold() for info in chosen}
            items = [i for i in items if str(i.path.resolve()).casefold() in wanted]
        jobs = export.make_plan(items, {str(i.path): formats for i in items}, folder,
                                arguments.get("template") or export.DEFAULT_TEMPLATE,
                                subfolders=bool(arguments.get("subfolders")),
                                overwrite=bool(arguments.get("overwrite")),
                                executions={str(i.path): export.ALL_EMBODIMENTS for i in items}
                                if arguments.get("all_embodiments") else None)
    except re.error as e:
        raise _Refused(f"Неверное регулярное выражение в name: {e}") from e
    except (ValueError, KompasError, OSError) as e:
        raise _Refused(f"Не удалось подготовить экспорт: {e}") from e
    if not jobs:
        raise _Refused("Выгружать нечего: под фильтр и форматы не подошла ни одна деталь "
                       "(DXF бывает только у листовых деталей, PDF только там, где есть чертёж).")
    return path, Path(folder), jobs, listing.warnings, kompas


def _plan_lines(path: Path, folder: Path, jobs: list, warnings: list[str]) -> list[str]:
    todo = [j for j in jobs if j.status != "skip"]
    lines = [f"Экспорт сборки «{path.name}» в папку {folder}: файлов {len(todo)}."]
    for job in jobs[:MAX_SHOWN]:
        note = {"create": "", "overwrite": " (заменит существующий)",
                "skip": " (уже есть, пропускается)"}[job.status]
        lines.append(f"- {job.target.relative_to(folder)}: {export.FORMAT_LABELS[job.fmt]} из "
                     f"{job.item.path.name}{note}")
    if len(jobs) > MAX_SHOWN:
        lines.append(f"… и ещё {len(jobs) - MAX_SHOWN}")
    if warnings:
        lines.append("Замечания: " + "; ".join(warnings[:20]))
    return lines


def assembly_export_preview(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        path, folder, jobs, warnings, _kompas = _plan(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    lines = _plan_lines(path, folder, jobs, warnings)
    lines.append("Это список: файлы не созданы. Для экспорта вызовите assembly_export с теми же аргументами.")
    return text_result("\n".join(lines), {"files": [str(j.target) for j in jobs if j.status != "skip"]})


def assembly_export(env: ToolEnv, arguments: dict) -> ToolResult:
    if env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    try:
        path, folder, jobs, warnings, kompas = _plan(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    todo = [j for j in jobs if j.status != "skip"]
    if not todo:
        return text_result("Все файлы уже есть в папке, ничего не записано. Чтобы заменить их, укажите overwrite.")
    lines = _plan_lines(path, folder, jobs, warnings)
    proposal = {
        "schema": 1,
        "title": f"Экспорт сборки «{path.stem}»: файлов {len(todo)}",
        "tool": "assembly_export",
        "changes": [{"kind": "replace" if j.status == "overwrite" else "create", "path": str(j.target)}
                    for j in todo],
        "note": "\n".join(lines[1:]),
        "open": False,
    }
    try:
        allowed, _open = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        out = error_result(f"Окно подтверждения не ответило: {e}. Ничего не записано")
        out.log.update(decision="refused", files=[])
        return out
    if not allowed:
        out = text_result("Пользователь отклонил экспорт. Ничего не записано.")
        out.log.update(decision="refused", files=[])
        return out
    try:
        with env.backups().begin("mcp", f"Экспорт сборки «{path.stem}»") as session:
            report = export.run_jobs(jobs, EXPORTER(kompas), session, cancelled=env.cancelled)
    except (KompasError, SafeIOError, OSError) as e:
        return error_result(f"Экспорт не выполнен: {e}")
    saved = [str(j.target) for j in report.saved]
    result = report.lines()
    if saved:
        result.append(f"Папка: {folder}. Откат: хаб MKGA → «История изменений» или `mkga undo {session.info.id}`.")
    text = "\n".join(result)
    if report.failed and not saved:
        out = error_result(text)
    else:
        out = text_result(text, {"session": session.info.id, "files": saved})
    out.log.update(decision="allowed", files=saved, session=session.info.id)
    return out


_PROPERTIES = {
    "path": {"type": "string", "maxLength": 1000, "description": "Полный путь к сохранённой сборке .a3d"},
    "formats": {"type": "array", "description": "Что выгружать: step, stl (детали), dxf (развёртки листовых "
                                                "деталей), pdf (готовые чертежи .cdw рядом с моделями)"},
    "folder": {"type": "string", "maxLength": 1000,
               "description": f"Полный путь папки для файлов; по умолчанию «{DEFAULT_FOLDER}» рядом со сборкой"},
    "name": {"type": "string", "maxLength": 200,
             "description": "Регулярное выражение по наименованию и имени файла детали (без учёта регистра)"},
    "section": {"type": ["integer", "string"], "description": "Раздел спецификации: 20 «Детали», 25 и т. д."},
    "material": {"type": "string", "maxLength": 100, "description": "Подстрока материала детали"},
    "template": {"type": "string", "maxLength": 200,
                 "description": "Шаблон имени файла; поля {обозначение} {наименование} {количество} {исполнение} "
                                f"{{файл}}. По умолчанию «{export.DEFAULT_TEMPLATE}»"},
    "subfolders": {"type": "boolean", "description": "Разложить по папкам STEP, STL, DXF, PDF"},
    "all_embodiments": {"type": "boolean", "description": "Выгрузить все исполнения деталей, а не только то, что "
                                                          "сохранено в файле"},
    "overwrite": {"type": "boolean", "description": "Заменять уже существующие файлы (только по просьбе человека)"},
}
_SCHEMA = {"type": "object", "properties": _PROPERTIES, "required": ["path", "formats"],
           "additionalProperties": False}

TOOLS: list[Tool] = [
    Tool(
        name="assembly_export_preview",
        description="Список файлов, которые даст экспорт всей сборки: STEP и STL деталей, DXF развёрток, PDF готовых "
                    "чертежей, с именами и количеством. Ничего не создаёт.",
        input_schema=_SCHEMA,
        handler=assembly_export_preview,
        writes=False,
    ),
    Tool(
        name="assembly_export",
        description="Экспортировать всю сборку пачкой в папку: окно подтверждения со списком файлов, после «Разрешить» "
                    "запись одной сессией отката. Модели и чертежи только читаются. Перед вызовом сделайте "
                    "assembly_export_preview.",
        input_schema=_SCHEMA,
        handler=assembly_export,
        writes=True,
    ),
]
