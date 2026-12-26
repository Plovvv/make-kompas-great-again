"""Снимки окна «Обозреватель проекта» для docs/images на выдуманном проекте.

    xvfb-run -a -s "-screen 0 2800x1800x24 -dpi 192" python tools/shoot_explorer_window.py light|dark <папка> 2600 1400

Нужны Tk и Pillow (инструмент разработки).
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "mods" / "explorer"):
    sys.path.insert(0, str(p))
from PIL import ImageGrab

from mkga.runner import ModContext
from mkga.ui.theme import DARK, LIGHT
from mkga_explorer.ui import ExplorerWindow
from tests.explorer_samples import demo_project

theme, out, width, height = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp())
folder = demo_project(tmp / "Стол сварочный")
for number, path in enumerate(sorted(folder.rglob("*.*"))):          # разные даты вместо «только что»
    stamp = time.mktime((2026, 12, 1 + number, 10 + number % 8, 15, 0, 0, 0, -1))
    os.utime(path, (stamp, stamp))
ctx = ModContext(mod_dir=ROOT / "mods" / "explorer", data_dir=tmp / "data", mod_id="explorer")
ctx.data_dir.mkdir()
w = ExplorerWindow(ctx, palette=DARK if theme == "dark" else LIGHT)
w.root.geometry(f"{width}x{height}+0+0")


def pump(n=15):
    for _ in range(n):
        w.root.update()
        time.sleep(0.04)


w.folder_var.set(str(folder))
w.scan_folder()
while w._busy or not w.documents:
    pump(3)
w.folder_var.set("D:\\Проекты\\Стол сварочный")
w._queue.put(("kompas", "●  КОМПАС-3D v25.0.5.0 (полная)", "ok", (25, 0, 5, 0)))
w.tree.selection_set(w.tree.get_children()[0])
pump()
r = w.root
box = (r.winfo_rootx(), r.winfo_rooty(), r.winfo_rootx() + r.winfo_width(), r.winfo_rooty() + r.winfo_height())
ImageGrab.grab(bbox=box).save(out / f"explorer-{theme}.png")
w.close()
