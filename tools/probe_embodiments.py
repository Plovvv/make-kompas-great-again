"""Проба A33, часть 2: исполнения детали (IEmbodimentsManager через QueryInterface). Своя скрытая деталь."""

from __future__ import annotations

import math
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, params3d  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402


def attempt(title, fn):
    print(f"\n=== {title}")
    try:
        return fn()
    except Exception:  # noqa: BLE001
        print("ОШИБКА:\n" + traceback.format_exc(limit=2))
        return None


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    print("КОМПАС", kompas.version)
    part = Part.new(kompas)
    try:
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 10)
        part.extrude(sk, 20)
        var = com_iface.call(part.top, "IPart7", "AddVariable", "L", 20.0, "Длина")
        com_iface.put(var, "IVariable7", "External", True)
        dv = [p for p in params3d.read_params(part.top) if p.name == "v20"][0]
        com_iface.put(dv.obj, "IVariable7", "Expression", "L")
        part.doc.RebuildDocument()
        print("объём", part.volume_mm3, "ожид.", math.pi * 100 * 20)

        # 1. где живёт IEmbodimentsManager
        mgr = None
        for label, obj in (("doc", part.doc), ("top", part.top)):
            def go(obj=obj):
                n = com_iface.get(obj, "IEmbodimentsManager", "EmbodimentCount")
                print(label, "EmbodimentCount", n)
                return obj
            r = attempt(f"QI IEmbodimentsManager у {label}", go)
            if r is not None and mgr is None:
                mgr = r
        # 2. дерево исполнений через IDocuments
        def tree():
            docs = kompas.api7.Documents
            print("GetEmbodimentsTree", com_iface.call(docs, "IDocuments", "GetEmbodimentsTree", 0, False, False))
        attempt("IDocuments.GetEmbodimentsTree", tree)
        if mgr is None:
            return 0
        I = "IEmbodimentsManager"

        def show():
            n = com_iface.get(mgr, I, "EmbodimentCount")
            print("count", n, "current", com_iface.get(mgr, I, "CurrentEmbodimentIndex"))
            for i in range(n):
                e = com_iface.get(mgr, I, "Embodiment", i)
                print("  emb", i, repr(com_iface.get(e, "IEmbodiment", "Name")),
                      "marking", repr(com_iface.call(e, "IEmbodiment", "GetMarking", 0, False)),
                      "mass", com_iface.get(e, "IEmbodiment", "Mass"))
        attempt("исполнения до", show)
        attempt("AddEmbodiment(0, False, '', '-01', '')",
                lambda: print(com_iface.call(mgr, I, "AddEmbodiment", 0, False, "", "-01", "")))
        attempt("исполнения после добавления", show)
        attempt("SetCurrent(1)", lambda: print(com_iface.call(mgr, I, "SetCurrentEmbodiment", 1)))

        def setl(value):
            L = [p for p in params3d.read_params(part.top) if p.name == "L"][0]
            com_iface.put(L.obj, "IVariable7", "Value", value)
            part.doc.RebuildDocument()
            print("L=", value, "объём", part.volume_mm3, "ожид.", math.pi * 100 * value, "broken", params3d.broken_features(part.top))
        attempt("в исполнении 1 поставить L=35", lambda: setl(35.0))

        def readL(label):
            part.doc.RebuildDocument()
            L = [p for p in params3d.read_params(part.top) if p.name == "L"][0]
            print(label, "L =", L.value, "объём", part.volume_mm3,
                  "масса исп.", com_iface.get(com_iface.get(mgr, I, "CurrentEmbodiment"), "IEmbodiment", "Mass"))
        attempt("SetCurrent(0)", lambda: print(com_iface.call(mgr, I, "SetCurrentEmbodiment", 0)))
        attempt("чтение в исп.0", lambda: readL("исп.0"))
        attempt("SetCurrent(1) снова", lambda: print(com_iface.call(mgr, I, "SetCurrentEmbodiment", 1)))
        attempt("чтение в исп.1", lambda: readL("исп.1"))
        attempt("исполнения в конце", show)
        attempt("SetCurrent(0) в конце", lambda: print(com_iface.call(mgr, I, "SetCurrentEmbodiment", 0)))
    finally:
        part.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
