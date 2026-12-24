"""Открытие сборки со штатным окном КОМПАС «Не прочитан файл компонента» и выбором нового файла (M01).

Программно (API) ссылку компонента на v25 сменить нельзя; окно «Заменить...» работает (`docs/RENAME.md`). Оно появляется
только когда сборку открывают как из Проводника (`os.startfile`), через `Documents.Open` КОМПАС молчит. Окно ведёт
`dlg.ps1` на UI Automation: без щелчков мышью и нажатий клавиш, только вызов кнопок и ввод в поле.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from mkga.core.api5 import document_path
from mkga.core.refs_scan import _path_key

SCRIPT = Path(__file__).with_name("dlg.ps1")
OPEN_TIMEOUT_S = 120.0


class DialogError(RuntimeError):
    """Окно замены не отработало: сборка не изменена."""


def watcher_command(new_file: Path, seconds: int = 90, script: Path = SCRIPT) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
            "-NewFile", str(new_file), "-Seconds", str(seconds)]


def _spawn(cmd: list[str]):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(cmd,  # mkga: allow-unsafe-io (наблюдатель окна: только UI Automation, файлы не пишет)
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags,
                            encoding="utf-8", errors="replace")


class DialogOpener:
    """`opener(сборка, новый_файл)` для `rename.apply_rename`: открывает сборку и проводит через окно замены."""

    def __init__(self, kompas, *, spawn=_spawn, start=None, sleep=time.sleep, timeout: float = OPEN_TIMEOUT_S):
        self.kompas = kompas
        self.spawn = spawn
        self.start = start or getattr(os, "startfile", None)
        self.sleep = sleep
        self.timeout = timeout
        self.last_log: list[str] = []

    def _find(self, assembly: Path):
        docs = self.kompas.app7.Documents
        for i in range(docs.Count):
            doc = docs.Item(i)
            path = document_path(doc)
            if path is not None and _path_key(path) == _path_key(assembly):
                return doc
        return None

    def __call__(self, assembly: Path, new_file: Path):
        if sys.platform != "win32" and self.start is None:
            raise DialogError("окно замены ссылки есть только в КОМПАС на Windows")
        if self.start is None:
            raise DialogError("нет os.startfile")
        watcher = self.spawn(watcher_command(new_file))
        try:
            self.start(str(assembly))
            deadline = time.monotonic() + self.timeout
            while watcher.poll() is None and time.monotonic() < deadline:
                self.sleep(0.5)
            if watcher.poll() is None:
                raise DialogError(f"{assembly.name}: окно замены не отработало за {int(self.timeout)} с")
            out = watcher.communicate()[0]
            lines = [x for x in (out or "").splitlines() if x.strip()]
            self.last_log = lines
            doc = None
            while doc is None and time.monotonic() < deadline:     # сборка открывается после выбора файла
                doc = self._find(assembly)
                if doc is None:
                    self.sleep(0.5)
            if watcher.returncode != 0 or not any(x.startswith("ГОТОВО") for x in lines):
                reason = next((x[len("ОШИБКА "):] for x in lines if x.startswith("ОШИБКА")), "окно замены не отработало")
                raise DialogError(f"{assembly.name}: {reason}")
            if doc is None:
                raise DialogError(f"{assembly.name}: КОМПАС не открыл сборку за {int(self.timeout)} с")
            return doc
        except BaseException:
            with_kill(watcher)
            raise


def with_kill(proc) -> None:
    """Остановить наблюдателя, который запустили мы сами (по объекту процесса)."""
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass
