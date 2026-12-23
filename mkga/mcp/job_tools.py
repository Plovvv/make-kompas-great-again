"""Инструменты ИИ: фоновые задания (A36). Подробно: docs/JOBS.md, ядро очереди: `mkga/jobs.py`.

`job_submit` ставит в очередь список шагов (инструменты MCP) после ОДНОГО окна подтверждения на всё задание; шаги
потом идут в процессе-исполнителе без новых окон, окно агента свободно. `job_status` и `job_list` читают состояние,
`job_cancel` останавливает после текущего шага и откатывает сделанное, `job_rollback` откатывает законченное.
"""

from __future__ import annotations

import dataclasses
from typing import Callable

from .. import jobs
from ..jobs import JobError, JobStore, StepResult
from .create_tools import _confirm_answer
from .tools import (Tool, ToolEnv, ToolInputError, ToolResult, all_tools, call_tool, check_arguments, error_result,
                    find_tool, text_result)

#: инструменты, которые в шаги не годятся: сами задания и план окна
_NOT_STEPS = set(jobs.JOB_TOOLS) | {"plan_update"}


def _confirm(env: ToolEnv, title: str, note: str, lines: list[str]) -> tuple[bool, str]:
    if env.confirm is None:
        return False, "Окно подтверждения недоступно: задание не поставлено"
    proposal = {"schema": 1, "title": title, "tool": "job", "note": note,
                "changes": [{"kind": "replace", "path": line} for line in lines] or
                           [{"kind": "replace", "path": title}]}
    try:
        allowed, _ = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        return False, f"Окно подтверждения не ответило: {e}. Ничего не сделано"
    return allowed, ""


def _describe(step: dict) -> str:
    args = ", ".join(f"{k}={v!r}"[:60] for k, v in (step.get("arguments") or {}).items())
    return f"{step['tool']}({args})"[:300]


def job_submit(env: ToolEnv, arguments: dict) -> ToolResult:
    tools = all_tools()
    steps = []
    for number, raw in enumerate(arguments["steps"], 1):
        name = raw["tool"]
        tool = find_tool(tools, name)
        if tool is None or name in _NOT_STEPS:
            return error_result(f"Шаг {number}: инструмент «{name}» нельзя поставить в задание")
        try:
            args = check_arguments(tool, raw.get("arguments") or {})
        except ToolInputError as e:
            return error_result(f"Шаг {number} ({name}): {e}")
        steps.append({"tool": name, "arguments": args})
    title = arguments.get("title") or f"{steps[0]['tool']} ×{len(steps)}"
    note = (f"Задание идёт в фоне, окно агента остаётся свободным. Окна подтверждения отдельных шагов не "
            f"показываются: вы разрешаете все {len(steps)} шаг. сразу. Отменить можно в любой момент "
            f"(сделанное откатится).")
    allowed, problem = _confirm(env, f"Фоновое задание «{title}»", note, [f"{i}. {_describe(s)}" for i, s in enumerate(steps, 1)])
    if problem:
        return error_result(problem)
    if not allowed:
        result = text_result("Пользователь отклонил задание. Ничего не поставлено.")
        result.log.update(decision="refused", files=[])
        return result
    store = JobStore()
    try:
        job = store.submit(title, steps, source=env.source)
    except JobError as e:
        return error_result(str(e))
    started = store.ensure_worker()
    result = text_result(f"Задание «{job.title}» поставлено в очередь (id {job.id}, шагов {len(steps)}). "
                         f"{'Исполнитель запущен.' if started else 'Исполнитель уже работает.'} Состояние: job_status.",
                         {"id": job.id})
    result.log.update(decision="allowed", files=[], job=job.id)
    return result


def _line(job: jobs.Job) -> str:
    return f"{job.id} [{job.status_title()}] «{job.title}» {job.step}/{len(job.steps)}"


def job_list(env: ToolEnv, arguments: dict) -> ToolResult:
    items = JobStore().list(int(arguments.get("limit") or 20))
    if not items:
        return text_result("Фоновых заданий нет.")
    return text_result("\n".join(_line(j) for j in items))


def job_status(env: ToolEnv, arguments: dict) -> ToolResult:
    store = JobStore()
    try:
        job = store.load(arguments["id"])
    except JobError as e:
        return error_result(str(e))
    data = {"id": job.id, "status": job.status, "step": job.step, "steps": len(job.steps), "files": job.files,
            "sessions": job.sessions, "rolled_back": job.rolled_back, "error": job.error}
    lines = [_line(job)] + (["Откачено."] if job.rolled_back else []) + store.read_log(job.id, 15)
    return text_result("\n".join(lines), data)


