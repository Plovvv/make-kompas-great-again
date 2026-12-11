"""Построить демо-сборку по рецепту так же, как инструмент assembly_create (через сессию отката).

python tools/video/build_frame.py <recipe.mkga.json> <папка> [имя_файла] [--replace]
Подтверждение записи даёт сам скрипт: использовать только для демо-папки.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mkga.core.kompas import connect  # noqa: E402
from mkga.mcp.assembly_tools import assembly_create  # noqa: E402
from mkga.mcp.tools import ToolEnv  # noqa: E402


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    recipe = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    folder = args[1]
    name = args[2] if len(args) > 2 else None
    k = connect()
    env = ToolEnv(kompas=lambda: k, confirm=lambda p: {"allowed": True, "open_after": True}, source="mcp",
                  log=lambda t: print(t, file=sys.stderr))
    arguments = {"recipe": recipe, "folder": folder, "open": True, "replace": "--replace" in sys.argv}
    if name:
        arguments["file_name"] = name
    if "--part" in sys.argv:
        from mkga.mcp.create_tools import recipe_create
        res = recipe_create(env, arguments)
    else:
        res = assembly_create(env, arguments)
    for c in res.content:
        if c.get("type") == "text":
            print(c["text"])
    return 1 if getattr(res, "is_error", False) else 0


if __name__ == "__main__":
    sys.exit(main())
