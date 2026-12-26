"""Образец для проверки экспорта на живом КОМПАС (M05): «плита + 4 винта + листовая деталь + подсборка».

Нужен ЗАПУЩЕННЫЙ КОМПАС. Всё создаётся в переданной (временной) папке через сессию отката, документы скрытые.
Используют `tools/probe_export_api.py` и `tests/test_live_export.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.core import constants as C  # noqa: E402
from mkga.core import com_iface, drawing2d, embodiments  # noqa: E402
from mkga.core.edges import select_edges  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.variables import depth_variable, link_expression  # noqa: E402

#: Развёртка листа 80 x 60, отгиб 90° длиной 20, радиус 3, толщина 2, K=0,4 (живой v25, A25).
FLAT_SIZE = (105.969, 60.0)


def _save_part(kompas, store, part, path: Path) -> Path:
    with store.begin("export-sample", path.stem) as session:
        part.save_as(session, path)
    part.doc.RebuildDocument()             # иначе v25 может спросить «Сохранить?» при закрытии своей же детали
    part.doc.Save()
    return path


def _plate(kompas, store, folder: Path) -> Path:
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(0, 0, 60, 40)
        part.extrude(sk, 5)
        part.set_title("Плита")
        part.top.Marking = "МКГА.001"
        part.top.Update()
        return _save_part(kompas, store, part, folder / "plate.m3d")


def _screw(kompas, store, folder: Path) -> Path:
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 3)
        part.extrude(sk, 16)
        part.set_title("Штырь")
        return _save_part(kompas, store, part, folder / "screw.m3d")


def _sheet(kompas, store, folder: Path) -> Path:
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(-40, -30, 80, 60)
        part.sheet_body(sk, 2, radius=3)
        edge = select_edges(part.edges(), {"kind": "line", "parallel": "y", "max": "x", "at": {"z": 2}})
        part.sheet_flange(edge[0], 90, 20, 3)
        part.set_title("Кожух")
        part.top.Marking = "МКГА.002"
        part.top.Update()
        return _save_part(kompas, store, part, folder / "sheet.m3d")


def _assembly(kompas, store, path: Path, title: str, marking: str, parts) -> Path:
    doc = kompas.new_document(C.ksDocumentAssembly, False)
    try:
        doc.TopPart.Name = title
        doc.TopPart.Marking = marking
        doc.TopPart.Update()
        for child, count in parts:
            for _ in range(count):
                if not doc.TopPart.Parts.AddFromFile(str(child), True, False):
                    raise RuntimeError(f"КОМПАС не вставил {child.name}")
        with store.begin("export-sample", title) as session:
            kompas.save_as(session, doc, path)
        doc.RebuildDocument()
        doc.Save()
    finally:
        kompas.close_document(doc)
    return path


def table_embodiments(kompas, store, folder: Path) -> Path:
    """Деталь как из рецепта: цилиндр R10, высота L = 20, исполнение -01 с L = 35 в таблице переменных."""
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 10)
        feature = part.extrude(sk, 20)
        var = com_iface.call(part.top, "IPart7", "AddVariable", "L", 20.0, "Длина")
        com_iface.put(var, "IVariable7", "External", True)
        link_expression(depth_variable(feature), "L")
        part.doc.RebuildDocument()
        embodiments.build_table(part, ["L"], [("основное", {"L": 20.0}), ("-01", {"L": 35.0})])
        embodiments.register_embodiments(part, ["-01"])
        part.top.Marking = "МКГА.003"
        part.top.Update()
        return _save_part(kompas, store, part, folder / "table.m3d")


def native_embodiments(kompas, store, folder: Path) -> Path:
    """Исполнение средствами КОМПАС: в новом исполнении добавлен цилиндр (объём 4000 и 4000 + 250π)."""
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(0, 0, 20, 20)
        part.extrude(sk, 10)
        part.top.Marking = "МКГА.004"
        part.top.Update()
        com_iface.call(part.doc, "IEmbodimentsManager", "AddEmbodiment", 0, False, "", "-01", "")
        com_iface.call(part.doc, "IEmbodimentsManager", "SetCurrentEmbodiment", 1)
        with part.sketch("XOY") as sk:
            sk.circle(40, 10, 5)
        part.extrude(sk, 10)
        com_iface.call(part.doc, "IEmbodimentsManager", "SetCurrentEmbodiment", 0)
        return _save_part(kompas, store, part, folder / "native.m3d")


def build(kompas, store, folder: Path) -> dict[str, Path]:
    """Создать образец и вернуть пути: plate, screw, sheet, sub, top, drawing."""
    folder.mkdir(parents=True, exist_ok=True)
    plate = _plate(kompas, store, folder)
    screw = _screw(kompas, store, folder)
    sheet = _sheet(kompas, store, folder)
    sub = _assembly(kompas, store, folder / "sub.a3d", "Узел", "МКГА.100", [(screw, 1)])
    top = _assembly(kompas, store, folder / "top.a3d", "Изделие", "МКГА.000",
                    [(plate, 1), (screw, 4), (sheet, 1), (sub, 1)])
    drawing = folder / "plate.cdw"
    with drawing2d.build(kompas, plate, {"format": "A4"}) as (doc, _report):
        with store.begin("export-sample", "чертёж плиты") as session:
            kompas.save_as(session, doc, drawing)
    return {"plate": plate, "screw": screw, "sheet": sheet, "sub": sub, "top": top, "drawing": drawing}


def dxf_extents(path: Path) -> tuple[int, float, float]:
    """(число LINE/ARC/CIRCLE, ширина, высота по LINE) текстового DXF: видно, попала ли в файл рамка чертежа."""
    rows = path.read_text(encoding="cp1251", errors="replace").splitlines()
    count, xs, ys, inside, entities = 0, [], [], False, False
    for code, value in zip(rows[0::2], rows[1::2]):
        code, value = code.strip(), value.strip()
        if code == "2" and value in ("ENTITIES", "BLOCKS"):
            entities = True
        elif code == "0":
            if value == "ENDSEC":
                entities = False
            inside = entities and value == "LINE"
            count += entities and value in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE")
        elif inside and code in ("10", "11"):
            xs.append(float(value))
        elif inside and code in ("20", "21"):
            ys.append(float(value))
    if not xs:
        return count, 0.0, 0.0
    return count, max(xs) - min(xs), max(ys) - min(ys)
