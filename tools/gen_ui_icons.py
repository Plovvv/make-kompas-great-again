"""Собрать mkga/ui/lucide.py из набора значков Lucide (ISC): `python tools/gen_ui_icons.py <папка icons из lucide-static>`."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NAMES = (
    "arrow-left circle-arrow-up bell bolt book-open box check chevron-down circle-check download ellipsis external-link eye "
    "folder-open git-branch history house info layers layout-grid list-checks message-circle mic nut package-open play plus "
    "refresh-cw rows-3 scroll-text search settings sparkles star trash-2 triangle-alert undo-2 upload workflow x"
).split()


def elements(path: Path) -> list[tuple]:
    out: list[tuple] = []
    for el in ET.fromstring(path.read_text(encoding="utf-8")):
        tag, a = el.tag.rsplit("}", 1)[-1], el.attrib
        if tag == "path":
            out.append(("path", a["d"]))
        elif tag == "circle":
            out.append(("circle", float(a["cx"]), float(a["cy"]), float(a["r"])))
        elif tag == "rect":
            out.append(("rect", float(a.get("x", 0)), float(a.get("y", 0)), float(a["width"]), float(a["height"]),
                        float(a.get("rx", 0))))
        elif tag == "line":
            out.append(("path", f"M{a['x1']} {a['y1']}L{a['x2']} {a['y2']}"))
        elif tag in ("polyline", "polygon"):
            out.append(("path", "M" + a["points"] + ("Z" if tag == "polygon" else "")))
        else:
            raise SystemExit(f"{path.name}: неизвестный элемент {tag}")
    return out


def main() -> None:
    src = Path(sys.argv[1])
    lines = ['"""Значки Lucide (https://lucide.dev), лицензия ISC: mkga/ui/assets/lucide-LICENSE.txt.',
             '', 'СГЕНЕРИРОВАНО `python tools/gen_ui_icons.py`, вручную не править."""', '', 'ICONS = {']
    for name in sorted(NAMES):
        lines.append(f"    {name!r}: (")
        lines += [f"        {el!r}," for el in elements(src / f"{name}.svg")]
        lines.append("    ),")
    lines.append("}")
    Path(__file__).resolve().parents[1].joinpath("mkga", "ui", "lucide.py").write_text("\n".join(lines) + "\n",
                                                                                   encoding="utf-8")


if __name__ == "__main__":
    main()
