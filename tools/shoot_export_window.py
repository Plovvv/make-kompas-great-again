"""Снимки окна «Экспорт сборки» для docs/images на демонстрационных данных и фейковом КОМПАС.

    xvfb-run -a -s "-screen 0 2500x1700x24 -dpi 192" python tools/shoot_export_window.py light|dark <папка> 2440 1560

Нужны Tk и Pillow (инструмент разработки).
"""
import sys, time, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "mods" / "export"):
    sys.path.insert(0, str(p))
from PIL import ImageGrab
from mkga.core import constants as C
from mkga.runner import ModContext
from mkga.core.fake import make_fake_kompas, FakeDocument
from mkga.ui.theme import LIGHT, DARK
from mkga_export.ui import ExportWindow
theme, out, width, height = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp())
folder = tmp / "Станок"; folder.mkdir()
k = make_fake_kompas((25, 0, 5, 0))
def doc(name, kind, title, marking="", sheet=False, parts=()):
    path = folder / name
    d = FakeDocument(name, path); d.DocumentType = kind; d._app = k.app7
    top = d.TopPart; top.Name, top.Marking = title, marking; top.fake_bbox_mm = (0, 0, 0, 20, 10, 2)
    if sheet: top.SheetMetalBodies.Add()
    for child, count in parts:
        for _ in range(count): top.Parts.AddFromFile(str(child), True, False)
    d.SaveAs(str(path)); return path
P, A = C.ksDocumentPart, C.ksDocumentAssembly
plate = doc("plate.m3d", P, "Плита опорная", "СТ.001")
screw = doc("screw.m3d", P, "Винт M6 x 16")
cover = doc("cover.m3d", P, "Кожух", "СТ.002", sheet=True)
bracket = doc("bracket.m3d", P, "Кронштейн", "СТ.003", sheet=True)
sub = doc("sub.a3d", A, "Опора", "СТ.100", parts=[(bracket, 2), (screw, 4)])
top = doc("top.a3d", A, "Станок", "СТ.000", parts=[(plate, 1), (screw, 8), (cover, 1), (sub, 2)])
for name in ("СТ.000 СБ.cdw", "СТ.001 Плита опорная.cdw", "СТ.002 Кожух.cdw"):
    (folder / name).write_bytes(b"x")
k.app7.saved[next(key for key in k.app7.saved if key.endswith("plate.m3d"))].fake_embodiments = {
    "names": ["Деталь"] * 3, "current": 0, "markings": ["СТ.001", "СТ.001-01", "СТ.001-02"]}
ctx = ModContext(mod_dir=ROOT / "mods" / "export", data_dir=tmp / "data", mod_id="export")
ctx.data_dir.mkdir()
w = ExportWindow(ctx, palette=DARK if theme == "dark" else LIGHT)
w.root.geometry(f"{width}x{height}+0+0")
def pump(n=15):
    for _ in range(n): w.root.update(); time.sleep(0.04)
from mkga.core import export
w.assembly_var.set("D:\\Проекты\\Станок\\top.a3d")
w._on_listing(export.read_items(k, top))
w.folder_var.set("D:\\Проекты\\Станок\\Экспорт")
w.format_vars["dxf"].set(True); w._toggle_format("dxf")
w.set_execution(next(i for i, item in w._rows.items() if item.path == plate), "all")
w._queue.put(("kompas", "●  КОМПАС-3D v25.0.5.0 (полная)", "ok", (25, 0, 5, 0)))
pump()
def grab(name):
    pump()
    r = w.root
    ImageGrab.grab(bbox=(r.winfo_rootx(), r.winfo_rooty(), r.winfo_rootx()+r.winfo_width(), r.winfo_rooty()+r.winfo_height())).save(out / f"{name}-{theme}.png")
grab("export")
# список файлов (пути демонстрационные)
w.folder_var.set(str(tmp / "Экспорт")); w.preview()
for i in w.changes_tree.get_children():
    v = list(w.changes_tree.item(i, "values")); v[2] = v[2].replace(str(tmp / "Экспорт"), "D:\\Проекты\\Станок\\Экспорт"); w.changes_tree.item(i, values=v)
w.folder_var.set("D:\\Проекты\\Станок\\Экспорт")
grab("export-files")
w.close()
