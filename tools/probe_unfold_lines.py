"""Живая проба линий сгибов на виде развёртки (A25/A29), v25. Свои деталь и чертёж во временной папке, скрытые документы.

    python tools/probe_unfold_lines.py ПАПКА_ВЫВОДА

Перебирает варианты (порядок Update и Rebuild, параметры развёртки в модели до сохранения, FoldLinesEnabled у операции
«Разогнуть», BendLinesVisible до Unfold) и печатает число линий в виде и значения свойств. Ничего не правит у чужих файлов.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402

PART_VARIANTS = ("plain", "plane_saved", "straighten_foldlines")
VIEW_VARIANTS = ("A_unfold_lines_update_rebuild", "B_lines_first", "C_rebuild_then_update", "D_update_rebuild_update")


def make_part(kompas, session, path, variant):
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(-40, -30, 80, 60)
        part.sheet_body(sk, 2.0, 3.0)
        edge = [e for e in part.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6
                and abs(e.end[0] - 40) < 1e-6 and e.length > 59][0]
        part.sheet_flange(edge, 90.0, 20.0, 3.0, up=True)
        faces = [f for f in part.faces() if getattr(f, "IsPlanar", False)]
        if variant == "plane_saved":
            params = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
            params.UnfoldPlane = faces[0]
            params.FixedFaces = [faces[0]]
            print("   в модели Unfold=True:", setattr(params, "Unfold", True), "IsCreated", params.IsCreated)
        elif variant == "straighten_foldlines":
            item = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendedStraightens").Add(536)
            item.FixedFace = faces[0]
            item.BendObjects = [com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBends").Item(0)]
            item.FoldLinesEnabled = True
            print("   разогнуть: Update", item.Update(), "Valid", item.Valid, "FoldLinesEnabled", item.FoldLinesEnabled)
        part.save_as(session, path)
        # КОМПАС спрашивает «Сохранить изменения?» при закрытии, если после сохранения модель ещё пересчиталась
        # (параметры развёртки, масса): сохраняем свою временную деталь ещё раз перед закрытием.
        try:
            part.doc.RebuildDocument()
        except Exception:  # noqa: BLE001
            pass
        # второй раз в ТОЙ ЖЕ сессии файл уже отслежен (safe_io откажет): берём новую сессию
        part.save_as(BackupStore(path.parent / "backups2").begin("probe", "пересохранение"), path)


def count_lines(view) -> str:
    out = []
    for iface, member in (("IDrawingContainer", "LineSegments"), ("IDrawingContainer", "Arcs"),
                          ("IDrawingContainer", "Lines")):
        try:
            out.append(f"{member}={com_iface.get(view, iface, member).Count}")
        except Exception as exc:  # noqa: BLE001
            out.append(f"{member}: {str(exc)[:40]}")
    return ", ".join(out)


def props(view) -> str:
    out = []
    for name in ("Unfold", "BendLinesVisible"):
        try:
            out.append(f"{name}={com_iface.get(view, 'IAssociationView', name)}")
        except Exception as exc:  # noqa: BLE001
            out.append(f"{name}: {str(exc)[:40]}")
    return ", ".join(out)


def apply(view, variant):
    def put(name, value=True):
        com_iface.put(view, "IAssociationView", name, value)

    def rebuild():
        return com_iface.call(view, "IAssociationView", "Rebuild")
    if variant == "B_lines_first":
        put("BendLinesVisible")
        put("Unfold")
        print("   Update", view.Update(), "Rebuild", rebuild())
    elif variant == "C_rebuild_then_update":
        put("Unfold")
        put("BendLinesVisible")
        print("   Rebuild", rebuild(), "Update", view.Update())
    elif variant == "D_update_rebuild_update":
        put("Unfold")
        put("BendLinesVisible")
        print("   Update", view.Update(), "Rebuild", rebuild(), "Update", view.Update())
    else:
        put("Unfold")
        put("BendLinesVisible")
        print("   Update", view.Update(), "Rebuild", rebuild())


def main(out: Path) -> int:
    ensure_utf8_output()
    out.mkdir(parents=True, exist_ok=True)
    kompas = connect()
    session = BackupStore(out / "backups").begin("probe", "линии сгибов")
    for pv in PART_VARIANTS:
        path = out / f"bent_{pv}.m3d"
        print(f"=== деталь {pv}")
        try:
            make_part(kompas, session, path, pv)
        except Exception as exc:  # noqa: BLE001
            print("   деталь не вышла:", str(exc)[:200])
            continue
        for vv in VIEW_VARIANTS:
            doc = kompas.new_document(C.ksDocumentDrawing, False)
            try:
                views = doc.ViewsAndLayersManager.Views
                ok = views.AddStandartViews(str(path), "#Спереди", (1,), 100.0, 100.0, 1.0, 20.0, 20.0)
                view = views.View(int(views.Count) - 1) if ok else None
                print(f"-- {pv} / {vv}: виды {ok}")
                if view is None:
                    continue
                print("   до:", count_lines(view), "|", props(view))
                apply(view, vv)
                print("   после:", count_lines(view), "|", props(view))
                if pv == "plain" and vv == VIEW_VARIANTS[0]:
                    try:
                        kompas.save_as(session, doc, out / "unfold_lines.cdw")
                    except Exception as exc:  # noqa: BLE001
                        print("   сохранить не вышло:", str(exc)[:80])
            except Exception as exc:  # noqa: BLE001
                print("   ошибка:", str(exc)[:200])
            finally:
                kompas.close_document(doc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("unfold-lines-out")))
