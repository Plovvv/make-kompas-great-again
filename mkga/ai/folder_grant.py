"""Разрешение «работать в этой папке» для ИИ-агента (A22, часть 2). Без интерфейса.

Агент ACP спрашивает разрешение на каждый скрипт и каждую запись файла. Человек один раз разрешает папку, и внутри
неё запись и запуск скриптов идут без вопросов. Остаётся человеку: удаление, сеть, установка программ, всё вне
папки, запись деталей КОМПАС (отдельное окно MKGA) и всё, что политика `permission_policy` не относит к чтению.

Что здесь реально ограничено, а что нет (это же сказано человеку в окне):

- Проверяется ЗАЯВЛЕННОЕ: пути файлов в запросе на запись и текст команды. Запись и правка файла внутри папки
  разрешаются, только если все пути запроса лежат в ней (после разбора `..`); так записи вне папки не пройдут.
- Текст команды проверяется по списку опасных признаков (удаление, сеть, установка, повышение прав) и по
  абсолютным путям вне папки. Это НЕ защита: запущенный скрипт сам может прочитать, изменить или удалить что угодно,
  о чём команда не говорит (файл скрипта читается уже при запуске). Запретить это на уровне системы MKGA не может,
  у Claude Code изоляция запускаемых программ (sandbox) на Windows, насколько известно, не работает.
- Поэтому разрешение отзывается одной кнопкой, каждое автоматическое решение видно в переписке, а выбор папки
  ограничен: корень диска, домашняя папка и системные папки не принимаются.

Хранение: «на этот разговор» только в памяти (`session_allow`, ключи `folder:<путь>`), «всегда» в
`%APPDATA%\\MKGA\\data\\acp\\folder_grants.json` (запись через сессию отката, как у остальных настроек агента).
"""

from __future__ import annotations

import json
import ntpath
import os
import posixpath
import re
from pathlib import Path
from typing import Any, Callable, Iterable

from .permission_policy import mkga_tool_name

#: ключ в `session_allow` для разрешения на один разговор: `folder:<путь>`
SESSION_PREFIX = "folder:"
STORE_NAME = "folder_grants.json"

#: виды вызовов ACP, которые разрешение папки закрывает
EDIT_KINDS = frozenset({"edit", "move"})
READ_KINDS = frozenset({"read", "search"})
RUN_KINDS = frozenset({"execute"})
#: виды, которые всегда остаются человеку
ALWAYS_ASK_KINDS = frozenset({"delete", "fetch", "think", "switch_mode"})

#: ключи аргументов, где агенты называют путь файла
_PATH_KEYS = ("file_path", "path", "filePath", "notebook_path", "new_path", "old_path", "source", "destination")

# Признаки команд, которые человеку показываются всегда (по тексту команды, не защита, см. шапку модуля).
_DANGEROUS = re.compile(
    r"""(?ix)
    (?:^|[\s;&|(`"'=])(?:
        rm | rmdir | rd | del | erase | unlink | shred | format | diskpart | mkfs | dd |
        remove-item | ri | remove-itemproperty | clear-content | move-item | mi |
        curl | wget | iwr | irm | invoke-webrequest | invoke-restmethod | invoke-expression | iex |
        ssh | scp | sftp | ftp | telnet | nc | ncat | netcat | nslookup | ping |
        pip | pip3 | pipx | uv | npm | npx | yarn | pnpm | winget | choco | scoop | apt | apt-get | brew | conda |
        msiexec | setup | installer | sc | schtasks | reg | regedit | setx | net | netsh | taskkill | wmic |
        sudo | su | runas | start-process | powershell\s+-e\w* | pwsh\s+-e\w* | cmd\s+/c\s+del
    )(?:\s|$|[;&|)`"'])
    | https?://
    | \b(?:rmtree|os\.remove|os\.unlink|os\.rmdir|shutil\.move|send2trash|urlopen|urlretrieve|requests\.|httpx\.|
          socket\.|subprocess|ctypes|winreg|__import__)\b
    | \bgit\s+(?:push|pull|fetch|clone|remote|reset|clean|checkout\s+--|rm|config)\b
    | \bpython\w*\s+-m\s+(?:pip|ensurepip|venv)\b
    | >\s*/dev/|\brm\s+-
    """)

_ABS_PATH = re.compile(r"""(?:(?<![\w.])[A-Za-z]:[\\/][^\s"'<>|;&]*|(?<![\w:.])/(?:[\w.-]+/)*[\w.-]+)""")


