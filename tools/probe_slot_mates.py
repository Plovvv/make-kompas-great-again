"""Проба на живом КОМПАС (18.12.2026): винт посередине паза. Как читаются скруглённые стенки паза и какое
сопряжение держит деталь в центре.

    python tools/probe_slot_mates.py

Плита 60x30x10 с пазом: центры скруглений (-10, 0) и (10, 0), радиус 3,3, сквозной. Винт DIN 912 M6x20 каталога.
Для каждого варианта новая скрытая сборка: винт ставится в центр (0, 0, 10 + k), «на расстоянии» от верхней грани,
плюс пробные сопряжения центровки; затем винт сдвигается на 3 мм вдоль паза и перестраивается.
Всё во временной папке; сборки закрываются без сохранения.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mods" / "components"))

from mkga.core import com_iface, selection  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core.assembly import _axes, _mate_constant, _origin, _place  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402


def faces(raw):
    return list(com_iface.get(raw, "IFeature7", "ModelObjects", C.o3d_face))


def main() -> None:
    k = connect()
    print("КОМПАС", k.version)
    for name in ("mc_Symmetric", "mc_Tangency", "mc_Distance", "mc_Parallel"):
        try:
            print(name, _mate_constant(k, name))
        except Exception as exc:  # noqa: BLE001
            print(name, "нет:", exc)
    tmp = Path(tempfile.mkdtemp(prefix="mkga-probe-slot-"))
    store = BackupStore(tmp / "store", trash=lambda p: p.unlink())
    plate_path = tmp / "plate.m3d"
    with store.begin("probe", "плита") as session:
        with Part.new(k) as part:
            with part.sketch("XOY") as sk:
                sk.rect(-30, -15, 60, 30)
            part.extrude(sk, 10)
            with part.sketch("XOY") as sk:
                sk.line(-10, -3.3, 10, -3.3)
                sk.arc(10, 0, 3.3, -90, 90)
                sk.line(10, 3.3, -10, 3.3)
                sk.arc(-10, 0, 3.3, 90, 270)
            part.cut_extrude(sk, direction="both")
            part.save_as(session, plate_path)
    from mkga.runner import ModContext
    from mkga_components.builder import Request, create_part, plan
    from mkga_components.catalog import load_catalog
    ctx = ModContext(mod_dir=ROOT / "mods" / "components", data_dir=tmp / "data", connect=lambda: k,
                     mod_id="components", backups=store)
    cat = load_catalog(ROOT / "mods" / "components" / "data")
    std = cat.standards["din-912"]
    req = Request(std, "M6", 20.0, tmp, open_after=False)
    create_part(ctx, req)
    screw_path = plan(req).path
    kk = std.dims("M6")["k"]

    def setup():
        doc = k.app7.Documents.Add(C.ksDocumentAssembly, False)
        top = doc.TopPart
        plate = top.Parts.AddFromFile(str(plate_path), True, False)
        plate.Fixed = True
        pf = faces(plate)
        ends = [f for f in pf if f.IsCylinder]
        topf = next(f for f in pf if f.IsPlanar and selection.describe(f, top)["normal"][2] > 0.5
                    and abs(selection.describe(f, top)["point"][2] - 10) < 1e-6)
        raw = top.Parts.AddFromFile(str(screw_path), True, False)
        ident_up = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))   # оси X, Y, Z столбцами: Y винта = +Z
        _place(raw, (0.0, 0.0, 10.0 + kk), ident_up, "винт")
        dist = top.MateConstraints.Add(_mate_constant(k, "mc_Distance"))
        dist.BaseObject1, dist.BaseObject2 = topf, raw.DefaultObject(C.o3d_planeXOZ)
        dist.ParamValue = float(kk)
        print("  плоскость Update:", dist.Update())
        return doc, top, raw, ends

    doc, top, raw, ends = setup()
    try:
        print("\nстенки паза:", len(ends))
        for f in ends:
            s = f.MathSurface
            print("  ", selection.describe(f, top), "U", s.ParamUMin, s.ParamUMax, "V", s.ParamVMin, s.ParamVMax)
        edges = [e for e in com_iface.get(top.Parts.Part(0), "IFeature7", "ModelObjects", C.o3d_edge)
                 if getattr(e, "IsArc", False)]
        print("дуги кромок:", len(edges))
        for e in edges[:4]:
            c = e.MathCurve
            print("  ", selection.describe(e, top), "t", c.ParamMin, c.ParamMax)
    finally:
        doc.Close(0)

    def check(name, add):
        doc, top, raw, ends = setup()
        try:
            mates = add(top, raw, ends)
            for m in mates:
                print(f"  [{name}] Update/Valid:", m.Update(), getattr(m, "Valid", "?"))
            top.RebuildModel(True)
            print("  положение:", _origin(raw), "ось Y:", _axes(raw)[1])
            o = _origin(raw)
            matrix = tuple(tuple(_axes(raw)[c][r] for c in range(3)) for r in range(3))
            try:
                _place(raw, (o[0] + 3.0, o[1], o[2]), matrix, "сдвиг")
                moved = True
            except Exception as exc:  # noqa: BLE001
                moved = False
                print("  сдвиг не принят:", exc)
            top.RebuildModel(True)
            back = _origin(raw)
            held = (not moved) or abs(back[0]) < 1e-3
            print(f"[{name}] после сдвига:", back, "=> ДЕРЖИТ" if held else "=> НЕ держит")
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ошибка:", exc)
        finally:
            doc.Close(0)

    def two_distances(top, raw, ends):
        out = []
        for f in ends:
            m = top.MateConstraints.Add(_mate_constant(k, "mc_Distance"))
            m.BaseObject1, m.BaseObject2 = f, raw.DefaultObject(C.o3d_axisOY)
            m.ParamValue = 10.0
            out.append(m)
        return out

    def symmetry(top, raw, ends):
        m = top.MateConstraints.Add(_mate_constant(k, "mc_Symmetric"))
        m.BaseObject1, m.BaseObject2 = ends[0], ends[1]
        try:
            m.BaseObject3 = raw.DefaultObject(C.o3d_axisOY)
        except Exception as exc:  # noqa: BLE001
            print("  BaseObject3 нет:", exc)
        return [m]

    def only_plane(top, raw, ends):
        return []

    check("только плоскость", only_plane)
    check("два расстояния до стенок 10", two_distances)
    check("симметрия", symmetry)
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
