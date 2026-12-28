"""Инструмент `step_to_recipe` (A31): размеры простой детали из STEP в рецепт с деревом построения.

Только чтение: STEP разбирается как текст (`mkga.core.stepfile`), КОМПАС не нужен, на диск ничего не пишется.
Импортированное тело в КОМПАС не переносится: деталь строится потом обычными `recipe_preview` и `recipe_create`.
"""

from __future__ import annotations

from pathlib import Path

from ..core import step_recipe
from ..core.recipe import to_text
from ..core.stepfile import StepError
from .tools import Tool, ToolEnv, ToolResult, error_result, text_result


def _checked_step_path(raw: str) -> Path:
    raw = raw.strip()
    if raw.startswith(("\\\\", "//")):
        raise StepError(f"сетевые и UNC-пути не поддерживаются: {raw}")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise StepError(f"нужен полный путь к файлу .stp или .step: {raw}")
    path = path.resolve()
    if not path.is_file():
        raise StepError(f"файл не найден: {path}")
    return path


def step_to_recipe(env: ToolEnv, arguments: dict) -> ToolResult:
    """Рецепт простой детали по файлу STEP или честный отказ с причиной."""
    try:
        result = step_recipe.convert(_checked_step_path(str(arguments.get("path", ""))))
    except StepError as exc:
        return error_result(f"Из этого STEP деталь с деревом построения не получается: {exc}. "
                            "Не подменяй построение импортом тела: скажи человеку, что не получилось и почему.")
    box = result.bbox_mm
    lines = [
        f"Деталь распознана: {result.method}.",
        f"Объём по файлу: {result.volume_mm3:.1f} мм³. Габарит: "
        f"{box[3] - box[0]:g} x {box[4] - box[1]:g} x {box[5] - box[2]:g} мм.",
        *result.notes,
        "Ничего не построено и не записано. Дальше recipe_preview, затем recipe_create с этим рецептом без "
        "изменения геометрии: expect сверит объём и габарит КОМПАС с файлом.",
        "Рецепт:",
        to_text(result.recipe),
    ]
    return text_result("\n".join(lines))


TOOLS: list[Tool] = [
    Tool(
        name="step_to_recipe",
        description="Прочитать размеры детали из файла STEP (.stp, .step) и вернуть рецепт с эскизами и операциями "
                    "КОМПАС. Подходят простые детали: плиты, уголки, профили, ступени, валы и втулки, круглые "
                    "отверстия, скругления и фаски, сквозные отверстия поперёк вала. Сложные (наклонные грани, "
                    "сплайны, пересекающиеся между собой отверстия, сборки) отклоняются с причиной. Импортировать STEP в КОМПАС нельзя. "
                    "Ничего не строит и не пишет.",
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string", "maxLength": 260,
                                    "description": "полный путь к файлу .stp или .step"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=step_to_recipe,
    ),
]
