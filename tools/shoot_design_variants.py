"""Временный: снимки главной хаба и «Своих материалов» в трёх направлениях оформления (MKGA_DESIGN).

    python tools/shoot_design_variants.py <a|b|c|now> <light|dark> <папка> [масштаб, %]

Пишет только во временную папку и в папку снимков. КОМПАС не нужен. Убрать после выбора направления.
"""

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "mods" / "materials")]
variant, theme_name, OUT = sys.argv[1], sys.argv[2], Path(sys.argv[3])
scale = int(sys.argv[4]) if len(sys.argv) > 4 else 100
only = sys.argv[5] if len(sys.argv) > 5 else ""
if not only:             # каждое окно в своём процессе: у двух корней Tk путаются переменные
    import subprocess
    for what in ("hub", "materials"):
        subprocess.run([sys.executable, __file__, *sys.argv[1:4], str(scale), what], check=True)
    sys.exit(0)
os.environ["MKGA_DESIGN"] = "" if variant == "now" else variant
os.environ["MKGA_NO_UPDATE_CHECK"] = "1"

from PIL import ImageGrab  # noqa: E402

from mkga.bundled import load_bundled, write_bundle  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from mkga.runner import ModContext  # noqa: E402
from mkga.ui import browser, theme as T  # noqa: E402

T.enable_dpi_awareness()
if sys.platform == "win32":      # настоящий масштаб экрана может быть любым: задаём нужный
    os.environ["MKGA_FAKE_SCREEN"] = f"2880x1800@{scale}"
else:
    os.environ["MKGA_FAKE_SCREEN"] = f"2880x1800@{scale}"
OUT.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp(prefix="mkga-design-"))
names = ("components", "versions", "bom", "agent", "automations", "materials", "visibility", "export")
write_bundle([ROOT / "mods" / m for m in names], tmp / "bundled",
             changelog=(ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), root=ROOT)
mods = tmp / "mods"
for m in names[:6]:              # шесть установлено, два нет
    shutil.copytree(ROOT / "mods" / m, mods / m, ignore=shutil.ignore_patterns("tests", "__pycache__"))
for mod, old, new in (("versions", "0.4.1", "0.4.0"), ("components", "0.21.18", "0.21.16")):
    manifest = mods / mod / "mkga-mod.json"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(f'"version": "{old}"', f'"version": "{new}"'),
                        encoding="utf-8")


def pump(root, n=25):
    for _ in range(n):
        root.update()
        time.sleep(0.03)


def grab(window, name):
    window.attributes("-topmost", True)
    window.lift()
    pump(window, 40)
    x, y = window.winfo_rootx(), window.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + window.winfo_width(), y + window.winfo_height())).save(OUT / f"{name}.png")
    print("shot", name)


def size(width, height):
    return f"{round(width * scale / 100)}x{round(height * scale / 100)}+0+0"


if only == "hub":
    app = browser.BrowserApp(registry="demo", mods_dir=mods, home_state={"pinned": ["components"], "view": "grid"},
                             theme_name=theme_name, tabs_path=tmp / "tabs.json", data_root=tmp / "data", fake_kompas=True,
                             launcher=lambda *a, **k: None, loader=lambda _s: [], start_watchdog=False,
                             bundled=load_bundled(tmp / "bundled")[0],
                             store=BackupStore(tmp / "backups", trash=lambda p: p.unlink()))
    app.start()
    win = app.main_window
    win.root.geometry(size(1280, 800))
    pump(win.root)
    app.update_release = SimpleNamespace(version="0.4.1", notes="", page_url="")
    app.refresh_home_pages() if hasattr(app, "refresh_home_pages") else win.refresh_home_pages()
    win.root.geometry(size(1280, 800))
    grab(win.root, "hub")
    os._exit(0)

from mkga_materials.ui import MaterialsWindow, Target  # noqa: E402

ctx = ModContext(mod_dir=ROOT / "mods" / "materials", data_dir=tmp / "mat", mod_id="materials")
ctx.data_dir.mkdir(parents=True, exist_ok=True)
MaterialsWindow.refresh_target = lambda self: None
mw = MaterialsWindow(ctx, palette=T.DARK if theme_name == "dark" else T.LIGHT)
mw.root.geometry(size(1080, 800))
pump(mw.root)
mw._show_target(Target("part", "Кронштейн.m3d", "Кронштейн.m3d", material="Сталь 10", mass_g=152.3,
                       volume_mm3=19400.0, areas={}))
for iid in mw.tree.get_children():
    if str(mw.tree.item(iid, "values")[0]).startswith("PETG (PolyLite"):
        mw.tree.selection_set(iid)
        mw.tree.see(iid)
        break
mw.root.geometry(size(1080, 800))
grab(mw.root, "materials")
os._exit(0)
