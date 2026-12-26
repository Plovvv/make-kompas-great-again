"""Свой раздел в списке плотностей КОМПАС (`Sys\\GRAPHIC.DNS`), M10 п. 4. Только по согласию человека.

Это файл самого КОМПАС, поэтому правила строгие:
- пишем только при закрытом КОМПАС, после подтверждения в окне;
- меняется только свой раздел `{ Свои материалы MKGA ... }`, остальные строки остаются байт в байт;
- перед записью копия уходит в хранилище откатов (`Session.track`); убрать раздел можно той же кнопкой;
- незнакомый формат (не UTF-16 с меткой, разошедшиеся скобки) значит отказ без записи.

Формат проверен по файлу v25 (26.12.2026): UTF-16LE с BOM, CRLF, вложенные разделы `{ Имя` ... `}`, строка
`Наименование = плотность|номер стиля штриховки`. Читает ли КОМПАС добавленный раздел, на живой установке ещё не
смотрели. Файл лежит в `Program Files`: без прав администратора Windows спросит разрешение на копирование.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .materials import GROUPS, Material
from .safe_io import BackupStore, SafeIOError

TITLE = "Свои материалы MKGA"
HEADER = "{ " + TITLE
ENV_PATH = "MKGA_GRAPHIC_DNS"          # для проверок: работать с этим файлом (копией), а не с файлами КОМПАС
_BOM = b"\xff\xfe"
_HATCH_BY_GROUP = {"Металлы": 0, "Дерево": 13}     # как в самом файле: 0 металлы, 1 неметаллы, 5 стекло, 13 дерево


class DnsError(SafeIOError):
    """Список плотностей КОМПАС не изменён (текст понятен человеку)."""


def find_files(program_files: str | Path | None = None) -> dict[str, Path]:
    """Версия КОМПАС («25») -> её GRAPHIC.DNS."""
    override = os.environ.get(ENV_PATH)
    if override:
        return {"копия": Path(override)} if Path(override).is_file() else {}
    base = Path(program_files or os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles")
                or r"C:\Program Files") / "ASCON"
    found = {}
    if base.is_dir():
        for sys_dir in sorted(base.glob("KOMPAS-3D*/Sys")):
            for f in sys_dir.iterdir():
                if f.name.casefold() == "graphic.dns" and f.is_file():
                    found[sys_dir.parent.name.rsplit("v", 1)[-1].strip()] = f
    return found


def _decode(raw: bytes, path: Path) -> str:
    if not raw.startswith(_BOM):
        raise DnsError(f"У файла {path} незнакомый формат (не UTF-16): ничего не меняю")
    try:
        return raw[2:].decode("utf-16-le")
    except UnicodeError:
        raise DnsError(f"Файл {path} не читается: ничего не меняю") from None


def _our_span(lines: list[str]) -> tuple[int, int] | None:
    """Номера строк своего раздела (начало, конец+1) по балансу скобок."""
    for start, line in enumerate(lines):
        if line.strip() != HEADER:
            continue
        depth = 0
        for end in range(start, len(lines)):
            stripped = lines[end].strip()
            if stripped.startswith("{"):
                depth += 1
            elif stripped == "}":
                depth -= 1
                if depth == 0:
                    return start, end + 1
        raise DnsError("Раздел MKGA в файле плотностей повреждён (нет закрывающей скобки): ничего не меняю")
    return None


def _check_braces(lines: Iterable[str]) -> None:
    depth = 0
    for line in lines:
        stripped = line.strip()
        depth += 1 if stripped.startswith("{") else -1 if stripped == "}" else 0
        if depth < 0:
            break
    if depth:
        raise DnsError("В файле плотностей расходятся скобки разделов: формат незнаком, ничего не меняю")


def _hatch(m: Material) -> int:
    if m.hatch.isdigit() and int(m.hatch) <= 14:
        return int(m.hatch)
    return _HATCH_BY_GROUP.get(m.group, 1)


def writable(materials: Iterable[Material]) -> list[Material]:
    """Материалы, чьё имя можно записать в файл (скобки в нём означают раздел)."""
    return [m for m in materials if not set("{}|=") & set(m.name) and not set("{}") & set(m.group)]


def block_lines(materials: Sequence[Material]) -> list[str]:
    order = {g: n for n, g in enumerate(GROUPS)}
    lines = [HEADER]
    for group in sorted({m.group for m in materials}, key=lambda g: (order.get(g, len(order)), g.casefold())):
        lines.append("  { " + group)
        lines += [f"    {m.name} = {m.density:g}|{_hatch(m)}"
                  for m in sorted(materials, key=lambda m: m.name.casefold()) if m.group == group]
        lines.append("  }")
    lines.append("}")
    return lines


def without_block(text: str) -> str:
    lines = text.split("\r\n")
    span = _our_span(lines)
    if span:
        del lines[span[0]:span[1]]
    return "\r\n".join(lines)


def with_block(text: str, materials: Sequence[Material]) -> str:
    """Свой раздел после последнего раздела файла (старый заменяется); пустые строки в конце остаются в конце."""
    lines = without_block(text).split("\r\n")
    last = max((n for n, line in enumerate(lines) if line.strip()), default=-1)
    lines[last + 1:last + 1] = block_lines(materials)
    return "\r\n".join(lines)


def read(path: str | Path) -> str:
    path = Path(path)
    text = _decode(path.read_bytes(), path)
    _check_braces(text.split("\r\n"))
    return text


def our_names(path: str | Path) -> list[str]:
    """Что из своего сейчас записано в файле (пусто: раздела нет)."""
    lines = read(path).split("\r\n")
    span = _our_span(lines)
    if not span:
        return []
    return [line.split("=")[0].strip() for line in lines[span[0]:span[1]] if "=" in line]


# --- запись -----------------------------------------------------------------------------------------

def _copy_as_admin(source: Path, target: Path) -> None:
    """Скопировать файл с правами администратора: Windows покажет свой запрос разрешения (UAC)."""
    if os.name != "nt":
        raise DnsError(f"Нет прав на запись в {target}")
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x00000040, lpVerb="runas", lpFile="cmd.exe",
                lpParameters=f'/d /c copy /y /b "{source}" "{target}"', nShow=0)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    if not shell32.ShellExecuteExW(ctypes.byref(info)) or not info.hProcess:
        raise DnsError("Windows не дала прав администратора: файл КОМПАС не изменён")
    try:
        code = wintypes.DWORD(1)
        if kernel32.WaitForSingleObject(info.hProcess, 120_000) != 0:
            raise DnsError("Копирование с правами администратора не закончилось за две минуты")
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        if code.value:
            raise DnsError("Не удалось скопировать файл с правами администратора")
    finally:
        kernel32.CloseHandle(info.hProcess)


def put_file(path: Path, data: bytes) -> None:
    """Записать содержимое в файл КОМПАС: напрямую, а если прав нет, через запрос администратора."""
    try:
        with open(path, "r+b") as f:          # в папке Sys новый файл не создать, пишем в существующий
            f.write(data)
            f.truncate()
        return
    except PermissionError:
        pass
    with tempfile.TemporaryDirectory(prefix="mkga-dns-") as tmp:
        source = Path(tmp) / "GRAPHIC.DNS"
        source.write_bytes(data)
        _copy_as_admin(source, path)


@dataclass
class DnsResult:
    version: str
    path: Path
    changed: bool
    count: int


def apply(path: str | Path, materials: Sequence[Material], *, version: str = "", store: BackupStore | None = None,
          running: Callable[[], bool] | None = None, put: Callable[[Path, bytes], None] = put_file) -> DnsResult:
    """Записать свой раздел (пустой `materials`: убрать его). Бросает DnsError, файл тогда прежний."""
    if running is None:
        from ..kompas_menu import is_kompas_running as running
    path = Path(path)
    if running():
        raise DnsError("КОМПАС запущен. Сохраните работу, закройте его и повторите.")
    original = path.read_bytes()
    text = read(path)
    chosen = writable(materials)
    new = with_block(text, chosen) if chosen else without_block(text)
    data = _BOM + new.encode("utf-16-le")
    result = DnsResult(version, path, data != original, len(chosen))
    if not result.changed:
        return result
    _check_braces(new.split("\r\n"))
    session = (store or BackupStore()).begin("materials", "Свои материалы в списке КОМПАС" if chosen
                                             else "Убрать свои материалы из списка КОМПАС")
    session.track(path)
    try:
        put(path, data)
        if path.read_bytes() != data:
            raise DnsError("Файл КОМПАС записался не полностью")
    except BaseException as e:
        if path.read_bytes() != original:
            put(path, original)               # не вышло и это: сессия остаётся открытой, копия в ней
        session.discard()
        if isinstance(e, OSError):
            raise DnsError(f"Не удалось записать файл КОМПАС: {e}") from e
        raise
    session.commit()
    return result