def _is_windows_path(text: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", text)) or "\\" in text or text.startswith("\\\\")


def normalize(path: str | os.PathLike) -> str:
    """Путь без `..` и `.`, в одном регистре и с `/`, для сравнения (Windows и POSIX; симлинки не разворачиваются)."""
    text = os.fspath(path).strip().strip('"')
    if _is_windows_path(text):
        return ntpath.normpath(text).replace("\\", "/").rstrip("/").lower() or "/"
    return posixpath.normpath(text).rstrip("/") or "/"


def is_inside(path: str | os.PathLike, folder: str | os.PathLike) -> bool:
    """Лежит ли путь в папке (или совпадает с ней). Относительные пути считаются вне папки: неизвестно, откуда."""
    text = os.fspath(path).strip().strip('"')
    if not (re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith(("/", "\\\\", "\\"))):
        return False
    a, b = normalize(path), normalize(folder)
    return a == b or a.startswith(b + "/")


def too_broad(folder: str | os.PathLike) -> str | None:
    """Причина, по которой папку нельзя разрешать целиком, или None."""
    text = os.fspath(folder).strip()
    if not text or not (re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith("/")):
        return "Нужен полный путь к папке."
    norm = normalize(text)
    if norm == "/" or re.fullmatch(r"[a-z]:", norm):
        return "Корень диска слишком широкий: выберите папку проекта."
    home = normalize(Path.home())
    if norm == home:
        return "Домашняя папка слишком широкая: выберите папку проекта внутри неё."
    banned = ("c:/windows", "c:/program files", "c:/program files (x86)", "c:/programdata", "c:/users",
              "/etc", "/usr", "/bin", "/sbin", "/var", "/boot", "/sys", "/proc", "/lib", "/opt", "/root", "/home")
    if norm in banned or any(norm.startswith(item + "/") for item in banned if item.startswith("c:/windows")
                             or item.startswith("c:/program")):
        return "Системные папки разрешать нельзя."
    appdata = os.environ.get("APPDATA")
    if appdata and normalize(appdata) == norm:
        return "Папка настроек программ слишком широкая."
    return None


# ---------------------------------------------------------------------------- хранение «всегда»

def store_path() -> Path:
    from .paths import data_dir

    return data_dir().parent / "acp" / STORE_NAME


def load_always(agent_id: str, path: Path | None = None) -> list[str]:
    """Папки, разрешённые «всегда» для агента. Нет файла или он повреждён -> []."""
    try:
        data = json.loads((path or store_path()).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    items = data.get(agent_id) if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return [str(item) for item in items if isinstance(item, str) and too_broad(item) is None]


def _save_always(data: dict, begin: Callable[[str], Any], path: Path, title: str):
    path.parent.mkdir(parents=True, exist_ok=True)       # служебная папка агента в данных MKGA
    with begin(title) as session:
        session.write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return session


def _load_all(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def add_always(agent_id: str, folder: str | os.PathLike, begin: Callable[[str], Any], path: Path | None = None):
    """Запомнить папку «всегда» (через сессию отката). Слишком широкая папка -> ValueError."""
    reason = too_broad(folder)
    if reason:
        raise ValueError(reason)
    path = path or store_path()
    data = _load_all(path)
    items = [item for item in data.get(agent_id, []) if isinstance(item, str)]
    if normalize(folder) in {normalize(item) for item in items}:
        return None
    data[agent_id] = items + [os.fspath(folder)]
    return _save_always(data, begin, path, "Разрешить ИИ-агенту работу в папке")


def remove_always(agent_id: str, folder: str | os.PathLike | None, begin: Callable[[str], Any],
                  path: Path | None = None):
    """Отозвать папку «всегда» (folder=None: все папки агента). Нечего отзывать -> None."""
    path = path or store_path()
    data = _load_all(path)
    items = [item for item in data.get(agent_id, []) if isinstance(item, str)]
    kept = [] if folder is None else [item for item in items if normalize(item) != normalize(folder)]
    if kept == items:
        return None
    if kept:
        data[agent_id] = kept
    else:
        data.pop(agent_id, None)
    return _save_always(data, begin, path, "Отозвать разрешение ИИ-агента на папку")


# ---------------------------------------------------------------------------- набор действующих папок

def session_key(folder: str | os.PathLike) -> str:
    return SESSION_PREFIX + os.fspath(folder)


def session_folders(session_allow: Iterable[str] | None) -> list[str]:
    return sorted(item[len(SESSION_PREFIX):] for item in (session_allow or ()) if item.startswith(SESSION_PREFIX))


def active_folders(session_allow: Iterable[str] | None, always: Iterable[str] | None = ()) -> list[str]:
    """Папки, где сейчас разрешена работа: «на разговор» и «всегда» вместе, без повторов."""
    seen: dict[str, str] = {}
    for folder in list(session_folders(session_allow)) + list(always or ()):
        seen.setdefault(normalize(folder), folder)
    return list(seen.values())


# ---------------------------------------------------------------------------- решение по вызову

def tool_paths(tool: Any) -> list[str]:
    """Пути файлов запроса: из аргументов и из `locations` (ACP)."""
    paths: list[str] = []
    args = getattr(tool, "arguments", None) or {}
    for key in _PATH_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value:
            paths.append(value)
    for item in list(getattr(tool, "locations", None) or []) + list(args.get("locations") or []):
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            paths.append(item["path"])
        elif isinstance(item, str):
            paths.append(item)
    return paths


def command_text(tool: Any) -> str:
    args = getattr(tool, "arguments", None) or {}
    for key in ("command", "cmd", "script"):
        value = args.get(key)
        if isinstance(value, list):
            value = " ".join(str(part) for part in value)
        if isinstance(value, str) and value.strip():
            return value
    title = str(getattr(tool, "title", "") or "")
    return title


def command_risk(text: str, folders: Iterable[str]) -> str | None:
    """Причина, по которой команду надо показать человеку, или None. Проверка по тексту, не защита (см. шапку)."""
    if not text.strip():
        return "команда не видна"
    if _DANGEROUS.search(text):
        return "в команде удаление, сеть, установка или запуск другой программы"
    folders = list(folders)
    for match in _ABS_PATH.finditer(text):
        found = match.group(0)
        if found in ("/", "/dev/null") or found.lower() in ("/c", "/k"):
            continue
        if folders and not any(is_inside(found, folder) for folder in folders):
            return f"в команде путь вне разрешённой папки: {found}"
    if "..\\" in text or "../" in text or "~" in text.split():
        return "в команде выход из папки (..)"
    return None


def _allow_once(options: Iterable[dict] | None) -> str | None:
    options = [option for option in (options or []) if isinstance(option, dict)]
    for wanted in ("allow_once", "allow_always"):
        for option in options:
            if option.get("kind") == wanted and option.get("optionId"):
                return str(option["optionId"])
    return None


def decide(tool: Any, options: list[dict] | None, folders: list[str]) -> tuple[str | None, str]:
    """Решить запрос разрешения по разрешённым папкам: (id варианта или None, пояснение для переписки / причина).

    None значит «нужна карточка». Инструменты записи MKGA сюда не относятся: их всегда подтверждает окно MKGA и
    сам агент спрашивает про них отдельно.
    """
    option_id = _allow_once(options)
    if option_id is None or not folders:
        return None, ""
    name = mkga_tool_name(tool)
    if name is not None:
        return None, ""                       # инструменты MKGA решает permission_policy
    kind = str(getattr(tool, "kind", "") or "").lower()
    title = str(getattr(tool, "title", "") or kind)
    if kind in ALWAYS_ASK_KINDS:
        return None, "удаление и сеть спрашиваются"
    if kind in EDIT_KINDS or kind in READ_KINDS:
        paths = tool_paths(tool)
        if paths and all(any(is_inside(path, folder) for folder in folders) for path in paths):
            return option_id, f"Разрешено в папке: {title}"
        return None, "путь вне разрешённой папки"
    if kind in RUN_KINDS:
        text = command_text(tool)
        reason = command_risk(text, folders)
        if reason:
            return None, reason
        return option_id, f"Разрешено в папке: {title}"
    return None, ""


def proposed_folder(tool: Any, work_dir: str | os.PathLike | None) -> str | None:
    """Папка, которую предложить человеку по вызову: каталог файла запроса, иначе рабочая папка агента."""
    kind = str(getattr(tool, "kind", "") or "").lower()
    if kind in EDIT_KINDS | READ_KINDS:
        for path in tool_paths(tool):
            parent = ntpath.dirname(path) if _is_windows_path(path) else posixpath.dirname(path)
            if parent and too_broad(parent) is None:
                return parent
    if kind in RUN_KINDS | EDIT_KINDS | READ_KINDS and work_dir is not None:
        return os.fspath(work_dir)
    return None


def offered(tool: Any) -> bool:
    """Показывать ли у карточки кнопку «разрешить работу в папке»: запись, чтение и запуск команд, не MKGA и не удаление."""
    kind = str(getattr(tool, "kind", "") or "").lower()
    if mkga_tool_name(tool) is not None:
        return False
    return kind in EDIT_KINDS | READ_KINDS | RUN_KINDS


#: коротко на карточке: что станет без вопросов, что останется, и честная оговорка о защите
GRANT_EXPLANATION = (
    "Разрешить агенту работать в папке {folder}?\n"
    "Без вопросов: менять файлы и запускать там скрипты. Удаление, интернет, установку и всё вне папки спросим."
)
GRANT_WARNING = "Запущенный скрипт технически может выйти за пределы папки."
#: под «Подробнее»
GRANT_DETAILS = (
    "Без вопросов: читать, создавать и менять файлы в этой папке и запускать там свои скрипты.\n\n"
    "По-прежнему спросим: удаление файлов, интернет и сеть, установку программ, всё вне папки. Запись деталей "
    "КОМПАС подтверждает отдельное окно MKGA.\n\n"
    "О защите: MKGA проверяет только текст команды и пути в запросе. Запущенный скрипт может сам сделать больше, "
    "чем написано в команде, а изолировать запускаемые программы на Windows не получится. Выбирайте папку, где "
    "нет ничего ценного без копии.\n\n"
    "Всё, что агент делает без вопросов, видно в переписке. Отозвать: меню ☰ → «Папки агента…»."
)

__all__ = [
    "GRANT_DETAILS", "GRANT_EXPLANATION", "GRANT_WARNING", "SESSION_PREFIX", "active_folders", "add_always", "command_risk", "decide", "is_inside",
    "load_always", "normalize", "offered", "proposed_folder", "remove_always", "session_folders", "session_key",
    "store_path", "too_broad", "tool_paths",
]
