"""Проба API ребра жёсткости и листового металла (A25). Только чтение библиотеки типов, КОМПАС не нужен.

    python tools/probe_rib_sheet.py > probe.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core.typelib import describe_interface, find_types  # noqa: E402

PARTS = ("Rib", "Sheet", "Bend", "Fold", "Unfold", "Flange", "Lobe", "Jumper", "Hem", "Louver", "Stamp", "Closure",
         "Corner", "Cutout", "Slit", "Crease")


def main() -> int:
    ensure_utf8_output()
    seen = []
    for p in PARTS:
        for n in find_types(p):
            if n not in seen:
                seen.append(n)
    print("# найдено:", ", ".join(seen))
    for n in seen:
        if n.startswith(("I", "ksSheet")) :
            try:
                for line in describe_interface(n):
                    print(line)
            except KeyError:
                pass
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
