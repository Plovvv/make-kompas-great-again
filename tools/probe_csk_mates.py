"""Проба на живом КОМПАС (18.12.2026): какое сопряжение держит потайной винт в зенковке.

    python tools/probe_csk_mates.py

Строит плиту вращением (отверстие 6,4, зенковка 90° радиусом 6,3 на верхней грани y = 0) и винт DIN 7991 M6x20
каталога во временной папке, затем для каждого варианта в новой скрытой сборке: соосность оси винта с
отверстием и пробное сопряжение конуса зенковки с конусом головки. Печатает Update/Valid, затем пытается
сдвинуть винт на 2 мм по оси и перестраивает: «держит», если винт вернулся или КОМПАС не дал сдвинуть.
Ничего не сохраняет вне временной папки; сборки закрываются без сохранения.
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


def is_cone(f):
    try:
        return bool(f.IsCone)
    except Exception:  # noqa: BLE001
        return False


def main() -> None:
    k = connect()
    print("КОМПАС", k.version)
    tmp = Path(tempfile.mkdtemp(prefix="mkga-probe-csk-"))
    store = BackupStore(tmp / "store", trash=lambda p: p.unlink())
    plate_path, screw_path = tmp / "plate.m3d", tmp / "screw.m3d"
    from mkga_components.builder import Request, create_part, plan
    from mkga_components.catalog import load_catalog
    from mkga.runner import ModContext
    with store.begin("probe", "плита") as session:
        with Part.new(k) as part:
            with part.sketch("XOY") as sk:
                sk.polyline([(3.2, -10.0), (20.0, -10.0), (20.0, 0.0), (6.3, 0.0), (3.2, -3.1)])
            part.revolve(sk, axis="OY")
            part.save_as(session, plate_path)
    ctx = ModContext(mod_dir=ROOT / "mods" / "components", data_dir=tmp / "data", connect=lambda: k,
                     mod_id="components", backups=store)
    cat = load_catalog(ROOT / "mods" / "components" / "data")
    std = cat.standards["din-7991"]
    req = Request(std, "M6", 20.0, tmp, open_after=False)
    create_part(ctx, req)
    screw_path = plan(req).path
    print("винт:", screw_path.name)

    def variant(name, mate_name, *, swap=False, alignment=None, edge=False):
        doc = k.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            top = doc.TopPart
            plate = top.Parts.AddFromFile(str(plate_path), True, False)
            plate.Fixed = True
            pf = faces(plate)
            sink = next(f for f in pf if is_cone(f))
            hole = next(f for f in pf if f.IsCylinder and abs(float(f.Radius) - 3.2) < 1e-6)
            raw = top.Parts.AddFromFile(str(screw_path), True, False)
            ident = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
            _place(raw, (0.0, 0.0, 0.0), ident, "винт")
            coax = top.MateConstraints.Add(_mate_constant(k, "mc_Concentric"))
            coax.BaseObject1, coax.BaseObject2 = hole, raw.DefaultObject(C.o3d_axisOY)
            print(f"\n[{name}] соосность Update:", coax.Update())
            sf = [f for f in faces(raw) if is_cone(f)]
            head = max(sf, key=lambda f: float(f.GetArea(C.ksLUnMM)))
            target = sink
            if edge:          # верхняя кромка зенковки (окружность R6,3) вместо грани
                target = next(e for e in com_iface.get(plate, "IFeature7", "ModelObjects", C.o3d_edge)
                              if getattr(e, "IsCircle", False) and abs(float(e.MathCurve.Radius) - 6.3) < 1e-6)
            m = top.MateConstraints.Add(_mate_constant(k, mate_name))
            a, b = (head, target) if swap else (target, head)
            m.BaseObject1, m.BaseObject2 = a, b
            if alignment is not None:
                try:
                    m.Alignment = alignment
                except Exception as exc:  # noqa: BLE001
                    print("  Alignment не задаётся:", exc)
            print("  Update:", m.Update(), "Valid:", getattr(m, "Valid", "?"),
                  "Alignment:", getattr(m, "Alignment", "?"))
            print("  перестроение:", top.RebuildModel(True), "начало:", _origin(raw))
            matrix = tuple(tuple(_axes(raw)[c][r] for c in range(3)) for r in range(3))
            try:
                _place(raw, (0.0, 2.0, 0.0), matrix, "сдвиг")
                moved = True
            except Exception as exc:  # noqa: BLE001
                moved = False
                print("  сдвиг не принят:", exc)
            top.RebuildModel(True)
            back = _origin(raw)
            held = (not moved) or abs(back[1]) < 1e-3
            print("  после сдвига и перестроения:", back, "=> ДЕРЖИТ" if held else "=> НЕ держит")
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ошибка:", exc)
        finally:
            doc.Close(0)

    tan = "mc_Tangency"
    variant("касание зенковка-головка", tan)
    variant("касание головка-зенковка", tan, swap=True)
    variant("касание, Alignment 0", tan, alignment=0)
    variant("касание, Alignment 1", tan, alignment=1)
    variant("совпадение конусов", "mc_Coincidence")
    variant("совпадение конусов, Alignment 1", "mc_Coincidence", alignment=1)
    variant("касание головки к кромке зенковки", tan, edge=True)
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
