"""Проба API ассоциативных чертежей КОМПАС v25 (задача A29).

Создаёт СВОЮ деталь и СВОЙ чертёж в новой временной папке, документы скрытые и закрываются без сохранения
(кроме своих файлов во временной папке). Чужие документы не читаются и не трогаются.

    python tools/probe_drawing_api.py ПАПКА_ВЫВОДА

Каждый шаг печатает результат или ошибку и идёт дальше.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, typelib  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core.kompas import API7_TYPELIB, connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402

# деталь: плита 80x40x10 (X, Y, Z) с отверстием d12 и бобышкой d20 высотой 25: по габаритам видно, что куда смотрит
VOLUME = 80 * 40 * 10 - 3.14159265358979 * 36 * 10 + 3.14159265358979 * 100 * 25


def step(name, func):
    print(f"\n=== {name} ===")
    try:
        out = func()
        print("ОК", "" if out is None else out)
        return out
    except Exception:      # noqa: BLE001 - проба: записать и идти дальше
        traceback.print_exc()
        return None


def attr(obj, name):
    try:
        value = getattr(obj, name)
    except Exception as e:      # noqa: BLE001
        return f"<{type(e).__name__}: {e}>"
    return value


def enums():
    for guid in (API7_TYPELIB, typelib.CONSTANTS3D_TYPELIB, "{75C9F5D0-B5B8-4526-8681-9903C567D2ED}"):
        try:
            found = typelib.read_enums(guid)
        except Exception as e:      # noqa: BLE001
            print(guid, "не читается", e)
            continue
        for enum, members in found.items():
            key = enum.lower()
            if any(k in key for k in ("viewtype", "projection", "documentformat", "stamp", "linedimension",
                                      "arrow", "ltview")):
                print(enum, members)


def view_info(kompas, view, label):
    info = {n: attr(view, n) for n in ("Number", "Name", "X", "Y", "Scale", "Angle", "ViewType", "ObjectCount")}
    print(label, info)
    for name in ("SourceFileName", "ProjectionName"):
        try:
            print("  ", name, com_iface.get(view, "IAssociationView", name))
        except Exception as e:      # noqa: BLE001
            print("  ", name, "нет:", e)
    for x, y, z in ((0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)):
        outs = com_iface.out_doubles(2)
        try:
            com_iface.call(view, "IAssociationView", "GetProjectionPoint", x, y, z, *outs)
            print("   GetProjectionPoint", (x, y, z), "->", [o.value for o in outs])
        except Exception as e:      # noqa: BLE001
            print("   GetProjectionPoint:", e)
            break
    try:
        ref = view.Reference
        code = next((m["ko_RectParam"] for m in typelib.read_enums("{75C9F5D0-B5B8-4526-8681-9903C567D2ED}").values()
                     if "ko_RectParam" in m), None)
        rect = kompas.api5.GetParamStruct(code) if code is not None else None
        d5 = kompas.api5.ActiveDocument2D()
        if rect is not None and d5 is not None:
            ok = d5.ksGetObjGabaritRect(ref, rect)
            bot, top = rect.GetpBot(), rect.GetpTop()
            print("   габарит API5", ok, (bot.x, bot.y, top.x, top.y))
    except Exception as e:      # noqa: BLE001
        print("   габарит API5:", e)


def main(out: Path) -> int:
    ensure_utf8_output()
    out.mkdir(parents=True, exist_ok=True)
    step("enums", enums)
    kompas = connect(launch=True)
    print("версия", kompas.version)
    print("открытые документы:", [kompas.app7.Documents.Item(i).Name for i in range(kompas.app7.Documents.Count)])
    store = BackupStore(out / "backups")
    session = store.begin("probe", "проба чертежа")
    source = out / "probe_part.m3d"

    def make_part():
        with Part.new(kompas) as part:
            with part.sketch("XOY") as sk:
                sk.rect(-40, -20, 80, 40)
            part.extrude(sk, 10)
            with part.sketch("XOY", 10) as boss:
                boss.circle(20, 0, 10)
            part.extrude(boss, 25)
            with part.sketch("XOY", 10) as hole:
                hole.circle(-20, 0, 6)
            part.cut_extrude(hole, None, direction="reverse")
            part.set_title("Плита пробная")
            part.save_as(session, source)
        return source

    step("деталь", make_part)
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        def sheet():
            s = doc.LayoutSheets.Item(0)
            fmt = s.Format
            print("формат до:", attr(fmt, "Format"), attr(fmt, "FormatWidth"), attr(fmt, "FormatHeight"),
                  attr(fmt, "VerticalOrientation"))
            fmt.Format = 3
            fmt.VerticalOrientation = False
            print("Update", s.Update())
            print("формат после:", attr(s.Format, "Format"), attr(s.Format, "FormatWidth"), attr(s.Format, "FormatHeight"))
        step("лист A3", sheet)

        views = doc.ViewsAndLayersManager.Views
        step("видов до", lambda: views.Count)

        def standard():
            for projection in ("#Спереди", "Спереди", "#Главный вид", ""):
                for types in ((1, 2, 3), [1, 2, 3, 7]):
                    before = views.Count
                    try:
                        ok = views.AddStandartViews(str(source), projection, types, 150.0, 180.0, 1.0, 20.0, 20.0)
                    except Exception as e:      # noqa: BLE001
                        print(repr(projection), types, "ошибка:", e)
                        continue
                    print(repr(projection), types, "->", ok, "видов стало", views.Count, "было", before)
                    if views.Count > before:
                        return
        step("AddStandartViews", standard)

        def info():
            for i in range(views.Count):
                view_info(kompas, views.View(i), f"вид {i}")
        step("виды", info)

        def stamp():
            st = doc.LayoutSheets.Item(0).Stamp
            for cell in range(1, 201):
                try:
                    text = st.Text(cell).Str
                except Exception:      # noqa: BLE001
                    continue
                if text:
                    print("ячейка", cell, repr(text))
            st.Text(2).Str = "МКГА.001"
            print("Update", st.Update(), "->", st.Text(2).Str)
        step("штамп", stamp)

        def dimension():
            view = views.View(views.Count - 1) if views.Count > 1 else views.ActiveView
            container = view if hasattr(view, "LineDimensions") else None
            dims = com_iface.get(view, "ISymbols2DContainer", "LineDimensions")
            dim = com_iface.call(dims, "ILineDimensions", "Add") if container is None else dims.Add()
            for name, value in (("X1", -10.0), ("Y1", 0.0), ("X2", 10.0), ("Y2", 0.0), ("X3", 0.0), ("Y3", 20.0)):
                setattr(dim, name, value)
            print("Update", dim.Update())
            text = com_iface.get(dim, "IDimensionText", "NominalValue")
            print("номинал", text, "ObjectCount", view.ObjectCount)
        step("размер", dimension)

        def edges():
            view = views.View(1)
            part_doc = kompas.app7.Documents.Open(str(source), False, True)
            try:
                top = part_doc.TopPart
                body_edges = com_iface.get(top, "IFeature7", "ModelObjects", C.o3d_edge)
                for i, edge in enumerate(body_edges or ()):
                    objs = com_iface.get(view, "IAssociationView", "AssociationObjects", edge)
                    print("ребро", i, "->", objs if not isinstance(objs, tuple) else len(objs))
                    for o in (objs if isinstance(objs, tuple) else [objs])[:2]:
                        if o is not None:
                            print("    ", {n: attr(o, n) for n in ("Type", "DrawingObjectType", "X1", "Y1", "X2",
                                                                      "Y2", "Xc", "Yc", "Radius")})
                    if i >= 6:
                        break
            finally:
                part_doc.Close(0)
        step("рёбра на виде", edges)

        def picture():
            target = out / "probe.cdw"
            print("SaveAs", doc.SaveAs(str(target)))
            raster = doc.RasterFormatParam() if callable(attr(doc, "RasterFormatParam")) else None
            print("RasterFormatParam", raster)
            d5 = kompas.api5.ActiveDocument2D()
            print("ActiveDocument2D", d5)
        step("сохранение", picture)
    finally:
        doc.Close(0)
        session.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
