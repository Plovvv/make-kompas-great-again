"""Мод в отдельном окне поверх КОМПАС и переход между вкладкой хаба и окном (без Tk).

Мод с ``"window": true`` в манифесте живёт в одном месте: либо вкладкой хаба, либо своим окном. Пока окно
открыто, оно держит маленький локальный сервер команд (как хаб, `single_instance`) с файлом ``window.json``
в папке данных мода: по нему хаб и повторный запуск находят окно и показывают его, а не открывают второе.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from . import single_instance
from .launcher import open_command

WINDOW_FILE_NAME = "window.json"
MODE_FILE_NAME = "open-as.json"         # как человек открывал мод в последний раз
WINDOW, TAB = "window", "tab"


def open_mode(data_dir: str | Path) -> str:
    """Как открывать мод: "window" (по умолчанию) или "tab", если его вернули в хаб."""
    try:
        data = json.loads((Path(data_dir) / MODE_FILE_NAME).read_text(encoding="utf-8"))
        return TAB if data.get("mode") == TAB else WINDOW
    except (OSError, ValueError, AttributeError):
        return WINDOW


def remember_mode(data_dir: str | Path, mode: str) -> None:
    """Запомнить выбор человека. Свои данные MKGA; не записалось — в следующий раз сработает прежний выбор."""
    path = Path(data_dir) / MODE_FILE_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"mode": mode}), encoding="utf-8")
    except OSError:
        pass


def window_info_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / WINDOW_FILE_NAME


def command_window(data_dir: str | Path, cmd: str) -> bool:
    """Передать команду ("show" или "close") открытому окну мода. False: такого окна нет."""
    return single_instance.send_command({"cmd": cmd}, info_path=window_info_path(data_dir))


def return_to_hub(mods_dir: str | Path, mod_id: str, popen=subprocess.Popen) -> None:
    """Открыть мод вкладкой: команда запущенному хабу, а без хаба запуск нового."""
    if single_instance.send_command({"cmd": "return_mod", "mod": mod_id}):
        return
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if not getattr(sys, "frozen", False):
        env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent) + os.pathsep + env.get("PYTHONPATH", "")
    popen(open_command(mods_dir, mod_id), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, creationflags=0x08000000 if os.name == "nt" else 0)
