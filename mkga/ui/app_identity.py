"""Имя и значок мода в уведомлениях Windows.

Windows подписывает уведомление по AppUserModelID отправителя. Незарегистрированный идентификатор она не знает и
берёт имя и значок exe («Python 3.13»). Регистрация для программ без установщика: ключ
``HKCU\\Software\\Classes\\AppUserModelId\\<id>`` с ``DisplayName`` и ``IconUri``. Ключ только у текущего
пользователя, удаляется ``unregister``. Значок кладётся в папку данных мода.

Мод открыт вкладкой хаба: процесс общий, поэтому идентификатор мода ставится не процессу, а окну, от которого
идёт уведомление (``set_window_app_id``).

Не на Windows ничего не делается.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from . import mod_icon

REGISTRY_ROOT = r"Software\Classes\AppUserModelId"
IS_WINDOWS = os.name == "nt"
ICON_NAME = "notify-icon.png"
ICON_SIZE = 64


@dataclass(frozen=True)
class AppIdentity:
    app_id: str                     # MKGA.<id мода>
    name: str                       # как мод называется в уведомлении
    icon: mod_icon.IconChoice
    data_dir: Path                  # сюда кладётся PNG значка


def register(identity: AppIdentity) -> str:
    """Записать имя и значок в реестр. Возвращает текст ошибки ("" если всё в порядке или не Windows)."""
    if not IS_WINDOWS:
        return ""
    try:
        import winreg
        path = Path(identity.data_dir).resolve() / ICON_NAME
        data = mod_icon.png_bytes(identity.icon, ICON_SIZE)
        if not path.is_file() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{REGISTRY_ROOT}\\{identity.app_id}") as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, identity.name)
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(path))
    except (OSError, ValueError) as e:
        return f"имя и значок для уведомлений не записаны: {e}"
    return ""


def unregister(app_id: str) -> None:
    """Убрать запись из реестра (при удалении мода)."""
    if not IS_WINDOWS:
        return
    try:
        import winreg
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{REGISTRY_ROOT}\\{app_id}")
    except OSError:
        pass                                    # записи не было


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


def _guid(d1: int, d2: int, d3: int, *d4: int) -> _GUID:
    return _GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", wintypes.WORD), ("r1", wintypes.WORD), ("r2", wintypes.WORD), ("r3", wintypes.WORD),
                ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


_VT_LPWSTR = 31


def set_window_app_id(hwnd: int, app_id: str) -> str:
    """Задать AppUserModelID одному окну. Возвращает текст ошибки ("" если всё в порядке или не Windows)."""
    if not IS_WINDOWS or not hwnd:
        return ""
    try:
        shell32 = ctypes.WinDLL("shell32")
        iid = _guid(0x886D8EEB, 0x8CF2, 0x4446, 0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99)
        key = _PROPERTYKEY(_guid(0x9F4C2855, 0x9F79, 0x4B39, 0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3), 5)
        get_store = shell32.SHGetPropertyStoreForWindow
        get_store.argtypes = [wintypes.HWND, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        get_store.restype = ctypes.c_long
        store = ctypes.c_void_p()
        hr = get_store(hwnd, ctypes.byref(iid), ctypes.byref(store))
        if hr != 0 or not store:
            return f"свойства окна недоступны: HRESULT {hr & 0xFFFFFFFF:#010x}"
        vtable = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
                             ctypes.POINTER(ctypes.c_void_p))
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PROPERTYKEY),
                                       ctypes.POINTER(_PROPVARIANT))(vtable[6])
        try:
            value = _PROPVARIANT(_VT_LPWSTR, 0, 0, 0, app_id, None)
            hr = set_value(store, ctypes.byref(key), ctypes.byref(value))
        finally:
            release(store)
        if hr != 0:
            return f"идентификатор окна не задан: HRESULT {hr & 0xFFFFFFFF:#010x}"
    except (AttributeError, OSError) as e:
        return f"идентификатор окна не задан: {e}"
    return ""
