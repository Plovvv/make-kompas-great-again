"""Линии сгибов на виде развёртки (вторая проба, A25), v25: деталь с параметрами развёртки в модели, стили линий вида, PNG.

    python tools/probe_unfold_lines2.py ПАПКА_ВЫВОДА
"""
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import api5, com_iface  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from tools.probe_unfold_lines import props  # noqa: E402


def styles(view) -> str:
    try:
        items = com_iface.get(view, "IDrawingContainer", "LineSegments")
        counter = collections.Counter()
        for i in range(int(items.Count)):
            seg = items.LineSegment(i) if hasattr(items, "LineSegment") else items.Item(i)
            counter[(getattr(seg, "Style", "?"), getattr(seg, "Layer", "?") if False else "")] += 1
        return str(dict(counter))
    except Exception as exc:  # noqa: BLE001
        return f"стили не прочитаны: {str(exc)[:80]}"


def main(out: Path) -> int:
    ensure_utf8_output()
    out.mkdir(parents=True, exist_ok=True)
    kompas = connect()
    store = BackupStore(out / "backups")
    session = store.begin("probe", "линии сгибов 2")
    path = out / "bent_plane.m3d"
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(-40, -30, 80, 60)
        part.sheet_body(sk, 2.0, 3.0)
        edge = [e for e in part.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6
                and abs(e.end[0] - 40) < 1e-6 and e.length > 59][0]
        part.sheet_flange(edge, 90.0, 20.0, 3.0, up=True)
        face = [f for f in part.faces() if getattr(f, "IsPlanar", False)][0]
        params = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
        params.UnfoldPlane = face
        params.FixedFaces = [face]
        params.Unfold = True
        print("модель: Unfold", params.Unfold, "IsCreated", params.IsCreated)
        part.save_as(session, path)
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        views = doc.ViewsAndLayersManager.Views
        ok = views.AddStandartViews(str(path), "#Спереди", (1,), 100.0, 100.0, 1.0, 20.0, 20.0)
        view = views.View(int(views.Count) - 1)
        print("вид:", ok, "до:", props(view), styles(view))
        for name in ("Unfold", "BendLinesVisible"):
            com_iface.put(view, "IAssociationView", name, True)
        print("Update", view.Update(), "Rebuild", com_iface.call(view, "IAssociationView", "Rebuild"))
        print("после:", props(view), styles(view))
        target = out / "unfold_lines2.cdw"
        kompas.save_as(session, doc, target)
    finally:
        kompas.close_document(doc)
    try:
        (out / "unfold_lines2.png").write_bytes(api5.render_drawing(kompas, target, dpi=100))
        print("PNG:", out / "unfold_lines2.png")
    except Exception as exc:  # noqa: BLE001
        print("PNG не вышел:", str(exc)[:120])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("unfold-lines2-out")))
