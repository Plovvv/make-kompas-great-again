"""ИИ-агент строит детали только в КОМПАС, с деревом построения (T17).

Агент ACP (Claude Code, Codex, Antigravity) имеет свою оболочку и запись файлов и может построить тело во FreeCAD
или CadQuery и открыть STEP в КОМПАС: получится «Операция без истории», которую нельзя править. Здесь правило для
подсказок (`KOMPAS_ONLY_RULE`), запрещающие правила Claude Code (`claude_deny_rules`) и проверка запроса
разрешения (`forbidden_reason`): такой вызов отклоняется без карточки. Без интерфейса и без зависимостей.

Это защита от честного обхода, а не от намеренного: команду можно записать так, что имя программы в ней не видно.
"""

from __future__ import annotations

import re
from typing import Any

KOMPAS_ONLY_RULE = (
    "Детали и сборки строй только инструментами MKGA в КОМПАС, с деревом построения. FreeCAD, CadQuery, OpenSCAD, "
    "Blender, build123d, создание и импорт STEP/IGES/STL/OBJ и «Операция без истории» запрещены (размеры из STEP: step_to_recipe). Не хватает "
    "инструмента: скажи человеку, какого, а не обходи запрет."
)

#: Расширения чужих форматов: агенту их нельзя ни писать, ни открывать.
FOREIGN_SUFFIXES = (".step", ".stp", ".iges", ".igs", ".stl", ".obj")

# Имена сторонних CAD в команде или имени инструмента. `occ` только как пакет Python (OCC.Core, pythonocc).
_CAD = re.compile(r"(?i:freecad|cadquery|openscad|build123d|pythonocc|(?<![a-z])blender(?![a-z]))"
                  r"|\bOCC\.|\b(?:from|import)\s+(?:OCC|OCP)\b")
# `args.step(…)` и `self.objects` не файлы: после расширения не буква, не цифра и не «(».
_FOREIGN_FILE = re.compile(r"(?i)\.(?:step|stp|iges|igs|stl|obj)(?![\w(])")
# В тексте скрипта, который агент пишет, важны только обращения к сторонним CAD.
_SCRIPT_IMPORT = re.compile(r"(?m)^\s*(?:import|from)\s+(?:FreeCAD|cadquery|build123d|OCC|OCP|bpy)\b")
_SCRIPT_SUFFIXES = (".py", ".pyw", ".fcmacro")

_COMMAND_KEYS = ("command", "cmd", "script")
_PATH_KEYS = ("file_path", "path", "filePath", "filename", "notebook_path", "abs_path")
_CONTENT_KEYS = ("content", "new_string", "newText", "new_source", "text")
_LOOK_KINDS = ("read", "search", "fetch", "think")


def _field(tool: Any, name: str) -> Any:
    return tool.get(name) if isinstance(tool, dict) else getattr(tool, name, None)


def _text(value: Any) -> str:
    """Команда или путь строкой; Codex присылает команду списком."""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value)
    return ""


def _paths(arguments: dict) -> list[str]:
    """Пути из полей вызова, `locations` запроса ACP и `changes` (патч Codex: путь -> изменение)."""
    paths = [_text(arguments.get(key)) for key in _PATH_KEYS]
    for key in ("locations", "changes"):
        value = arguments.get(key)
        if isinstance(value, (dict, list)):
            paths += [_text(item.get("path") if isinstance(item, dict) else item) for item in value]
    return [path.lower() for path in paths if path]


def _reason(what: str) -> str:
    return (f"Отклонено автоматически: {what}. В MKGA агент строит детали только инструментами MKGA в КОМПАС, "
            "с деревом построения: без FreeCAD и других CAD, без STEP/IGES/STL/OBJ.")


def forbidden_reason(tool: Any) -> str | None:
    """Почему вызов агента нельзя разрешать (для окна), или None. `tool`: `ToolInfo` или dict с теми же полями."""
    from .permission_policy import mkga_tool_name

    if mkga_tool_name(tool) is not None:
        return None
    title = str(_field(tool, "title") or "")
    kind = str(_field(tool, "kind") or "").lower()
    arguments = _field(tool, "arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    if kind in _LOOK_KINDS:                      # прочитать или поискать про FreeCAD можно
        return None

    if title.startswith("mcp__") and _CAD.search(title):
        return _reason("инструмент сторонней CAD")

    commands = [_text(arguments.get(key)) for key in _COMMAND_KEYS]
    if kind == "execute":
        commands.append(title)
    for command in commands:
        if _CAD.search(command):
            return _reason("команда запускает стороннюю CAD")
        if _FOREIGN_FILE.search(command):
            return _reason("команда работает с файлом STEP/IGES/STL/OBJ")

    for path in _paths(arguments):
        if path.endswith(FOREIGN_SUFFIXES):
            return _reason("запись файла STEP/IGES/STL/OBJ")
        if path.endswith(".scad"):
            return _reason("скрипт OpenSCAD")
        if path.endswith(_SCRIPT_SUFFIXES):
            body = "\n".join(_text(arguments.get(name)) for name in _CONTENT_KEYS)
            if _SCRIPT_IMPORT.search(body):
                return _reason("скрипт для сторонней CAD")
    return None


def claude_deny_rules() -> list[str]:
    """Запрещающие правила Claude Code (`disallowedTools`): действуют в любом режиме, и без вопроса тоже.

    Правила Bash различают регистр, PowerShell нет; `Edit(...)` действует и на Write (gitignore-шаблоны).
    """
    words = ("freecad", "FreeCAD", "cadquery", "openscad", "OpenSCAD", "blender", "Blender", "build123d",
             "pythonocc", "OCC.")
    shell = [f"*{word}*" for word in words]
    for suffix in FOREIGN_SUFFIXES:
        for name in (suffix, suffix.upper()):
            shell += [f"*{name}", f"*{name} *", f"*{name}\"*", f"*{name}'*"]
    rules = [f"{tool}({pattern})" for tool in ("Bash", "PowerShell") for pattern in shell]
    for suffix in (*FOREIGN_SUFFIXES, ".scad"):
        rules += [f"Edit(**/*{suffix})", f"Edit(**/*{suffix.upper()})"]
    return rules