def _undo(env: ToolEnv) -> Callable[[str], object]:
    return lambda sid: env.backups().undo(sid)


def job_cancel(env: ToolEnv, arguments: dict) -> ToolResult:
    store = JobStore()
    try:
        job = store.load(arguments["id"])
    except JobError as e:
        return error_result(str(e))
    allowed, problem = _confirm(env, f"Отменить задание «{job.title}»",
                                "Исполнитель остановится после текущего шага и откатит всё, что задание уже записало.",
                                [_line(job)])
    if problem:
        return error_result(problem)
    if not allowed:
        return text_result("Пользователь отклонил отмену. Задание продолжается.")
    try:
        store.request_cancel(job.id)
    except JobError as e:
        return error_result(str(e))
    return text_result("Отмена принята: исполнитель остановится после текущего шага и откатит сделанное.")


def job_rollback(env: ToolEnv, arguments: dict) -> ToolResult:
    store = JobStore()
    busy = jobs.busy_message(store)
    if busy:
        return error_result(busy)
    try:
        job = store.load(arguments["id"])
        allowed, problem = _confirm(env, f"Откатить задание «{job.title}»",
                                    "Файлы вернутся к состоянию до задания (корзина и снимки сессий отката).",
                                    [f"сессий: {len(job.sessions)}"])
        if problem:
            return error_result(problem)
        if not allowed:
            return text_result("Пользователь отклонил откат.")
        failed = jobs.rollback_finished(store, job.id, _undo(env))
    except JobError as e:
        return error_result(str(e))
    return text_result("Задание откачено." if not failed else f"Не удалось откатить сессии: {', '.join(failed)}")


# --- исполнитель --------------------------------------------------------------------------------------

def make_step_runner(env: ToolEnv, tools: list[Tool], worker) -> jobs.StepRunner:
    """Шаг задания: инструмент MCP в COM-потоке `worker`; окна подтверждения шагов автоматически «да»
    (человек уже подтвердил задание целиком), запись остаётся в сессиях отката."""
    store = env.backups()

    def runner(tool: str, arguments: dict, cancelled: Callable[[], bool]) -> StepResult:
        job_env = dataclasses.replace(env, confirm=lambda proposal: True, source="job", cancelled=cancelled)
        before = {s.id for s in store.sessions()}
        result = worker.submit(lambda: call_tool(job_env, tools, tool, arguments)).result()
        new = [s.id for s in reversed(store.sessions()) if s.id not in before]
        return StepResult(tool, not result.is_error, result.text()[:2000],
                          [str(f) for f in result.log.get("files") or []], new)

    return runner


TOOLS: list[Tool] = [
    Tool(
        name="job_submit",
        description="Поставить долгую работу в очередь фоновых заданий: список шагов {tool, arguments} (любые "
                    "инструменты записи, например drawing_create для каждой детали). Человек подтверждает всё задание "
                    "одним окном, дальше шаги идут без вас, окно агента свободно, по готовности придёт уведомление. "
                    "Пока задание идёт, записывающие инструменты отказывают: читать можно, новые задания ставить можно.",
        input_schema={"type": "object", "properties": {
            "title": {"type": "string", "maxLength": 120, "description": "короткое название по-русски"},
            "steps": {"type": "array", "minItems": 1, "maxItems": jobs.MAX_STEPS, "items": {
                "type": "object", "properties": {"tool": {"type": "string"}, "arguments": {"type": "object"}},
                "required": ["tool"], "additionalProperties": False}}},
            "required": ["steps"], "additionalProperties": False},
        handler=job_submit, writes=True),
    Tool(name="job_list", description="Список фоновых заданий и их состояние. Только чтение.",
         input_schema={"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
                       "additionalProperties": False},
         handler=job_list),
    Tool(name="job_status", description="Состояние фонового задания по id: шаг, файлы, журнал. Только чтение.",
         input_schema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"],
                       "additionalProperties": False},
         handler=job_status),
    Tool(name="job_cancel",
         description="Отменить фоновое задание: остановится после текущего шага, сделанное откатится. Человек подтверждает.",
         input_schema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"],
                       "additionalProperties": False},
         handler=job_cancel, writes=True),
    Tool(name="job_rollback", description="Откатить законченное фоновое задание целиком. Человек подтверждает.",
         input_schema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"],
                       "additionalProperties": False},
         handler=job_rollback, writes=True),
]
