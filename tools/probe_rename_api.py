"""Проба API для мода «Переименование» (M01). НЕ ВЫПОЛНЯЛАСЬ: написана без КОМПАС 23.12.2026.

Нужен ЗАПУЩЕННЫЙ КОМПАС v25. Всё происходит на СВОИХ временных деталях и сборках во временной папке; документы
пользователя не открываются и не меняются. Если у пользователя открыты документы, лучше закрыть КОМПАС и дать
скрипту свой (проверка «документов до и после» в конце).

    python tools/probe_rename_api.py        # один короткий прогон, шаги идут подряд

Шаги (каждый печатает ОК или ОШИБКА и идёт дальше):
  1. filename: можно ли записать `IPart7.FileName` компонента открытой сборки (запись, чтение обратно, ошибка);
  2. keep: после смены файла те же состав, положение, фиксация, масса;
  3. save: сохранить сборку на то же место, открыть заново, ссылка указывает на новый файл;
  4. dialogs: сколько документов открыто, не появилось ли блокирующее окно (скрипт его не видит: смотрите на экран;
     блокирующее окно повесит вызов, поэтому прогон идёт с таймером из журнала времени шагов).

Результат перенести в docs/RENAME.md (раздел «Проба API») и обновить `mkga/core/rename.py`, если запись FileName
не разрешена (тогда запасной путь придётся искать отдельно: правка `Sources` в `.a3d` запрещена).
"""

from __future__ import annotations

import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import rename  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from probe_assembly_api import sample_parts  # noqa: E402

RESULTS: list[tuple[str, str, str]] = []


def step(name, func, *args):
    print(f"\n=== {name} ===")
    started = time.time()
    try:
        detail = func(*args) or ""
        RESULTS.append((name, "ОК", f"{detail} ({time.time() - started:.1f} с)"))
        print("ОК", detail)
        return True
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        RESULTS.append((name, "ОШИБКА", f"{type(e).__name__}: {e}"))
        return False


def main() -> int:
    ensure_utf8_output()
    from mkga.core.kompas import com_thread, connect
    with com_thread():
        k = connect()
        print("КОМПАС", ".".join(map(str, k.version)))
        before = k.app7.Documents.Count
        with tempfile.TemporaryDirectory(prefix="mkga-probe-rename-", ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            cyl, box = sample_parts(k, folder)
            twin = folder / "цилиндр новый.m3d"
            twin.write_bytes(cyl.read_bytes())          # копия под новым именем (как делает мод)
            asm = folder / "сборка.a3d"
            store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
            state: dict = {}

            def build():
                doc = k.new_document(C.ksDocumentAssembly, False)
                top = doc.TopPart
                top.Parts.AddFromFile(str(box), True, False)
                top.Parts.AddFromFile(str(cyl), True, False)
                with store.begin("probe-rename", "сборка") as session:
                    k.save_as(session, doc, asm)
                k.close_document(doc)
                return f"сборка {asm.name}"

            def filename():
                doc = k.open_document(asm, visible=False)
                state["doc"] = doc
                top = doc.TopPart
                state["before"] = rename._snapshot(top)
                comp = next(top.Parts.Part(i) for i in range(top.Parts.Count)
                            if Path(str(top.Parts.Part(i).FileName)).name == cyl.name)
                print("FileName до:", comp.FileName)
                comp.FileName = str(twin)
                print("FileName после записи:", comp.FileName)
                if Path(str(comp.FileName)).name != twin.name:
                    raise RuntimeError(f"запись принята, но имя прежнее: {comp.FileName}")
                return "запись FileName работает"

            def keep():
                top = state["doc"].TopPart
                try:
                    top.RebuildModel(True)
                except Exception as e:  # noqa: BLE001
                    print("RebuildModel:", e)
                diffs = rename._same(state["before"], rename._snapshot(top))
                print("до:", state["before"])
                print("после:", rename._snapshot(top))
                if diffs:
                    raise RuntimeError("; ".join(diffs))
                return "состав, положения, фиксация, масса прежние"

            def save():
                doc = state["doc"]
                print("Changed:", doc.Changed)
                with store.begin("probe-rename", "сохранение") as session:
                    k.save_as(session, doc, asm)
                doc.Close(0)
                doc = k.open_document(asm, visible=False)
                names = [Path(str(doc.TopPart.Parts.Part(i).FileName)).name for i in range(doc.TopPart.Parts.Count)]
                doc.Close(0)
                print("после повторного открытия:", names)
                if twin.name not in names or cyl.name in names:
                    raise RuntimeError(f"ссылка не сохранилась: {names}")
                return "ссылка сохранена"

            def old_removed():
                cyl.rename(folder / "старый цилиндр.m3d")      # старого файла нет: сборка должна открыться без окна
                doc = k.open_document(asm, visible=False)
                count = doc.TopPart.Parts.Count
                doc.Close(0)
                return f"сборка открылась без старого файла, компонентов {count} (если был диалог, он блокировал вызов)"

            if step("build: сборка из двух деталей", build):
                if step("filename: запись IPart7.FileName", filename):
                    step("keep: состав, положения, масса после смены", keep)
                    if step("save: сохранить и открыть заново", save):
                        step("old_removed: открытие без старого файла", old_removed)
                    else:
                        with __import__("contextlib").suppress(Exception):
                            state["doc"].Close(0)
        print("\nДокументов до и после:", before, k.app7.Documents.Count)
    print("\nИтог (перенесите в docs/RENAME.md):")
    for name, status, detail in RESULTS:
        print(f"  {status:7} {name}: {detail}")
    return 0 if all(status == "ОК" for _n, status, _d in RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
