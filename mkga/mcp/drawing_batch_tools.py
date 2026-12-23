"""Инструмент ИИ: чертежи пачкой (A29 + A36): `drawing_batch`.

Агент передаёт список деталей `.m3d` или сборку `.a3d` (берутся все разные детали сборки, каждая один раз).
Человек подтверждает всё одним окном, дальше пакет идёт в фоне (`mkga/jobs.py`) одним шагом: чертёж каждой
детали строится готовыми `drawing_create`-функциями, сбой на одной детали не останавливает остальные, уже
существующий `.cdw` без `replace=true` не трогается. Итог: что готово, что пропущено, предупреждения, ошибки.
Каждая деталь пишется своей сессией отката, поэтому «Отмена» задания убирает сделанные чертежи.
"""

from __future__ import annotations

from pathlib import Path

from .. import jobs
from ..core import drawing_layout as dl
from ..core.kompas import KompasError
from ..core.safe_io import SafeIOError
from . import drawing_tools as dt
from .job_tools import _confirm
from .read_tools import BadPath, _connect, checked_part_path
from .tools import Tool, ToolEnv, ToolResult, error_result, text_result

MAX_PARTS = 100
#: настройки чертежа, общие для всех деталей пакета
_OPTIONS = ("format", "scale", "views", "section", "requirements", "dimensions")


def _options(arguments: dict) -> dict:
    return {k: arguments[k] for k in _OPTIONS if k in arguments}


def _resolve(env: ToolEnv, arguments: dict) -> tuple[list[Path], list[str]]:
    """Детали пакета без повторов и замечания к списку."""
    notes: list[str] = []
    found: dict[str, Path] = {}
    for raw in arguments.get("paths") or []:
        try:
            path = checked_part_path(raw)
        except BadPath as e:
            notes.append(str(e))
            continue
        if path.suffix.lower() != ".m3d":
            notes.append(f"Пропущено {path.name}: чертёж строится по детали .m3d")
            continue
        found.setdefault(str(path).casefold(), path)
    assembly = arguments.get("assembly")
    if assembly:
        from ..core import assembly_bulk as bulk
        try:
            top = checked_part_path(assembly)
        except BadPath as e:
            raise ValueError(str(e)) from e
        if top.suffix.lower() != ".a3d":
            raise ValueError(f"В assembly нужна сборка .a3d, а не {top.name}")
        kompas, problem = _connect(env)
        if kompas is None:
            raise ValueError(problem)
        try:
            walked = bulk.walk(kompas, top, read_props=False)
        except (KompasError, OSError) as e:
            raise ValueError(f"Не удалось прочитать сборку: {e}") from e
        notes += walked.errors
        for info in walked.parts.values():
            found.setdefault(str(info.path).casefold(), info.path)
    paths = list(found.values())
    if not paths:
        raise ValueError("Нет ни одной детали: передайте paths (.m3d) или assembly (.a3d). " + " ".join(notes))
    if len(paths) > MAX_PARTS:
        raise ValueError(f"Деталей {len(paths)}, в одном пакете не больше {MAX_PARTS}: разбейте на несколько")
    return paths, notes


def _state(path: Path, replace: bool) -> str:
    target = path.with_suffix(".cdw")
    if not target.exists():
        return "создать"
    return "заменить" if replace else "пропустить: чертёж уже есть"


def _submit(env: ToolEnv, paths: list[Path], notes: list[str], arguments: dict) -> ToolResult:
    replace = bool(arguments.get("replace"))
    step = {"tool": "drawing_batch", "arguments": dict(_options(arguments), paths=[str(p) for p in paths],
                                                       replace=replace)}
    title = arguments.get("title") or f"Чертежи пачкой ×{len(paths)}"
    lines = [f"{p.stem}.cdw: {_state(p, replace)}" for p in paths] + notes
    note = (f"Чертежи {len(paths)} деталей строятся в фоне одним заданием, окно агента свободно. Существующие "
            f"чертежи {'заменяются' if replace else 'не трогаются'}. Сбой одной детали не останавливает остальные; "
            f"отмена откатывает сделанное.")
    allowed, problem = _confirm(env, f"Фоновое задание «{title}»", note, lines)
    if problem:
        return error_result(problem)
    if not allowed:
        out = text_result("Пользователь отклонил пакет чертежей. Ничего не поставлено.")
        out.log.update(decision="refused", files=[])
        return out
    store = jobs.JobStore()
    try:
        job = store.submit(title, [step], source=env.source)
    except jobs.JobError as e:
        return error_result(str(e))
    started = store.ensure_worker()
    out = text_result(f"Пакет из {len(paths)} чертежей поставлен в очередь (задание {job.id}). "
                      f"{'Исполнитель запущен.' if started else 'Исполнитель уже работает.'} Ход: job_status, "
                      f"итог придёт по готовности.", {"id": job.id, "parts": len(paths)})
    out.log.update(decision="allowed", files=[], job=job.id)
    return out


