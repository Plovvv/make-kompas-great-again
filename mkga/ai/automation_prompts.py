"""Тексты заданий агенту для автоматизаций (A34): «Сделать», «Доработать», «Объединить». Без интерфейса.

Окно агента кладёт готовый текст в строку запроса, человек дописывает, что нужно, и отправляет. Код скрипта
идёт в текст как данные: агент правит его и сохраняет инструментом `automation_save` (человек видит код в окне
подтверждения и решает, сохранять ли).
"""

from __future__ import annotations

from ..automations import Automation

#: Код длиннее этого в текст задания не вставляется целиком (агент прочитает его инструментом automation_list).
MAX_INLINE_CODE = 6000

_RULES = ("Скрипт: функция run(ctx, params) поверх mkga.core; файлы пользователя пишет только через "
          "ctx.session(...), КОМПАС через ctx.kompas(); поля ввода опиши в params. Сохрани инструментом "
          "automation_save.")


def make_prompt() -> str:
    return ("Сделай автоматизацию, чтобы потом запускать её без ИИ. Что она должна делать: \n\n" + _RULES)


def _code_block(auto: Automation) -> str:
    code = auto.code
    if len(code) > MAX_INLINE_CODE:
        code = code[:MAX_INLINE_CODE] + "\n# ... (код обрезан, весь код возьми из automation_list)"
    return f"```python\n{code}\n```"


def refine_prompt(auto: Automation) -> str:
    return (f"Доработай автоматизацию «{auto.name}» (id {auto.id}, версия {auto.version}). Что изменить: \n\n"
            f"Сначала возьми код и поля инструментом automation_get. Сохрани под тем же id с replace=true: "
            f"получится новая версия, прежняя останется, её можно вернуть (automation_restore). {_RULES}\n\n"
            f"Текущий код:\n{_code_block(auto)}")


def merge_prompt(first: Automation, second: Automation) -> str:
    return (f"Объедини две автоматизации в одну новую: «{first.name}» (id {first.id}) и «{second.name}» "
            f"(id {second.id}). Как их склеить (порядок, общие поля ввода): \n\n"
            f"Если достаточно выполнить их подряд, вызови automation_merge (ids в нужном порядке, общие поля "
            f"введутся один раз, при сбое записанное откатится). Если шаги надо связать данными, напиши код сам "
            f"и сохрани через automation_save под новым именем. Старые автоматизации не заменяй. {_RULES}\n\n"
            f"Код «{first.name}»:\n{_code_block(first)}\n\nКод «{second.name}»:\n{_code_block(second)}")


def restore_prompt(auto: Automation, number: int) -> str:
    return (f"Верни автоматизацию «{auto.name}» (id {auto.id}) к версии {number}: сначала покажи различия "
            f"(automation_get с version={number}), затем вызови automation_restore.")
