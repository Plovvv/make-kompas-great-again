"""Проба API экспорта (M05) на живом КОМПАС v25. ЕЩЁ НЕ ЗАПУСКАЛАСЬ.

Нужен ЗАПУЩЕННЫЙ КОМПАС. Скрипт строит СВОЙ образец во временной папке и выгружает его форматы по одному;
документы пользователя не открывает и не меняет. Каждый шаг печатает «ОК» или «ОШИБКА» и идёт дальше.
Файлы остаются в папке `--out` (по умолчанию %TEMP%\\mkga-export-probe-<время>), чтобы посмотреть на них.

    python tools/probe_export_api.py            # всё, кроме reopen
    python tools/probe_export_api.py reopen     # дополнительно открыть STEP обратно и сравнить объём
                                                # (КОМПАС может показать окно импорта: смотрите на экран)

Шаги: коды форматов из библиотеки типов, образец, состав, STEP, STL, PDF, DXF (с размерами контура в DXF:
развёртка должна быть 105,97 x 60; если больше, в файл попала рамка чертежа), открытые документы до и после.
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

import export_sample  # noqa: E402

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import export  # noqa: E402
from mkga.core.export_com import KompasExporter, format_code  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def step(name: str, action):
    print(f"\n=== {name} ===", flush=True)
    started = time.monotonic()
    try:
        detail = str(action() or "")
    except Exception as e:  # noqa: BLE001 - исследование: записать и идти дальше
        traceback.print_exc()
        RESULTS.append((name, False, f"{type(e).__name__}: {e}"))
        return False
    RESULTS.append((name, True, detail))
    print(f"ОК ({time.monotonic() - started:.1f} с) {detail}", flush=True)
    return True


def documents(kompas) -> list[str]:
    docs = kompas.app7.Documents
    return [str(docs.Item(i).Name) for i in range(int(docs.Count))]


def main(argv: list[str]) -> int:
    ensure_utf8_output()
    from mkga.core.kompas import connect

    kompas = connect()
    out = Path(tempfile.gettempdir()) / f"mkga-export-probe-{time.strftime('%H%M%S')}"
    out.mkdir()
    print("Папка:", out, "\nКОМПАС:", kompas.version, "\nОткрыто:", documents(kompas))
    store = BackupStore(out / "backups", trash=lambda p: p.unlink())
    exporter = KompasExporter(kompas)
    sample: dict = {}

    step("коды форматов", lambda: {f: format_code(f) for f in ("step", "stl")})
    step("папка конвертера PDF", exporter.pdf_library)
    if not step("образец", lambda: sample.update(export_sample.build(kompas, store, out / "sample")) or "готов"):
        return 1

    def listing():
        found = export.read_items(kompas, sample["top"])
        for item in found.items:
            print(f"  {item.path.name}: {item.label}, кол-во {item.quantity}, лист {item.sheet}, "
                  f"исполнений {item.embodiments}, чертёж {item.drawing.name if item.drawing else '-'}")
        return found.warnings

    step("состав сборки", listing)

    def one(fmt: str, item: export.Item):
        target = out / f"result-{item.path.stem}{export.SUFFIXES[fmt]}"
        exporter.make(item, fmt, target)
        export.check_output(target, fmt)
        extra = ""
        if fmt == "dxf":
            extra = ", контуры/ширина/высота: %d, %.3f, %.3f" % export_sample.dxf_extents(target)
        return f"{target.name}, {target.stat().st_size} байт, открыто: {documents(kompas)}{extra}"

    if sample:
        plate = export.Item(sample["plate"], "part", drawing=sample["drawing"])
        sheet = export.Item(sample["sheet"], "part", sheet=True)
        for fmt, item in (("step", plate), ("stl", plate), ("pdf", plate), ("step", sheet), ("dxf", sheet)):
            step(f"{fmt.upper()} {item.path.stem}", lambda f=fmt, i=item: one(f, i))

    if "reopen" in argv:
        def reopen():
            from mkga.core.model3d import Part

            target = out / "result-plate.stp"
            doc = kompas.open_document(target, visible=False, allow_import=True)
            try:
                return f"объём {Part(kompas, doc, owned=False).volume_mm3:.3f}, у детали 12000"
            finally:
                doc.Close(0)

        step("STEP открывается обратно", reopen)

    print("\nОткрыто после:", documents(kompas))
    print("\nИтог:")
    for name, ok, detail in RESULTS:
        print(f"  {'ОК    ' if ok else 'ОШИБКА'} {name}: {detail}")
    return 0 if all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
