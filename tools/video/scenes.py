"""Сцены ролика MKGA 0.4.0 (tools/video/SCENES.md). Запуск: python scenes.py NN [--rec].

Без --rec это репетиция (тот же сценарий, без записи, файлы с суффиксом _rehearsal в raw/_репетиции).
Экран 2880x1800 (200 %). Координаты сняты со скриншотов хаба в его обычном месте.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import win32con
import win32gui

import kview
import rec
from rec import Recorder

SCRATCH = os.environ.get("TEMP", ".")
HUB_TITLE = "MKGA"


def kompas():
    return rec.find("КОМПАС-3D", exe="KOMPAS")


def hub():
    return rec.find(HUB_TITLE, exe="MKGA")


def close_hub():
    h = hub()
    if h:
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        for _ in range(50):
            if not hub():
                break
            time.sleep(0.2)
        time.sleep(1)


def kompas_front():
    h = kompas()
    rec.front(h)
    if not win32gui.GetWindowPlacement(h)[1] == win32con.SW_SHOWMAXIMIZED:
        rec.maximize(h)
    return h


def show_model(r: Recorder, text: str, seconds: float = 4.0, spin=True, wheel=0, std_iso=False):
    """КОМПАС крупно: Z вверх (или стандартная изометрия), показать всё, вращение средней кнопкой."""
    h = kompas_front()
    r.window("kompas", h)
    view = kview.iso if std_iso else kview.zup2
    view()
    if wheel:
        rec.wheel(wheel, 1640, 1080)
    r.zoom(text, [800, 300, 2080, 1480])
    if spin:
        rec.sleep(0.8)
        cx, cy = 1800, 1050
        rec.move(cx - 150, cy, 0.4)
        rec.drag(cx - 150, cy, cx + 250, cy - 40, dur=seconds * 0.7, button="middle")
        rec.sleep(0.6)
        view()
        if wheel:
            rec.wheel(wheel, 1640, 1080)
    rec.sleep(1.0)


TILE_COLORS = {"components": (15, 123, 108), "agent": (109, 40, 217), "bom": (29, 78, 216),
               "versions": (194, 65, 12)}
TILE_NAMES = {"components": "Каталог комплектующих", "agent": "ИИ-агент", "bom": "Ведомость и раскрой",
              "versions": "GitCAD"}


def tile_pos(mod, y=468):
    """Плитки на «Главной» идут по давности запуска: ищем плитку по цвету значка."""
    from PIL import ImageGrab
    im = ImageGrab.grab(all_screens=True)
    want = TILE_COLORS[mod]
    for yy in (y, y + 40, y + 80):
        for x in range(240, 2650, 3):
            c = im.getpixel((x, yy))
            if all(abs(c[i] - want[i]) < 12 for i in range(3)):
                return x + 200, 520
    raise RuntimeError(f"плитка {mod} не найдена")


def tab_pos(mod):
    """Вкладка хаба по цвету её значка в строке вкладок."""
    from PIL import ImageGrab
    im = ImageGrab.grab(all_screens=True)
    want = TILE_COLORS[mod]
    for yy in range(200, 228, 3):
        for x in range(280, 2650, 2):
            c = im.getpixel((x, yy))
            if all(abs(c[i] - want[i]) < 14 for i in range(3)):
                return x + 90, 212
    raise RuntimeError(f"вкладка {mod} не найдена")


def go_tab(r: Recorder, mod, pause=1.8):
    x, y = tab_pos(mod)
    r.click(f"вкладка «{TILE_NAMES[mod]}»", x, y)
    rec.sleep(pause)


def restart_hub_home():
    """Хаб заново с одной «Главной» (hub-tabs.json из _stage копирует PowerShell: здесь только запуск)."""
    import subprocess
    subprocess.Popen([os.environ.get("MKGA_EXE", str(Path.home() / "Project/Kompas/MKGA/build/dist-main/MKGA/MKGA.exe"))])
    h = rec.find(HUB_TITLE, exe="MKGA", timeout=30)
    rec.sleep(3)
    return h


def open_tile(r: Recorder, mod):
    r.click("«Главная» (домик)", 256, 214)
    rec.sleep(1.0)
    x, y = tile_pos(mod)
    r.click(f"открываю «{TILE_NAMES[mod]}» вкладкой", x, y)
    rec.sleep(2.5)


# --- сцены ---------------------------------------------------------------------------------------------

def scene01(r: Recorder):
    """Запуск из меню КОМПАС."""
    kh = kompas_front()
    r.window("kompas", kh)
    rec.move(1300, 900, 0.3)
    rec.sleep(1.5)
    r.zoom("КОМПАС открыт, меню «Приложения»", [1400, 0, 1300, 160])
    r.click("открываю меню «Приложения»", 1556, 38)
    rec.sleep(1.0)
    rec.move(1590, 600, 0.6)
    rec.move(1600, 1106, 0.6)
    r.zoom("«Утилиты» → «MKGA»", [1450, 1000, 1400, 300])
    rec.sleep(1.0)
    rec.move(2150, 1106, 0.5)
    rec.sleep(0.4)
    r.click("щелчок «MKGA»: один пункт MKGA в меню КОМПАС", 2260, 1104)
    h = hub() or rec.find(HUB_TITLE, exe="MKGA", timeout=30)
    rec.sleep(2.5)
    r.window("hub", h)
    r.zoom("открылся хаб MKGA, «Главная» с плитками модов", [212, 114, 2482, 600])
    rec.sleep(1.0)
    for i, x in enumerate((480, 966, 1450, 1940)):
        rec.move(x, 520, 0.5)
        r.ev(f"наведение на плитку мода {i + 1} из 4 (ИИ-агент, Ведомость, Каталог, GitCAD)")
        rec.sleep(0.9)
    rec.move(1300, 1200, 0.6)
    rec.sleep(2.0)


def scene02(r: Recorder):
    """Хаб со вкладками, тема, обновления. Начало: хаб открыт, только «Главная»."""
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.move(1300, 1100, 0.3)
    rec.sleep(1.5)
    r.zoom("«Главная»: плитки модов", [212, 114, 2482, 600])
    for mod in ("components", "agent", "bom", "versions"):
        open_tile(r, mod)
    r.zoom("все моды во вкладках одного окна", [212, 160, 2000, 110])
    rec.sleep(1.0)
    for mod in ("components", "agent", "bom", "versions", "components"):
        go_tab(r, mod)
    r.click("«Главная» (домик)", 256, 214)
    rec.sleep(1.2)
    r.click("«Настройки»", 1288, 1504)
    rec.sleep(2.0)
    r.zoom("Настройки: тема", [212, 400, 1000, 200])
    r.click("тема «тёмная» (без перезапуска)", 948, 520)
    rec.sleep(2.5)
    go_tab(r, "components", 2.2)
    r.ev("каталог в тёмной теме")
    go_tab(r, "versions", 2.0)
    r.ev("GitCAD в тёмной теме")
    # вкладка «Настройки» без значка: она последняя, рядом с «+»
    x = settings_tab_x()
    r.click("вкладка «Настройки»", x, 212)
    rec.sleep(1.5)
    r.click("тема «светлая»", 676, 520)
    rec.sleep(2.0)
    r.zoom("Обновления: проверка", [212, 1020, 1200, 260])
    r.click("«Проверить обновления»", 456, 1192)
    rec.sleep(3.0)
    r.zoom("«Обновлений нет»: установлена 0.4.0 Beta (обновления хаб ищет сам)", [212, 1080, 1200, 600])
    rec.sleep(2.0)


def settings_tab_x():
    """Вкладка «Настройки» открыта последней: слева от «+». Ищем «+» по тёмным пикселям в конце строки."""
    xs = [tab_pos(m)[0] for m in ("components", "agent", "bom", "versions")]
    return max(xs) + 270


LEAF_Y = [676, 740, 804, 868, 932]


def catalog_search(r: Recorder, q, leaf, label):
    r.click("поиск по каталогу", 524, 460)
    rec.key("ctrl+a")
    rec.type_text(q, cps=9)
    r.ev(f"ввожу «{q}»")
    rec.sleep(1.2)
    r.click(f"выбираю «{label}»", 420, LEAF_Y[leaf])
    rec.sleep(1.5)


def set_combo(r: Recorder, x, y, value, label):
    r.click(label, x, y)
    rec.key("ctrl+a")
    rec.type_text(value, cps=8)
    rec.key("enter")
    rec.sleep(1.2)


CAT_DIR = str(Path.home() / r"Documents\MKGA-Demo\0.4.0\Каталог")


def create_and_wait(r: Recorder, timeout=60, folder=CAT_DIR):
    """«Создать деталь» и ждать новый .m3d в демо-папке (COM во время построения не опрашиваем)."""
    import os
    t0 = time.time()
    r.click("«Создать деталь»", 1842, 1580)
    new = None
    while time.time() - t0 < timeout:
        for f in os.listdir(folder):
            p = os.path.join(folder, f)
            if f.lower().endswith(".m3d") and os.path.getmtime(p) >= t0 - 1:
                new = f
        if new:
            break
        time.sleep(0.3)
    rec.sleep(2.5)
    r.ev("деталь создана и открыта в КОМПАС" + (f": {new}" if new else " (не дождался)"))
    return new


def back_to_hub(r: Recorder):
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.sleep(0.8)


def scene05(r: Recorder):
    """Каталог: стандартная деталь DIN 912 M5x12. Начало: хаб, вкладка «Каталог»."""
    h = hub()
    rec.front(h)
    go_tab(r, "components", 1.5)
    r.zoom("каталог комплектующих: 130+ стандартов и изделий", [212, 114, 2482, 1536])
    catalog_search(r, "912", 1, "DIN 912 · Винт")
    set_combo(r, 1084, 720, "M5", "типоразмер M5")
    set_combo(r, 1480, 720, "12", "длина 12 мм")
    r.zoom("чертёж с размерами обновился: d 5, l 12, dk 8,5", [1760, 340, 920, 780])
    rec.move(2100, 760, 0.6)
    rec.sleep(2.0)
    r.zoom("имя файла и наименование по стандарту, раздел «Стандартные изделия»", [240, 1150, 2440, 220])
    rec.move(900, 1208, 0.6)
    rec.sleep(1.2)
    rec.move(2200, 1334, 0.6)
    rec.sleep(1.5)
    create_and_wait(r)
    show_model(r, "винт DIN 912 M5x12 с условным изображением резьбы, имя в дереве", 4.0)
    r.zoom("дерево: наименование, эскизы, вращение, резьба", [40, 280, 760, 520])
    rec.move(400, 330, 0.6)
    rec.sleep(2.0)
    back_to_hub(r)
    r.zoom("«Создание детали: готово»", [212, 1520, 1400, 120])
    rec.sleep(1.5)


SERIES = [  # запрос, строка результата, подпись, вид
    ("GT2", 0, "Шкив GT2", {}),
    ("подшипник", 0, "Подшипник ISO 15", {}),
    ("HGH", 0, "Каретка HIWIN HGH", {}),
    ("кулачк", 1, "Муфта кулачковая KTR ROTEX GS", {"wheel": 4}),
    ("KQ2L", 0, "Пневмофитинг SMC KQ2L", {}),
    ("профиль", 4, "Профиль серия 40 (паз 10)", {"std_iso": True}),
]


def scene06(r: Recorder):
    """Каталог: быстрая серия настоящих изделий. Начало: хаб, вкладка «Каталог»."""
    h = hub()
    rec.front(h)
    go_tab(r, "components", 1.0)
    for q, leaf, label, view in SERIES:
        catalog_search(r, q, leaf, label)
        if q == "профиль":
            set_combo(r, 1480, 720, "750", "профиль любой длины: 750 мм")
        r.zoom(f"{label}: чертёж и параметры", [240, 340, 2440, 780])
        rec.sleep(1.0)
        create_and_wait(r)
        show_model(r, f"{label} в КОМПАС", 2.5, **view)
        back_to_hub(r)
    rec.sleep(1.0)


# --- наборы крепежа (окно «Новый набор» в координатах экрана, хаб на обычном месте) ---

SET_NAME = "М5 в паз 10: винт, шайба, т-гайка"


def pick(x, y, n, label=None, r=None):
    """Выпадающий список только для чтения: открыть, наверх, n раз вниз, Enter."""
    if r is not None and label:
        r.click(label, x, y)
    else:
        rec.click(x, y)
    rec.sleep(0.5)
    for _ in range(40):
        rec.key("up", pause=0.0)
    for _ in range(n):
        rec.key("down", pause=0.0)
        rec.sleep(0.12)
    rec.sleep(0.4)
    rec.key("enter")
    rec.sleep(0.8)


def set_search(r, q, row, label):
    r.click("поиск детали каталога", 1016, 466)
    rec.key("ctrl+a")
    rec.type_text(q, cps=10)
    rec.sleep(1.0)
    r.click(f"выбираю «{label}»", 460, 552 + 64 * row)
    rec.sleep(0.8)


def _ys():
    y = rec.locate_y("tpl/size_label.png", 384, 600, 900)
    return y or 768


def scene08(r):
    """Свой набор: редактор «Новый набор». Начало: вкладка «Каталог», режим «Наборы крепежа»."""
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.sleep(1.0)
    r.click("«Новый набор…»", 1232, 462)
    rec.sleep(1.5)
    d = rec.find("Новый набор", exe="MKGA", timeout=10)
    r.window("set_editor", d)
    r.zoom("редактор набора: детали из каталога и схема «Как будет выглядеть»", [333, 142, 2266, 1598])
    r.click("название набора", 1016, 330)
    rec.type_text(SET_NAME, cps=16)
    rec.sleep(0.6)
    set_search(r, "т-гайка", 1, "Т-гайка (для паза 6, 8, 10)")
    y = _ys()
    pick(684, y, 7, "типоразмер M5 паз 10", r)
    r.click("«Добавить»: т-гайка", 959, y)
    rec.sleep(1.2)
    r.zoom("схема появилась сразу", [1700, 230, 880, 300])
    set_search(r, "125", 0, "Шайба DIN 125 A")
    y = _ys()
    pick(684, y, 5, "типоразмер M5", r)
    r.click("«Добавить»: шайба", 959, y)
    rec.sleep(1.2)
    set_search(r, "912", 1, "Винт DIN 912")
    y = _ys()
    pick(684, y, 5, "типоразмер M5", r)
    y = _ys()
    pick(1094, y, 5, "длина 20 мм", r)
    r.click("«Добавить»: винт", 1354, y)
    rec.sleep(1.5)
    r.zoom("стопка: винт, шайба, т-гайка; схема в масштабе", [333, 820, 2266, 600])
    # шайба ложится на плоскость (верх плиты), т-гайка под стенкой профиля: зазор 12 = плита 8 + стенка 4
    y = _ys()
    r.click("выбираю шайбу в стопке", 460, y + 194)
    rec.sleep(0.6)
    yb = rec.locate_y("tpl/seat_btn.png", 1110, 950, 1350) or 1104
    r.click("«Эта на плоскости»: шайба ляжет на верх плиты", 1212, yb)
    rec.sleep(1.5)
    y = _ys()
    r.click("выбираю т-гайку в стопке", 460, y + 258)
    rec.sleep(0.6)
    yg = rec.locate_y("tpl/gap_label.png", 384, 1050, 1450) or 1204
    r.click("поле зазора", 932, yg)
    rec.key("ctrl+a")
    rec.type_text("12", cps=6)
    r.click("«Задать»: зазор 12 мм (плита 8 + стенка профиля 4)", 1166, yg)
    rec.sleep(2.0)
    r.zoom("схема поменялась сразу: шайба на плоскости, т-гайка под стенкой, зазор 12 мм", [1700, 230, 880, 700])
    rec.move(2100, 500, 0.8)
    rec.sleep(2.5)
    r.click("«Сохранить»", 524, 1644)
    rec.sleep(2.0)
    r.zoom("набор сохранён и выбран: схема «Как ляжет набор»", [212, 330, 2482, 900])
    rec.sleep(2.5)


HOLES = [(1308, 837), (1659, 1011)]   # отверстия М5 плиты двигателя на экране (вид после zoom_motor)
TOPF = (1560, 870)


def zoom_motor():
    """КОМПАС на весь экран, сборка рамы, вид Z вверх и приближение к плите двигателя."""
    k = kompas_front()
    kview.activate("Рама станка.a3d")
    kview.zup2()
    rec.sleep(0.8)
    rec.wheel(6, 1470, 954)
    rec.sleep(0.8)
    return k


def scene07(r):
    """Наборы крепежа: выделить отверстия плиты двигателя, «Поставить в выделенное». Начало: zoom_motor()."""
    k = kompas()
    r.window("kompas", k)
    rec.move(1900, 600, 0.4)
    rec.sleep(1.5)
    r.zoom("сборка рамы: плита двигателя на профиле, два отверстия под М5", [900, 600, 1100, 650])
    rec.move(*HOLES[0], 0.7)
    rec.sleep(0.8)
    r.ev("отверстие 1 (щелчок)", click_px=list(HOLES[0]))
    rec.move(*HOLES[1], 0.7)
    rec.sleep(0.8)
    r.ev("отверстие 2 (Ctrl + щелчок)", click_px=list(HOLES[1]))
    rec.move(*TOPF, 0.6)
    rec.sleep(0.5)
    print(kview.select_motor_holes())
    r.ev("Ctrl + щелчок по верху плиты: выделены 2 отверстия и плоскость", click_px=list(TOPF))
    r.zoom("выделение подсвечено в КОМПАС", [900, 600, 1100, 650])
    rec.sleep(2.0)
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.sleep(2.0)
    r.zoom("режим «Наборы крепежа»: набор «винт + шайба + т-гайка», статус выделения", [240, 340, 1700, 760])
    rec.move(1100, 770, 0.6)
    rec.sleep(1.5)
    r.zoom("схема «Как ляжет набор»", [1900, 340, 760, 700])
    rec.move(2200, 650, 0.6)
    rec.sleep(2.0)
    before = kview.part_count()
    r.click("«Поставить в выделенное»", 498, 848)
    t = time.time()
    rec.sleep(3.0)
    r.zoom("журнал расстановки", [240, 1370, 2420, 140])
    while time.time() - t < 120:
        try:
            if kview.part_count() >= before + 6:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.0)
    rec.sleep(2.0)
    r.ev(f"крепёж поставлен: компонентов было {before}, стало {kview.part_count()}")
    rec.front(k)
    r.window("kompas", k)
    rec.sleep(2.0)
    r.zoom("винт, шайба и т-гайка встали в оба отверстия", [900, 600, 1100, 650])
    kview.unselect()
    rec.sleep(1.5)
    cx, cy = 1600, 1000
    rec.move(cx - 150, cy, 0.4)
    r.ev("поворот вокруг плиты: винты с шайбами сидят в отверстиях", zoom_px=[900, 600, 1100, 650])
    rec.drag(cx - 150, cy, cx + 200, cy - 30, dur=3.0, button="middle")
    rec.sleep(1.5)
    zoom_motor()
    rec.sleep(1.5)


def scene09(r):
    """Откат: «Отменить последнюю расстановку», затем «История изменений» → отменить создание детали.
    Начало: zoom_motor() после сцены 07 (крепёж стоит), хаб на вкладке каталога в режиме наборов."""
    k = kompas()
    r.window("kompas", k)
    rec.sleep(2.0)
    r.zoom("крепёж стоит в отверстиях плиты", [900, 600, 1100, 650])
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.sleep(1.5)
    rec.move(999, 846, 0.7)
    rec.sleep(0.8)
    before = kview.part_count()
    r.click("«Отменить последнюю расстановку»", 999, 846)
    t = time.time()
    while time.time() - t < 60:
        try:
            if kview.part_count() <= before - 6:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)
    rec.sleep(1.5)
    r.ev(f"расстановка отменена: компонентов было {before}, стало {kview.part_count()}")
    rec.front(k)
    r.window("kompas", k)
    rec.sleep(1.0)
    r.zoom("плита снова без крепежа: всё вернулось как было", [900, 600, 1100, 650])
    rec.sleep(3.0)
    rec.front(h)
    r.window("hub", h)
    rec.sleep(1.0)
    r.click("домой", 256, 214)
    rec.sleep(1.5)
    r.click("«История изменений»", 711, 1491)
    rec.sleep(2.0)
    r.zoom("история: каждая операция мода над файлами, всё можно отменить", [230, 240, 1350, 1200])
    rec.sleep(1.5)
    r.click("запись «Создать деталь Профиль 40x40 - 750»", 600, 687)
    rec.sleep(2.0)
    r.zoom("справа: какие файлы изменила операция", [1630, 380, 1020, 520])
    rec.sleep(1.5)
    r.click("«Отменить выбранное»", 450, 1503)
    rec.sleep(2.0)
    r.zoom("подтверждение: что именно вернётся (созданный файл уйдёт в корзину)", [1000, 690, 900, 520])
    rec.sleep(2.5)
    r.click("«Да»", 1590, 1152)
    rec.sleep(3.0)
    r.zoom("операция отменена, состояние записи изменилось", [230, 380, 2420, 1150])
    rec.sleep(2.0)


def scene09b(r, row_y=753):
    """Только история: открыть, выбрать запись, «Отменить выбранное», «Да», «Обновить» (хаб 0.4.0 сам
    строку не обновляет), снова выбрать запись: «Откачено». Начало: хаб на главной, вкладка истории закрыта."""
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.sleep(1.5)
    r.click("«История изменений»", 711, 1491)
    rec.sleep(2.0)
    r.zoom("история: каждая операция мода над файлами, всё можно отменить", [230, 240, 1350, 1200])
    rec.sleep(1.5)
    r.click("запись «Создать деталь ...»", 600, row_y)
    rec.sleep(2.0)
    r.zoom("справа: какие файлы изменила операция", [1630, 380, 1020, 520])
    rec.sleep(1.5)
    r.click("«Отменить выбранное»", 450, 1503)
    rec.sleep(2.0)
    r.zoom("подтверждение: что именно вернётся (созданный файл уйдёт в корзину)", [1000, 690, 900, 520])
    rec.sleep(2.5)
    r.click("«Да»", 1590, 1152)
    rec.sleep(2.5)
    r.click("«Обновить»", 822, 1503)
    rec.sleep(1.5)
    r.click("снова та же запись", 600, row_y)
    rec.sleep(1.5)
    r.zoom("состояние «Откачено»: файл в корзине, его можно вернуть", [230, 380, 2420, 900])
    rec.sleep(3.0)


def prep10():
    """Без записи: снова поставить крепёж в плиту двигателя, чтобы он попал в ведомость."""
    k = kompas()
    kview.activate("Рама станка.a3d")
    print(kview.select_motor_holes())
    h = hub()
    rec.front(h)
    rec.sleep(0.8)
    rec.click(531, 213)
    rec.sleep(1.5)
    rec.click(498, 848)
    for _ in range(120):
        time.sleep(1)
        try:
            if kview.part_count() >= 24:
                break
        except Exception:  # noqa: BLE001
            pass
    print(kview.part_count())
    kview.unselect()


XLSX = str(Path.home() / r"Documents\MKGA-Demo\0.4.0\Ведомость рамы.xlsx")


def scene10(r):
    """Ведомость и раскрой: активная сборка, собрать, вкладки, раскрой, Excel, открыть в Excel.
    Начало: prep10 (крепёж стоит), хаб на вкладке «Ведомость и раскрой», развёрнут."""
    import os
    h = hub()
    rec.front(h)
    r.window("hub", h)
    rec.sleep(1.5)
    r.zoom("вкладка «Ведомость и раскрой»", [0, 120, 2880, 1680])
    r.click("«Активный документ»: берём открытую сборку рамы", 222, 546)
    rec.sleep(1.2)
    r.click("«Собрать ведомость»", 1704, 1731)
    t = time.time()
    rec.sleep(6.0)
    r.zoom("покупные и стандартные: каретки, т-гайки, шайбы, винты, с массой и количеством", [720, 280, 2140, 400])
    rec.sleep(2.5)
    r.click("вкладка «Профиль»", 1134, 321)
    rec.sleep(1.0)
    r.zoom("профиль: длины, количество, сумма; рельс по габариту помечен «проверьте»", [720, 280, 2140, 600])
    rec.sleep(3.0)
    r.click("вкладка «Раскрой»", 1260, 321)
    rec.sleep(0.8)
    r.click("«Рассчитать раскрой»", 2118, 1731)
    rec.sleep(4.0)
    r.zoom("раскрой хлыстов 6000 мм: что из какого хлыста резать и остаток", [720, 280, 2140, 400])
    rec.sleep(3.0)
    r.click("«Excel...»", 2724, 1731)
    rec.sleep(2.0)
    r.ev("окно сохранения (папка демонстрации)", hide_px=[0, 230, 330, 450])
    rec.click(800, 693)
    rec.key("ctrl+a")
    rec.type_text("Ведомость рамы", 12)
    rec.sleep(0.8)
    rec.key("enter")
    rec.sleep(2.0)
    r.zoom("MKGA подтверждает запись файла", [1000, 720, 900, 450])
    rec.sleep(2.0)
    r.click("«Да»", 1596, 1122)
    rec.sleep(3.0)
    os.startfile(XLSX)
    x = None
    for _ in range(30):
        time.sleep(0.5)
        w = rec.windows("Ведомость рамы", "excel")
        if w:
            x = w[0][0]
            break
    rec.sleep(4.0)
    rec.maximize(x)
    rec.front(x)
    r.window("excel", x)
    rec.sleep(1.5)
    _autofit()
    rec.click(120, 520)
    r.ev("ведомость в Excel: лист «Покупные и стандартные»", hide_px=[2480, 20, 120, 60])
    r.zoom("три листа: покупные, профиль, раскрой", [0, 380, 1500, 400])
    rec.sleep(3.5)
    r.click("лист «Профиль»", 681, 1725)
    rec.sleep(3.0)
    r.click("лист «Раскрой»", 846, 1725)
    rec.sleep(3.5)


def _autofit():
    """Ширина столбцов в открытой книге (только в памяти Excel, файл не сохраняется)."""
    import win32com.client
    xl = win32com.client.GetActiveObject("Excel.Application")
    wb = xl.ActiveWorkbook
    for ws in wb.Worksheets:
        ws.UsedRange.Columns.AutoFit()
    wb.Saved = True


def close_excel():
    import win32com.client
    xl = win32com.client.GetActiveObject("Excel.Application")
    for wb in list(xl.Workbooks):
        wb.Close(False)
    if xl.Workbooks.Count == 0:
        xl.Quit()


SCENES = {"01": ("01-menu-kompas", scene01), "02": ("02-hub-tabs", scene02), "05": ("05-catalog-din912", scene05),
          "06": ("06-catalog-series", scene06)}


def main():
    if sys.argv[1] == "act":
        from live import LiveR
        fn = globals()[sys.argv[2]]
        args = [int(a) if a.lstrip("-").isdigit() else a for a in sys.argv[3:]]
        fn(*args) if sys.argv[2].startswith("prep") else fn(LiveR(), *args)
        return
    num = sys.argv[1]
    record = "--rec" in sys.argv
    name, fn = SCENES[num]
    if record:
        r = Recorder(name)
    else:
        r = Recorder(name + "_rehearsal", folder=rec.OUT / "raw" / "_репетиции", record="--rec-rehearsal" in sys.argv)
    r.start()
    try:
        fn(r)
    except Exception as e:  # noqa: BLE001
        r.notes.append(f"ошибка сцены: {e!r}")
        raise
    finally:
        r.stop()


if __name__ == "__main__":
    main()
