"""Живая проба листового металла (A25), v25: контейнер, листовое тело, объём. Скрытый НОВЫЙ документ, ничего не сохраняет.

    python tools/probe_sheet_live.py            (нужен запущенный КОМПАС; одна именованная проба)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402


def who_returns(name: str) -> list[str]:
    """Интерфейсы и члены типовой библиотеки, возвращающие `name*`."""
    import pythoncom
    from mkga.core.typelib import _type_name
    tlb = pythoncom.LoadRegTypeLib("{69AC2981-37C0-4379-84FD-5DD2F3C0A520}", 1, 0, 0)
    found = []
    for i in range(tlb.GetTypeInfoCount()):
        ti = tlb.GetTypeInfo(i)
        attr = ti.GetTypeAttr()
        for j in range(attr.cFuncs):
            fd = ti.GetFuncDesc(j)
            try:
                ret = _type_name(ti, fd.rettype[0] if isinstance(fd.rettype, tuple) else fd.rettype)
            except Exception:  # noqa: BLE001
                continue
            if ret == name + "*":
                found.append(f"{tlb.GetDocumentation(i)[0]}.{ti.GetNames(fd.memid)[0]}")
    return found


def main() -> int:
    ensure_utf8_output()
    print("кто возвращает ISheetMetalContainer:", who_returns("ISheetMetalContainer"))
    print("кто возвращает ISheetMetalBodies:", who_returns("ISheetMetalBodies"))
    kompas = connect()
    with Part.new(kompas) as part:
        top = part.top
        holders = [("TopPart", top), ("doc", part.doc)]
        for name in ("Owner", "Part"):
            try:
                holders.append((f"TopPart.{name}", getattr(top, name)))
            except Exception as exc:  # noqa: BLE001
                print("нет", name, exc)
        holder = None
        for label, obj in holders:
            for member in ("SheetMetalBodies", "SheetMetalPlates"):
                try:
                    got = com_iface.get(obj, "ISheetMetalContainer", member)
                    print("QI ISheetMetalContainer.", member, "ок у", label, "->", got)
                    holder = holder or obj
                except Exception as exc:  # noqa: BLE001
                    print("QI", member, "у", label, "не вышел:", str(exc)[:150])
        if holder is None:
            print("контейнер не найден ни у одного носителя")
            return 0
        for member in ("SheetMetalBodies", "SheetMetalPlates", "SheetMetalShoulders", "SheetMetalLineBends",
                       "SheetMetalBends", "SheetMetalSketchBends", "SheetMetalCuts", "SheetMetalFlangings"):
            try:
                coll = com_iface.get(holder, "ISheetMetalContainer", member)
                print(member, "Count =", coll.Count)
            except Exception as exc:  # noqa: BLE001
                print(member, "не прочитан:", str(exc)[:150])
        with part.sketch("XOY") as sk:
            sk.rect(-40, -30, 80, 60)
        for variant in ("Bodies", "Plates"):
            try:
                coll = com_iface.get(holder, "ISheetMetalContainer", "SheetMetal" + variant)
                item = coll.Add()
                item.Sketch = sk.raw
                item.Thickness = 2.0
                if variant == "Bodies":
                    item.Radius = 3.0
                print(variant, "Update:", item.Update(), "Valid:", item.Valid)
                print("  объём мм3 (ожидается 9600):", part.volume_mm3)
                break
            except Exception as exc:  # noqa: BLE001
                print(variant, "построение не вышло:", str(exc)[:200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
