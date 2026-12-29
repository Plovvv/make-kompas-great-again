"""Запрос разрешения агента обычным языком: что он хочет сделать, с какими файлами и чем это опасно. Без интерфейса.

Всё, кроме цели (`Summary.goal`, это слова самой модели), берётся из самой команды, путей и аргументов вызова, а не из описания модели.
Если по тексту команды понять действие нельзя, так и пишется. Это разбор текста, а не защита: запущенный скрипт
может сделать больше, чем видно в команде (см. `folder_grant`). Полный текст команды всегда есть в `details`.
"""

from __future__ import annotations

import json
import ntpath
import posixpath
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import folder_grant
from .permission_policy import mkga_tool_name

__all__ = ["MKGA_ACTIONS", "Summary", "describe", "short_label"]

#: что делает инструмент MKGA, для фразы «Агент хочет: …»
MKGA_ACTIONS = {
    "kompas_status": "посмотреть состояние КОМПАС", "kompas_selection": "прочитать выделенное в КОМПАС",
    "catalog_search": "поискать в каталоге", "catalog_describe": "прочитать стандарт из каталога",
    "part_inspect": "прочитать деталь", "part_image": "снять вид детали", "part_params": "прочитать размеры детали",
    "part_params_set": "изменить размеры детали", "part_create_from_standard": "создать деталь из каталога",
    "recipe_validate": "проверить рецепт детали", "step_to_recipe": "прочитать размеры из STEP",
    "recipe_preview": "построить предпросмотр детали",
    "recipe_create": "создать деталь", "assembly_preview": "построить предпросмотр сборки",
    "assembly_create": "создать сборку", "assembly_part_preview": "примерить деталь в сборке",
    "assembly_part_add": "добавить деталь в сборку", "assembly_fasten_preview": "примерить крепёж в отверстия",
    "assembly_fasten": "поставить крепёж в отверстия", "assembly_parts": "прочитать состав сборки",
    "assembly_mass": "посчитать массу сборки", "assembly_material_preview": "проверить замену материалов",
    "assembly_material_apply": "назначить материал деталям сборки",
    "assembly_export_preview": "посмотреть, что даст экспорт сборки", "assembly_export": "экспортировать сборку", "model_info": "разобрать модель",
    "model_edit_preview": "попробовать правку на копии", "model_edit_apply": "изменить модель",
    "drawing_preview": "сделать чертёж на пробу", "drawing_create": "сделать чертёж",
    "modeling_guide": "прочитать руководство", "recipe_examples": "поискать образцы",
    "recipe_example": "прочитать образец", "vcs_status": "посмотреть версии", "vcs_log": "прочитать журнал версий",
    "vcs_commit": "сохранить версию", "vcs_restore": "вернуть прежнюю версию",
    "automation_list": "посмотреть автоматизации", "automation_get": "прочитать автоматизацию",
    "automation_save": "сохранить автоматизацию", "automation_run": "запустить автоматизацию",
    "automation_restore": "вернуть прежнюю автоматизацию", "automation_merge": "объединить автоматизации",
    "job_submit": "запустить фоновое задание", "job_list": "посмотреть задания",
    "job_status": "посмотреть, как идёт задание", "job_cancel": "остановить задание",
    "job_rollback": "отменить сделанное заданием", "knowledge_list": "посмотреть папки знаний",
    "material_list": "посмотреть ваши материалы", "knowledge_search": "поискать в ваших документах", "knowledge_read": "прочитать ваш документ",
}

UNKNOWN = "Что именно она делает, по тексту понять нельзя."
SCRIPT_UNKNOWN = "Что делает сам скрипт, по команде не видно."
CODE_HINT = "Код можно проверить ниже."
NO_GOAL = "Зачем это нужно, агент не написал."
GOAL_LIMIT = 90
_QUOTED_FILE = re.compile(r"""["']([^"'\n<>|?]{1,60}\.[A-Za-z][A-Za-z0-9]{0,4})["']""")

_DELETE = "Удаляет файлы."
_NET = "Выходит в интернет или в сеть."
_INSTALL = "Устанавливает программы или пакеты."
_SYSTEM = "Меняет настройки системы или запущенные программы."
_HIDDEN = "Команда зашифрована: что в ней, не видно."
_WARNING_ORDER = (_HIDDEN, _DELETE, _NET, _INSTALL, _SYSTEM)


