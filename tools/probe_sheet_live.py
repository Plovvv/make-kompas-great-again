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
        cont = None
        for label, obj in (("TopPart", top), ("doc", part.doc)):
            try:
                cont = com_iface.get(obj, "ISheetMetalContainer", "SheetMetalBodies")
                print("QueryInterface ISheetMetalContainer ок у", label, "->", cont)
                holder = obj
                break
            except Exception as exc:  # noqa: BLE001
                print("QueryInterface у", label, "не вышел:", exc)
        if cont is not None:
            cont = com_iface.get(holder, "ISheetMetalContainer", "SheetMetalBodies")
            with part.sketch("XOY") as sk:
                sk.rect(-40, -30, 80, 60)
            body = cont.Add()
            body.Sketch = sk.raw
            body.Thickness = 2.0
            body.Radius = 3.0
            print("Update:", body.Update(), "Valid:", body.Valid)
            print("объём мм3 (ожидается 9600):", part.volume_mm3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
