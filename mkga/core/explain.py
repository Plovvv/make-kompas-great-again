"""Ошибки простыми словами: что случилось и что сделать.

Окна модов показывают человеку не тип исключения и не трассировку, а причину и следующий шаг; технический текст
остаётся в «Подробностях» (mkga/ui/base.py). Тексты самих модов (на русском) не переписываются: заменяются только
системные куски вроде «[WinError 3] ...: 'путь'» или кодов COM.
"""

from __future__ import annotations

import errno
import re
import urllib.error

_NOT_FOUND = "Нет такого файла или папки{path}. Возможно, их переместили, переименовали или удалили: выберите заново."
_DENIED = ("Нет доступа{path}. Закройте этот файл в КОМПАС и других программах, проверьте, что папка не только для "
           "чтения, и повторите.")
_NO_SPACE = "На диске не хватает места. Освободите место и повторите."
_LONG_PATH = "Слишком длинный путь к файлу{path}. Выберите папку поближе к корню диска."
_BAD_NAME = "Такое имя файла или папки использовать нельзя{path}. Уберите знаки \\ / : * ? \" < > |."
_NO_DRIVE = "Диск или сетевая папка недоступны{path}. Подключите диск или выберите другую папку."
_EXISTS = "Такой файл или папка уже есть{path}."

_WIN = {2: _NOT_FOUND, 3: _NOT_FOUND, 5: _DENIED, 32: _DENIED, 33: _DENIED, 112: _NO_SPACE, 39: _NO_SPACE,
        123: _BAD_NAME, 161: _BAD_NAME, 206: _LONG_PATH, 21: _NO_DRIVE, 53: _NO_DRIVE, 67: _NO_DRIVE,
        80: _EXISTS, 183: _EXISTS}
_ERRNO = {errno.ENOENT: _NOT_FOUND, errno.EACCES: _DENIED, errno.EPERM: _DENIED, errno.ENOSPC: _NO_SPACE,
          errno.ENAMETOOLONG: _LONG_PATH, errno.EEXIST: _EXISTS, errno.EROFS: _DENIED}

_KOMPAS_GONE = "КОМПАС закрылся или не отвечает. Запустите КОМПАС и повторите."
_KOMPAS_BUSY = ("КОМПАС занят: в нём открыто окно или идёт команда. Закройте окно в КОМПАС, нажмите Esc и повторите.")
_KOMPAS_FAILED = ("КОМПАС не выполнил команду. Проверьте, что в нём не открыто диалоговое окно, и повторите; если не "
                  "поможет, перезапустите КОМПАС.")
_HRESULT = {0x800706BA: _KOMPAS_GONE, 0x800706BE: _KOMPAS_GONE, 0x80010108: _KOMPAS_GONE, 0x80010007: _KOMPAS_GONE,
            0x80010012: _KOMPAS_GONE, 0x80010001: _KOMPAS_BUSY, 0x8001010A: _KOMPAS_BUSY}
_NETWORK = "Нет связи с сервером. Проверьте интернет и повторите."

_OS_TEXT = re.compile(r"\[(?:WinError (?P<win>\d+)|Errno (?P<no>\d+))\][^:\n]*(?::\s*(?P<path>'[^'\n]*'|\"[^\"\n]*\"))?"
                      r"(?:\s*->\s*(?:'[^'\n]*'|\"[^\"\n]*\"))?")
_PYWIN_TEXT = re.compile(r"\(-\d{9,10},\s*'[^\n]*\)")
_HEX = re.compile(r"(?:код\s+)?0x(8[0-9A-Fa-f]{7})")


def _with_path(template: str, path) -> str:
    text = str(path or "").strip("'\"").replace("\\\\", "\\")
    return template.format(path=f": {text}" if text else "") if "{path}" in template else template


def _os_replace(match: re.Match) -> str:
    if match["win"]:
        template = _WIN.get(int(match["win"]))
    else:
        template = _ERRNO.get(int(match["no"]))
    return _with_path(template, match["path"]) if template else match.group(0)


def humanize(text: str) -> str:
    """Заменить системные куски сообщения на понятные; остальной текст не меняется."""
    text = _OS_TEXT.sub(_os_replace, str(text))
    codes = [int(code, 16) for code in _HEX.findall(text)]
    pywin = _PYWIN_TEXT.search(text)
    if pywin:
        codes.append(int(pywin.group(0)[1:].split(",")[0]) & 0xFFFFFFFF)
    for code in codes:
        advice = _HRESULT.get(code) or (_KOMPAS_FAILED if pywin else None)
        if advice:
            prefix = re.split(r"[(:]\s*(?=-\d{9}|0x8)|,\s*код\s+0x8|:\s", text, maxsplit=1)[0].strip(" :,(")
            return f"{prefix}: {advice}" if prefix and prefix not in advice and not prefix.startswith("-") else advice
    return text


def _russian(text: str) -> bool:
    return bool(re.search("[А-Яа-яЁё]", text))


def explain(exc: BaseException) -> str:
    """Причина и совет для исключения, не пойманного модом."""
    if type(exc).__name__ == "com_error":
        code = exc.args[0] & 0xFFFFFFFF if exc.args and isinstance(exc.args[0], int) else 0
        return _HRESULT.get(code, _KOMPAS_FAILED)
    if isinstance(exc, (urllib.error.URLError, ConnectionError, TimeoutError)):
        return _NETWORK
    if isinstance(exc, OSError):
        template = _WIN.get(getattr(exc, "winerror", None) or 0) or _ERRNO.get(exc.errno or 0)
        if template:
            return _with_path(template, exc.filename)
    message = str(exc)
    if message and _russian(message):
        return humanize(message[0].upper() + message[1:])
    return (f"Внутренняя ошибка мода ({type(exc).__name__}). Нажмите «Подробности», скопируйте текст и пришлите его "
            "автору мода.")
