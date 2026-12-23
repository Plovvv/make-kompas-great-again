"""Проба: штатное окно КОМПАС «файл не найден» с кнопкой «Заменить» как способ сменить ссылку (M01, идея Fedor 23.12.2026).

НЕ ВЫПОЛНЯЛАСЬ: написана без КОМПАС. Нужен ЗАПУЩЕННЫЙ КОМПАС v25, Windows и pywin32. Только СВОИ временные файлы.

    python tools/probe_rename_dialog.py

Что делает (настоящие мышь и клавиатура не используются, только сообщения Windows окнам процесса КОМПАС):
  A1. Сборка с деталью, деталь переименована на диске; сборка открывается СКРЫТО: появляется ли окно (наблюдатель
      пишет заголовок, класс и все дочерние элементы), чем кончается открытие.
  A2. То же ВИДИМО; наблюдатель печатает окно и нажимает кнопку «Пропустить» (или закрывает окно).
  B.  Видимо; наблюдатель нажимает «Заменить», печатает следующее окно (выбор файла), вписывает путь новой детали
      и нажимает «Открыть»; затем сборка сохраняется, закрывается, открывается заново, сверяется состояние. Сборка с двумя
      вхождениями детали (второе вхождение проверяет, спросит ли КОМПАС ещё раз).
Наблюдатель работает только с окнами процесса КОМПАС, у которых нет родителя и есть кнопка. Любое окно, которое он тронул
и которое не закрылось за 60 секунд, закрывается WM_CLOSE: на экране оно не остаётся. Журнал окон: dialog-log.txt рядом
с запуском.
"""

from __future__ import annotations

import ctypes
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

LOG = Path("dialog-log.txt")
BM_CLICK, WM_CLOSE, WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH = 0x00F5, 0x0010, 0x000C, 0x000D, 0x000E


