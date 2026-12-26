"""Инструмент ИИ: библиотека «Свои материалы» (M10, п. 6). Только чтение.

Файл библиотеки читается напрямую, а не через `materials.Library`: та при повреждённом файле переименовывает его, а
инструмент чтения ничего на диске не меняет. Пока мод ни разу не открывали, отдаётся готовый список из поставки.
"""

from __future__ import annotations

from ..core import materials as M
from ..installer import default_mods_dir
from .tools import Tool, ToolEnv, ToolResult, error_result, text_result

DEFAULT_LIMIT = 80


def library_path():
    """`data/materials/materials/library.json`: папка данных мода и путь внутри неё, как в окне мода."""
    return default_mods_dir().parent / "data" / "materials" / "materials" / "library.json"


def material_list(env: ToolEnv, arguments: dict) -> ToolResult:
    path = library_path()
    notes: list[str] = []
    if path.is_file():
        try:
            items, notes = M.parse_exchange(path.read_text(encoding="utf-8-sig"))
        except (M.MaterialError, OSError, UnicodeError) as e:
            return error_result(f"Не удалось прочитать библиотеку материалов: {e}")
        origin = "Библиотека «Свои материалы»"
    else:
        items = list(M.SEED)
        origin = "Мод «Свои материалы» ещё не открывали: это готовый список из поставки"
    needle = str(arguments.get("query") or "").strip().casefold()
    group = str(arguments.get("group") or "").strip().casefold()
    found = [m for m in items
             if (not needle or needle in m.name.casefold() or needle in m.note.casefold())
             and (not group or m.group.casefold() == group)
             and (not arguments.get("favorites") or m.favorite)]
    found.sort(key=lambda m: (not m.favorite, m.group.casefold(), m.name.casefold()))
    shown = found[:int(arguments.get("limit") or DEFAULT_LIMIT)]
    lines = [f"{origin}: подходит {len(found)} из {len(items)}."]
    if len(found) > len(shown):
        lines.append(f"Показаны первые {len(shown)}: уточните query или group.")
    if not found:
        groups = ", ".join(sorted({m.group for m in items}))
        lines.append(f"Разделы библиотеки: {groups or 'нет'}. Подходящего материала нет: плотность не выдумывай, "
                     "спроси человека.")
    else:
        lines.append("Имя и плотность бери отсюда как есть: в рецепт (props.material: name, density_g_cm3) или в "
                     "assembly_material_apply (set_material, density_g_cm3).")
    if notes:
        lines.append("Часть записей пропущена: " + "; ".join(notes[:3]))
    data = [{"name": m.name, "density_g_cm3": m.density, "group": m.group, "note": m.note, "source": m.source,
             "favorite": m.favorite} for m in shown]
    return text_result("\n".join(lines), data)


TOOLS: list[Tool] = [
    Tool(
        name="material_list",
        description="Материалы человека из мода «Свои материалы» с плотностью (пластики для 3D-печати, алюминиевые "
                    "сплавы, его собственные марки). Вызывай перед тем, как задать материал детали или сборки, и "
                    "бери имя и плотность отсюда. Избранные идут первыми. Ничего не меняет.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": 100,
                          "description": "часть названия или заметки, например «PETG»"},
                "group": {"type": "string", "maxLength": 60,
                          "description": "раздел: " + ", ".join(M.GROUPS)},
                "favorites": {"type": "boolean", "description": "только избранные"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            "additionalProperties": False,
        },
        handler=material_list,
    ),
]
