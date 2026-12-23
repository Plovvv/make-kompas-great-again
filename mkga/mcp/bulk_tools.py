"""Инструменты ИИ: действия над всей сборкой (A32): состав с фильтром, масса по материалам, материал всем сразу.

`assembly_parts` и `assembly_mass` только читают сохранённую сборку (детали открываются скрыто, на чтение).
`assembly_material_preview` считает массу «до/после» на КОПИЯХ деталей, `assembly_material_apply` после окна
подтверждения («что изменится») записывает все затронутые детали одной сессией отката. Деталь, открытая в
КОМПАС, пропускается с пояснением: её файл заменить нельзя. Экспорт и переименование ждут модов M05 и M01.
"""

from __future__ import annotations

import contextlib
import re
import shutil
from pathlib import Path
from typing import Any

from ..core import assembly_bulk as bulk, inspect3d
from ..core.kompas import KompasError
from ..core.safe_io import BackupStore, SafeIOError
from .create_tools import _confirm_answer, _temp_dir
from .read_tools import BadPath, _connect, _num, checked_part_path
from .tools import Tool, ToolEnv, ToolResult, error_result, text_result

MAX_SHOWN = 60
_FILTERS = {
    "name": {"type": "string", "maxLength": 200,
             "description": "Регулярное выражение по наименованию и имени файла детали (без учёта регистра)"},
    "section": {"type": ["integer", "string"],
                "description": "Раздел спецификации: 25 или «Стандартные изделия» (весь крепёж), 20 «Детали», "
                               "30 «Прочие изделия»"},
    "material": {"type": "string", "maxLength": 100, "description": "Подстрока текущего материала детали"},
}
_PATH = {"type": "string", "maxLength": 1000, "description": "Полный путь к сохранённой сборке .a3d"}


class _Refused(Exception):
    pass


def _walk(env: ToolEnv, arguments: dict):
    raw = arguments.get("path")
    try:
        path = checked_part_path(raw or "")
    except BadPath as e:
        raise _Refused(str(e)) from e
    if path.suffix.lower() != ".a3d":
        raise _Refused(f"Нужна сборка .a3d, а не {path.name}")
    kompas, problem = _connect(env)
    if kompas is None:
        raise _Refused(problem)
    try:
        found = bulk.walk(kompas, path)
        chosen = bulk.select(found.parts.values(), name=arguments.get("name"),
                             section=arguments.get("section"), material=arguments.get("material"))
    except re.error as e:
        raise _Refused(f"Неверное регулярное выражение в name: {e}") from e
    except (ValueError, KompasError, OSError) as e:
        raise _Refused(f"Не удалось прочитать сборку: {e}") from e
    return kompas, path, found, chosen


def _line(info: bulk.PartInfo) -> str:
    mass = f"{_num(info.mass_g)} г" if info.mass_g is not None else "масса не прочитана"
    return (f"- «{info.name}» ({info.path.name}) × {info.quantity}: материал {info.material or '—'}, {mass}, "
            f"раздел {info.section if info.section is not None else '—'}")


def _problems(found: bulk.Walk) -> list[str]:
    return found.errors + [f"{i.path.name}: {i.error}" for i in found.parts.values() if i.error]