def _run(env: ToolEnv, paths: list[Path], arguments: dict) -> ToolResult:
    """Сам пакет (в процессе-исполнителе, подтверждение уже получено)."""
    replace = bool(arguments.get("replace"))
    options = _options(arguments)
    done: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []
    warned: list[str] = []
    files: list[str] = []
    cancelled = False
    for index, path in enumerate(paths, 1):
        if env.cancelled():
            cancelled = True
            break
        target = path.with_suffix(".cdw")
        if target.is_symlink() or target.is_dir():
            failed.append(f"{path.name}: нельзя записать чертёж по пути {target}")
            continue
        if target.exists() and not replace:
            skipped.append(f"{path.name}: чертёж уже есть")
            continue
        env.log(f"[{index}/{len(paths)}] {path.name}")
        try:
            kompas, source = dt._source(env, {"path": str(path)})
            built = dt._build(env, kompas, source, dict(options), render=False)
            session = env.backups().begin("mcp", f"Чертёж детали {path.stem} (пакет)")
            try:
                session.write_bytes(target, built.content)
                session.commit()
            except BaseException:
                session.rollback()
                raise
        except (dt._Refused, dl.LayoutError, KompasError, SafeIOError, OSError) as e:
            failed.append(f"{path.name}: {e}")
            continue
        except Exception as e:  # noqa: BLE001 - сбой одной детали не должен останавливать пакет
            failed.append(f"{path.name}: {type(e).__name__}: {e}")
            continue
        done.append(path.name)
        files.append(str(target))
        warned += [f"{path.name}: {w}" for w in built.report.warnings]

    lines = [f"Чертежей: готово {len(done)}, пропущено {len(skipped)}, ошибок {len(failed)} из {len(paths)}."]
    if cancelled:
        lines.insert(0, "Отменено: оставшиеся детали не обработаны, сделанное откатывается.")
    lines += [f"Готово: {n}" for n in done] + [f"Пропущено: {n}" for n in skipped]
    lines += [f"Внимание: {w}" for w in warned] + [f"Ошибка: {e}" for e in failed]
    lines.append("Допуски, шероховатость и фамилии не заполняются: проверьте чертежи в КОМПАС.")
    data = {"done": done, "skipped": skipped, "failed": failed, "warnings": warned, "cancelled": cancelled}
    # шаг считается неудачным только если не вышло ничего (и не из-за пропусков) или просили отменить
    ok = not cancelled and (bool(done) or bool(skipped) or not failed)
    out = text_result("\n".join(lines), data) if ok else error_result("\n".join(lines))
    out.log.update(files=files, decision="allowed")
    return out


def drawing_batch(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        paths, notes = _resolve(env, arguments)
    except ValueError as e:
        return error_result(str(e))
    if env.source == "job":
        return _run(env, paths, arguments)
    return _submit(env, paths, notes, arguments)


_SCHEMA = {
    "type": "object",
    "properties": dict(dt._SCHEMA["properties"], **{
        "paths": {"type": "array", "maxItems": MAX_PARTS, "items": {"type": "string", "maxLength": 1000},
                  "description": "Полные пути деталей .m3d"},
        "assembly": {"type": "string", "maxLength": 1000,
                     "description": "Полный путь сборки .a3d: чертёж каждой её разной детали (один на файл)"},
        "title": {"type": "string", "maxLength": 120, "description": "Короткое название задания по-русски"},
    }),
    "additionalProperties": False,
}
for _key in ("path", "stamp"):          # в пакете у каждой детали своя основная надпись, путь один не годится
    _SCHEMA["properties"].pop(_key, None)

TOOLS: list[Tool] = [
    Tool(name="drawing_batch",
         description="Чертежи пачкой: список деталей .m3d (paths) или сборка .a3d (assembly, каждая разная деталь "
                     "один раз). Человек подтверждает одним окном, пакет идёт в фоне: сбой одной детали не "
                     "останавливает остальные, готовые чертежи не перезаписываются без replace=true. Итог со "
                     "списком готовых, пропущенных, предупреждений и ошибок придёт по готовности (job_status).",
         input_schema=_SCHEMA, handler=drawing_batch, writes=True),
]
