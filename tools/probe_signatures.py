"""Печать сигнатур членов типовой библиотеки API7 (КОМПАС не нужен, нужна установка): python tools/probe_signatures.py Интерфейс.Член ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402


def main() -> int:
    ensure_utf8_output()
    import pythoncom
    from mkga.core.typelib import _type_name
    tlb = pythoncom.LoadRegTypeLib("{69AC2981-37C0-4379-84FD-5DD2F3C0A520}", 1, 0, 0)
    wanted: dict[str, set[str]] = {}
    for a in sys.argv[1:]:
        wanted.setdefault(a.split(".")[0], set()).add(a.split(".")[1])
    for i in range(tlb.GetTypeInfoCount()):
        iname = tlb.GetDocumentation(i)[0]
        if iname not in wanted:
            continue
        ti = tlb.GetTypeInfo(i)
        for j in range(ti.GetTypeAttr().cFuncs):
            fd = ti.GetFuncDesc(j)
            names = ti.GetNames(fd.memid)
            if names[0] not in wanted[iname]:
                continue
            params = []
            for k, p in enumerate(fd.args):
                try:
                    t = _type_name(ti, p[0])
                except Exception:  # noqa: BLE001
                    t = "?"
                params.append(f"{t} {names[k + 1] if k + 1 < len(names) else k}(flags {p[1]})")
            try:
                ret = _type_name(ti, fd.rettype[0] if isinstance(fd.rettype, tuple) else fd.rettype)
            except Exception:  # noqa: BLE001
                ret = "?"
            print(f"{iname}.{names[0]}(invkind {fd.invkind}) -> {ret}: " + ", ".join(params))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
