"""Замер способов ускорить скрытие компонентов (M07) на запущенном КОМПАС-3D.

    python tools/probe_visibility_speed.py [число плит, по умолчанию 200] [папка для снимков вида]

На своей временной сборке (как `probe_visibility.py`) скрывает всё, кроме первого компонента, разными способами,
каждый раз на заново открытой сборке. Для каждого печатает время (для текущего способа отдельно запись `Hidden` и
`Update()`), сколько компонентов читаются скрытыми и совпадает ли снимок вида с тем, что даёт текущий способ.
Чужие документы не трогает.
"""

from __future__ import annotations

import contextlib
import ctypes
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probe_visibility import build_fixture  # noqa: E402

from mkga import png  # noqa: E402
from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import viewshot  # noqa: E402
from mkga.ui import dock  # noqa: E402

WM_SETREDRAW, REDRAW_ALL = 0x000B, 0x0001 | 0x0004 | 0x0080 | 0x0400


@contextlib.contextmanager
def no_redraw():
    """Выключить перерисовку главного окна КОМПАС на время блока; всегда включается обратно."""
    hwnd = dock.Win32().find_kompas()
    if not hwnd:
        raise OSError("окно КОМПАС не найдено")
    user32 = ctypes.windll.user32
    user32.SendMessageW(hwnd, WM_SETREDRAW, 0, 0)
    try:
        yield
    finally:
        user32.SendMessageW(hwnd, WM_SETREDRAW, 1, 0)
        user32.RedrawWindow(hwnd, None, None, REDRAW_ALL)


def each(parts, doc) -> str:
    set_time = update_time = 0.0
    for part in parts:
        start = time.perf_counter()
        part.Hidden = True
        middle = time.perf_counter()
        part.Update()
        set_time += middle - start
        update_time += time.perf_counter() - middle
    return f"запись Hidden {set_time:.2f} с, Update {update_time:.2f} с"


def set_then_rebuild(parts, doc) -> str:
    for part in parts:
        part.Hidden = True
    return f"RebuildDocument {doc.RebuildDocument()!r}"


def set_only(parts, doc) -> str:
    for part in parts:
        part.Hidden = True
    return ""


def set_then_top_update(parts, doc) -> str:
    for part in parts:
        part.Hidden = True
    return f"TopPart.Update {doc.TopPart.Update()!r}"


def set_then_one_update(parts, doc) -> str:
    for part in parts:
        part.Hidden = True
    return f"Update одного {parts[-1].Update()!r}"


def each_without_redraw(parts, doc) -> str:
    with no_redraw():
        return each(parts, doc)


VARIANTS = (("как сейчас: Hidden + Update каждого", each), ("только Hidden", set_only),
            ("Hidden всем, потом RebuildDocument", set_then_rebuild),
            ("Hidden всем, потом TopPart.Update", set_then_top_update),
            ("Hidden всем, потом Update одного", set_then_one_update),
            ("как сейчас без перерисовки окна", each_without_redraw))


def main(argv: list[str]) -> int:
    ensure_utf8_output()
    from mkga.core.kompas import connect

    count = int(argv[0]) if argv else 200
    shots = Path(argv[1]) if len(argv) > 1 else Path("visibility-speed")
    shots.mkdir(parents=True, exist_ok=True)
    kompas = connect()
    before = kompas.app7.Documents.Count
    folder = Path(tempfile.mkdtemp(prefix="mkga-probe-speed-"))
    try:
        doc, path = build_fixture(kompas, folder, count)
        doc.Close(0)
        reference = None
        for n, (label, action) in enumerate(VARIANTS):
            doc = kompas.app7.Documents.Open(str(path), True, False)
            try:
                top = doc.TopPart.Parts
                parts = [top.Part(i) for i in range(1, int(top.Count))]
                shown = viewshot.snapshot_active(kompas, dpi=96).png
                start = time.perf_counter()
                note = action(parts, doc)
                spent = time.perf_counter() - start
                hidden = sum(bool(top.Part(i).Hidden) for i in range(int(top.Count)))
                shot = viewshot.snapshot_active(kompas, dpi=96).png
                (shots / f"{n}.png").write_bytes(shot)
                pixels = png.decode(shot)
                reference = pixels if reference is None else reference
                print(f"{n}. {label}: {spent:.2f} с, скрыто {hidden} из {len(parts)}, вид изменился "
                      f"{png.decode(shown) != pixels}, как у текущего способа {pixels == reference}. {note}")
            except Exception as exc:  # noqa: BLE001 - проба печатает отказ и идёт дальше
                print(f"{n}. {label}: ОШИБКА {type(exc).__name__}: {exc}")
            finally:
                doc.Close(0)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        print("снимки:", shots.resolve(), "документов до и после:", before, kompas.app7.Documents.Count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
