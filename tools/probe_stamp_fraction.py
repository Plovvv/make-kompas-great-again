"""Проба: как записать дробь в графу «Материал» (ячейка 3 штампа) и как прочитать толщину листового тела, v25.

Свои скрытый чертёж и деталь; чужие документы не трогает, на диск пишет только картинки в указанную папку.

    python tools/probe_stamp_fraction.py <папка для картинок>
"""

from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import api5, com_iface, constants as C, drawing2d, sheet_material as sm  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402


def step(name, func):
    print(f"\n=== {name} ===")
    try:
        print("ОК", func())
    except Exception:      # noqa: BLE001 - проба: записать и идти дальше
        traceback.print_exc()


def main() -> int:
    ensure_utf8_output()
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    kompas = connect()
    work = Path(tempfile.mkdtemp(prefix="mkga-stamp-"))
    session = BackupStore(work / "backups").begin("test", "проба штампа")
    text = sm.compose("4 ГОСТ 19903-2015", "Ст3сп ГОСТ 380-2005")
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        stamp = doc.LayoutSheets.Item(0).Stamp
        step("Str с $d", lambda: (setattr(stamp.Text(3), "Str", text), stamp.Update(), repr(stamp.Text(3).Str)))
        target = work / "stamp.cdw"
        kompas.save_as(session, doc, target)
        step("картинка", lambda: (out / "stamp-fraction.png").write_bytes(api5.render_drawing(kompas, target, dpi=200)))
    finally:
        kompas.close_document(doc)
    with Part.new(kompas) as part:
        with part.sketch("XOY") as sk:
            sk.rect(-60, -30, 120, 60)
        part.sheet_body(sk, 4.0, 2.0)
        step("листовые тела: члены", lambda: [n for n in dir(com_iface.get(
            part.top, "ISheetMetalContainer", "SheetMetalBodies")) if not n.startswith("_")])
        step("толщина", lambda: drawing2d.read_sheet_thickness(part.top))
        step("материал детали", lambda: repr(part.top.Material))
    session.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
