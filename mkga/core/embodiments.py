"""Исполнения детали: таблица значений переменных и записи исполнений (задача A33).

Проверено на живом КОМПАС v25.0.5.0 (23.12.2026, `tools/probe_embodiments*.py`):

- менеджер исполнений это `IEmbodimentsManager` документа (QueryInterface, свойства `EmbodimentsManager` нет);
  `AddEmbodiment(0, False, "", "-01", "")` добавляет исполнение (имя в `Name` остаётся «Деталь», обозначение пустое);
- значения переменных исполнений хранит ТАБЛИЦА ПЕРЕМЕННЫХ: `IPart7.VariableTable` (до первой колонки `RowsCount` = -1),
  `AddColumn(имя переменной)`, `AddRow(подпись)` (возвращает номер строки), `Cell(строка, колонка)` на запись,
  `ApplyVars(строка)` ставит значения строки в переменные; после `RebuildDocument()` деталь перестроена (L 20 → 35 → 12:
  объём сходится с расчётом);
- переключение `SetCurrentEmbodiment` само значения переменных НЕ меняет (проверено двумя порядками действий), и значение
  переменной общее для всех исполнений. Поэтому исполнение здесь = строка таблицы переменных + запись менеджера исполнений,
  а масса каждого исполнения измеряется через `ApplyVars` и пересборку.
"""

from __future__ import annotations

from typing import Mapping, Sequence

from . import com_iface
from .kompas import KompasError, com_errors

__all__ = ["build_table", "apply_row", "register_embodiments", "EmbodimentError"]

_TABLE = "IVariableTable"
_MANAGER = "IEmbodimentsManager"


class EmbodimentError(KompasError):
    """Исполнения не удалось создать."""


def build_table(part, variables: Sequence[str], rows: Sequence[tuple[str, Mapping[str, float]]]) -> None:
    """Колонки по переменным и строки `(подпись, значения)`; строка 0 это основной вариант детали."""
    with com_errors("таблица переменных"):
        table = com_iface.get(part.top, "IPart7", "VariableTable")
        for name in variables:
            com_iface.call(table, _TABLE, "AddColumn", name)
        for label, values in rows:
            index = com_iface.call(table, _TABLE, "AddRow", label)
            for column, name in enumerate(variables):
                com_iface.put(table, _TABLE, "Cell", int(index), column, float(values[name]))


def apply_row(part, row: int) -> None:
    """Поставить значения строки таблицы в переменные и пересобрать деталь."""
    with com_errors("применение строки таблицы переменных"):
        table = com_iface.get(part.top, "IPart7", "VariableTable")
        if not com_iface.call(table, _TABLE, "ApplyVars", int(row)):
            raise EmbodimentError(f"КОМПАС не применил строку {row} таблицы переменных")
        part.doc.RebuildDocument()


def register_embodiments(part, names: Sequence[str]) -> int:
    """Добавить записи исполнений в менеджер; текущим остаётся основное (0). Возвращает их число после добавления."""
    with com_errors("исполнения детали"):
        manager = part.doc
        for name in names:
            if not com_iface.call(manager, _MANAGER, "AddEmbodiment", 0, False, "", name, ""):
                raise EmbodimentError(f"КОМПАС не добавил исполнение «{name}»")
        com_iface.call(manager, _MANAGER, "SetCurrentEmbodiment", 0)
        return int(com_iface.get(manager, _MANAGER, "EmbodimentCount"))


