"""Снимки окна «Для старой версии» для docs/images на демонстрационных данных.

    xvfb-run -a -s "-screen 0 2500x1700x24 -dpi 192" python tools/shoot_oldversion_window.py light|dark <папка> 2200 1300

Нужны Tk и Pillow (инструмент разработки).
"""
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "mods" / "oldversion"):
    sys.path.insert(0, str(p))
from PIL import ImageGrab  # noqa: E402

from mkga.core import oldversion  # noqa: E402
from mkga.runner import ModContext  # noqa: E402
from mkga.ui.theme import DARK, LIGHT  # noqa: E402
from mkga_oldversion.ui import OldVersionWindow  # noqa: E402

theme, out, width, height = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp())
folder = tmp / "Станок"
folder.mkdir()


def make(name, refs=(), drawing=False):
    with zipfile.ZipFile(folder / name, "w") as zf:
        zf.writestr("FileInfo", "AppFullVersion=25.0".encode("utf-16"))
        if drawing:
            body = "".join(f'<property id="fullFileName" value="{r}"/>' for r in refs)
            zf.writestr("MetaProductInfo", body.encode("utf-16-be"))
        elif refs:
            zf.writestr("Sources", "".join(f"<source>{r}</source>" for r in refs).encode("utf-16"))


for name in ("СТ.001 Плита.m3d", "СТ.002 Кожух.m3d", "СТ.003 Кронштейн.m3d", "Винт M6x16.m3d"):
    make(name)
make("СТ.100 Опора.a3d", ["СТ.003 Кронштейн.m3d", "Винт M6x16.m3d"])
make("СТ.000 Станок.a3d", ["СТ.001 Плита.m3d", "СТ.002 Кожух.m3d", "СТ.100 Опора.a3d", "Винт M6x16.m3d"])
make("СТ.001 Плита.cdw", ["СТ.001 Плита.m3d"], drawing=True)
make("СТ.000 СБ.cdw", ["СТ.000 Станок.a3d"], drawing=True)

ctx = ModContext(mod_dir=ROOT / "mods" / "oldversion", data_dir=tmp / "data", mod_id="oldversion")
ctx.data_dir.mkdir()
w = OldVersionWindow(ctx, palette=DARK if theme == "dark" else LIGHT)
w.root.geometry(f"{width}x{height}+0+0")


def pump(n=15):
    for _ in range(n):
        w.root.update()
        time.sleep(0.04)


w.show_plan(oldversion.collect(folder / "СТ.000 Станок.a3d"))
demo = "D:\\Проекты\\Станок"
w.file_var.set(demo + "\\СТ.000 Станок.a3d")
w.folder_var.set(demo + "\\СТ.000 Станок для v24")
for item in w.changes_tree.get_children():
    values = list(w.changes_tree.item(item, "values"))
    values[2] = demo
    w.changes_tree.item(item, values=values)
w._queue.put(("kompas", "●  КОМПАС-3D v25.0.5.0 (полная)", "ok", (25, 0, 5, 0)))
pump()
r = w.root
ImageGrab.grab(bbox=(r.winfo_rootx(), r.winfo_rooty(), r.winfo_rootx() + r.winfo_width(),
                     r.winfo_rooty() + r.winfo_height())).save(out / f"oldversion-{theme}.png")
w.close()
