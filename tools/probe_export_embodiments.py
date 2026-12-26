"""Проба: экспорт выбранного исполнения (M05). Нужен ЗАПУЩЕННЫЙ КОМПАС v25.

Строит СВОИ детали во временной папке, документы пользователя не открывает и не меняет. Отвечает на вопросы:
что отдаёт `GetMarking`, сохраняется ли в файле текущее исполнение после `SetCurrentEmbodiment` + `Save`,
отличается ли геометрия исполнений и попадает ли она в STEP.

    python tools/probe_export_embodiments.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, embodiments, params3d  # noqa: E402
from mkga.core.export_com import KompasExporter  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from mkga.core.variables import depth_variable, link_expression  # noqa: E402

M, E, T = "IEmbodimentsManager", "IEmbodiment", "IVariableTable"


def attempt(title, fn):
    try:
        result = fn()
    except Exception:  # noqa: BLE001 - исследование: записать и идти дальше
        print(f"{title}: ОШИБКА {traceback.format_exc(limit=1).strip().splitlines()[-1]}", flush=True)
        return None
    print(f"{title}: {result!r}", flush=True)
    return result


def save(kompas, store, part, path: Path) -> None:
    with store.begin("probe", path.stem) as session:
        part.save_as(session, path)
    part.doc.RebuildDocument()
    part.doc.Save()


def describe(part) -> int:
    count = attempt("  исполнений", lambda: com_iface.get(part.doc, M, "EmbodimentCount")) or 0
    attempt("  текущее", lambda: com_iface.get(part.doc, M, "CurrentEmbodimentIndex"))
    attempt("  обозначение детали", lambda: part.top.Marking)
    for i in range(count):
        e = com_iface.get(part.doc, M, "Embodiment", i)
        attempt(f"  [{i}] Name", lambda: com_iface.get(e, E, "Name"))
        for mode in (-1, 0, 1, 2):
            attempt(f"  [{i}] GetMarking({mode})", lambda: com_iface.call(e, E, "GetMarking", mode, False))
    table = com_iface.get(part.top, "IPart7", "VariableTable")
    rows = attempt("  строк таблицы", lambda: com_iface.get(table, T, "RowsCount")) or 0
    attempt("  колонки", lambda: com_iface.get(table, T, "VarNames"))
    for r in range(max(rows, 0)):
        attempt(f"  строка {r}", lambda: com_iface.get(table, T, "TableRow", r))
    return count


def table_part(kompas, store, folder: Path) -> Path:
    """Как строит рецепт: переменная L, строки таблицы, записи исполнений."""
    path = folder / "table.m3d"
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 10)
        feature = part.extrude(sk, 20)
        var = com_iface.call(part.top, "IPart7", "AddVariable", "L", 20.0, "Длина")
        com_iface.put(var, "IVariable7", "External", True)
        raw = getattr(feature, "raw", feature)
        link_expression(depth_variable(raw), "L")
        part.doc.RebuildDocument()
        embodiments.build_table(part, ["L"], [("основное", {"L": 20.0}), ("-01", {"L": 35.0})])
        embodiments.register_embodiments(part, ["-01"])
        part.top.Marking = "ПРОБА.001"
        part.top.Update()
        save(kompas, store, part, path)
    return path


def native_part(kompas, store, folder: Path) -> Path:
    """Исполнение без таблицы: переключиться и добавить элемент; общий он или только у этого исполнения?"""
    path = folder / "native.m3d"
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(0, 0, 20, 20)
        part.extrude(sk, 10)
        part.top.Marking = "ПРОБА.002"
        part.top.Update()
        attempt("AddEmbodiment", lambda: com_iface.call(part.doc, M, "AddEmbodiment", 0, False, "", "-01", ""))
        attempt("SetCurrent(1)", lambda: com_iface.call(part.doc, M, "SetCurrentEmbodiment", 1))
        attempt("обозначение в исп.1", lambda: part.top.Marking)
        with part.sketch("XOY") as sk:
            sk.circle(40, 10, 5)
        attempt("выдавить в исп.1", lambda: part.extrude(sk, 10) and "ок")
        for i in (0, 1, 0):
            attempt(f"SetCurrent({i})", lambda: com_iface.call(part.doc, M, "SetCurrentEmbodiment", i))
            part.doc.RebuildDocument()
            attempt(f"  объём в исп.{i}", lambda: round(part.volume_mm3, 2))
        save(kompas, store, part, path)
    return path


def switch(kompas, source: Path, folder: Path, index: int, apply_table: bool) -> Path:
    """Копия файла с текущим исполнением `index`."""
    copy = folder / f"{source.stem}-{index}{'-table' if apply_table else ''}.m3d"
    shutil.copy2(source, copy)
    with params3d._opened(kompas, copy, read_only=False) as doc:
        attempt("SetCurrent", lambda: com_iface.call(doc, M, "SetCurrentEmbodiment", index))
        part = Part.existing(kompas, doc)
        if apply_table:
            attempt("ApplyVars", lambda: embodiments.apply_row(part, index) or "ок")
        for _ in range(2):
            doc.RebuildDocument()
            doc.Save()
    with params3d._opened(kompas, copy, read_only=True) as doc:
        part = Part.existing(kompas, doc)
        attempt("  после открытия: текущее", lambda: com_iface.get(doc, M, "CurrentEmbodimentIndex"))
        attempt("  после открытия: объём", lambda: round(part.volume_mm3, 2))
        attempt("  после открытия: обозначение", lambda: part.top.Marking)
    return copy


def step_volume(kompas, model: Path, folder: Path) -> None:
    target = folder / f"{model.stem}.stp"
    attempt("STEP", lambda: KompasExporter(kompas).model(model, "step", target) or target.stat().st_size)

    def reopen():
        doc = kompas.open_document(target, visible=False, allow_import=True)
        try:
            return round(Part(kompas, doc, owned=False).volume_mm3, 2)
        finally:
            doc.Close(0)

    attempt("  объём из STEP", reopen)


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    before = int(kompas.app7.Documents.Count)
    folder = Path(tempfile.gettempdir()) / f"mkga-probe-emb-{time.strftime('%H%M%S')}"
    folder.mkdir()
    store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
    print("КОМПАС", kompas.version, "папка", folder, "открыто документов", before)
    for title, build, table in (("таблица переменных", table_part, True), ("без таблицы", native_part, False)):
        print(f"\n########## {title}")
        path = attempt("построить", lambda: build(kompas, store, folder))
        if path is None:
            continue
        with params3d._opened(kompas, path, read_only=True) as doc:
            describe(Part.existing(kompas, doc))
        for index in (1, 0):
            for apply_table in ((False, True) if table else (False,)):
                print(f"\n--- исполнение {index}, таблица применена: {apply_table}")
                copy = switch(kompas, path, folder, index, apply_table)
                step_volume(kompas, copy, folder)
    print("\nоткрыто документов после:", int(kompas.app7.Documents.Count), "было", before)
    return 0


if __name__ == "__main__":
    sys.exit(main())
