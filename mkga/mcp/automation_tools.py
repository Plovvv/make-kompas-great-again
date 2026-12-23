"""Инструменты ИИ: автоматизации (A34). Скрипт, написанный один раз, потом запускается без ИИ.

`automation_save` проверяет скрипт стражем и после окна подтверждения («Код») записывает его в
`%APPDATA%\\MKGA\\automations` сессией отката; `automation_list` показывает сохранённые; `automation_run`
после окна подтверждения запускает сохранённую автоматизацию (файлы пользователя скрипт пишет только через
`ctx.session`, откат в «Истории» хаба). Подробно: docs/AUTOMATIONS.md.
"""

from __future__ import annotations

from .. import automations
from ..automations import AutomationError
from .create_tools import _confirm_answer
from .tools import Tool, ToolEnv, ToolResult, error_result, text_result

_PARAM = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "имя переменной в params (латиница)"},
        "label": {"type": "string", "description": "подпись поля в форме, по-русски"},
        "type": {"type": "string", "enum": list(automations.PARAM_TYPES)},
        "default": {},
        "choices": {"type": "array", "items": {"type": "string"}},
        "help": {"type": "string"},
    },
    "required": ["name", "type"],
}


def _proposal(title: str, tool: str, changes: list[dict], note: str) -> dict:
    return {"schema": 1, "title": title, "tool": tool, "changes": changes, "note": note}


def _ask(env: ToolEnv, proposal: dict) -> tuple[bool, str]:
    if env.confirm is None:
        return False, "Окно подтверждения недоступно: запись и запуск отключены"
    try:
        allowed, _ = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        return False, f"Окно подтверждения не ответило: {e}. Ничего не сделано"
    return allowed, ""


def automation_save(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        auto = automations.build(
            arguments["name"], arguments["code"], description=arguments.get("description", ""),
            category=arguments.get("category", ""), params=arguments.get("params"),
            needs_kompas=arguments.get("needs_kompas", True))
    except AutomationError as e:
        return error_result(f"Автоматизация не принята: {e}")
    replace = bool(arguments.get("replace", False))
    root = automations.automations_dir()
    folder = root / auto.id
    if folder.exists() and not replace:
        return error_result(f"Автоматизация «{auto.id}» уже есть. Назовите иначе или передайте replace=true.")
    fields = "\n".join(f"  - {p.label} ({p.type})" for p in auto.params) or "  (полей нет)"
    note = (f"{auto.description}\n\nКатегория: {auto.category}\nПоля ввода:\n{fields}\n\n"
            f"Код (страж проверил: записи в обход ctx.session нет):\n{auto.code}")
    changes = [{"kind": "replace" if folder.exists() else "create", "path": str(folder / automations.SCRIPT)},
               {"kind": "replace" if folder.exists() else "create", "path": str(folder / automations.MANIFEST)}]
    allowed, problem = _ask(env, _proposal(f"Сохранить автоматизацию «{auto.name}»", "automation_save", changes, note))
    if problem:
        return error_result(problem)
    if not allowed:
        result = text_result("Пользователь отклонил сохранение. Ничего не записано.")
        result.log.update(decision="refused", files=[])
        return result
    try:
        automations.save(auto, env.backups(), root=root, replace=replace)
    except AutomationError as e:
        return error_result(str(e))
    return text_result(f"Автоматизация «{auto.name}» сохранена (id {auto.id}). Запуск без ИИ: окно «Мои автоматизации» "
                       f"в хабе или automation_run.", {"automation": {"id": auto.id, "name": auto.name}})


def automation_list(env: ToolEnv, arguments: dict) -> ToolResult:
    items = automations.search(automations.list_all(), arguments.get("query", ""), arguments.get("category", ""))
    if not items:
        return text_result("Сохранённых автоматизаций нет.")
    lines = []
    for a in items:
        fields = ", ".join(f"{p.name}:{p.type}" for p in a.params) or "без полей"
        lines.append(f"- {a.id}: «{a.name}» [{a.category}] ({fields}). {a.description}")
    return text_result("\n".join(lines))


def automation_run(env: ToolEnv, arguments: dict) -> ToolResult:
    aid = arguments["id"]
    try:
        auto = automations.load(automations.automations_dir() / aid)
        params = automations.resolve_params(auto, arguments.get("params"))
        automations.check_code(auto.code)
    except AutomationError as e:
        return error_result(str(e))
    shown = "\n".join(f"  {k} = {v}" for k, v in params.items()) or "  (полей нет)"
    note = f"{auto.description}\n\nПараметры:\n{shown}\n\nКод:\n{auto.code}"
    changes = [{"kind": "replace", "path": f"Файлы, которые изменит скрипт «{auto.name}» (через сессию отката)"}]
    allowed, problem = _ask(env, _proposal(f"Запустить автоматизацию «{auto.name}»", "automation_run", changes, note))
    if problem:
        return error_result(problem)
    if not allowed:
        result = text_result("Пользователь отклонил запуск. Ничего не сделано.")
        result.log.update(decision="refused", files=[])
        return result
    out: list[str] = []
    ctx = automations.make_context(auto, log=out.append, store=env.backups(), connect=env.kompas)
    try:
        value = automations.run(auto, params, ctx)
    except AutomationError as e:
        return error_result(str(e))
    except Exception as e:  # noqa: BLE001 - ошибку скрипта возвращаем агенту, откат сессии делает сам скрипт
        return error_result(f"Автоматизация «{auto.name}» упала: {type(e).__name__}: {e}\n" + "\n".join(out[-20:]))
    return text_result("\n".join([*out[-40:], f"Готово: «{auto.name}»." + (f" Результат: {value}" if value else "")]))


TOOLS: list[Tool] = [
    Tool(
        name="automation_save",
        description="Сохранить повторяемое задание как автоматизацию: скрипт `run(ctx, params)` поверх mkga.core, "
                    "который потом запускается без ИИ из окна «Мои автоматизации». Файлы пользователя скрипт пишет "
                    "ТОЛЬКО через `with ctx.session('название') as s: s.write_text(...)`; КОМПАС через `ctx.kompas()`. "
                    "Поля ввода (число, текст, список, папка, файл) описывает params, значения приходят в словаре "
                    "params. Страж проверяет код; человек видит код в окне подтверждения.",
        input_schema={"type": "object", "properties": {
            "name": {"type": "string"}, "description": {"type": "string"}, "category": {"type": "string"},
            "code": {"type": "string", "description": "текст run.py с функцией run(ctx, params)"},
            "params": {"type": "array", "items": _PARAM},
            "needs_kompas": {"type": "boolean"}, "replace": {"type": "boolean"}},
            "required": ["name", "code"], "additionalProperties": False},
        handler=automation_save, writes=True,
    ),
    Tool(
        name="automation_list",
        description="Сохранённые автоматизации (id, имя, категория, поля). Только чтение.",
        input_schema={"type": "object", "properties": {"query": {"type": "string"}, "category": {"type": "string"}},
                      "additionalProperties": False},
        handler=automation_list, writes=False,
    ),
    Tool(
        name="automation_run",
        description="Запустить сохранённую автоматизацию по id с значениями полей. Человек видит код и параметры в "
                    "окне подтверждения; изменения файлов записываются сессиями отката.",
        input_schema={"type": "object", "properties": {"id": {"type": "string"}, "params": {"type": "object"}},
                      "required": ["id"], "additionalProperties": False},
        handler=automation_run, writes=True,
    ),
]
