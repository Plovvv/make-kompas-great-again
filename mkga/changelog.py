"""Записи «что нового» модов из CHANGELOG.md и дата последнего изменения мода из git (для поставки хаба).

Запись мода это абзац CHANGELOG, который начинается жирной строкой с названием мода и версией:
«**Каталог комплектующих 0.21.18: …**», «**Новый мод «Экспорт сборки» 0.1.0 (M05).**».
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

MAX_ENTRIES = 5


def _plain(text: str) -> str:
    """Убрать разметку, которая в окне не нужна: жирность, обратные кавычки, адреса ссылок."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(text.replace("**", "").replace("`", "").split())


def mod_changes(changelog: str, name: str, limit: int = MAX_ENTRIES) -> list[tuple[str, str]]:
    """[(версия, текст абзаца)] про мод `name`, новые версии первыми."""
    pattern = re.compile(re.escape(name) + r"»?\s+(\d+\.\d+\.\d+)")
    found: list[tuple[str, str]] = []
    for block in re.split(r"\n\s*\n", changelog):
        block = block.strip()
        if not block.startswith("**"):
            continue
        title = block[2:].split("**", 1)[0]
        match = pattern.search(" ".join(title.split()))
        if match:
            found.append((match.group(1), _plain(block)))
    found.sort(key=lambda item: tuple(int(p) for p in item[0].split(".")), reverse=True)
    return found[:limit]


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def last_change_date(root: str | Path, folder: str) -> str:
    """Дата (ГГГГ-ММ-ДД) последнего коммита в папке; "" без git и в неполной копии (там дата была бы неверной)."""
    root = Path(root)
    if _git(root, "rev-parse", "--is-shallow-repository") != "false":
        return ""
    return _git(root, "log", "-1", "--format=%cs", "--", folder)
