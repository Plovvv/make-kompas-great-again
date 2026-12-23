"""Проба A33, часть 3: значения переменных в исполнениях через таблицу переменных (IVariableTable). Своя скрытая деталь."""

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

T = "IVariableTable"
M = "IEmbodimentsManager"


def attempt(title, fn):
    print(f"\n--- {title}")
    try:
        return fn()
    except Exception:  # noqa: BLE001
        print("ОШИБКА:", traceback.format_exc(limit=1).strip().splitlines()[-1])
        return None


def make(kompas):
    part = Part.new(kompas)
    with part.sketch("XOY") as sk:
        sk.circle(0, 0, 10)
    part.extrude(sk, 20)
    var = com_iface.call(part.top, "IPart7", "AddVariable", "L", 20.0, "Длина")
    com_iface.put(var, "IVariable7", "External", True)
    dv = [p for p in params3d.read_params(part.top) if p.name == "v20"][0]
    com_iface.put(dv.obj, "IVariable7", "Expression", "L")
    part.doc.RebuildDocument()
    return part


def state(part, t, mgr):
    print("  table rows", com_iface.get(t, T, "RowsCount"), "cols", com_iface.get(t, T, "ColumnsCount"),
          "names", com_iface.get(t, T, "VarNames"))
    n = com_iface.get(mgr, M, "EmbodimentCount")
    print("  emb count", n, "current", com_iface.get(mgr, M, "CurrentEmbodimentIndex"))
    rows = com_iface.get(t, T, "RowsCount")
    for r in range(max(rows, 0)):
        print("  row", r, "->", attempt_quiet(lambda r=r: com_iface.get(t, T, "TableRow", r)))
    L = [p for p in params3d.read_params(part.top) if p.name == "L"][0]
    print("  L =", L.value, "объём", part.volume_mm3)


def attempt_quiet(fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        return f"ошибка {e}"


def scenario_table_first(kompas):
    print("\n########## A: сначала таблица переменных, потом исполнения")
    part = make(kompas)
    try:
        t = com_iface.get(part.top, "IPart7", "VariableTable")
        mgr = part.doc
        state(part, t, mgr)
        attempt("AddColumn('L')", lambda: print(com_iface.call(t, T, "AddColumn", "L")))
        state(part, t, mgr)
        attempt("AddRow('r0')", lambda: print(com_iface.call(t, T, "AddRow", "r0")))
        state(part, t, mgr)
        attempt("Cell(0,0)=20", lambda: com_iface.put(t, T, "Cell", 0, 0, 20.0))
        attempt("AddRow('r1')", lambda: print(com_iface.call(t, T, "AddRow", "r1")))
        attempt("Cell(1,0)=35", lambda: com_iface.put(t, T, "Cell", 1, 0, 35.0))
        attempt("AddRow('r2')", lambda: print(com_iface.call(t, T, "AddRow", "r2")))
        attempt("Cell(2,0)=12", lambda: com_iface.put(t, T, "Cell", 2, 0, 12.0))
        state(part, t, mgr)
        attempt("Cell читаем", lambda: print([com_iface.get(t, T, "Cell", r, 0) for r in range(3)]))
        for i in (1, 2, 0):
            attempt(f"ApplyVars({i})", lambda i=i: print(com_iface.call(t, T, "ApplyVars", i)))
            part.doc.RebuildDocument()
            state(part, t, mgr)
        attempt("AddEmbodiment -01", lambda: print(com_iface.call(mgr, M, "AddEmbodiment", 0, False, "", "-01", "")))
        state(part, t, mgr)
        attempt("AddEmbodiment -02", lambda: print(com_iface.call(mgr, M, "AddEmbodiment", 0, False, "", "-02", "")))
        state(part, t, mgr)
        for i in (1, 2, 0):
            attempt(f"SetCurrent({i})", lambda i=i: print(com_iface.call(mgr, M, "SetCurrentEmbodiment", i)))
            part.doc.RebuildDocument()
            state(part, t, mgr)
    finally:
        part.close()


def scenario_embodiments_first(kompas):
    print("\n########## B: сначала исполнения, потом значения в каждом (SetCurrent + запись Value)")
    part = make(kompas)
    try:
        t = com_iface.get(part.top, "IPart7", "VariableTable")
        mgr = part.doc
        for name in ("-01", "-02"):
            attempt(f"AddEmbodiment {name}", lambda name=name: print(com_iface.call(mgr, M, "AddEmbodiment", 0, False, "", name, "")))
        state(part, t, mgr)

        def setl(v):
            L = [p for p in params3d.read_params(part.top) if p.name == "L"][0]
            com_iface.put(L.obj, "IVariable7", "Value", v)
            part.doc.RebuildDocument()
        for i, v in ((1, 35.0), (2, 12.0)):
            attempt(f"SetCurrent({i}); L={v}", lambda i=i, v=v: (com_iface.call(mgr, M, "SetCurrentEmbodiment", i), setl(v)))
            state(part, t, mgr)
        for i in (0, 1, 2, 0):
            attempt(f"SetCurrent({i})", lambda i=i: print(com_iface.call(mgr, M, "SetCurrentEmbodiment", i)))
            part.doc.RebuildDocument()
            state(part, t, mgr)
    finally:
        part.close()


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    print("КОМПАС", kompas.version)
    scenario_table_first(kompas)
    scenario_embodiments_first(kompas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