@dataclass
class Summary:
    title: str                                     # что агент хочет сделать, одна строка
    lines: list[str] = field(default_factory=list)      # файлы, оговорки, «со слов агента»
    warnings: list[str] = field(default_factory=list)   # опасное: удаление, сеть, установка, вне папки
    details: str = ""                              # полный текст команды или аргументов, без сокращений
    details_label: str = "Показать подробности"
    goal: str = ""            # зачем, со слов агента: очищено и ограничено по длине
    wants_goal: bool = False  # запрос команды: без цели так и пишем


# ---------------------------------------------------------------------------- пути и строки

def _cut(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _base(path: str) -> str:
    mod = ntpath if "\\" in path or re.match(r"^[A-Za-z]:", path) else posixpath
    return mod.basename(path.rstrip("\\/")) or path


def _short_path(path: str, limit: int = 60) -> str:
    """Длинный путь с многоточием в середине: начало (диск) и имя файла остаются на виду."""
    if len(path) <= limit:
        return path
    name = _base(path)
    head = max(8, limit - len(name) - 2)
    return path[:head] + "…" + path[-(len(name) + 1):]


def _names(items: Iterable[str], count: int = 2) -> str:
    items = list(dict.fromkeys(_cut(_base(item), 40) for item in items if item))
    text = ", ".join(items[:count])
    return f"{text} и ещё {len(items) - count}" if len(items) > count else text


# ---------------------------------------------------------------------------- разбор команды

_WRAPPER = re.compile(
    r"""(?isx) ^\s* (?:"[^"]*?(?:bash|sh|zsh|cmd|powershell|pwsh)(?:\.exe)?" | (?:\S*[\\/])?(?:bash|sh|zsh|cmd|powershell|pwsh)(?:\.exe)?)
        (?:\s+-(?:NoProfile|NoLogo|NonInteractive|ExecutionPolicy\s+\w+))*
        \s+(?:-lc|-c|/c|-Command)\s+ (.*)$ """)
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(.*?)(?:\n\s*\2\s*(?=\n|$)|$)", re.S)
_SEGMENT = re.compile(r"""("(?:\\.|[^"\\])*"|'[^']*')|(&&|\|\||[;|\n]|(?<![>&\d])&(?![>&]))""")
_TOKEN = re.compile(r""""((?:\\.|[^"\\])*)"|'([^']*)'|(\d?>>?&?\d?)|([^\s"'<>]+)""")

_DELETE_CMDS = {"rm", "rmdir", "rd", "del", "erase", "unlink", "shred", "remove-item", "ri", "clear-content",
                "remove-itemproperty"}
_NET_CMDS = {"curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod", "ssh", "scp", "sftp", "ftp",
             "telnet", "nc", "ncat", "netcat", "ping", "nslookup", "start-bitstransfer"}
_PACKAGE_CMDS = {"pip", "pip3", "pipx", "uv", "npm", "npx", "yarn", "pnpm", "winget", "choco", "scoop", "apt",
                 "apt-get", "brew", "conda", "msiexec"}
_INSTALL_WORDS = {"install", "i", "add", "upgrade", "update", "ci", "sync", "/i"}
_SYSTEM_CMDS = {"reg", "regedit", "setx", "netsh", "schtasks", "sc", "taskkill", "stop-process", "kill", "sudo",
                "su", "runas", "shutdown", "format", "diskpart", "mkfs", "dd", "set-itemproperty",
                "set-executionpolicy", "wmic", "net"}
_READ_CMDS = {"ls", "dir", "cat", "type", "more", "head", "tail", "findstr", "grep", "rg", "find", "where", "which",
              "get-childitem", "gci", "get-content", "gc", "select-string", "pwd", "tree", "stat", "wc", "sort",
              "test-path", "get-item", "echo", "write-output"}
_COPY_CMDS = {"cp", "copy", "xcopy", "robocopy", "copy-item"}
_MOVE_CMDS = {"mv", "move", "move-item", "ren", "rename", "rename-item"}
_MKDIR_CMDS = {"mkdir", "md", "new-item"}
_SKIP_CMDS = {"cd", "set-location", "pushd", "popd", "chcp", "set", "export", "true", "exit", "sleep"}
_INTERPRETERS = {"python", "python3", "py", "pythonw", "node", "ruby", "perl", "bash", "sh", "cmd", "powershell",
                 "pwsh"}
_SCRIPT_SUFFIXES = (".py", ".pyw", ".js", ".mjs", ".ps1", ".bat", ".cmd", ".sh", ".vbs", ".exe", ".msi")

# признаки в тексте кода (внутри `-c`, heredoc и самой команды)
_CODE_SIGNS = (
    (_DELETE, re.compile(r"(?i)\brmtree\b|os\.(?:remove|unlink|rmdir)\b|\.unlink\(|send2trash|\bDeleteFile\b"
                         r"|\bfs\.(?:rm|unlink)|\bRemove-Item\b|\bgit\s+(?:clean|rm|reset\s+--hard|checkout\s+--)")),
    (_NET, re.compile(r"(?i)https?://|\burlopen\b|urlretrieve|\brequests\.\w|\bhttpx\.|\bsocket\.|\bfetch\("
                      r"|DownloadString|DownloadFile|\bgit\s+(?:push|pull|fetch|clone)\b")),
    (_INSTALL, re.compile(r"(?i)\b(?:pip3?|npm|winget|choco)\s+(?:install|i|add)\b|-m\s+(?:pip|ensurepip)\b")),
    (_SYSTEM, re.compile(r"(?i)\bwinreg\b|\bos\.kill\b|\bgit\s+config\b")),
)
_OPAQUE_CODE = re.compile(r"(?i)\bsubprocess\b|os\.system|os\.popen|\bctypes\b|__import__|\beval\(|\bexec\("
                          r"|\bInvoke-Expression\b|\biex\b|FromBase64String")


def _unwrap(command: str) -> str:
    """`bash -lc "…"`, `powershell -Command "…"`: разбираем то, что внутри."""
    for _ in range(3):
        found = _WRAPPER.match(command)
        if not found:
            break
        inner = found.group(1).strip()
        if len(inner) > 1 and inner[0] == inner[-1] and inner[0] in "\"'":
            inner = inner[1:-1]
        command = inner
    return command


def _segments(command: str) -> list[str]:
    parts, last = [], 0
    for match in _SEGMENT.finditer(command):
        if match.group(2):
            parts.append(command[last:match.start()])
            last = match.end()
    parts.append(command[last:])
    return [part.strip().strip("(){}").strip() for part in parts if part.strip()]


def _tokens(segment: str) -> tuple[list[str], list[str]]:
    """(слова команды, файлы перенаправления вывода)."""
    words: list[str] = []
    written: list[str] = []
    redirect = False
    for match in _TOKEN.finditer(segment):
        double, single, arrow, bare = match.groups()
        if arrow:
            redirect = "&" not in arrow
            continue
        word = next((item for item in (double, single, bare) if item is not None), "")
        if redirect:
            if word.lower() not in ("/dev/null", "nul", "$null"):
                written.append(word)
            redirect = False
        else:
            words.append(word)
    return words, written


def _targets(words: list[str]) -> list[str]:
    """Аргументы, похожие на файлы и папки (без ключей)."""
    found = []
    for word in words:
        if word.startswith("-") or re.fullmatch(r"/[A-Za-z?](?::\w+)?", word) or "://" in word or word in ("*", "."):
            continue
        found.append(word)
    return found


class _Command:
    """Что видно в команде: действия по порядку, опасности, пути."""

    def __init__(self, command: str):
        self.actions: list[str] = []
        self.warnings: set[str] = set()
        self.notes: set[str] = set()
        self.paths: list[str] = []
        self.inline: list[str] = []          # свой код агента (-c или heredoc)
        self._parse(_unwrap(command))

    def _add(self, action: str) -> None:
        if action not in self.actions:
            self.actions.append(action)

    def _parse(self, command: str) -> None:
        bodies: list[str] = []

        def cut_body(match: re.Match) -> str:
            bodies.append(match.group(4))
            return " <<HEREDOC " + match.group(3)

        outer = _HEREDOC.sub(cut_body, command)
        for text in [outer] + bodies:
            for warning, sign in _CODE_SIGNS:
                if sign.search(text):
                    self.warnings.add(warning)
            if _OPAQUE_CODE.search(text):
                self.notes.add("Запускает другие программы или код: что именно, по тексту не видно.")
        for segment in _segments(outer):
            self._segment(segment, bodies)
        if self.inline:
            names = list(dict.fromkeys(m.group(1) for text in [outer] + bodies + self.inline
                                       for m in _QUOTED_FILE.finditer(text)))
            if names:
                self.notes.add("Файлы из кода: " + ", ".join(_cut(n, 40) for n in names[:3])
                               + (f" и ещё {len(names) - 3}" if len(names) > 3 else ""))
        self.paths += [m.group(0) for text in bodies for m in folder_grant._ABS_PATH.finditer(text)
                       if len(m.group(0)) > 3]

    def _segment(self, segment: str, bodies: list[str]) -> None:
        words, written = _tokens(segment)
        if words and words[0] == "&":
            words = words[1:]
        while words and re.match(r"^[A-Za-z_]\w*=|^\$\w+$|^=$", words[0]):
            words = words[1:]
        for path in written:
            self.paths.append(path)
            self._add(f"записать файл {_base(path)}")
        if not words:
            return
        raw = words[0]
        head = _base(raw).lower()
        if head.endswith(".exe"):
            head = head[:-4]
        args = words[1:]
        lower = [arg.lower() for arg in args]
        targets = _targets([arg for arg in args if arg != "HEREDOC"])
        self.paths += [t for t in targets if re.search(r"[\\/]|\.\w{1,6}$", t)]
        if folder_grant._is_windows_path(raw) or raw.startswith("/"):
            self.paths.append(raw)
        named = _names(targets)
        if head in _SKIP_CMDS:
            return
        if head in _DELETE_CMDS or (head == "find" and "-delete" in lower):
            self.warnings.add(_DELETE)
            self._add(f"удалить {named}" if named else "удалить файлы")
        elif head in _NET_CMDS:
            self.warnings.add(_NET)
            url = re.search(r"https?://([^/\s\"']+)", segment)
            self._add(f"обратиться в сеть: {url.group(1)}" if url else "обратиться в сеть")
        elif head in _PACKAGE_CMDS:
            if head in ("npx", "msiexec") or _INSTALL_WORDS & set(lower):
                self.warnings.add(_INSTALL)
                packages = [arg for arg in targets if arg.lower() not in _INSTALL_WORDS | {"pip"}]
                self._add(f"установить {_names(packages)}" if packages else "установить пакеты")
            else:
                self._add(f"выполнить команду «{_cut(head + ' ' + ' '.join(lower[:1]), 40).strip()}»")
                self.notes.add(UNKNOWN)
        elif head == "git":
            verb = next((arg for arg in lower if not arg.startswith("-")), "")
            if verb in ("push", "pull", "fetch", "clone"):
                self.warnings.add(_NET)
                self._add(f"git {verb}: обмен с сервером")
            elif verb in ("status", "log", "diff", "show", "branch"):
                self._add("посмотреть состояние git")
            else:
                self._add(f"выполнить git {verb}".strip())
        elif head in _SYSTEM_CMDS:
            self.warnings.add(_SYSTEM)
            self._add(f"выполнить системную команду «{head}»")
        elif head in _INTERPRETERS or head.startswith("python"):
            self._interpreter(head, args, lower, bodies)
        elif head in ("start-process", "start"):
            self._add(f"запустить программу {named}".strip())
            self.notes.add(SCRIPT_UNKNOWN)
        elif head in _READ_CMDS:
            if head in ("echo", "write-output"):
                if not written:
                    self._add("вывести текст")
            elif head in ("cat", "type") and written:
                return
            else:
                files = [t for t in targets if re.search(r"\.\w{1,6}$", t) and "*" not in t]
                self._add(f"посмотреть {_names(files)}" if files else "посмотреть файлы")
        elif head in _COPY_CMDS:
            self._add(f"скопировать {named}".strip())
        elif head in _MOVE_CMDS:
            self._add(f"переместить или переименовать {named}".strip())
        elif head in _MKDIR_CMDS:
            self._add(f"создать {named}" if named else "создать папку")
        elif head.endswith(_SCRIPT_SUFFIXES):
            self._add(f"запустить {_base(raw)}")
            self.notes.add(SCRIPT_UNKNOWN)
        else:
            self._add(f"выполнить команду «{_cut(_base(raw), 30)}»")
            self.notes.add(UNKNOWN)

    def _interpreter(self, head: str, args: list[str], lower: list[str], bodies: list[str]) -> None:
        language = {"node": "JavaScript", "powershell": "PowerShell", "pwsh": "PowerShell", "bash": "оболочки",
                    "sh": "оболочки", "cmd": "cmd"}.get(head, "Python" if head.startswith("py") else head)
        if any(flag in ("-e", "-ec", "-encodedcommand", "-enc") for flag in lower) and language == "PowerShell":
            self.warnings.add(_HIDDEN)
            self._add("выполнить зашифрованную команду PowerShell")
            return
        if "-m" in lower:
            module = args[lower.index("-m") + 1] if lower.index("-m") + 1 < len(args) else ""
            if module in ("pip", "ensurepip") and ("install" in lower or module == "ensurepip"):
                self.warnings.add(_INSTALL)
                packages = [a for a in _targets(args) if a.lower() not in ("pip", "install", "ensurepip")]
                self._add(f"установить {_names(packages)}" if packages else "установить пакеты")
            else:
                self._add(f"запустить модуль {language} «{_cut(module, 30)}»")
                self.notes.add(SCRIPT_UNKNOWN)
            return
        script = next((a for a in args if a.lower().endswith(_SCRIPT_SUFFIXES)), "")
        code = next((args[i + 1] for i, a in enumerate(lower) if a in ("-c", "-command", "-e") and i + 1 < len(args)), "")
        if script:
            self._add(f"запустить скрипт {_base(script)}")
        elif code or "HEREDOC" in args:
            text = code or (bodies[0] if bodies else "")
            self._add(f"выполнить свой скрипт {language}")
            self.inline.append(text)
            self.notes.add(CODE_HINT)
            return
        else:
            self._add(f"запустить {head}")
        self.notes.add(SCRIPT_UNKNOWN)


# ---------------------------------------------------------------------------- пути вне разрешённого

def _outside(paths: Iterable[str], folders: Iterable[str]) -> list[str]:
    folders = [str(folder) for folder in folders if folder]
    if not folders:
        return []
    found = []
    for path in paths:
        text = str(path).strip().strip('"')
        if text.startswith("~") or re.search(r"(^|[\\/])\.\.([\\/]|$)", text):
            found.append(text)
        elif (re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith(("/", "\\\\"))) \
                and text.lower() not in ("/dev/null", "/c", "/k") \
                and not re.fullmatch(r"/[A-Za-z?]", text) \
                and not any(folder_grant.is_inside(text, folder) for folder in folders):
            found.append(text)
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------------------- главный разбор

def _args(tool: Any) -> dict:
    value = getattr(tool, "arguments", None)
    return value if isinstance(value, dict) else {}


def _full_text(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return str(value)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _goal(args: dict) -> str:
    """Цель со слов агента одной строкой. Значки (⚠, ✓), управляющие символы и кавычки убираются, длина ограничена,
    чтобы текст модели не выглядел как предупреждение или проверка MKGA."""
    for key in ("description", "explanation", "justification", "reason"):
        value = args.get(key)
        if not isinstance(value, str):
            continue
        clean = "".join(" " if ch.isspace() else ch for ch in value
                        if ch.isspace() or (unicodedata.category(ch)[0] not in "SC" and ch not in "«»\"!"))
        clean = _cut(clean, GOAL_LIMIT).strip(" .:-")
        if clean:
            return clean
    return ""


def _command_of(tool: Any) -> str:
    args = _args(tool)
    for key in ("command", "cmd", "script"):
        value = args.get(key)
        if isinstance(value, list):
            value = " ".join(f'"{part}"' if " " in str(part) else str(part) for part in value)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _mkga_summary(name: str, args: dict) -> Summary:
    title = f"Агент хочет: {MKGA_ACTIONS.get(name, name)}"
    subject = ""
    for key in ("name", "title", "path", "file", "file_path", "folder"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            subject = value
            break
    recipe = args.get("recipe")
    if not subject and isinstance(recipe, dict):
        subject = str(recipe.get("name") or recipe.get("title") or "")
    lines = [_short_path(subject)] if subject else []
    lines.append("Это инструмент MKGA. Перед записью файла MKGA покажет своё окно подтверждения.")
    return Summary(title, lines, [], _full_text(args), "Показать параметры") if args else Summary(title, lines)


def describe(tool: Any, folders: Iterable[str] = ()) -> Summary:
    """Разбор запроса разрешения. folders: папки, где агенту уже можно работать (и его рабочая папка)."""
    args = _args(tool)
    kind = str(getattr(tool, "kind", "") or "").lower()
    title = str(getattr(tool, "title", "") or "").strip()
    mkga = mkga_tool_name(tool)
    if mkga is not None:
        return _mkga_summary(mkga, args)
    folders = list(folders)
    paths = folder_grant.tool_paths(tool)
    command = _command_of(tool)
    if not command and kind == "execute":
        command = title.strip("`")

    if command:
        parsed = _Command(command)
        actions = parsed.actions[:3]
        head = ", затем ".join(actions) if actions else "выполнить команду"
        if len(parsed.actions) > 3:
            head += f" и ещё действий: {len(parsed.actions) - 3}"
        notes = set(parsed.notes)
        if not actions:
            notes.add(UNKNOWN)
        outside = _outside(parsed.paths + paths, folders)
        places = [p for p in dict.fromkeys(parsed.paths + paths) if p not in outside and re.match(r"^[A-Za-z]:[\\/]|^/\w[^/]*/", p)]
        where = [f"Где: {', '.join(_short_path(p) for p in places[:2])}"
                 + (f" и ещё {len(places) - 2}" if len(places) > 2 else "")] if places else []
        lines = where + sorted(notes, key=lambda note: (note == CODE_HINT, note))
        warnings = [w for w in _WARNING_ORDER if w in parsed.warnings or (w == _DELETE and kind == "delete")]
        if outside:
            warnings.append(f"Вне разрешённой папки: {_short_path(outside[0])}"
                            + (f" и ещё {len(outside) - 1}" if len(outside) > 1 else ""))
        details = command
        rest = {k: v for k, v in args.items() if k not in ("command", "cmd", "script")}
        if rest:
            details += "\n\n" + _full_text(rest)
        return Summary(f"Агент хочет: {_cut(head, 150)}", lines, warnings, details, "Показать команду",
                       goal=_goal(args), wants_goal=True)

    named = _names(paths)
    host = ""
    url = args.get("url")
    if isinstance(url, str):
        found = re.search(r"//([^/]+)", url)
        host = found.group(1) if found else _cut(url, 60)
    warnings: list[str] = []
    lines: list[str] = []
    if kind == "delete":
        head = f"удалить {named}" if named else "удалить файлы"
        warnings.append(_DELETE)
    elif kind == "fetch" or host:
        head = f"открыть в интернете {host}" if host else "обратиться в интернет"
        warnings.append(_NET)
    elif kind == "move":
        head = f"переместить или переименовать {named or 'файлы'}"
    elif kind == "edit":
        content = args.get("content")
        head = f"{'записать' if isinstance(content, str) else 'изменить'} файл {named}" if named else "изменить файлы"
    elif kind in ("read", "search"):
        query = args.get("pattern") or args.get("query")
        if kind == "search" and isinstance(query, str):
            head = f"найти в файлах «{_cut(query, 40)}»"
        else:
            head = f"прочитать {named}" if named else "прочитать файлы"
    elif title:
        head = f"выполнить действие «{_cut(title, 60)}»"
        lines.append("Что оно делает, по запросу понять нельзя.")
    else:
        head = "выполнить действие"
        lines.append("Что это за действие, по запросу понять нельзя.")
    outside = _outside(paths, folders)
    shown = [path for path in dict.fromkeys(paths) if path not in outside]
    lines = [_short_path(path) for path in shown[:2]] + lines
    if outside:
        warnings.append(f"Вне разрешённой папки: {_short_path(outside[0])}")
    details_source: Any = args or ({"title": title} if title else {})
    if paths and not args:
        details_source = {"title": title, "files": paths}
    details = _full_text(details_source) if details_source else ""
    return Summary(f"Агент хочет: {_cut(head, 120)}", lines, warnings, details, goal=_goal(args))


def short_label(name: str, arguments: dict | None = None) -> str:
    """Короткая подпись чужого инструмента для строки переписки: команда и скрипт целиком в строку не попадают."""
    args = arguments if isinstance(arguments, dict) else {}
    command = ""
    for key in ("command", "cmd", "script"):
        value = args.get(key)
        if isinstance(value, list):
            value = " ".join(str(part) for part in value)
        if isinstance(value, str) and value.strip():
            command = value
            break
    if command:
        actions = _Command(command).actions
        if actions:
            return _sentence(_cut(actions[0] + (" и другое" if len(actions) > 1 else ""), 60))
        return "Команда"
    text = str(name or "").strip().strip("`")
    for key in ("file_path", "path", "filePath"):
        value = args.get(key)
        if isinstance(value, str) and value and (len(text) > 60 or "\n" in text or "\\" in text or "/" in text):
            verb = text.split()[0] if text else "Файл"
            return _cut(f"{verb} {_base(value)}", 60)
    lines = text.splitlines()
    if len(lines) > 1 or len(text) > 60:
        return _cut(lines[0], 59).rstrip("…") + "…"
    return text