def log(text: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {text}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def process_image(pid: int) -> str:
    """Путь исполняемого файла процесса (пусто, если не открылся)."""
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_uint(1024)
        ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return buf.value
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def kompas_pids() -> set[int]:
    import win32gui
    import win32process
    pids: set[int] = set()

    def visit(hwnd, _):
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid and pid not in pids and "kompas" in process_image(pid).lower():
            pids.add(pid)
        return True
    win32gui.EnumWindows(visit, None)
    return pids


def text_of(hwnd) -> str:
    import win32gui
    try:
        return win32gui.GetWindowText(hwnd)
    except Exception:  # noqa: BLE001
        return ""


def children_of(hwnd) -> list[dict]:
    import win32gui
    out: list[dict] = []

    def visit(child, _):
        out.append({"hwnd": child, "cls": win32gui.GetClassName(child), "text": text_of(child),
                    "id": win32gui.GetDlgCtrlID(child), "visible": bool(win32gui.IsWindowVisible(child)),
                    "enabled": bool(win32gui.IsWindowEnabled(child))})
        return True
    win32gui.EnumChildWindows(hwnd, visit, None)
    return out


def describe(hwnd) -> list[dict]:
    import win32gui
    kids = children_of(hwnd)
    log(f"ОКНО {hwnd:#x} заголовок={text_of(hwnd)!r} класс={win32gui.GetClassName(hwnd)!r} дочерних={len(kids)}")
    for kid in kids:
        log(f"   {kid['hwnd']:#x} класс={kid['cls']!r} текст={kid['text']!r} id={kid['id']} видим={kid['visible']} доступен={kid['enabled']}")
    return kids


def find_button(kids: list[dict], *words: str):
    for kid in kids:
        if "button" in kid["cls"].lower() and kid["visible"] and any(w in kid["text"].lower().replace("&", "") for w in words):
            return kid
    return None


class Watcher(threading.Thread):
    """Следит за новыми окнами процесса КОМПАС и действует по сценарию `actions` (список слов кнопок по очереди)."""

    def __init__(self, pids: set[int], scenario: str, new_file: Path | None = None):
        super().__init__(daemon=True)
        self.pids, self.scenario, self.new_file = pids, scenario, new_file
        self.stop = threading.Event()
        self.seen: dict[int, float] = {}
        self.found: list[str] = []
        self.stage = 0

    def run(self) -> None:
        import win32gui
        import win32process
        base = set()
        def collect(hwnd, acc):
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in self.pids and win32gui.IsWindowVisible(hwnd):
                acc.add(hwnd)
            return True
        win32gui.EnumWindows(collect, base)          # окна, которые уже были: не трогаем
        while not self.stop.is_set():
            current: set[int] = set()
            win32gui.EnumWindows(collect, current)
            for hwnd in sorted(current - base):
                if hwnd in self.seen:
                    if time.time() - self.seen[hwnd] > 60:
                        log(f"окно {hwnd:#x} висит больше 60 с: закрываю WM_CLOSE")
                        win32gui.PostMessage(hwnd, WM_CLOSE, 0, 0)
                        self.seen[hwnd] = time.time()
                    continue
                self.seen[hwnd] = time.time()
                if win32gui.GetParent(hwnd):
                    continue
                kids = describe(hwnd)
                if not any("button" in k["cls"].lower() for k in kids):
                    continue
                self.found.append(text_of(hwnd))
                self.act(hwnd, kids)
            time.sleep(0.15)

    def act(self, hwnd, kids) -> None:
        import win32gui
        if self.scenario == "skip":
            button = find_button(kids, "пропустить", "skip", "отмена", "cancel", "нет", "no")
            if button:
                log(f"нажимаю «{button['text']}» (BM_CLICK)")
                win32gui.PostMessage(button["hwnd"], BM_CLICK, 0, 0)
            else:
                log("кнопки пропуска нет, закрываю WM_CLOSE")
                win32gui.PostMessage(hwnd, WM_CLOSE, 0, 0)
        elif self.scenario == "replace":
            self.stage += 1
            edit = next((k for k in kids if k["cls"].lower() in ("edit", "richedit20w") and k["visible"]), None)
            if self.stage == 1 and not (edit and find_button(kids, "открыть", "open")):
                button = find_button(kids, "заменить", "замен", "replace")
                if button:
                    log(f"нажимаю «{button['text']}» (BM_CLICK)")
                    win32gui.PostMessage(button["hwnd"], BM_CLICK, 0, 0)
                    return
                log("кнопки «Заменить» нет, закрываю WM_CLOSE")
                win32gui.PostMessage(hwnd, WM_CLOSE, 0, 0)
                return
            if edit and self.new_file is not None:                       # окно выбора файла
                log(f"вписываю путь {self.new_file} в {edit['hwnd']:#x} (WM_SETTEXT)")
                win32gui.SendMessage(edit["hwnd"], WM_SETTEXT, 0, str(self.new_file))
                ok = find_button(kids, "открыть", "open", "ok")
                if ok:
                    log(f"нажимаю «{ok['text']}»")
                    win32gui.PostMessage(ok["hwnd"], BM_CLICK, 0, 0)
                    return
            button = find_button(kids, "заменить", "замен", "replace")
            if button:                                                    # второе вхождение: снова «Заменить»
                log(f"нажимаю «{button['text']}» (BM_CLICK)")
                win32gui.PostMessage(button["hwnd"], BM_CLICK, 0, 0)
            else:
                log("не знаю, что делать с этим окном, закрываю WM_CLOSE")
                win32gui.PostMessage(hwnd, WM_CLOSE, 0, 0)


def run_open(k, path: Path, visible: bool, scenario: str, new_file: Path | None, pids: set[int]):
    watcher = Watcher(pids, scenario, new_file)
    watcher.start()
    started = time.time()
    doc = None
    try:
        doc = k.open_document(path, visible=visible)
        log(f"Open вернулся за {time.time() - started:.1f} с, окон с кнопками было: {watcher.found}")
    finally:
        time.sleep(1.0)
        watcher.stop.set()
    return doc


def uia_watcher(pids: set[int], scenario: str, new_file: Path | None, seconds: int = 45):
    """Запустить наблюдателя UI Automation (PowerShell) в фоне; вывод пишется в журнал по окончании."""
    import subprocess
    script = ROOT / "tools" / "probe_rename_uia.ps1"
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Pids",
           ",".join(map(str, sorted(pids))), "-Scenario", scenario, "-NewFile", str(new_file or ""), "-Seconds", str(seconds)]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                            creationflags=0x08000000)       # CREATE_NO_WINDOW


