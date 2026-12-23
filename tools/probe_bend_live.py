"""Живая проба сгибов листового металла (A25), v25: отгиб по ребру и сгиб по эскизу. Скрытые НОВЫЕ документы.

    python tools/probe_bend_live.py     (нужен запущенный КОМПАС; одна именованная проба)
Каждый вариант в новой детали, ошибки варианта не обрывают остальные. Печатаются объём, габарит, Valid.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, inspect3d  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402


def new_sheet(kompas):
    part = Part.new(kompas)
    with part.sketch("XOY") as sk:
        sk.rect(-40, -30, 80, 60)
    part.sheet_body(sk, 2.0, 3.0)
    return part


def container(part, member):
    return com_iface.get(part.top, "ISheetMetalContainer", member)


def report(part, label):
    try:
        print(f"  {label}: объём {part.volume_mm3:.3f}, габарит {inspect3d.read_bounds(part.top)}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {label}: не прочитано: {exc}")


def flange_variants(kompas):
    probe = new_sheet(kompas)
    try:
        edges = [e for e in probe.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6 and abs(e.end[0] - 40) < 1e-6
                 and e.length > 59]
        print("рёбра на x=40:", [(e.index, e.start, e.end) for e in edges])
    finally:
        probe.close()
    for number in range(len(edges)):
        for direction in (True, False):
            part = new_sheet(kompas)
            try:
                edge = [e for e in part.edges() if e.kind == "line" and abs(e.start[0] - 40) < 1e-6
                        and abs(e.end[0] - 40) < 1e-6 and e.length > 59][number]
                print(f"отгиб по ребру {number} z={edge.start[2]} Direction={direction}")
                report(part, "до")
                bend = container(part, "SheetMetalBends").Add()
                bend.BendObject = edge.raw
                bend.Angle = 90.0
                bend.Length = 20.0
                bend.Radius = 3.0
                bend.InternalRadius = True
                bend.Direction = direction
                print("  Update:", bend.Update(), "Valid:", bend.Valid)
                report(part, "после")
            except Exception as exc:  # noqa: BLE001
                print("  не вышло:", str(exc)[:250])
            finally:
                part.close()


def sketch_bend(kompas):
    for direction in (True, False):
        part = new_sheet(kompas)
        try:
            print(f"сгиб по эскизу Direction={direction}")
            report(part, "до")
            with part.sketch("XOY") as sk:
                sk.line(0, -30, 0, 30)
            bend = container(part, "SheetMetalSketchBends").Add()
            bend.Sketch = sk.raw
            bend.Radius = 3.0
            bend.InternalRadius = True
            bend.Direction = 0 if direction else 1
            print("  Update:", bend.Update(), "Valid:", bend.Valid)
            report(part, "после")
        except Exception as exc:  # noqa: BLE001
            print("  не вышло:", str(exc)[:250])
        finally:
            part.close()


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    flange_variants(kompas)
    sketch_bend(kompas)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
