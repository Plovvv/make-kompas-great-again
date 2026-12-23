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
    if folder.exists():
        try:
            prev = automations.load(folder)
        except AutomationError:
            prev = None
        if prev is not None:
            fields += (f"\n\nЗамена: сейчас версия {prev.version}, после записи будет {prev.version + 1}; "
                       f"прежняя останется в сохранённых версиях и вернётся инструментом automation_restore.")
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
    return text_result(f"Автоматизация «{auto.name}» сохранена (id {auto.id}, версия {auto.version}). Запуск без ИИ: окно «Мои автоматизации» "
                       f"в хабе или automation_run.", {"automation": {"id": auto.id, "name": auto.name,
                                                                          "version": auto.version}})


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


def _load(aid: str):
    try:
        return automations.load(automations.automations_dir() / aid)
    except AutomationError as e:
        raise AutomationError(f"автоматизации «{aid}» нет: {e}") from e


def _params_text(auto) -> str:
    return "\n".join(f"  {p.name} ({p.type}{', ' + '/'.join(p.choices) if p.choices else ''}): {p.label}"
                      + (f", по умолчанию {p.default}" if p.default is not None else "") for p in auto.params) \
        or "  (полей нет)"


def automation_get(env: ToolEnv, arguments: dict) -> ToolResult:
    """Код и поля автоматизации целиком: основа для «Доработать» и «Объединить»."""
    try:
        auto = _load(arguments["id"])
        number = arguments.get("version")
        shown = automations.load_version(auto, int(number)) if number else auto
    except (AutomationError, ValueError) as e:
        return error_result(str(e))
    old = automations.list_versions(auto)
    head = (f"«{shown.name}» (id {auto.id}), версия {shown.version}"
            + (f", прежние версии: {', '.join(map(str, old))}" if old else "") + f"\nКатегория: {shown.category}. "
            f"{shown.description}\nПоля:\n{_params_text(shown)}\n\nКод:\n{shown.code}")
    return text_result(head)


def automation_restore(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        auto = _load(arguments["id"])
        number = int(arguments["version"])
        old = automations.load_version(auto, number)
    except (AutomationError, ValueError) as e:
        return error_result(str(e))
    note = (f"Сейчас версия {auto.version}. Код версии {number} станет новой версией {auto.version + 1}, "
            f"текущая останется в сохранённых.\n\nПоля:\n{_params_text(old)}\n\nКод версии {number}:\n{old.code}")
    folder = auto.path
    changes = [{"kind": "replace", "path": str(folder / automations.SCRIPT)},
               {"kind": "replace", "path": str(folder / automations.MANIFEST)}]
    allowed, problem = _ask(env, _proposal(f"Вернуть «{auto.name}» к версии {number}", "automation_restore",
                                           changes, note))
    if problem:
        return error_result(problem)
    if not allowed:
        result = text_result("Пользователь отклонил возврат версии. Ничего не записано.")
        result.log.update(decision="refused", files=[])
        return result
    try:
        again = automations.restore_version(auto, number, env.backups())
    except AutomationError as e:
        return error_result(str(e))
    return text_result(f"Версия {number} возвращена: «{again.name}» теперь версия {again.version}.",
                       {"automation": {"id": again.id, "name": again.name, "version": again.version}})


def automation_merge(env: ToolEnv, arguments: dict) -> ToolResult:
    """Склеить сохранённые автоматизации подряд в новую (порядок как в `ids`)."""
    try:
        items = [_load(i) for i in arguments["ids"]]
        merged = automations.merge(items, arguments["name"], description=arguments.get("description", ""),
                                   category=arguments.get("category", ""))
    except AutomationError as e:
        return error_result(f"Объединение не принято: {e}")
    folder = automations.automations_dir() / merged.id
    if folder.exists():
        return error_result(f"Автоматизация «{merged.id}» уже есть. Назовите объединённую иначе.")
    order = "\n".join(f"  {i}. {a.name} (id {a.id})" for i, a in enumerate(items, 1))
    note = (f"Шаги по порядку:\n{order}\n\nПоля общей формы (одинаковые поля шагов введены один раз):\n"
            f"{_params_text(merged)}\n\nЕсли шаг упадёт, записанное прежними шагами откатится. Исходные "
            f"автоматизации не меняются.\n\nКод (страж проверил):\n{merged.code}")
    changes = [{"kind": "create", "path": str(folder / automations.SCRIPT)},
               {"kind": "create", "path": str(folder / automations.MANIFEST)}]
    allowed, problem = _ask(env, _proposal(f"Объединить в «{merged.name}»", "automation_merge", changes, note))
    if problem:
        return error_result(problem)
    if not allowed:
        result = text_result("Пользователь отклонил объединение. Ничего не записано.")
        result.log.update(decision="refused", files=[])
        return result
    try:
        automations.save(merged, env.backups())
    except AutomationError as e:
        return error_result(str(e))
    return text_result(f"Объединённая автоматизация «{merged.name}» сохранена (id {merged.id}).",
                       {"automation": {"id": merged.id, "name": merged.name, "version": merged.version}})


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
    Tool(
        name="automation_get",
        description="Полный код, поля и номера версий сохранённой автоматизации (version: показать прежнюю). "
                    "Нужен перед доработкой и объединением. Только чтение.",
        input_schema={"type": "object", "properties": {"id": {"type": "string"}, "version": {"type": "integer"}},
                      "required": ["id"], "additionalProperties": False},
        handler=automation_get, writes=False,
    ),
    Tool(
        name="automation_restore",
        description="Вернуть прежнюю версию автоматизации: её код становится новой версией, текущая остаётся "
                    "в сохранённых. Человек видит код в окне подтверждения.",
        input_schema={"type": "object", "properties": {"id": {"type": "string"}, "version": {"type": "integer"}},
                      "required": ["id", "version"], "additionalProperties": False},
        handler=automation_restore, writes=True,
    ),
    Tool(
        name="automation_merge",
        description="Склеить несколько сохранённых автоматизаций в новую: шаги идут по порядку ids, одинаковые поля "
                    "(имя и тип) вводятся один раз, при сбое шага записанное прежними шагами откатывается. "
                    "Исходные не меняются. Если шаги нужно связать данными, напишите код сами и сохраните "
                    "через automation_save.",
        input_schema={"type": "object", "properties": {
            "ids": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            "name": {"type": "string"}, "description": {"type": "string"}, "category": {"type": "string"}},
            "required": ["ids", "name"], "additionalProperties": False},
        handler=automation_merge, writes=True,
    ),
]