def assembly_parts(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        _k, path, found, chosen = _walk(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    lines = [f"Сборка «{path.name}»: деталей разных {len(found.parts)}, под фильтр подходит {len(chosen)}."]
    lines += [_line(i) for i in chosen[:MAX_SHOWN]]
    if len(chosen) > MAX_SHOWN:
        lines.append(f"… и ещё {len(chosen) - MAX_SHOWN}")
    problems = _problems(found)
    if problems:
        lines.append("Не прочитано (деталь открыта в КОМПАС или повреждена): " + "; ".join(problems))
    return text_result("\n".join(lines), {"parts": [i.as_dict() for i in chosen], "problems": problems})


def assembly_mass(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        _k, path, found, chosen = _walk(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    report = bulk.mass_report(chosen)
    lines = [f"Масса «{path.name}» по деталям под фильтр ({len(chosen)} шт.): {_num(report['total_g'])} г "
             f"({_num(report['total_g'] / 1000)} кг)."]
    for material, row in sorted(report["by_material"].items()):
        lines.append(f"- {material}: {_num(row['mass_g'])} г, {row['count']} шт.")
    if report["unknown"]:
        lines.append("Масса не прочитана: " + ", ".join(report["unknown"]))
    problems = _problems(found)
    if problems:
        lines.append("Не прочитано: " + "; ".join(problems))
    return text_result("\n".join(lines), {**report, "problems": problems})


# --- материал всем сразу ----------------------------------------------------------------------------

def _material_args(arguments: dict) -> tuple[str, float]:
    material = str(arguments.get("set_material") or "").strip()
    density = arguments.get("density_g_cm3")
    if not material:
        raise _Refused("Укажите set_material: имя нового материала")
    if not isinstance(density, (int, float)) or isinstance(density, bool) or not 0.05 <= density <= 25:
        raise _Refused("Укажите density_g_cm3: плотность материала в г/см³ (от 0,05 до 25)")
    return material, float(density)


def _build(env: ToolEnv, kompas, chosen: list[bulk.PartInfo], material: str, density: float):
    """Правка на копиях: [(информация, готовые байты, отчёт)] и список пропущенных деталей."""
    work = _temp_dir(env)
    done, skipped = [], []
    try:
        store = BackupStore(work / "backups")      # служебное хранилище во временной папке
        session = store.begin("mcp", "Предпросмотр материала (MCP)")
        for number, info in enumerate(chosen):
            if info.mass_g is not None and info.material == material and \
                    info.density_g_cm3 is not None and abs(info.density_g_cm3 - density) < 1e-9:
                skipped.append(f"{info.path.name}: материал уже такой")
                continue
            if inspect3d.is_open(kompas, info.path):
                skipped.append(f"{info.path.name}: открыта в КОМПАС, закройте её")
                continue
            source = work / f"{number}-in" / info.path.name
            result = work / f"{number}-out" / info.path.name
            source.parent.mkdir()
            result.parent.mkdir()
            shutil.copy2(info.path, source)
            report = bulk.set_material_copy(kompas, session, source, result, material, density)
            done.append((info, result.read_bytes(), report, info.path.stat()))
        session.commit()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return done, skipped


def _material_lines(path: Path, material: str, density: float, done, skipped) -> list[str]:
    before = sum((i.mass_g or 0.0) * i.quantity for i, _b, _r, _s in done)
    after = sum((r["mass_after_g"] or 0.0) * i.quantity for i, _b, r, _s in done)
    lines = [f"Материал «{material}» ({_num(density)} г/см³) для {len(done)} деталей сборки «{path.name}»:"]
    for info, _b, report, _s in done[:MAX_SHOWN]:
        lines.append(f"- «{info.name}» × {info.quantity}: {report['old_material'] or '—'} → {material}, "
                     f"масса {_num(report['mass_before_g'])} → {_num(report['mass_after_g'])} г")
    if len(done) > MAX_SHOWN:
        lines.append(f"… и ещё {len(done) - MAX_SHOWN}")
    lines.append(f"Масса этих деталей в сборке: {_num(before)} → {_num(after)} г.")
    if skipped:
        lines.append("Пропущено: " + "; ".join(skipped))
    return lines


def _prepare(env: ToolEnv, arguments: dict):
    material, density = _material_args(arguments)
    kompas, path, found, chosen = _walk(env, arguments)
    if not chosen:
        problems = _problems(found)
        raise _Refused("Под фильтр не подошла ни одна деталь: уточните name, section или material."
                       + (" Не прочитано (деталь открыта в КОМПАС или повреждена): " + "; ".join(problems)
                          if problems else ""))
    problems = _problems(found)
    try:
        done, skipped = _build(env, kompas, chosen, material, density)
    except (KompasError, OSError, SafeIOError) as e:
        raise _Refused(f"Материал не применился на копиях, детали не изменены: {e}") from e
    if not done:
        raise _Refused("Менять нечего. " + ("Пропущено: " + "; ".join(skipped) if skipped else ""))
    return path, material, density, done, skipped + problems


def assembly_material_preview(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        path, material, density, done, skipped = _prepare(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    lines = _material_lines(path, material, density, done, skipped)
    lines.append("Это предпросмотр на копиях: детали не изменены. Для записи вызовите assembly_material_apply "
                 "с теми же аргументами.")
    return text_result("\n".join(lines), {"files": [str(i.path) for i, *_ in done]})


def assembly_material_apply(env: ToolEnv, arguments: dict) -> ToolResult:
    if env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    try:
        path, material, density, done, skipped = _prepare(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    lines = _material_lines(path, material, density, done, skipped)
    proposal: dict[str, Any] = {
        "schema": 1,
        "title": f"Материал «{material}» для {len(done)} деталей сборки «{path.stem}»",
        "tool": "assembly_material_apply",
        "changes": [{"kind": "replace", "path": str(info.path)} for info, *_ in done],
        "note": "\n".join(lines[1:]),
        "open": False,
    }
    try:
        allowed, _open = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        out = error_result(f"Окно подтверждения не ответило: {e}. Детали не изменены")
        out.log.update(decision="refused", files=[])
        return out
    if not allowed:
        out = text_result("Пользователь отклонил изменение материала. Детали не изменены.")
        out.log.update(decision="refused", files=[])
        return out
    for info, _content, _report, stamp in done:
        now = info.path.stat() if info.path.is_file() else None
        if now is None or (now.st_mtime_ns, now.st_size) != (stamp.st_mtime_ns, stamp.st_size):
            return error_result(f"Пока ждали подтверждения, файл {info.path.name} изменился: ничего не записано, "
                                "повторите")
    session = env.backups().begin("mcp", f"Материал «{material}» для {len(done)} деталей")
    try:
        for info, content, _report, _stamp in done:
            session.write_bytes(info.path, content)
        session.commit()
    except BaseException as e:
        with contextlib.suppress(SafeIOError, OSError):
            session.rollback()
        if isinstance(e, (SafeIOError, OSError)):
            return error_result(f"Не удалось записать детали, всё возвращено как было: {e}")
        raise
    sid = session.info.id
    lines.append(f"Записано деталей: {len(done)}. Откат одной сессией: хаб MKGA → «История изменений» или "
                 f"`mkga undo {sid}`.")
    out = text_result("\n".join(lines), {"session": sid, "files": [str(i.path) for i, *_ in done]})
    out.log.update(decision="allowed", files=[str(i.path) for i, *_ in done], session=sid)
    return out


# --- реестр -----------------------------------------------------------------------------------------

def _schema(extra: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": {"path": _PATH, **_FILTERS, **(extra or {})},
            "required": ["path", *(required or [])], "additionalProperties": False}


_MATERIAL = {
    "set_material": {"type": "string", "maxLength": 100, "description": "Имя нового материала, например «Сталь 12Х18Н10Т»"},
    "density_g_cm3": {"type": "number", "description": "Плотность материала, г/см³"},
}

TOOLS: list[Tool] = [
    Tool(
        name="assembly_parts",
        description="Состав сохранённой сборки .a3d по деталям (подсборки раскрыты, повторы посчитаны) с материалом, "
                    "массой и разделом спецификации; фильтры name, section, material. Ничего не меняет. "
                    "«Весь крепёж» это section=25 (Стандартные изделия).",
        input_schema=_schema(),
        handler=assembly_parts,
        writes=False,
    ),
    Tool(
        name="assembly_mass",
        description="Масса сохранённой сборки .a3d по материалам (масса детали × количество); те же фильтры, что у "
                    "assembly_parts. Ничего не меняет.",
        input_schema=_schema(),
        handler=assembly_mass,
        writes=False,
    ),
    Tool(
        name="assembly_material_preview",
        description="Предпросмотр: задать материал всем деталям сборки под фильтр (name, section, material). "
                    "Считается на копиях: показывает, что изменится и как изменится масса. Файлы не трогает.",
        input_schema=_schema(_MATERIAL, ["set_material", "density_g_cm3"]),
        handler=assembly_material_preview,
        writes=False,
    ),
    Tool(
        name="assembly_material_apply",
        description="Задать материал всем деталям сборки под фильтр: окно подтверждения со списком деталей, после "
                    "«Разрешить» запись всех файлов одной сессией отката. Детали, открытые в КОМПАС, пропускаются. "
                    "Перед вызовом сделайте assembly_material_preview.",
        input_schema=_schema(_MATERIAL, ["set_material", "density_g_cm3"]),
        handler=assembly_material_apply,
        writes=True,
    ),
]
