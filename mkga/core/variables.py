"""Переменные детали: параметры рецепта становятся внешними переменными модели (задача A33).

Проверено на живом КОМПАС v25.0.5.0 (23.12.2026, `tools/probe_variables.py`):

- `IPart7.AddVariable(имя, значение, примечание)` создаёт переменную детали; `IVariable7.External = True` делает её
  внешней (видна в окне «Переменные» и в таблице как свободная);
- `IVariable7.Expression = "L"` у переменной «Расстояние 1» выдавливания (`v20`) связывает глубину с `L`;
  после `IKompasDocument3D.RebuildDocument()` смена `L` меняет объём (20 → 30 мм: 6283.19 → 9424.78 мм³, как по расчёту);
- `IPart7.IsVariableNameValid(имя)` у уже занятого имени даёт False (у свободного `v20` True).

Связываются только глубины выдавливания и выреза (`direction` normal, один размер): размеры эскизов рецепт создаёт
без размерных ограничений, поэтому привязать их к переменной нечем.
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence

from . import com_iface
from .kompas import KompasError, com_errors

__all__ = ["add_variable", "depth_variable", "link_expression", "linkable_expression", "set_value", "VariableError"]

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SAFE = re.compile(r"[A-Za-z0-9_+\-*/(). ]+")
_CONSTANTS = {"pi": math.pi}


class VariableError(KompasError):
    """Переменную не удалось создать или связать."""


def add_variable(part, name: str, value: float, note: str = ""):
    """Создать внешнюю переменную детали `name = value`; возвращает `IVariable7`."""
    with com_errors(f"создание переменной «{name}»"):
        variable = com_iface.call(part.top, "IPart7", "AddVariable", name, float(value), note)
        if variable is None:
            raise VariableError(f"КОМПАС не создал переменную «{name}» (имя занято или недопустимо)")
        com_iface.put(variable, "IVariable7", "External", True)
    return variable


def set_value(variable, value: float) -> None:
    """Записать число в переменную (замещает выражение числом)."""
    with com_errors("запись переменной"):
        com_iface.put(variable, "IVariable7", "Value", float(value))


def linkable_expression(source: Any, variables: Sequence[str], values: Mapping[str, float]) -> str | None:
    """Выражение рецепта в виде, понятном КОМПАСу, или None, если связывать нечего или нельзя.

    Годится строка из имён, чисел и `+ - * / ( )` без функций и степени, где есть хотя бы одна переменная из `variables`.
    Остальные параметры рецепта и `pi` подставляются числами.
    """
    if not isinstance(source, str) or not _SAFE.fullmatch(source) or "**" in source:
        return None
    used = False
    out = []
    pos = 0
    for match in _IDENT.finditer(source):
        name = match.group()
        if source[match.end():].lstrip().startswith("("):
            return None                           # вызов функции: синтаксис выражений КОМПАС другой
        out.append(source[pos:match.start()])
        pos = match.end()
        if name in variables:
            used = True
            out.append(name)
        elif name in values:
            out.append(repr(float(values[name])))
        elif name in _CONSTANTS:
            out.append(repr(_CONSTANTS[name]))
        else:
            return None
    out.append(source[pos:])
    expression = "".join(out)
    return expression if used else None


def depth_variable(feature, side: int = 1):
    """Переменная «Расстояние `side`» элемента выдавливания или None."""
    from .params3d import _text, _variables
    label = f"Расстояние {side}"
    for variable in _variables(feature):
        note = _text(_note(variable))
        if note.startswith(label):
            return variable
    return None


def _note(variable):
    try:
        return com_iface.get(variable, "IVariable7", "ParameterNote")
    except Exception:  # noqa: BLE001
        return ""


def link_expression(variable, expression: str) -> None:
    """Связать переменную элемента с выражением над переменными детали (`IVariable7.Expression`)."""
    with com_errors("связь размера с переменной"):
        com_iface.put(variable, "IVariable7", "Expression", expression)
