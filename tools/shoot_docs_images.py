"""Снимки окон для README (docs/images): хаб, каталог, окно набора, ведомость, на демонстрационных данных и фейковом КОМПАС.

    xvfb-run -a -s "-screen 0 1700x1100x24" python tools/shoot_docs_images.py light|dark <папка>

Нужны Tk и Pillow (инструмент разработки). Нужны размер экрана не меньше 1600x1000. Результат скопировать в docs/images/
как <имя>-light.png и <имя>-dark.png (versions пока снимается руками; агент: tools/shoot_agent_readme.py).
"""
import sys, time, shutil, tempfile, gc, os
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/"tests")); sys.path.insert(0, str(ROOT/"mods"/"bom"))
os.environ["MKGA_NO_UPDATE_CHECK"] = "1"
from PIL import ImageGrab
from mkga.ui import browser
from mkga.core.safe_io import BackupStore
theme = sys.argv[1]; OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp(prefix="mkga-shots-")); mods = tmp/"mods"
for m in ("components", "versions", "agent", "bom"):
    shutil.copytree(ROOT/"mods"/m, mods/m, ignore=shutil.ignore_patterns("tests", "__pycache__"))
from mkga.bundled import load_bundled, write_bundle
write_bundle([ROOT/"mods"/m for m in ("components", "versions", "agent", "bom", "automations", "materials", "visibility", "export", "explorer", "oldversion")],
             tmp/"bundled", changelog=(ROOT/"CHANGELOG.md").read_text(encoding="utf-8"), root=ROOT)
manifest = mods/"versions"/"mkga-mod.json"                 # на главной виден мод с обновлением
manifest.write_text(manifest.read_text(encoding="utf-8").replace('"version": "0.4.4"', '"version": "0.4.0"'), encoding="utf-8")
app = browser.BrowserApp(registry="demo", mods_dir=mods, home_state={"pinned": ["components"]}, theme_name=theme, tabs_path=tmp/"tabs.json", data_root=tmp/"data",
    fake_kompas=True, launcher=lambda *a, **k: None, loader=lambda _s: [], start_watchdog=False, bundled=load_bundled(tmp/"bundled")[0],
    store=BackupStore(tmp/"backups", trash=lambda p: p.unlink()))
app.start(); win = app.main_window; root = win.root
root.geometry("1600x1000+0+0")
def pump(n=20):
    for _ in range(n): root.update(); time.sleep(0.05)
def grab(w, name):
    pump(); time.sleep(0.4); root.update()
    x, y = w.winfo_rootx(), w.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x+w.winfo_width(), y+w.winfo_height())).save(OUT/f"{name}.png"); print("shot", name)
def find(cls): return next(o for o in gc.get_objects() if type(o).__name__ == cls)
pump(); grab(root, "hub")
win.open_mod("components"); pump(40)
cw = find("ComponentsWindow")
cw.search_var.set("DIN 912"); cw._fill_tree(); pump()
def walk(i=""):
    for c in cw.tree.get_children(i):
        yield c; yield from walk(c)
for iid in walk():
    if cw.tree.item(iid, "text").startswith("DIN 912  ·"):
        p = cw.tree.parent(iid)
        while p: cw.tree.item(p, open=True); p = cw.tree.parent(p)
        cw.tree.selection_set(iid); cw._on_tree_select(); break
pump(40); grab(root, "components")
cw.folder_var.set(str(tmp/"parts")); cw._toggle_sets(); pump()
from mkga_components import sets as S
tset = S.FastenerSet("Профиль 30: винт + шайба + т-гайка", (S.FastenerItem("t-nut-profile", "M5 паз 6", None, 5.0), S.FastenerItem("din-125-a", "M5"), S.FastenerItem("din-912", "M5", 16.0)), seat=1)
cw._fastener_sets.insert(0, tset); cw.set_name_var.set(tset.name); cw._refresh_sets(); pump(); cw._stop_selection_poll()
cw._on_sets_status("Сейчас выделено: 2 отверстия ✓, плоскость ✓ — можно ставить", True); grab(root, "sets")
try:
    cw._selected_set = tset; cw._open_set_editor(True); pump(30); top = cw._ed_top; top.geometry("+40+40"); grab(top, "set-editor"); top.destroy(); pump()
except Exception as e: print("editor", repr(e))
win.open_mod("versions"); pump(40); grab(root, "versions")
win.open_mod("agent"); pump(40); grab(root, "agent")
from tests.test_bom import save_part, save_assembly
from mkga.core.fake import make_fake_kompas
from mkga_bom import collect
from mkga_bom.collect import collect_assembly, cut_groups
folder = tmp/"Проекты"/"Станок"; folder.mkdir(parents=True)
k = make_fake_kompas((25, 0, 5, 0)); secs = {}
def part(fn, title, sec, **kw):
    p = save_part(k, folder, fn, title=title, section=sec, **kw); secs[str(p.resolve())] = sec; return p
