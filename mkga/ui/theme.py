"""Единый стиль окон MKGA (docs/UI_STYLE.md): современная плоская тема со скруглениями.

Без внешних зависимостей: на основе ttk-темы `clam`. Все скругления, поля, галочки, полосы
прокрутки рисуются при запуске растеризатором mkga.ui.raster ПОД ТЕКУЩИЙ МАСШТАБ ЭКРАНА, поэтому
вид одинаково чёткий на 100%, 150% и 200% (в отличие от готовых тем с фиксированными PNG).

    enable_dpi_awareness()                 # ДО создания tk.Tk()
    root = tk.Tk()
    theme = apply_theme(root)              # LIGHT по умолчанию; apply_theme(root, DARK)
    ttk.Frame(root, style="Card.TFrame")   # карточка; внутри используйте Card.TLabel и т.п.

Все размеры в пикселях передавайте через theme.px(): Tk не масштабирует пиксели сам.

Стили: TButton (обычная), Primary.TButton (главное действие), Ghost.TButton (без рамки), TEntry,
TCombobox, TCheckbutton, TRadiobutton, TProgressbar, Treeview, Vertical/Horizontal.TScrollbar,
Card.TFrame (+ Card.TLabel, Card.Muted.TLabel, Card.TCheckbutton, Card.TRadiobutton),
Title.TLabel, Heading.TLabel, Muted.TLabel, PillOk/PillError/PillMuted.TLabel (плашки статуса).
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import font, ttk
from typing import Callable

from . import design as designs
from . import keys, raster, vector


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str            # фон окна
    surface: str       # фон карточек и полей
    border: str
    border_strong: str
    text: str
    muted: str
    accent: str
    accent_hover: str
    accent_press: str
    accent_soft: str   # выделение строк, наведение на «призрачные» кнопки
    on_accent: str
    ok: str
    ok_soft: str
    error: str
    error_soft: str
    warn: str          # «сделано не всё»
    warn_soft: str
    disabled_bg: str
    disabled_text: str
    log_bg: str        # журнал выглядит как тёмная консоль в обеих темах
    log_text: str
    log_ok: str
    log_error: str
    log_muted: str
    dark: bool = False


# Оформление «Графит» (mkga/ui/design.py): нейтральные серые, главная кнопка почти чёрная (в тёмной почти белая)
LIGHT = Palette(
    name="light", bg="#F6F6F7", surface="#FFFFFF", border="#E7E7EA", border_strong="#D9D9DE",
    text="#17171A", muted="#6E6E77", accent="#3552C8", accent_hover="#2C45AD", accent_press="#243993",
    accent_soft="#EEF1FC", on_accent="#FFFFFF", ok="#15803D", ok_soft="#E3F4E8", error="#C62828",
    error_soft="#FBE9E7", warn="#8A5300", warn_soft="#FCF0D6", disabled_bg="#F1F1F3", disabled_text="#A2A2AB",
    log_bg="#17171B", log_text="#E6E6EA", log_ok="#4ADE80", log_error="#F87171", log_muted="#9D9DA7",
)

DARK = Palette(
    name="dark", bg="#101012", surface="#18181B", border="#27272B", border_strong="#38383F",
    text="#EDEDEF", muted="#ABABB4", accent="#8EA3F5", accent_hover="#A5B6F8", accent_press="#7A91EA",
    accent_soft="#222638", on_accent="#101012", ok="#4ADE80", ok_soft="#1C3326", error="#F87171",
    error_soft="#3A2224", warn="#F5C15C", warn_soft="#35291A", disabled_bg="#1F1F23", disabled_text="#5F5F68",
    log_bg="#0A0A0C", log_text="#E6E6EA", log_ok="#4ADE80", log_error="#F87171", log_muted="#9D9DA7",
    dark=True,
)


def system_palette() -> Palette:
    """Палитра по системной теме Windows (Параметры, Персонализация, Цвета); вне Windows светлая."""
    if sys.platform != "win32":
        return LIGHT
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return LIGHT if light else DARK
    except OSError:
        return LIGHT


def palette_by_name(name: str) -> Palette:
    """'light' | 'dark' | 'system' -> палитра (неизвестное имя даёт системную)."""
    return {"light": LIGHT, "dark": DARK}.get(name) or system_palette()


def enable_dpi_awareness() -> bool:
    """Включить поддержку высокого DPI в Windows, чтобы окно не размывалось.

    Вызывать один раз, до создания tk.Tk(). Tk не поддерживает разные масштабы на разных мониторах
    (per-monitor), поэтому берётся системный масштаб. Возвращает True, если режим включён.
    """
    if sys.platform != "win32":
        return False
    import ctypes

    try:
        # S_OK (0) или E_ACCESSDENIED (режим уже задан): оба случая нас устраивают.
        result = ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return result in (0, -2147024891)
    except (AttributeError, OSError):  # старая Windows без shcore
        try:
            return bool(ctypes.windll.user32.SetProcessDPIAware())
        except (AttributeError, OSError):
            return False


@dataclass
class Theme:
    px: Callable[[int], int]          # перевод «пикселей при 96 DPI» в реальные
    pad: int                          # основной отступ
    pad_small: int
    palette: Palette
    font_title: font.Font
    font_heading: font.Font
    font_small: font.Font
    font_mono: font.Font
    images: list                      # ссылки на PhotoImage (иначе Tk их удалит)
    compact: bool = False             # маленький экран по высоте: отступы и поля ниже, окнам нужно меньше места
    timing: dict = field(default_factory=dict)   # замер первого кадра (bench.py): начало и конец apply_theme, perf_counter
    look: "designs.Look | None" = None           # кнопки и рамки темы (mkga/ui/design.py)
    root: "tk.Misc | None" = None
    _icons: dict = field(default_factory=dict)

    def ui_icon(self, name: str, color: str | None = None, size: int = 16, *, filled: bool = False,
                gap: int = 0) -> tk.PhotoImage:
        """Линейный значок (Lucide) нужного цвета; `gap` добавляет прозрачный отступ справа под подпись."""
        color = color or self.palette.text
        key = (name, color, size, filled, gap)
        photo = self._icons.get(key)
        if photo is None:
            side = self.px(size)
            im = raster.Image(side + (self.px(gap) if gap else 0), side)
            vector.draw_icon(im, name, 0, 0, side, color, stroke=1.8, filled=filled)
            photo = self._icons[key] = tk.PhotoImage(master=self.root, data=im.to_base64_png())
        return photo

    def dot(self, color: str) -> tk.PhotoImage:
        """Кружок состояния с отступом под подпись."""
        key = ("dot", color)
        photo = self._icons.get(key)
        if photo is None:
            side = self.px(8)
            im = raster.Image(side + self.px(7), side)
            im.circle(side / 2, side / 2, side / 2, color)
            photo = self._icons[key] = tk.PhotoImage(master=self.root, data=im.to_base64_png())
        return photo

    def step_heading(self, parent: tk.Misc, number: int, text: str) -> ttk.Label:
        """Заголовок шага в карточке: номер в кружке и текст."""
        key = ("step", self.palette.name)
        photo = self._icons.get(key)
        if photo is None:
            side = self.px(24)
            im = raster.Image(side + self.px(10), side)
            im.circle(side / 2, side / 2, side / 2, self.palette.accent_soft)
            photo = self._icons[key] = tk.PhotoImage(master=self.root, data=im.to_base64_png())
        row = ttk.Frame(parent, style="CardInner.TFrame")
        badge = tk.Label(row, image=photo, text=str(number), compound="center", font=self.font_heading,
                         background=self.palette.surface, foreground=self.palette.accent, borderwidth=0,
                         padx=0, pady=0)
        badge.pack(side="left")
        # кружок сдвинут влево от центра картинки на половину зазора: сдвигаем и цифру
        badge.configure(text=f"{number}   ")
        ttk.Label(row, text=text, style="Card.Heading.TLabel").pack(side="left")
        return row

    def card(self, parent: tk.Misc, padding: int | None = None, **kw) -> ttk.Frame:
        """Карточка (скруглённая белая панель). Внутри используйте стили Card.*."""
        pad = self.pad if padding is None else padding
        return ttk.Frame(parent, style="Card.TFrame", padding=pad, **kw)

    def button_image(self, name: str, style: str = "TButton", gap: int = 6) -> tuple:
        """Значение опции `image` кнопки: значок `name` (ICONS) цветом подписи стиля и бледный для выключенной."""
        kind = style.replace("Card.", "").replace("Banner.", "")
        primary = kind in ("Primary.TButton", "ToolPrimary.TButton", "Soft.TButton")
        color = self.look.primary.text if primary else self.palette.text
        glyph = ICONS.get(name, name)
        return (self.ui_icon(glyph, color, gap=gap), "disabled",
                self.ui_icon(glyph, self.palette.disabled_text, gap=gap))


# Имя значка действия (ModWindow.add_action, BaseWindow.decorate) -> значок Lucide
ICONS = designs.ACTION_ICONS


def _first_family(have: set[str], candidates: tuple[str, ...]) -> str | None:
    return next((f for f in candidates if f in have), None)


def style_titlebar(root: tk.Tk, p: Palette) -> None:
    """Цвет заголовка окна под тему (Windows 11; на старых версиях Windows молча ничего не делает)."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()

        def set_attr(attr: int, value: int) -> None:
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

        def bgr(color: str) -> int:
            r, g, b = raster.parse_color(color)
            return int(b) << 16 | int(g) << 8 | int(r)

        set_attr(20, 1 if p.dark else 0)       # DWMWA_USE_IMMERSIVE_DARK_MODE
        set_attr(35, bgr(p.bg))                # DWMWA_CAPTION_COLOR
        set_attr(36, bgr(p.text))              # DWMWA_TEXT_COLOR
        set_attr(34, bgr(p.border))            # DWMWA_BORDER_COLOR
    except Exception:  # noqa: BLE001  косметика не должна ломать запуск
        pass