def finish_uia(proc) -> None:
    try:
        out, _ = proc.communicate(timeout=90)
    except Exception:  # noqa: BLE001
        proc.kill()
        out, _ = proc.communicate()
    for line in (out or "").splitlines():
        log("UIA " + line)


def main_uia() -> int:
    """Режим `uia`: сообщения приложения показаны, открытие через API и через os.startfile, дерево окна через UI Automation."""
    import os
    from mkga.console import ensure_utf8_output
    ensure_utf8_output()
    import probe_rename_relink as relink
    from mkga.core.kompas import API7_TYPELIB, com_thread, connect
    from mkga.core.safe_io import BackupStore
    LOG.write_text("", encoding="utf-8")
    results = []
    with com_thread():
        k = connect()
        pids = kompas_pids()
        log(f"КОМПАС {'.'.join(map(str, k.version))}, процессы: {sorted(pids)}")
        try:
            from mkga.core import typelib
            for name, members in typelib.read_enums(API7_TYPELIB).items():
                if "essage" in name:
                    log(f"enum {name}: {members}")
        except Exception as e:  # noqa: BLE001
            log(f"enum не прочитан: {e}")
        old_hide = None
        try:
            old_hide = k.app7.HideMessage
            log(f"HideMessage сейчас: {old_hide!r}")
        except Exception as e:  # noqa: BLE001
            log(f"HideMessage не читается: {e}")
        before = k.app7.Documents.Count
        with tempfile.TemporaryDirectory(prefix="mkga-probe-uia-", ignore_cleanup_errors=True) as tmp:
            for name in ("api-open", "startfile"):
                folder = Path(tmp) / name
                folder.mkdir()
                store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
                log(f"=== {name} ===")
                try:
                    cyl, twin, asm = relink.build_sample(k, folder, store, twice=True)
                    state = relink.read_state(k, asm)
                    log(f"ДО: {state}")
                    twin.unlink()
                    gone = folder / "лежит-под-новым-именем.m3d"
                    cyl.rename(gone)
                    gone.rename(twin)
                    try:
                        k.app7.HideMessage = 0           # показывать сообщения (значение 0 проверяется по enum выше)
                        log(f"HideMessage поставлен в 0, читается: {k.app7.HideMessage!r}")
                    except Exception as e:  # noqa: BLE001
                        log(f"HideMessage не записался: {e}")
                    proc = uia_watcher(pids, "replace", twin)
                    time.sleep(2.0)
                    docs0 = k.app7.Documents.Count
                    if name == "api-open":
                        doc = k.open_document(asm, visible=True)
                    else:
                        os.startfile(str(asm))                                    # как из Проводника
                        doc = None
                        for _ in range(40):
                            time.sleep(0.5)
                            if k.app7.Documents.Count > docs0:
                                doc = k.app7.Documents.Item(k.app7.Documents.Count - 1)
                                break
                        log(f"после startfile процессы КОМПАС: {sorted(kompas_pids())} (были {sorted(pids)})")
                    finish_uia(proc)
                    if doc is None:
                        results.append((name, "ОШИБКА", "документ не открылся"))
                        continue
                    names = [Path(str(doc.TopPart.Parts.Part(i).FileName)).name for i in range(doc.TopPart.Parts.Count)]
                    log(f"ссылки в открытой сборке: {names}, масса {doc.TopPart.Mass}, Changed={doc.Changed}")
                    with store.begin("probe-uia", "сохранение") as session:
                        k.save_as(session, doc, asm)
                    doc.Close(0)
                    after = relink.read_state(k, asm)
                    log(f"ПОСЛЕ повторного открытия: {after}")
                    want = {**state, "comps": [{**c, "file": twin.name if c["file"] == cyl.name else c["file"]}
                                                for c in state["comps"]]}
                    results.append((name, "ОК" if after == want else "ОШИБКА", f"ждали {want}"))
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    results.append((name, "ОШИБКА", f"{type(e).__name__}: {e}"))
        if old_hide is not None:
            try:
                k.app7.HideMessage = old_hide
                log(f"HideMessage возвращён: {k.app7.HideMessage!r}")
            except Exception as e:  # noqa: BLE001
                log(f"HideMessage не вернулся: {e}")
        log(f"Документов до и после: {before} {k.app7.Documents.Count}")
    for name, status, detail in results:
        log(f"ИТОГ {status} {name}: {detail}")
    return 0 if all(r[1] == "ОК" for r in results) else 1