AL = "AlMgSi 6060 T6 (алюминиевый сплав)"
P = lambda n, L, m: part(f"Профиль 30х30 - {L}.m3d", f"Профиль алюминиевый конструкционный (паз 8) 30х30, длина {L} мм", 30, material=AL, length=L, mass_g=m)
p1000, p600, p400 = P(0, 1000, 850), P(0, 600, 510), P(0, 400, 340)
scr = part("Винт DIN 912 - M6 x 16.m3d", "Винт с цилиндрической головкой DIN 912 - M6 x 16", 25, length=16, mass_g=6)
wsh = part("Шайба DIN 125 A - M6.m3d", "Шайба DIN 125 A - M6", 25, length=1.6, mass_g=1.1)
tn = part("Гайка Т-образная - M6 паз 8.m3d", "Гайка (Т-образная) - M6 паз 8", 30, length=6, mass_g=4)
ang = part("Уголок 30.m3d", "Уголок соединительный 30х30", 30, material=AL, length=28, mass_g=25)
brg = part("Подшипник KFL08.m3d", "Подшипник фланцевый KFL08", 30, length=27, mass_g=180)
frame = save_assembly(k, folder, "Рама.a3d", "Рама", [(p1000, 4), (p600, 4), (p400, 4), (ang, 8), (scr, 16), (wsh, 16), (tn, 16)])
top_a = save_assembly(k, folder, "Станок.a3d", "Станок", [(frame, 1), (p600, 2), (brg, 2), (scr, 8), (wsh, 8), (tn, 8)])
with mock.patch.object(collect.inspect3d, "_spec_section", side_effect=lambda d: secs.get(str(Path(getattr(d, "Path", "")).resolve()))):
    bom = collect_assembly(k, top_a, data_dir=tmp/"bomdata")
win.open_mod("bom"); pump(40); bw = find("BomWindow"); bw.assembly_var.set(str(top_a)); bw._on_collected(bom); pump()
vals = bw._cut_values()
if vals:
    b, mapping = vals; bw._on_cut(cut_groups(b.profiles, mapping)); bw.notebook.select(2); pump()
grab(root, "bom")
app.close()
# «Показать только выбранное»: своё маленькое окно (для крупного снимка: MKGA_FAKE_SCREEN=2880x1800@200)
sys.path.insert(0, str(ROOT/"mods"/"visibility"))
from tests.test_visibility import assembly
from mkga.runner import ModContext
from mkga.ui.theme import LIGHT, DARK
from mkga_visibility.ui import VisibilityWindow
asm = tmp/"узел"; asm.mkdir()
k, doc, items = assembly(asm, ["Плита"] + [f"Болт{i}" for i in range(46)] + ["Корпус", "Крышка", "Вал", "Фланец", "Шкив"])
doc.Name = "Узел привода.a3d"
ctx = ModContext(mod_dir=ROOT/"mods"/"visibility", data_dir=tmp/"visibility", connect=lambda: k, mod_id="visibility")
vw = VisibilityWindow(ctx, palette=DARK if theme == "dark" else LIGHT); vw.fit_min_size(); root = vw.root
def settle():
    for _ in range(20): root.update(); time.sleep(0.05)
doc.select_objects(items[5]); vw.poll(); settle(); vw.hide_button.invoke(); settle()
doc.select_objects(*items[47:51]); vw.poll(); settle()
grab(root, "visibility"); vw.close()

# «Свои материалы»: вкладка хаба с кнопкой «Открыть поверх КОМПАС» и своё маленькое окно
from mkga.ui import overlay as overlay_ui
sys.path.insert(0, str(ROOT/"mods"/"materials"))
from mkga_materials import ui as materials_ui

materials_ui.MaterialsWindow.refresh_target = lambda self: None        # КОМПАС здесь нет
demo = materials_ui.Target("part", "Кронштейн.m3d", "Кронштейн.m3d", material="Сталь 10", mass_g=412.0,
                           volume_mm3=52500.0)
def fill(win_):
    win_._show_target(demo); win_._select("PETG (PolyLite PETG)")

shutil.copytree(ROOT/"mods"/"materials", mods/"materials", ignore=shutil.ignore_patterns("__pycache__"))
app = browser.BrowserApp(registry="demo", mods_dir=mods, theme_name=theme, tabs_path=tmp/"tabs2.json",
    data_root=tmp/"data", fake_kompas=True, launcher=lambda *a, **k: None, loader=lambda _s: [], start_watchdog=False,
    bundled=[], store=BackupStore(tmp/"backups2", trash=lambda p: p.unlink()))
app.start(); win = app.main_window; root = win.root
root.geometry("1400x900+0+0")
from mkga import overlay as mod_overlay
mod_overlay.remember_mode(tmp/"data"/"materials", mod_overlay.TAB)
tab = win.open_mod("materials"); pump(20); fill(win._tab_mods[tab.id]); pump(); grab(root, "materials")
app.close()
ctx = ModContext(mod_dir=ROOT/"mods"/"materials", data_dir=tmp/"materials", mod_id="materials")
mw = materials_ui.MaterialsWindow(ctx, palette=DARK if theme == "dark" else LIGHT)
mw.overlay = overlay_ui.Overlay(mw, serve=False); mw.fit_min_size(); root = mw.root; root.geometry("+40+10")
pump(); fill(mw); pump(); grab(root, "materials-window")
mw.close()
