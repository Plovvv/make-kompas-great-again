"""Логика мода без интерфейса: предпросмотр и выполнение (на ядре `mkga.core.rename`)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from mkga.core import rename
from mkga.core.api5 import document_path
from . import dialog


def active_file(kompas) -> str:
    """Путь активной детали или сборки КОМПАС (пусто, если нет или не сохранена)."""
    try:
        doc = kompas.app7.ActiveDocument
    except Exception:  # noqa: BLE001
        return ""
    path = document_path(doc) if doc is not None else None
    return str(path) if path and path.suffix.lower() in rename.SUPPORTED else ""


def make_plan(ctx, values: dict, log: Callable[[str, str], None]) -> rename.RenamePlan:
    """План по значениям полей окна. Без запущенного КОМПАС открытые документы не проверяются (об этом пишется)."""
    kompas = None
    try:
        kompas = ctx.kompas()
    except Exception as e:  # noqa: BLE001
        log(f"КОМПАС не подключён ({e}): открытые документы не проверены.", "muted")
    src = values.get("file", "").strip()
    if not src and kompas is not None:
        src = active_file(kompas)
    if not src:
        raise rename.RenameError("укажите файл или откройте сохранённую деталь или сборку в КОМПАС")
    folder = values.get("folder", "").strip() or str(Path(src).parent)
    return rename.plan_rename(src, values.get("new_name", ""), folder, kompas, relink=bool(values.get("relink")))


def preview(ctx, values: dict, log, set_changes) -> rename.RenamePlan:
    plan = make_plan(ctx, values, log)
    for line in plan.lines():
        log(line, "error" if line.startswith("НЕЛЬЗЯ") else ("muted" if line.startswith("Внимание") else ""))
    if plan.ok:
        with ctx.session("Переименование (предпросмотр)", dry_run=True) as session:
            rename.apply_rename(plan, ctx.kompas() if _has_kompas(ctx) else None, session)
            set_changes(session.changes)
        log("Предпросмотр готов: файлы не тронуты.", "ok")
    return plan


def _has_kompas(ctx) -> bool:
    try:
        ctx.kompas()
        return True
    except Exception:  # noqa: BLE001
        return False


def execute(ctx, values: dict, log, set_changes, ask: Callable[[str, str], bool],
            opener=None) -> rename.RenameResult | None:
    plan = make_plan(ctx, values, log)
    if not plan.ok:
        for line in plan.lines():
            log(line, "error" if line.startswith("НЕЛЬЗЯ") else "")
        return None
    if not ask("\n".join(plan.lines()), "Переименовать?"):
        log("Отменено.", "muted")
        return None
    kompas = ctx.kompas() if _has_kompas(ctx) else None
    title = values.get("title") or None
    marking = values.get("marking") or None
    with ctx.session(f"Переименование {plan.src.name} → {plan.dst.name}") as session:
        result = rename.apply_rename(plan, kompas, session, opener=opener or (dialog.DialogOpener(kompas) if plan.relink else None),
                                     log=lambda text: log(text, ""), title=title, marking=marking)
        set_changes(session.changes)
    for check in result.checks:
        log(check, "ok")
    log(f"Готово: {plan.dst.name}. Откат: журнал в хабе.", "ok")
    return result