def main() -> int:
    if sys.argv[1:2] == ["uia"]:
        return main_uia()
    from mkga.console import ensure_utf8_output
    ensure_utf8_output()
    import probe_rename_relink as relink
    from mkga.core.kompas import com_thread, connect
    from mkga.core.safe_io import BackupStore
    LOG.write_text("", encoding="utf-8")
    results = []
    with com_thread():
        k = connect()
        pids = kompas_pids()
        log(f"КОМПАС {'.'.join(map(str, k.version))}, процессы: {sorted(pids)}")
        if not pids:
            print("процесс КОМПАС не найден")
            return 1
        before = k.app7.Documents.Count
        with tempfile.TemporaryDirectory(prefix="mkga-probe-dialog-", ignore_cleanup_errors=True) as tmp:
            for name, visible, scenario in (("A1 скрыто", False, "skip"), ("A2 видимо, пропустить", True, "skip"),
                                            ("B видимо, заменить", True, "replace")):
                folder = Path(tmp) / name.split()[0]
                folder.mkdir()
                store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
                log(f"=== {name} ===")
                try:
                    cyl, twin, asm = relink.build_sample(k, folder, store, twice=(scenario == "replace"))
                    state = relink.read_state(k, asm)
                    log(f"ДО: {state}")
                    twin.unlink()                          # build_sample кладёт копию под новым именем: убрать
                    cyl.rename(folder / "переименована-вручную.m3d")   # деталь «переименована» вне КОМПАС
                    twin_src = folder / "переименована-вручную.m3d"
                    twin_src.rename(twin)                  # итог: файл лежит под НОВЫМ именем, под старым его нет
                    doc = run_open(k, asm, visible, scenario, twin, pids)
                    if doc is not None:
                        names = [Path(str(doc.TopPart.Parts.Part(i).FileName)).name
                                 for i in range(doc.TopPart.Parts.Count)]
                        log(f"ссылки в открытой сборке: {names}, масса {doc.TopPart.Mass}, Changed={doc.Changed}")
                        if scenario == "replace":
                            with store.begin("probe-dialog", "сохранение") as session:
                                k.save_as(session, doc, asm)
                            doc.Close(0)
                            after = relink.read_state(k, asm)
                            log(f"ПОСЛЕ повторного открытия: {after}")
                            want = {**state, "comps": [{**c, "file": twin.name if c["file"] == cyl.name else c["file"]}
                                                        for c in state["comps"]]}
                            results.append((name, "ОК" if after == want else "ОШИБКА", f"ждали {want}"))
                        else:
                            doc.Close(0)
                            results.append((name, "ОК", "открыто"))
                    else:
                        results.append((name, "ОШИБКА", "документ не открылся"))
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    results.append((name, "ОШИБКА", f"{type(e).__name__}: {e}"))
        log(f"Документов до и после: {before} {k.app7.Documents.Count}")
    for name, status, detail in results:
        log(f"ИТОГ {status} {name}: {detail}")
    return 0 if all(r[1] == "ОК" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