def make_photo(master: tk.Misc, im: raster.Image, stretch: tuple[int, int, int] | None = None) -> tk.PhotoImage:
    """PhotoImage из картинки растеризатора, при `stretch=(border, new_w, new_h)` растянутой «девятью частями».

    Результат совпадает с `PhotoImage(data=im.stretched(border, new_w, new_h).to_base64_png())` пиксель в пиксель, но
    растягивает Tk: `copy -from -to` размножает середину плиткой в C, правило `set` копирует и альфа-канал как есть.
    Только в главном потоке (объект Tk)."""
    src = tk.PhotoImage(master=master, data=im.to_base64_png())
    if stretch is None:
        return src
    border, new_w, new_h = stretch
    im.stretched_check(border, new_w, new_h)
    dst = tk.PhotoImage(master=master, width=new_w, height=new_h)
    for sy0, sy1, dy0, dy1 in raster.stretch_spans(im.h, new_h, border):
        for sx0, sx1, dx0, dx1 in raster.stretch_spans(im.w, new_w, border):
            if sy1 > sy0 and sx1 > sx0 and dy1 > dy0 and dx1 > dx0:
                dst.tk.call(dst.name, "copy", src.name, "-from", sx0, sy0, sx1, sy1, "-to", dx0, dy0, dx1, dy1,
                            "-compositingrule", "set")
    return dst


