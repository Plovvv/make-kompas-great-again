"""Типовые технические требования чертежа детали (A29), без КОМПАС.

Порядок и формулировки взяты из практики оформления учебных и производственных комплектов: размеры для справок,
общие допуски, неуказанные радиусы, сквозные отверстия, радиусы гибки. Ничего не придумывается: пункт появляется
только если его включили, а числа (радиусы) задал человек.
"""

from __future__ import annotations

import re
from typing import Mapping

from .drawing_layout import LayoutError

GENERAL_TOLERANCES = "Неуказанные предельные отклонения размеров H14, h14, ±IT14/2."
THROUGH_HOLES = "Все отверстия являются сквозными и определяются толщиной материала."
REFERENCE_SIZES = "*Размеры для справок."
KEYS = {"reference_sizes", "general_tolerances", "fillet_radius", "through_holes", "bend_radius"}
MAX_RADIUS = 200.0

# заглушки, которые нельзя отдавать как требование: «ТТ на листах…», «заполнить», «TODO»
_PLACEHOLDER = re.compile(r"(\.\.\.|…)\s*$|на\s+листах|todo|заполнить|xxx", re.IGNORECASE)


def _number(value: float) -> str:
    return f"{round(float(value), 3):g}".replace(".", ",")


def check_notes(raw) -> dict:
    """`notes` из аргументов инструмента: словарь с ключами из KEYS; радиусы это числа от 0 до 200 мм."""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping) or set(raw) - KEYS:
        raise LayoutError("notes: объект с полями " + ", ".join(sorted(KEYS)))
    out: dict = {}
    for key in ("reference_sizes", "general_tolerances", "through_holes"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise LayoutError(f"notes.{key}: true или false")
            out[key] = raw[key]
    for key in ("fillet_radius", "bend_radius"):
        if key in raw:
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= MAX_RADIUS:
                raise LayoutError(f"notes.{key}: число от 0 до {MAX_RADIUS:g} мм")
            out[key] = float(value)
    return out


def compose(notes: Mapping) -> list[str]:
    """Пункты в обычном порядке; пустой словарь даёт пустой список."""
    lines: list[str] = []
    if notes.get("reference_sizes"):
        lines.append(REFERENCE_SIZES)
    if notes.get("general_tolerances"):
        lines.append(GENERAL_TOLERANCES)
    if "fillet_radius" in notes:
        lines.append(f"Неуказанные радиусы скруглений {_number(notes['fillet_radius'])} мм.")
    if notes.get("through_holes"):
        lines.append(THROUGH_HOLES)
    if "bend_radius" in notes:
        lines.append(f"Радиусы гибки всех сгибов {_number(notes['bend_radius'])} мм, углы 90°±1°.")
    return lines


def reject_placeholders(lines) -> None:
    for text in lines:
        if _PLACEHOLDER.search(text):
            raise LayoutError(f"requirements: «{text}» похоже на заглушку; напишите настоящее требование или уберите")
