"""Живая проба: при каком порядке вызовов параметры развёртки переживают сохранение детали (A25), v25.

    python tools/probe_unfold_save.py     (нужен запущенный КОМПАС; одна именованная проба, только временная папка)

Лист 80×60×2 с отгибом 90° (развёртка 105,969 × 60). Три способа записать неподвижную грань; деталь сохраняется во
временную папку, открывается заново для записи и без неё, и при `Unfold=True` меряется габарит.
"""
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, params3d  # noqa: E402
from mkga.core.inspect3d import read_bounds  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402

FLAT = 100 + (3 + 0.4 * 2) * math.pi / 2


def params_of(top):
    return com_iface.get(top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")


def longest(top) -> float:
    box = read_bounds(top)
    return round(max(box[i + 3] - box[i] for i in range(3)), 3)


def build(kompas):
    part = Part.new(kompas)
    with part.sketch("XOY") as sk:
        sk.rect(-40, -30, 80, 60)
    part.sheet_body(sk, 2.0, 3.0)
    edge = max((e for e in part.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6
                and abs(e.end[0] - 40) < 1e-6), key=lambda e: e.start[2])
    part.sheet_flange(edge, 90, 20, 3.0)
    return part


def flat_face(part):
    params = params_of(part.top)
    for face in part.faces():
        if not face.IsPlanar:
            continue
        params.UnfoldPlane, params.FixedFaces, params.Unfold = face, [face], True
        found = abs(longest(part.top) - FLAT) < 0.01
        params.Unfold = False
        if found:
            return face
    raise RuntimeError("ни одна грань не даёт развёртку 105,969")


def write(part, how: str) -> None:
    face = flat_face(part)
    params = params_of(part.top)
    params.UnfoldPlane, params.FixedFaces = face, [face]
    if how == "UpdateParam":
        print("  UpdateParam:", com_iface.call(params, "ISheetMetalBendUnfoldParameters", "UpdateParam"))
    elif how == "Unfold туда-обратно":
        params.Unfold = True
        params.Unfold = False


def state(params) -> str:
    fixed = params.FixedFaces
    return f"IsCreated={params.IsCreated} Unfold={params.Unfold} грань={'есть' if fixed else 'нет'}"


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for number, how in enumerate(("только присвоить", "UpdateParam", "Unfold туда-обратно")):
            print("способ:", how)
            path = Path(tmp) / f"unfold{number}.m3d"
            with build(kompas) as part:
                write(part, how)
                print("  до сохранения:", state(params_of(part.top)), "габарит", longest(part.top))
                session = BackupStore(Path(tmp) / "backups").begin("probe", "развёртка")
                part.save_as(session, path)
                session.commit()
                part.doc.RebuildDocument()      # без повторного сохранения КОМПАС спросит «Сохранить?»
                again = BackupStore(Path(tmp) / "backups").begin("probe", "развёртка, повторно")
                part.save_as(again, path)
                again.commit()
            for read_only in (True, False):
                with params3d._opened(kompas, path, read_only=read_only) as doc:
                    params = params_of(doc.TopPart)
                    print(f"  открыта заново (read_only={read_only}):", state(params))
                    params.Unfold = True
                    print("    Unfold=True: габарит", longest(doc.TopPart))
                    doc.RebuildDocument()
                    print("    после перестроения: габарит", longest(doc.TopPart), f"(нужно {FLAT:.3f})")
                    params.Unfold = False
                    doc.RebuildDocument()
                    if not read_only:
                        doc.Save()              # только наша временная деталь: чтобы закрылась без вопроса
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