FAKE_SCREEN_ENV = "MKGA_FAKE_SCREEN"
COMPACT_BELOW_PX = 960      # логическая высота экрана, ниже которой включается компактный вид


def fake_screen() -> tuple[int, int, float] | None:
    """Подмена экрана ТОЛЬКО для замера и проверки раскладки: `MKGA_FAKE_SCREEN=1366x768@100` (ширина x высота @ масштаб, %).

    Обычному пользователю не нужна. Размеры окон считаются от подменённого экрана, масштаб шрифтов Tk выравнивается
    (см. `apply_theme`). Неверное значение молча игнорируется.
    """
    raw = os.environ.get(FAKE_SCREEN_ENV, "").strip().lower()
    if not raw:
        return None
    try:
        size, _, percent = raw.partition("@")
        w, _, h = size.partition("x")
        return int(w), int(h), (float(percent) if percent else 100.0) / 100.0
    except ValueError:
        return None


def screen_size(root: tk.Misc) -> tuple[int, int]:
    """Размер экрана в физических пикселях (с учётом подмены `MKGA_FAKE_SCREEN`)."""
    fake = fake_screen()
    return (fake[0], fake[1]) if fake else (root.winfo_screenwidth(), root.winfo_screenheight())


def geometry_over(owner: tk.Misc, width: int, height: int) -> str:
    """Строка `geometry` для окна width x height по центру окна-владельца (по горизонтали, чуть выше середины),
    не за краями экрана. Без неё Windows ставит новое окно в левый верхний угол экрана."""
    owner = owner.winfo_toplevel()
    with contextlib.suppress(tk.TclError):
        owner.update_idletasks()
    sw, sh = screen_size(owner)
    width, height = min(width, sw), min(height, sh)
    x = owner.winfo_rootx() + (owner.winfo_width() - width) // 2
    y = owner.winfo_rooty() + max(0, (owner.winfo_height() - height) // 3)
    x = max(0, min(x, sw - width))
    y = max(0, min(y, sh - height))
    return f"{width}x{height}+{x}+{y}"


def apply_theme(root: tk.Tk, palette: Palette = LIGHT) -> Theme:
    """Применить стиль MKGA к окну: тема, шрифты, картинки элементов, именованные стили."""
    t_start = time.perf_counter()
    fake = fake_screen()
    if fake:   # шрифты Tk задаются в пунктах: подгоняем масштаб Tk под подменённый, иначе px и шрифты разойдутся
        scale = fake[2]
        root.tk.call("tk", "scaling", scale * 96.0 / 72.0)
    else:
        scale = root.winfo_fpixels("1i") / 96.0

    def px(n: float) -> int:
        return max(1, round(n * scale))

    # Низкий экран (ноутбук 1366x768 при 100%, 1920x1080 при 125%): отступы и высота полей меньше, иначе окнам
    # не хватает места. Порог считается в «логических» пикселях, поэтому не зависит от масштаба экрана.
    compact = screen_size(root)[1] / scale < COMPACT_BELOW_PX

    look = designs.look_for(palette)
    designs.load_fonts()
    p = palette
    style = ttk.Style(root)
    style.theme_use("clam")  # одинаковая основа на любой ОС
    root.configure(background=p.bg)
    images: list = []

    # --- шрифты --------------------------------------------------------------------------
    have = set(font.families(root))    # один раз: на Windows с сотнями шрифтов перечисление заметно по времени
    ui_family = _first_family(have, ("Segoe UI Variable Text", "Segoe UI", "Helvetica Neue", "DejaVu Sans"))
    mono_family = _first_family(have, ("Cascadia Mono", "Consolas", "DejaVu Sans Mono"))
    base = 10
    if designs.FONT in have:
        ui_family = designs.FONT
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkCaptionFont", "TkTooltipFont", "TkHeadingFont"):
        f = font.nametofont(name)
        f.configure(size=base, **({"family": ui_family} if ui_family else {}))
    default = font.nametofont("TkDefaultFont")
    fixed = font.nametofont("TkFixedFont")
    fixed.configure(size=base, **({"family": mono_family} if mono_family else {}))
    fam = default.cget("family")
    strong = designs.FONT_STRONG if designs.FONT_STRONG in have else fam
    weight = "normal" if strong != fam else "bold"
    title = font.Font(root, family=strong, size=base + 10, weight=weight)
    heading = font.Font(root, family=strong, size=base + 1, weight=weight)
    small = font.Font(root, family=fam, size=base - 1)

    # --- картинки -------------------------------------------------------------------------
    def photo(im: raster.Image, stretch: tuple[int, int, int] | None = None) -> tk.PhotoImage:
        """PhotoImage из картинки; `stretch=(border, new_w, new_h)`: растянуть «девятью частями» (как `Image.stretched`).

        Растягивает сам Tk (`copy -from -to` размножает плиткой в C): в PNG переводится только маленький исходник.
        Раньше большая картинка собиралась и переводилась в PNG в Python, на экране 200% это было ~90% первого кадра (T03).
        Пиксели те же байт в байт (тест test_ui: ThemeImageTests)."""
        ph = make_photo(root, im, stretch)
        images.append(ph)
        return ph

    tile = px(160)  # размер «середины» картинки: ttk закрашивает середину плитками этого размера

    def box(fill: str | None, border: str | None, radius: float, bw: float = 1.0, under: str | None = None):
        """Картинка со скруглением для растягиваемого элемента. Возвращает (PhotoImage, радиус в px).

        Рисуется минимальной (2r+2), затем середина размножается до tile: иначе ttk выкладывает большую
        карточку плитками по 2 пикселя (сотни тысяч отрисовок, секунды на кадр). Минимальный размер
        элемента задавайте через width/height = 2r+2.
        """
        r = px(radius)
        s0 = 2 * r + 2
        im = raster.Image(s0, s0)
        if under is not None:
            im.flood(under)       # непрозрачная картинка: скруглённые углы сразу «запечены» на фон родителя
        im.rrect(0, 0, s0, s0, r, fill, border, px(bw) if border else 0)
        return photo(im, (r, 2 * r + tile, 2 * r + tile)), r

    bw = 1.0
    rad = designs.RADIUS                     # радиус скругления кнопок и полей
    card_rad = designs.CARD_RADIUS

    # Кнопки: (fill, border) по состояниям
    def button_element(name: str, normal, hover, pressed, disabled, focus_border: str, under: str | None = None) -> None:
        imgs = {}
        r = px(rad)
        for key, (fill, border) in dict(n=normal, h=hover, p=pressed, d=disabled, f=(normal[0], focus_border)).items():
            imgs[key], _ = box(fill, border, rad, bw if key != "f" else 2.0, under=under)
        style.element_create(name, "image", imgs["n"], ("disabled", imgs["d"]), ("pressed", imgs["p"]),
                             ("active", imgs["h"]), ("focus", imgs["f"]), border=(r, r, r, r), sticky="nswe",
                             width=2 * r + 2, height=2 * r + 2)

    # Картинки НЕПРОЗРАЧНЫЕ (углы запечены на фон родителя): Tk рисует их в разы быстрее картинок с альфа-каналом, а от
    # этого зависит, как окно перерисовывается при изменении размера. Поэтому два набора: «.c» для кнопок внутри карточки.
    for suffix, around in (("", p.bg), (".c", p.surface)):
        for kind in ("primary", "secondary", "selected"):
            b = getattr(look, kind)
            disabled = (p.disabled_bg, p.disabled_bg)
            button_element(f"Mkga.{kind}.bg{suffix}", (b.fill, b.border),
                           (b.hover, b.hover if b.fill == b.border else b.border),
                           (b.press, b.press if b.fill == b.border else b.border), disabled, p.accent, under=around)
        button_element(f"Mkga.ghost.bg{suffix}", (around, around), (look.ghost_hover, look.ghost_hover),
                       (p.border, p.border), (around, around), p.accent, under=around)

    def button_layout(name: str, element: str) -> None:
        style.layout(name, [(element, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])

    style.configure(".", background=p.bg, foreground=p.text, font=default, bordercolor=p.border,
                    lightcolor=p.bg, darkcolor=p.bg, troughcolor=p.surface, focuscolor=p.bg)
    # Фон САМОГО виджета должен совпадать с фоном родителя, иначе он закрасит скруглённые углы картинки.
    # Для кнопок внутри карточек есть варианты Card.TButton / Card.Primary.TButton / Card.Ghost.TButton.
    for prefix, around in (("", p.bg), ("Card.", p.surface)):
        suffix = ".c" if prefix else ""
        v = 0 if compact else 1
        for name, kind, pad, fnt in (
                ("TButton", "secondary", (px(14), px(6 + v)), default),
                ("Primary.TButton", "primary", (px(16), px(6 + v)), heading),
                ("Ghost.TButton", "ghost", (px(10), px(6 + v)), default),
                ("Tool.TButton", "secondary", (px(6), px(5 + v)), default),
                ("ToolPrimary.TButton", "primary", (px(6), px(5 + v)), heading),
                ("Soft.TButton", "primary", (px(8), px(5 + v)), heading),      # «Обновить» в карточках
                ("Selected.TButton", "selected", (px(14), px(6 + v)), heading),
                ("ToolSelected.TButton", "selected", (px(6), px(5 + v)), default),
                ("Icon.TButton", "ghost", (px(5), px(5 + v)), default)):
            full = prefix + name
            button_layout(full, f"Mkga.{kind}.bg{suffix}")
            fg = p.text if kind == "ghost" else getattr(look, kind).text
            style.configure(full, padding=pad, foreground=fg, background=around, relief="flat", borderwidth=0,
                            anchor="center", font=fnt, width=0, compound="left")
            style.map(full, foreground=[("disabled", p.disabled_text)], background=[("disabled", around)])

    # Боковая навигация: пункт и выбранный пункт (текст слева, выбранный залит серым, как включённый сегмент)
    button_element("Mkga.Nav.bg", (p.bg, p.bg), (look.ghost_hover, look.ghost_hover), (p.border, p.border),
                   (p.bg, p.bg), p.accent, under=p.bg)
    sel = (look.selected.fill, look.selected.border)
    button_element("Mkga.NavActive.bg", sel, sel, sel, sel, p.accent, under=p.bg)
    for name, element, fg, fnt in (("Nav.TButton", "Mkga.Nav.bg", p.text, default),
                                   ("NavActive.TButton", "Mkga.NavActive.bg", look.selected.text, heading)):
        button_layout(name, element)
        style.configure(name, compound="left", padding=(px(16), px(8) if compact else px(11)), foreground=fg, background=p.bg,
                        relief="flat", borderwidth=0, anchor="w", font=fnt)
        style.map(name, foreground=[("disabled", p.disabled_text)])

    # Поля ввода
    r = px(rad)
    for suffix, around in (("", p.bg), (".c", p.surface)):
        fld_n, _ = box(p.surface, look.field_border, rad, bw, under=around)
        fld_f, _ = box(p.surface, p.accent, rad, 2.0, under=around)
        fld_d, _ = box(p.disabled_bg, p.border, rad, bw, under=around)
        style.element_create("Mkga.Field.bg" + suffix, "image", fld_n, ("disabled", fld_d), ("focus", fld_f),
                             border=(r, r, r, r), sticky="nswe", width=2 * r + 2, height=2 * r + 2)
    for name, suffix in (("TEntry", ""), ("Card.TEntry", ".c")):
        style.layout(name, [("Mkga.Field.bg" + suffix, {"sticky": "nswe", "children": [
            ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TEntry", padding=(px(10), px(4) if compact else px(7)), fieldbackground=p.surface, foreground=p.text,
                    insertcolor=p.text, selectbackground=p.accent, selectforeground=p.on_accent, background=p.bg)
    style.map("TEntry", foreground=[("disabled", p.disabled_text)], fieldbackground=[("disabled", p.disabled_bg)])
    style.configure("Card.TEntry", background=p.surface)

    chev = px(22)

    def chevron(color: str) -> tk.PhotoImage:
        im = raster.Image(chev, chev)
        c = chev / 2.0
        im.polyline([(c - px(4), c - px(2)), (c, c + px(2.5)), (c + px(4), c - px(2))], max(1.5, px(1.6)), color)
        return photo(im)

    style.element_create("Mkga.Chevron", "image", chevron(p.muted), ("disabled", chevron(p.disabled_text)),
                         ("active", chevron(p.text)), sticky="")
    for name, suffix in (("TCombobox", ""), ("Card.TCombobox", ".c")):
        style.layout(name, [("Mkga.Field.bg" + suffix, {"sticky": "nswe", "children": [
            ("Mkga.Chevron", {"side": "right", "sticky": "ns"}),
            ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [("Combobox.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TCombobox", padding=(px(10), px(4) if compact else px(7)), fieldbackground=p.surface, foreground=p.text,
                    background=p.bg, arrowsize=px(12), selectbackground=p.surface, selectforeground=p.text)
    style.configure("Card.TCombobox", background=p.surface)
    style.map("TCombobox", fieldbackground=[("readonly", p.surface)], foreground=[("disabled", p.disabled_text)],
              selectbackground=[("readonly", p.surface)], selectforeground=[("readonly", p.text)])
    root.option_add("*TCombobox*Listbox.background", p.surface)
    root.option_add("*TCombobox*Listbox.foreground", p.text)
    root.option_add("*TCombobox*Listbox.selectBackground", p.accent)
    root.option_add("*TCombobox*Listbox.selectForeground", p.on_accent)
    root.option_add("*TCombobox*Listbox.font", default)

    # Карточка
    cr = px(card_rad)
    card_img, _ = box(p.surface, look.card_border, card_rad, bw, under=p.bg)
    style.element_create("Mkga.Card.bg", "image", card_img, border=(cr, cr, cr, cr), sticky="nswe",
                         width=2 * cr + 2, height=2 * cr + 2)
    style.layout("Card.TFrame", [("Mkga.Card.bg", {"sticky": "nswe", "children": [
        ("Card.padding", {"sticky": "nswe"})]})])
    style.configure("Card.TFrame", background=p.bg)  # внутренний отступ задаётся виджетом: Theme.card()
    # полоса «новая версия»: мягкая заливка вместо жирной рамки
    banner_img, _ = box(p.accent_soft, p.accent_soft, card_rad, bw, under=p.bg)
    style.element_create("Mkga.Banner.bg", "image", banner_img, border=(cr, cr, cr, cr), sticky="nswe",
                         width=2 * cr + 2, height=2 * cr + 2)
    style.layout("Banner.TFrame", [("Mkga.Banner.bg", {"sticky": "nswe", "children": [
        ("Banner.padding", {"sticky": "nswe"})]})])
    style.configure("Banner.TFrame", background=p.bg)
    style.configure("Banner.TLabel", background=p.accent_soft, foreground=p.text, font=heading)
    button_element("Mkga.Bghost.bg", (p.accent_soft, p.accent_soft), (p.surface, p.surface), (p.border, p.border),
                   (p.accent_soft, p.accent_soft), p.accent, under=p.accent_soft)
    b = look.primary
    button_element("Mkga.Bprimary.bg", (b.fill, b.border), (b.hover, b.hover), (b.press, b.press),
                   (p.disabled_bg, p.disabled_bg), p.accent, under=p.accent_soft)
    for name, element, fg, fnt in (("Banner.Ghost.TButton", "Mkga.Bghost.bg", p.text, default),
                                   ("Banner.Primary.TButton", "Mkga.Bprimary.bg", b.text, heading)):
        button_layout(name, element)
        style.configure(name, padding=(px(14), px(6)), foreground=fg, background=p.accent_soft, relief="flat",
                        borderwidth=0, anchor="center", font=fnt, width=0, compound="left")
    # Полоса результата в окнах модов (mkga/ui/result.py): мягкая заливка по виду
    for kind, fill, fg in (("Ok", p.ok_soft, p.ok), ("Error", p.error_soft, p.error),
                           ("Warn", p.warn_soft, p.warn), ("Info", p.accent_soft, p.text)):
        name = f"Result{kind}"
        result_img, _ = box(fill, fill, card_rad, bw, under=p.bg)
        style.element_create(f"Mkga.{name}.bg", "image", result_img, border=(cr, cr, cr, cr), sticky="nswe",
                             width=2 * cr + 2, height=2 * cr + 2)
        style.layout(f"{name}.TFrame", [(f"Mkga.{name}.bg", {"sticky": "nswe", "children": [
            (f"{name}.padding", {"sticky": "nswe"})]})])
        style.configure(f"{name}.TFrame", background=p.bg)
        style.configure(f"{name}.TLabel", background=fill, foreground=p.text)
        style.configure(f"{name}.Title.TLabel", background=fill, foreground=fg, font=heading)
        button_element(f"Mkga.B{name}.bg", (fill, fill), (p.surface, p.surface), (p.border, p.border),
                       (fill, fill), p.accent, under=fill)
        button_layout(f"{name}.TButton", f"Mkga.B{name}.bg")
        style.configure(f"{name}.TButton", padding=(px(10), px(3)), foreground=p.text, background=fill,
                        relief="flat", borderwidth=0, anchor="center", font=default, width=0)
    # Выбранная карточка (плитка мода на главной хаба): та же, с акцентной рамкой в два пикселя
    selected_img, _ = box(p.surface, p.accent, card_rad, 2.0, under=p.bg)
    style.element_create("Mkga.CardSelected.bg", "image", selected_img, border=(cr, cr, cr, cr), sticky="nswe",
                         width=2 * cr + 2, height=2 * cr + 2)
    style.layout("Selected.Card.TFrame", [("Mkga.CardSelected.bg", {"sticky": "nswe", "children": [
        ("Card.padding", {"sticky": "nswe"})]})])
    style.configure("Selected.Card.TFrame", background=p.bg)
    # Обычный контейнер ВНУТРИ карточки (без своей рамки): фон как у карточки
    style.configure("CardInner.TFrame", background=p.surface)
    # Тёмная «консольная» карточка для журнала
    log_img, _ = box(p.log_bg, p.log_bg, card_rad, bw, under=p.bg)
    style.element_create("Mkga.LogCard.bg", "image", log_img, border=(cr, cr, cr, cr), sticky="nswe",
                         width=2 * cr + 2, height=2 * cr + 2)
    style.layout("Log.TFrame", [("Mkga.LogCard.bg", {"sticky": "nswe", "children": [
        ("Log.padding", {"sticky": "nswe"})]})])
    style.configure("Log.TFrame", background=p.bg)
    style.configure("Log.Muted.TLabel", background=p.log_bg, foreground=p.log_muted, font=small)
    style.configure("Card.TLabel", background=p.surface, foreground=p.text)
    style.configure("Card.Muted.TLabel", background=p.surface, foreground=p.muted)
    style.configure("Card.Small.Muted.TLabel", background=p.surface, foreground=p.muted, font=small)
    style.configure("Card.Heading.TLabel", background=p.surface, foreground=p.text, font=heading)
    style.configure("Card.Link.TLabel", background=p.surface, foreground=p.accent, font=small)
    style.configure("Card.Small.Accent.TLabel", background=p.surface, foreground=p.accent, font=small)
    style.configure("Card.Title.TLabel", background=p.surface, foreground=p.text, font=title)

    # Метки
    style.configure("TLabel", background=p.bg, foreground=p.text)
    style.configure("Title.TLabel", font=title)
    style.configure("Heading.TLabel", font=heading)
    style.configure("Muted.TLabel", foreground=p.muted)
    style.configure("Small.Muted.TLabel", foreground=p.muted, font=small)

    # Плашки статуса (скруглённые)
    def pill(name: str, fill: str, fg: str) -> None:
        h = px(14)
        s = 2 * h + 2  # +2: у картинки должна быть растягиваемая середина (иначе виден только край)
        for suffix, around in (("", p.bg), (".c", p.surface)):       # непрозрачные: «.c» для плашек внутри карточки
            im = raster.Image(s, s)
            im.flood(around)
            im.rrect(0, 0, s, s, h, fill)
            style.element_create(f"Mkga.{name}.bg{suffix}", "image", photo(im, (h, 2 * h + tile, 2 * h + tile)),
                                 border=(h, h, h, h), sticky="nswe", width=s, height=s)
        for prefix, around in (("", p.bg), ("Card.", p.surface)):
            style.layout(f"{prefix}{name}.TLabel", [(f"Mkga.{name}.bg{'.c' if prefix else ''}", {"sticky": "nswe", "children": [
                ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})]})])
            style.configure(f"{prefix}{name}.TLabel", background=around, foreground=fg,
                            padding=(px(12), px(4)), font=default)

    pill("PillOk", p.ok_soft, p.ok)
    pill("PillError", p.error_soft, p.error)
    pill("PillMuted", p.bg, p.muted)
    pill("PillAccent", p.accent_soft, p.accent)

    # Флажки и переключатели
    ind = px(18)

    gap = px(8)  # прозрачный зазор справа от значка: отступ до текста

    def check(state: str) -> tk.PhotoImage:
        im = raster.Image(ind + gap, ind)
        rr = px(5)
        if state == "off":
            im.rrect(0, 0, ind, ind, rr, p.surface, p.border_strong, px(1.5))
        elif state == "hover":
            im.rrect(0, 0, ind, ind, rr, p.accent_soft, p.accent, px(1.5))
        elif state == "off_d":
            im.rrect(0, 0, ind, ind, rr, p.disabled_bg, p.border, px(1.5))
        else:
            fill = p.accent if state == "on" else p.border_strong
            im.rrect(0, 0, ind, ind, rr, fill, fill, px(1.5))
            s = ind / 18.0
            im.polyline([(4.5 * s, 9.5 * s), (7.7 * s, 12.7 * s), (13.5 * s, 5.8 * s)], max(1.6, 2.0 * s), p.on_accent)
        return photo(im)

    style.element_create("Mkga.Check.ind", "image", check("off"),
                         ("disabled", "selected", check("on_d")), ("disabled", check("off_d")),
                         ("selected", check("on")), ("active", check("hover")), sticky="")

    def radio(state: str) -> tk.PhotoImage:
        im = raster.Image(ind + gap, ind)
        c, rr = ind / 2.0, ind / 2.0
        if state == "off":
            im.circle(c, c, rr, p.surface, p.border_strong, px(1.5))
        elif state == "hover":
            im.circle(c, c, rr, p.accent_soft, p.accent, px(1.5))
        elif state == "off_d":
            im.circle(c, c, rr, p.disabled_bg, p.border, px(1.5))
        else:
            col = p.accent if state == "on" else p.border_strong
            im.circle(c, c, rr, p.surface, col, px(2.0))
            im.circle(c, c, rr * 0.45, col)
        return photo(im)

    style.element_create("Mkga.Radio.ind", "image", radio("off"),
                         ("disabled", "selected", radio("on_d")), ("disabled", radio("off_d")),
                         ("selected", radio("on")), ("active", radio("hover")), sticky="")
    for cls, element in (("Checkbutton", "Mkga.Check.ind"), ("Radiobutton", "Mkga.Radio.ind")):
        for prefix, bg in (("T", p.bg), ("Card.T", p.surface)):
            name = f"{prefix}{cls}"
            style.layout(name, [(f"{cls}.padding", {"sticky": "nswe", "children": [
                (element, {"side": "left", "sticky": ""}),
                (f"{cls}.focus", {"side": "left", "sticky": "w", "children": [(f"{cls}.label", {"sticky": "nswe"})]})]})])
            style.configure(name, background=bg, foreground=p.text, padding=(0, px(3)), indicatorsize=ind)
            style.map(name, background=[("active", bg)], foreground=[("disabled", p.disabled_text)])
        # отступ между значком и текстом
    for name in ("TCheckbutton", "TRadiobutton", "Card.TCheckbutton", "Card.TRadiobutton"):
        style.configure(name, padding=(0, px(3)))

    # Прогресс
    ph = px(4)  # радиус: полоса толщиной 8 «логических» пикселей
    ps = 2 * ph + 2  # +2: растягиваемая середина
    trough = raster.Image(ps, ps)
    trough.rrect(0, 0, ps, ps, ph, p.border)
    bar = raster.Image(ps, ps)
    bar.rrect(0, 0, ps, ps, ph, p.accent)
    # Имена элементов обязаны оканчиваться на «.trough» / «.pbar»: по ним виджет находит свои части.
    style.element_create("Mkga.Horizontal.Progressbar.trough", "image", photo(trough, (ph, ps + tile, ps)),
                         border=(ph, ph, ph, ph), sticky="nswe", width=ps, height=ps)
    style.element_create("Mkga.Horizontal.Progressbar.pbar", "image", photo(bar, (ph, ps + tile, ps)),
                         border=(ph, ph, ph, ph), sticky="nswe", width=ps, height=ps)
    style.layout("Horizontal.TProgressbar", [("Mkga.Horizontal.Progressbar.trough", {"sticky": "nswe", "children": [
        ("Mkga.Horizontal.Progressbar.pbar", {"sticky": "ns", "side": "left"})]})])
    style.configure("Horizontal.TProgressbar", background=p.bg)
    style.configure("Card.Horizontal.TProgressbar", background=p.surface)

    # Полосы прокрутки: только тонкий ползунок, без стрелок
    tw = px(12)             # толщина полосы прокрутки
    inset = px(3)           # отступ ползунка от краёв
    cap = (tw - 2 * inset) // 2 + 1
    for orient in ("Vertical", "Horizontal"):
        vertical = orient == "Vertical"
        w, h = (tw, 2 * cap + 2 + 2 * inset) if vertical else (2 * cap + 2 + 2 * inset, tw)
        thumbs = []
        for col in (p.border_strong, p.muted, p.muted):
            im = raster.Image(w, h)
            t_ = tw - 2 * inset
            if vertical:
                im.rrect(inset, 0, t_, h, t_ / 2.0, col)
            else:
                im.rrect(0, inset, w, t_, t_ / 2.0, col)
            # середина вдоль полосы крупная (иначе Tk выкладывает ползунок сотнями плиток по 2 пикселя)
            thumbs.append(photo(im, (cap + inset, w, h + tile) if vertical else (cap + inset, w + tile, h)))
        # у картинки есть растягиваемая середина только вдоль полосы
        border = (0, cap + inset, 0, cap + inset) if vertical else (cap + inset, 0, cap + inset, 0)
        # имя элемента оканчивается на «.thumb»: так виджет прокрутки находит ползунок
        style.element_create(f"Mkga.{orient}.Scrollbar.thumb", "image", thumbs[0], ("pressed", thumbs[2]),
                             ("active", thumbs[1]), border=border, sticky="nswe", width=w, height=h)
        style.layout(f"{orient}.TScrollbar", [(f"{orient}.Scrollbar.trough", {
            "sticky": "ns" if orient == "Vertical" else "we",
            "children": [(f"Mkga.{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure(f"{orient}.TScrollbar", troughcolor=p.bg, borderwidth=0, relief="flat", background=p.bg,
                        bordercolor=p.bg, lightcolor=p.bg, darkcolor=p.bg)      # без рамки вокруг дорожки

    # полоса прокрутки на тёмной карточке журнала: дорожка цвета карточки
    style.layout("Log.Vertical.TScrollbar", style.layout("Vertical.TScrollbar"))
    style.configure("Log.Vertical.TScrollbar", troughcolor=p.log_bg, borderwidth=0, relief="flat",
                    background=p.log_bg, bordercolor=p.log_bg, lightcolor=p.log_bg, darkcolor=p.log_bg)

    # Таблица
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("Treeview", background=p.surface, fieldbackground=p.surface, foreground=p.text,
                    rowheight=default.metrics("linespace") + px(14), borderwidth=0, relief="flat")
    style.map("Treeview", background=[("selected", p.accent_soft)], foreground=[("selected", p.text)])
    style.configure("Treeview.Heading", background=p.surface, foreground=p.muted, font=small, relief="flat",
                    padding=(px(8), px(8)), borderwidth=0)
    style.map("Treeview.Heading", background=[("active", p.surface)])

    # Вкладки ttk.Notebook (мод «Ведомость и раскрой»): у clam нет своей палитры под тёмную тему,
    # поэтому без этого стиля ярлыки остаются светлыми, а текст наследует светлый цвет темы (белое на белом).
    style.configure("TNotebook", background=p.surface, borderwidth=1, bordercolor=p.border, lightcolor=p.surface,
                    darkcolor=p.surface)
    style.configure("TNotebook.Tab", background=p.bg, foreground=p.muted, bordercolor=p.border,
                    lightcolor=p.bg, darkcolor=p.bg, padding=(px(14), px(6)), borderwidth=1, font=default)
    # Выбранный ярлык как включённый сегмент хаба: заливка, а высота та же, что у соседних (у clam она меньше).
    on = look.selected
    style.map("TNotebook.Tab",
              padding=[("selected", (px(14), px(6)))], expand=[("selected", (0, 0, 0, 0))],
              background=[("selected", on.fill), ("active", look.ghost_hover)],
              bordercolor=[("selected", on.border)],
              lightcolor=[("selected", on.fill), ("active", look.ghost_hover)],
              darkcolor=[("selected", on.fill), ("active", look.ghost_hover)],
              foreground=[("selected", on.text), ("active", p.text)])

    style.configure("TSeparator", background=p.border)
    style.configure("TPanedwindow", background=p.bg)
    # граница блоков (mkga/ui/split.py): полоса цвета фона, при наведении курсор изменения размера
    style.configure("Sash", sashthickness=px(8), gripcount=0, background=p.bg, lightcolor=p.bg,
                    darkcolor=p.bg, bordercolor=p.bg, troughcolor=p.bg, sashrelief="flat")

    # clam подставляет СВОЙ серый фон для состояний active/pressed (открытый список комбобокса!), readonly и
    # disabled. Он закрасил бы скруглённые углы, поэтому фон виджета закрепляется во ВСЕХ состояниях.
    pinned_states = ("disabled", "readonly", "active", "pressed", "focus", "selected")
    for prefix, around in (("", p.bg), ("Card.", p.surface)):
        for base in ("TButton", "Primary.TButton", "Ghost.TButton", "Nav.TButton", "NavActive.TButton", "TEntry", "TCombobox", "Horizontal.TProgressbar",
                     "PillOk.TLabel", "PillError.TLabel", "PillMuted.TLabel", "PillAccent.TLabel", "TCheckbutton",
                     "TRadiobutton",
                     "Tool.TButton", "ToolPrimary.TButton", "Soft.TButton", "Selected.TButton", "ToolSelected.TButton",
                     "Icon.TButton"):
            style.map(prefix + base, background=[(state, around) for state in pinned_states])

    theme = Theme(px=px, pad=px(12 if compact else 16), pad_small=px(6 if compact else 8), palette=p, font_title=title, font_heading=heading,
                  font_small=small, font_mono=fixed, images=images, compact=compact,
                  look=look, root=root)
    root._mkga_theme = theme  # type: ignore[attr-defined]  # держим картинки живыми
    style_titlebar(root, p)
    keys.install(root)        # Ctrl+C/V/X/A и Ctrl+BackSpace/Delete работают в любой раскладке
    theme.timing.update(start=t_start, end=time.perf_counter())
    return theme
