"""Живая проба «Сгиб по линии» (`ISheetMetalLineBend`) и развёртки в модели (A25), v25.

    python tools/probe_line_bend.py     (нужен запущенный КОМПАС; одна именованная проба, ничего не сохраняет)

Раньше пробовали `SheetMetalSketchBends` (это «сгиб по эскизу», другая команда) и получали серверную ошибку COM.
Каждый вариант строится в новой скрытой детали. Проба останавливается на первом удачном варианте, а при
ошибке сервера COM сразу прекращает работу. Ожидаемый объём: лист 80×60×2, сгиб 90°, радиус 3, k=0,4: 9637,70 мм³.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, constants as C, inspect3d  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402

SERVER_DEAD = ("-2147417851", "-2147023174", "-2147023170")


def new_sheet(kompas):
    part = Part.new(kompas)
    with part.sketch("XOY") as sk:
        sk.rect(-40, -30, 80, 60)
    part.sheet_body(sk, 2.0, 3.0)
    return part


def big_faces(part):
    faces = [f for f in com_iface.get(part.top, "IFeature7", "ModelObjects", C.o3d_face) if f.IsPlanar]
    return sorted(faces, key=lambda f: -f.GetArea(C.ksLUnMM))[:2]


def line_sketch(part, on_face=None):
    sk = part.sketch("XOY")
    if on_face is not None:
        sk.raw.Plane = on_face
        sk.raw.Update()
    with sk:
        sk.line(10, -30, 10, 30)
    return sk


def sketch_edge(sk):
    found = com_iface.get(sk.raw, "IFeature7", "ModelObjects", C.o3d_edge)
    if found is None:
        return None
    return found[0] if isinstance(found, (tuple, list)) else found


def state(part) -> str:
    return f"объём {part.volume_mm3:.3f}, габарит {inspect3d.read_bounds(part.top)}"


def unfold(part):
    """Развёртка в модели: параметры на каждой из двух больших граней, габарит при Unfold=True, потом обратно."""
    params = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
    print("  развёртка: IsCreated", params.IsCreated)
    for number, face in enumerate(big_faces(part)):
        params.UnfoldPlane = face
        params.FixedFaces = [face]
        params.Unfold = True
        print(f"    грань {number}: Unfold={params.Unfold} IsCreated={params.IsCreated} {state(part)}")
        params.Unfold = False
        print(f"    грань {number}: свёрнуто обратно: {state(part)}")


def attempt(kompas, label, face_number, sketch_on_face, line_from, faces_as_list) -> bool:
    part = new_sheet(kompas)
    try:
        print(f"вариант {label}")
        before = part.volume_mm3
        face = big_faces(part)[face_number]
        sk = line_sketch(part, face if sketch_on_face else None)
        edge = sketch_edge(sk) if line_from == "edge" else sk.raw
        print("  линия:", edge is not None, "до:", state(part))
        face = big_faces(part)[face_number]
        bend = com_iface.get(part.top, "ISheetMetalContainer", "SheetMetalLineBends").Add()
        bend.Faces = [face] if faces_as_list else face
        bend.Line = edge
        bend.Angle = 90.0
        bend.Radius = 3.0
        bend.InternalRadius = True
        bend.Direction = True
        print("  Update:", bend.Update(), "Valid:", bend.Valid, "после:", state(part))
        if abs(part.volume_mm3 - before) < 1e-3:
            return False
        print(f"  УДАЧА: объём {part.volume_mm3:.3f}, расчёт {9600 - 2 * 60 * math.pi / 2 * 3.8 + math.pi / 4 * 16 * 60:.3f}")
        for name in ("BendLeftSideFixed", "AngleType", "Angle", "UnfoldType", "BendCoefficient"):
            print(f"    {name} = {getattr(bend, name)}")
        for name, value in (("Direction", False), ("BendLeftSideFixed", not bend.BendLeftSideFixed)):
            setattr(bend, name, value)
            print(f"  {name}={value}: Update {bend.Update()} Valid {bend.Valid} {state(part)}")
        unfold(part)
        return True
    finally:
        part.close()


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    variants = [("1: эскиз XOY, ребро эскиза, грань A", 0, False, "edge", True),
                ("2: эскиз XOY, ребро эскиза, грань B", 1, False, "edge", True),
                ("3: эскиз на грани B, ребро эскиза", 1, True, "edge", True),
                ("4: эскиз на грани A, ребро эскиза, грань не списком", 0, True, "edge", False),
                ("5: сам эскиз как линия, грань A", 0, False, "sketch", True),
                ("6: сам эскиз как линия, грань B", 1, False, "sketch", True)]
    for variant in variants:
        try:
            if attempt(kompas, *variant):
                return 0
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            print("  не вышло:", text[:300])
            if any(code in text for code in SERVER_DEAD):
                print("ОСТАНОВ: ошибка сервера COM, проверьте, не остался ли KOMPAS.exe без окна")
                return 2
    print("ни один вариант не построил сгиб")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
