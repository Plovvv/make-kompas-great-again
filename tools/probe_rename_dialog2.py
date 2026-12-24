"""Проба окна «Не прочитан файл компонента» (ReadErrorDlg) с заменой через UI Automation (M01, 23.12.2026).

Окно показывает КОМПАС при открытии сборки через os.startfile (как из Проводника): внутри главного окна, поэтому
прежний наблюдатель, ждавший НОВОЕ окно верхнего уровня, его не видел.

    python tools/probe_rename_dialog2.py cleanup <часть пути папки пробы>   # убрать висящее окно («Отменить») и закрыть документ
    python tools/probe_rename_dialog2.py run                                # полный сценарий на новой сборке: две детали, переименована

Только свои временные файлы. «Для всех» включается, чтобы проверить, спросит ли КОМПАС про второе вхождение.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
PS = ROOT / "mods" / "rename" / "mkga_rename" / "dlg.ps1"
OLD_PS = ROOT / "tools" / "probe_rename_dlg.ps1"


def watcher(pids, action, new_file="", seconds=60, must="mkga-probe-", for_all=False):
    """`replace`: наблюдатель мода (dlg.ps1, подробный лог, запасные способы нажатия); `cancel`: старый для уборки."""
    if action == "replace":
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS), "-NewFile", str(new_file),
               "-Seconds", str(seconds)]
    else:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OLD_PS), "-Pids",
               ",".join(map(str, sorted(pids))), "-Action", action, "-NewFile", str(new_file), "-Seconds", str(seconds),
               "-MustContain", must]
        if for_all:
            cmd.append("-ForAll")
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", creationflags=0x08000000)


def finish(proc, label):
    try:
        out, _ = proc.communicate(timeout=120)
    except Exception:  # noqa: BLE001
        proc.kill()
        out, _ = proc.communicate()
    for line in (out or "").splitlines():
        print(f"{label} {line}", flush=True)


def kompas_pids():
    import probe_rename_dialog as d
    return d.kompas_pids()


def sweep() -> None:
    """Закрыть свои окна пробы через UI Automation (выбор файла «Отмена», окно замены «Отменить») и сообщить, что осталось."""
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS), "-CleanupOnly"]
    finish(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", creationflags=0x08000000), "УБОРКА")


def main() -> int:
    try:
        return _main()
    finally:
        sweep()


def _main() -> int:
    from mkga.console import ensure_utf8_output
    ensure_utf8_output()
    import probe_rename_relink as relink
    from mkga.core.api5 import document_path
    from mkga.core.kompas import com_thread, connect
    from mkga.core.safe_io import BackupStore
    mode = sys.argv[1] if sys.argv[1:] else "run"
    pids = kompas_pids()
    print("процессы КОМПАС:", sorted(pids))
    if mode == "cleanup":
        part = sys.argv[2] if len(sys.argv) > 2 else "mkga-probe-uia"
        finish(watcher(pids, "cancel", seconds=15, must=part), "UIA")
        with com_thread():
            k = connect()
            for i in range(k.app7.Documents.Count - 1, -1, -1):
                d = k.app7.Documents.Item(i)
                p = document_path(d)
                print("документ:", p)
                if p is not None and part in str(p):
                    d.Close(0)
                    print("закрыт без сохранения")
            print("документов:", k.app7.Documents.Count)
        return 0
    with com_thread():
        k = connect()
        before = k.app7.Documents.Count
        with tempfile.TemporaryDirectory(prefix="mkga-probe-dlg-", ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
            cyl, twin, asm = relink.build_sample(k, folder, store, twice=True)
            state = relink.read_state(k, asm)
            print("ДО:", state)
            twin.unlink()
            cyl.rename(folder / "tmp-rename.m3d")
            (folder / "tmp-rename.m3d").rename(twin)         # на диске деталь только под новым именем
            sys.path.insert(0, str(ROOT / "mods" / "rename"))
            from mkga_rename.dialog import DialogError, DialogOpener
            opener = DialogOpener(k, timeout=240)             # тот же код, что в моде: наблюдатель + os.startfile
            doc = None
            try:
                doc = opener(asm, twin)
            except DialogError as e:
                print("ИТОГ ОШИБКА:", e)
            except Exception as e:  # noqa: BLE001
                print("ИТОГ ОШИБКА (исключение):", repr(e))
            for line in opener.last_log:
                print("UIA", line)
            print("процессы КОМПАС после:", sorted(kompas_pids()))
            try:
                print("документов в КОМПАС:", [str(document_path(k.app7.Documents.Item(i)))
                                              for i in range(k.app7.Documents.Count)])
                # если КОМПАС открыл сборку без окна: на что указывают ссылки и сколько весит
                for i in range(k.app7.Documents.Count):
                    d = k.app7.Documents.Item(i)
                    if document_path(d) and str(document_path(d)).lower() == str(asm).lower():
                        t = d.TopPart
                        print("сборка открыта без окна: ссылки",
                              [(str(t.Parts.Part(j).FileName), bool(Path(str(t.Parts.Part(j).FileName)).exists()))
                               for j in range(t.Parts.Count)], "масса", t.Mass)
                        d.Close(0)
            except Exception as e:  # noqa: BLE001
                print("список документов не получен:", repr(e))
            if doc is None:
                return 1
            top = doc.TopPart
            names = [Path(str(top.Parts.Part(i).FileName)).name for i in range(top.Parts.Count)]
            print("ссылки в открытой сборке:", names, "масса", top.Mass, "Changed", doc.Changed, "сопряжений", top.MateConstraints.Count)
            with store.begin("probe-dlg", "сохранение") as session:
                k.save_as(session, doc, asm)
            doc.Close(0)
            after = relink.read_state(k, asm)
            print("ПОСЛЕ повторного открытия:", after)
            want = {**state, "comps": [{**c, "file": twin.name if c["file"] == cyl.name else c["file"]} for c in state["comps"]]}
            print("ИТОГ", "ОК" if after == want else "ОШИБКА", f"ждали {want}")
        print("документов до и после:", before, k.app7.Documents.Count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
