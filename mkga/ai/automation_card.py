"""Карточка сохранённой автоматизации в переписке агента (A34): данные и фоновый запуск, без Tk.

После `automation_save` в окне агента появляется карточка «Запустить / Код / Экспорт». Здесь: разбор результата
инструмента и постановка запуска фоновым заданием (A36). Нажатие «Запустить» после формы с параметрами это
подтверждение человека; сам запуск идёт в процессе-исполнителе (`mkga.jobs`) шагом `automation_run`, откат
записанного доступен в «Истории» и в окне «Фоновые задания».
"""

from __future__ import annotations

from typing import Any

from .. import automations, jobs
from ..automations import Automation, AutomationError
from .result_card import _result_parts

__all__ = ["find_saved", "load_saved", "background_steps", "submit_background"]


def _kind(tool_name: Any) -> bool:
    name = str(tool_name or "").strip()
    short = name.rsplit("__", 1)[-1].rsplit(".", 1)[-1].rsplit(":", 1)[-1]
    return short in ("automation_save", "automation_merge", "automation_restore")


def find_saved(tool_name: str, result: Any) -> str | None:
    """id сохранённой автоматизации из результата `automation_save`; для ошибок и чужих инструментов None."""
    if not _kind(tool_name) or getattr(result, "is_error", False):
        return None
    if isinstance(result, dict) and result.get("is_error"):
        return None
    data, _image = _result_parts(result)
    info = data.get("automation") if isinstance(data, dict) else None
    aid = info.get("id") if isinstance(info, dict) else None
    return aid if isinstance(aid, str) and aid else None


def load_saved(aid: str) -> Automation:
    return automations.load(automations.automations_dir() / aid)


def background_steps(auto: Automation, values: dict | None) -> list[dict]:
    """Шаги задания: один `automation_run` с проверенными значениями полей."""
    params = automations.resolve_params(auto, values)
    automations.check_code(auto.code)
    return [{"tool": "automation_run", "arguments": {"id": auto.id, "params": params}}]


def submit_background(auto: Automation, values: dict | None, store: jobs.JobStore | None = None,
                      *, start_worker: bool = True) -> jobs.Job:
    """Поставить запуск в очередь фоновых заданий и (по умолчанию) запустить исполнителя."""
    steps = background_steps(auto, values)
    store = store or jobs.JobStore()
    try:
        job = store.submit(f"Автоматизация «{auto.name}»", steps, source="automation-card")
    except jobs.JobError as e:
        raise AutomationError(str(e)) from e
    if start_worker:
        store.ensure_worker()
    return job
