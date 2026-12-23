"""Проба A33: переменные детали и исполнения на живом КОМПАС (v25). Своя скрытая деталь, ничего не сохраняется.

    python tools/probe_variables.py

Печатает всё, что получилось и что нет; каждый шаг в своём try, чтобы один отказ не обрывал остальное.
"""

from __future__ import annotations

import math
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core import params3d  # noqa: E402


def step(title):
    def deco(fn):
        print(f"\n=== {title}")
        try:
            return fn()
        except Exception:  # noqa: BLE001
            print("ОШИБКА:\n" + traceback.format_exc())
    return deco


def scan_typelib():
    """Где в библиотеке типов можно получить менеджер исполнений."""
    import pythoncom
    from mkga.core.kompas import API7_TYPELIB
    lib = pythoncom.LoadRegTypeLib(API7_TYPELIB, 1, 0, 0)
    for i in range(lib.GetTypeInfoCount()):
        ti = lib.GetTypeInfo(i)
        iface = lib.GetDocumentation(i)[0]
        attr = ti.GetTypeAttr()
        for j in range(attr.cFuncs):
            fd = ti.GetFuncDesc(j)
            name = ti.GetNames(fd.memid)[0]
            if "mbodiment" in name and iface not in ("IEmbodimentsManager", "IEmbodiment"):
                print(f"{iface}.{name}")


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    print("КОМПАС", kompas.version)
    step("члены интерфейсов с Embodiment")(scan_typelib)
    part = Part.new(kompas)
    try:
        with part.sketch("XOY") as sk:
            sk.circle(0, 0, 10)
        part.extrude(sk, 20)
        density = part.density
        print("объём", part.volume_mm3, "ожид.", math.pi * 100 * 20)

        def read():
            for p in params3d.read_params(part.top):
                print(f"  {p.key!r} name={p.name} value={p.value} expr={p.expression!r} ext={p.external} scope={p.scope}")
        step("переменные до")(read)

        holder = {}

        def add():
            var = com_iface.call(part.top, "IPart7", "AddVariable", "L", 20.0, "Длина")
            holder["var"] = var
            print("AddVariable ->", var)
            for m in ("Name", "Value", "Expression", "External", "VariableType", "ReadOnly"):
                try:
                    print("  ", m, com_iface.get(var, "IVariable7", m))
                except Exception as e:  # noqa: BLE001
                    print("  ", m, "ошибка", e)
            try:
                com_iface.put(var, "IVariable7", "External", True)
                print("  External=True ->", com_iface.get(var, "IVariable7", "External"))
            except Exception as e:  # noqa: BLE001
                print("  External put ошибка", e)
        step("AddVariable L=20")(add)
        step("IsVariableNameValid")(lambda: print([ (n, com_iface.call(part.top, "IPart7", "IsVariableNameValid", n)) for n in ("L", "Длина", "1a", "v20", "a b")]))
        step("переменные после")(read)

        def link():
            params = params3d.read_params(part.top)
            depth = [p for p in params if p.scope == "feature" and "Расстояние 1" in (p.note or "")]
            print("depth vars:", [(p.key, p.name, p.value) for p in depth])
            dv = depth[0]
            com_iface.put(dv.obj, "IVariable7", "Expression", "L")
            print("Expression ->", com_iface.get(dv.obj, "IVariable7", "Expression"), com_iface.get(dv.obj, "IVariable7", "Value"))
            part.doc.RebuildDocument()
            print("после RebuildDocument объём", part.volume_mm3, "ожид.", math.pi * 100 * 20)
            com_iface.put(holder["var"], "IVariable7", "Value", 30.0)
            part.doc.RebuildDocument()
            print("L=30 объём", part.volume_mm3, "ожид.", math.pi * 100 * 30, "broken:", params3d.broken_features(part.top))
            com_iface.put(holder["var"], "IVariable7", "Value", 20.0)
            part.doc.RebuildDocument()
        step("связать глубину выдавливания с L, менять L")(link)

        def sketchvars():
            # переменные в элементах дерева и эскизах
            for f in params3d.features(part.top):
                print("  feature", params3d._text(params3d._get(f, "IFeature7", "Name")),
                      "vars:", [(params3d._text(params3d._get(v, "IVariable7", "Name")), params3d._get(v, "IVariable7", "Value"))
                                for v in params3d._variables(f)])
        step("переменные элементов")(sketchvars)

        def embodiments():
            doc = part.doc
            mgr = None
            for src, how in ((doc, "doc.EmbodimentsManager"), (part.top, "top.EmbodimentsManager")):
                try:
                    mgr = src.EmbodimentsManager
                    print(how, "->", mgr)
                    break
                except Exception as e:  # noqa: BLE001
                    print(how, "ошибка", e)
            if mgr is None:
                for iface in ("IKompasDocument3D", "IKompasDocument3D1", "IPart7", "IKompasDocument"):
                    try:
                        mgr = com_iface.get(doc if iface != "IPart7" else part.top, iface, "EmbodimentsManager")
                        print(iface, "EmbodimentsManager ->", mgr)
                        break
                    except Exception as e:  # noqa: BLE001
                        print(iface, "ошибка", e)
            if mgr is None:
                return
            print("EmbodimentCount", com_iface.get(mgr, "IEmbodimentsManager", "EmbodimentCount"))
            print("Current index", com_iface.get(mgr, "IEmbodimentsManager", "CurrentEmbodimentIndex"))
            top_e = com_iface.get(mgr, "IEmbodimentsManager", "TopEmbodiment")
            print("Top name", com_iface.get(top_e, "IEmbodiment", "Name"))
            ok = com_iface.call(mgr, "IEmbodimentsManager", "AddEmbodiment", 0, False, "", "-01", "")
            print("AddEmbodiment ->", ok, "count", com_iface.get(mgr, "IEmbodimentsManager", "EmbodimentCount"))
            for i in range(com_iface.get(mgr, "IEmbodimentsManager", "EmbodimentCount")):
                e = com_iface.get(mgr, "IEmbodimentsManager", "Embodiment", i)
                print("  emb", i, com_iface.get(e, "IEmbodiment", "Name"), "marking",
                      com_iface.call(e, "IEmbodiment", "GetMarking", 0, False))
            print("SetCurrent 1 ->", com_iface.call(mgr, "IEmbodimentsManager", "SetCurrentEmbodiment", 1))
            print("current", com_iface.get(mgr, "IEmbodimentsManager", "CurrentEmbodimentIndex"))
            # значение переменной в исполнении
            vars_now = params3d.read_params(part.top)
            Lvar = [p for p in vars_now if p.name == "L"][0]
            com_iface.put(Lvar.obj, "IVariable7", "Value", 35.0)
            part.doc.RebuildDocument()
            print("исп.1 L=35 объём", part.volume_mm3, "ожид.", math.pi * 100 * 35)
            print("SetCurrent 0 ->", com_iface.call(mgr, "IEmbodimentsManager", "SetCurrentEmbodiment", 0))
            part.doc.RebuildDocument()
            vars_now = params3d.read_params(part.top)
            Lvar = [p for p in vars_now if p.name == "L"][0]
            print("исп.0: L =", Lvar.value, "объём", part.volume_mm3, "ожид.", math.pi * 100 * 20)
            print("SetCurrent 1 ->", com_iface.call(mgr, "IEmbodimentsManager", "SetCurrentEmbodiment", 1))
            part.doc.RebuildDocument()
            vars_now = params3d.read_params(part.top)
            Lvar = [p for p in vars_now if p.name == "L"][0]
            print("исп.1 снова: L =", Lvar.value, "объём", part.volume_mm3, "ожид.", math.pi * 100 * 35)
            print("масса исполнения", com_iface.get(com_iface.get(mgr, "IEmbodimentsManager", "CurrentEmbodiment"), "IEmbodiment", "Mass"),
                  "ожид. г", math.pi * 100 * 35 * density / 1000)
            com_iface.call(mgr, "IEmbodimentsManager", "SetCurrentEmbodiment", 0)
        step("исполнения")(embodiments)

        def vtable():
            t = com_iface.get(part.top, "IPart7", "VariableTable")
            print("VariableTable", t)
            print("rows", com_iface.get(t, "IVariableTable", "RowsCount"), "cols", com_iface.get(t, "IVariableTable", "ColumnsCount"))
            print("names", com_iface.get(t, "IVariableTable", "VarNames"))
        step("таблица переменных")(vtable)
    finally:
        part.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
