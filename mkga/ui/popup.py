"""Всплывающее меню в стиле окон MKGA вместо системного `tk.Menu`.

Скруглённая карточка в цветах темы, подсветка строки, подменю, флажки и прокрутка длинных списков; все размеры
через `theme.px`. Набор методов повторяет нужную часть `tk.Menu`:

    menu = PopupMenu(master, theme)
    menu.add_command(label="Прикрепить файл", command=fn)
    sub = menu.submenu()
    menu.add_cascade(label="Знания", menu=sub)
    menu.popup(x, y, above=верх_кнопки)

Мышь: щелчок мимо закрывает меню. Клавиши: стрелки, Home/End, Enter и пробел, вправо и влево для подменю,
Esc (сначала подменю, потом всё меню). Уход фокуса в другую программу и перемещение окна тоже закрывают.

Флажок стоит справа, где у подменю стрелка, поэтому подписи всех пунктов начинаются от одного края.

Скругление: в Windows 11 углы и тень рисует система (DWM), рамку меню рисует ещё и само (системная на тёмной
карточке поверх такой же тёмной плитки почти не видна); в Windows 10 углы вырезаются прозрачным
цветом; в остальных системах углы заливаются фоном окна. Только главный поток Tk.
"""

from __future__ import annotations

import contextlib
import sys
import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from typing import Callable

from . import raster
from .theme import fake_screen, make_photo, screen_size

__all__ = ["PopupMenu", "MenuItem", "work_area"]

KEY_COLOR = "#FE01FE"       # прозрачный цвет углов в Windows 10
OPEN_DELAY_MS = 140         # наведение на пункт с подменю
CLOSE_DELAY_MS = 260        # уход на соседний пункт: запас, чтобы довести мышь до подменю по диагонали
WATCH_MS = 150              # проверка, не уехало ли и не свернулось ли окно


@dataclass
class MenuItem:
    kind: str                       # command | check | cascade | separator
    label: str = ""
    command: Callable | None = None
    state: str = "normal"
    menu: "PopupMenu | None" = None
    variable: tk.Variable | None = None
    onvalue: object = True
    offvalue: object = False

    @property
    def enabled(self) -> bool:
        return self.kind != "separator" and self.state != "disabled"

    @property
    def checked(self) -> bool:
        try:
            return self.kind == "check" and self.variable is not None and self.variable.get() == self.onvalue
        except tk.TclError:
            return False


def work_area(widget: tk.Misc, x: int, y: int) -> tuple[int, int, int, int]:
    """Свободная область монитора под точкой (без панели задач): left, top, right, bottom."""
    if sys.platform == "win32" and not fake_screen():
        with contextlib.suppress(Exception):
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            user32 = ctypes.WinDLL("user32")
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            user32.MonitorFromPoint.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            monitor = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)   # ближайший монитор
            if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                r = info.rcWork
                return r.left, r.top, r.right, r.bottom
    width, height = screen_size(widget)
    return 0, 0, width, height


def _round_natively(win: tk.Toplevel, border: str) -> bool:
    """Windows 11: скруглённые углы, цвет рамки и тень средствами системы. False, если система так не умеет."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()

        def set_attr(attr: int, value: int) -> int:
            v = ctypes.c_int(value)
            return ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

        if set_attr(33, 2) != 0:        # DWMWA_WINDOW_CORNER_PREFERENCE = DWMWCP_ROUND
            return False
        r, g, b = raster.parse_color(border)
        set_attr(34, int(b) << 16 | int(g) << 8 | int(r))       # DWMWA_BORDER_COLOR
        return True
    except Exception:  # noqa: BLE001  косметика не должна ломать меню
        return False


class PopupMenu:
    """Список пунктов меню; окна создаются при `popup` и уничтожаются при закрытии."""

    _active: "_Session | None" = None

    def __init__(self, master: tk.Misc, theme):
        self.master = master
        self.theme = theme
        self.items: list[MenuItem] = []

    # ------------------------------------------------------------------ состав

    def submenu(self) -> "PopupMenu":
        return PopupMenu(self.master, self.theme)

    def add_command(self, *, label: str, command: Callable | None = None, state: str = "normal") -> None:
        self.items.append(MenuItem("command", label, command, state))

    def add_checkbutton(self, *, label: str, variable: tk.Variable, command: Callable | None = None,
                        onvalue=True, offvalue=False, state: str = "normal") -> None:
        self.items.append(MenuItem("check", label, command, state, variable=variable,
                                   onvalue=onvalue, offvalue=offvalue))

    def add_separator(self) -> None:
        self.items.append(MenuItem("separator"))

    def add_cascade(self, *, label: str, menu: "PopupMenu", state: str = "normal") -> None:
        self.items.append(MenuItem("cascade", label, state=state, menu=menu))

    # ------------------------------------------------------------------ показ

    def popup(self, x: int, y: int, *, above: int | None = None, upward: bool = False,
              right: int | None = None) -> None:
        """Открыть меню левым верхним углом в (x, y).

        `above` это верх кнопки, открывшей меню: туда меню переворачивается, когда вниз не помещается.
        `right` это правый край кнопки: если меню от `x` вылезло бы за правый край окна, оно выравнивается по
        `right`. `upward=True`: сразу открывать вверх (строка ввода внизу окна), вниз только если сверху нет места.
        """
        if PopupMenu._active is not None:
            PopupMenu._active.close()
        if not self.items:
            return
        session = _Session(self)
        PopupMenu._active = session
        session.open(int(x), int(y), above, upward, right)

    def popup_under(self, widget: tk.Misc, *, upward: bool = False) -> None:
        """Открыть меню у кнопки: под ней, а если не помещается (или `upward`), над ней."""
        top, left, gap = widget.winfo_rooty(), widget.winfo_rootx(), self.theme.px(4)
        self.popup(left, top + widget.winfo_height() + gap, above=top - gap, upward=upward,
                   right=left + widget.winfo_width())

    def close(self) -> None:
        session = PopupMenu._active
        if session is not None and session.menu is self:
            session.close()

    def invoke(self, index: int) -> None:
        """Выполнить пункт (флажок сначала переключается), как щелчок по нему."""
        item = self.items[index]
        if not item.enabled or item.kind == "cascade":
            return
        if item.kind == "check" and item.variable is not None:
            item.variable.set(item.offvalue if item.checked else item.onvalue)
        if item.command is not None:
            item.command()


class _Panel:
    """Одно окно меню (само меню или подменю)."""

    def __init__(self, session: "_Session", menu: PopupMenu, parent: tk.Misc):
        self.session, self.menu = session, menu
        theme = menu.theme
        self.theme, p, px = theme, theme.palette, theme.px
        self.font = tkfont.nametofont("TkDefaultFont")
        self.win = tk.Toplevel(parent)
        self.win.withdraw()
        self.win.wm_overrideredirect(True)
        with contextlib.suppress(tk.TclError):
            self.win.attributes("-topmost", True)
        self.win.configure(background=p.surface)
        self.canvas = tk.Canvas(self.win, highlightthickness=0, borderwidth=0, background=p.surface)
        self.canvas.pack(fill="both", expand=True)
        self.pad = px(6)                        # поле карточки вокруг строк
        self.inner = px(10)                     # поле текста внутри строки
        self.row = self.font.metrics("linespace") + px(14)
        self.separator = px(9)
        self.arrow = px(16)                     # полоска прокрутки сверху и снизу
        self.radius = px(10)
        items = menu.items
        self.mark_w = px(22) if any(i.kind in ("check", "cascade") for i in items) else 0     # флажок или стрелка
        text_w = max((self.font.measure(i.label) for i in items), default=0)
        self.width = max(px(200), min(px(420), text_w + self.mark_w
                                      + 2 * (self.pad + self.inner)))
        self.full_height = 2 * self.pad + sum(self._height(i) for i in items)
        self.height = self.full_height
        self.x = self.y = 0
        self.first = 0                          # первый видимый пункт при прокрутке
        self.hover: int | None = None
        self.rows: dict[int, tuple[int, int]] = {}     # пункт -> (верх, низ) на холсте
        self._images: list[tk.PhotoImage] = []
        self._native = False
        self._highlight: tk.PhotoImage | None = None

    def _height(self, item: MenuItem) -> int:
        return self.separator if item.kind == "separator" else self.row

    @property
    def scrolls(self) -> bool:
        return self.height < self.full_height

    # ------------------------------------------------------------------ показ и рисование

    def show(self, x: int, y: int) -> None:
        self.x, self.y = x, y
        self.win.wm_geometry(f"{self.width}x{self.height}+{x}+{y}")
        self.canvas.configure(width=self.width, height=self.height)
        self.win.update_idletasks()
        self._native = _round_natively(self.win, self.theme.palette.border_strong)
        under = self.theme.palette.surface if self._native else self.theme.palette.bg
        radius = self.theme.px(8) if self._native else self.radius      # 8: радиус углов Windows 11
        if sys.platform == "win32" and not self._native:
            try:
                self.win.attributes("-transparentcolor", KEY_COLOR)
                under = KEY_COLOR
            except tk.TclError:
                pass
        self._card = self._box(self.width, self.height, radius, under, self.theme.palette.surface,
                               self.theme.palette.border_strong)
        self._highlight = self._box(self.width - 2 * self.pad, self.row, self.theme.px(6),
                                    self.theme.palette.surface, self.theme.palette.accent_soft, None)
        self.draw()
        self.win.deiconify()
        self.win.lift()

    def _box(self, w: int, h: int, radius: int, under: str, fill: str, border: str | None) -> tk.PhotoImage:
        radius = max(1, min(radius, (min(w, h) - 2) // 2))
        side = 2 * radius + 2
        im = raster.Image(side, side)
        if under == KEY_COLOR:
            # прозрачный цвет не смешивается: край без полутонов, иначе вокруг углов останется кайма
            im.flood(under)
            shape = raster.Image(side, side)
            shape.rrect(0, 0, side, side, radius, "#000000")
            solid = raster.Image(side, side)
            solid.flood(fill)
            solid.rrect(0, 0, side, side, radius, fill, border, self.theme.px(1) if border else 0)
            for i in range(0, len(im.pix), 4):
                if shape.pix[i + 3] >= 128:
                    im.pix[i:i + 4] = solid.pix[i:i + 4]
        else:
            im.flood(under)
            im.rrect(0, 0, side, side, radius, fill, border, self.theme.px(1) if border else 0)
        photo = make_photo(self.win, im, (radius, w, h))
        self._images.append(photo)
        return photo

    def draw(self) -> None:
        c, p, px = self.canvas, self.theme.palette, self.theme.px
        c.delete("all")
        c.create_image(0, 0, image=self._card, anchor="nw")
        self.rows = {}
        items = self.menu.items
        y, bottom = self.pad, self.height - self.pad
        if self.scrolls:
            y += self.arrow
            bottom -= self.arrow
        last = self.first
        for index in range(self.first, len(items)):
            item = items[index]
            h = self._height(item)
            if y + h > bottom:
                break
            last = index + 1
            if item.kind == "separator":
                mid = y + h // 2
                c.create_rectangle(self.pad + self.inner, mid, self.width - self.pad - self.inner,
                                   mid + max(1, px(1)), fill=p.border, outline="")
            else:
                self.rows[index] = (y, y + h)
                self._draw_row(index, item, y, h)
            y += h
        if self.scrolls:
            self._chevron(self.width / 2, self.pad + self.arrow / 2, "up",
                          p.muted if self.first > 0 else p.border)
            self._chevron(self.width / 2, self.height - self.pad - self.arrow / 2, "down",
                          p.muted if last < len(items) else p.border)

    def _draw_row(self, index: int, item: MenuItem, y: int, h: int) -> None:
        c, p, px = self.canvas, self.theme.palette, self.theme.px
        if index == self.hover and item.enabled:
            c.create_image(self.pad, y, image=self._highlight, anchor="nw")
        color = p.text if item.enabled else p.muted
        left = self.pad + self.inner
        middle = y + h / 2
        if item.checked:
            mark = self.width - self.pad - self.inner - px(13)
            c.create_line(mark, middle, mark + px(4), middle + px(4), mark + px(11), middle - px(4),
                          fill=p.accent if item.enabled else p.muted, width=max(2, px(2)),
                          capstyle="round", joinstyle="round")
        space = self.width - left - self.pad - self.inner - self.mark_w
        c.create_text(left, middle, text=self._fit(item.label, space), anchor="w", fill=color, font=self.font)
        if item.kind == "cascade":
            self._chevron(self.width - self.pad - self.inner - px(4), middle, "right",
                          p.muted if item.enabled else p.border_strong)

    def _fit(self, text: str, space: int) -> str:
        if self.font.measure(text) <= space:
            return text
        while text and self.font.measure(text + "…") > space:
            text = text[:-1]
        return text + "…"

    def _chevron(self, x: float, y: float, way: str, color: str) -> None:
        px = self.theme.px
        a, b = px(4), px(2)
        points = {"right": (x - b, y - a, x + b, y, x - b, y + a),
                  "up": (x - a, y + b, x, y - b, x + a, y + b),
                  "down": (x - a, y - b, x, y + b, x + a, y - b)}[way]
        self.canvas.create_line(*points, fill=color, width=max(1, px(1.6)), capstyle="round", joinstyle="round")

    # ------------------------------------------------------------------ состояние

    def contains(self, x_root: int, y_root: int) -> bool:
        return self.x <= x_root < self.x + self.width and self.y <= y_root < self.y + self.height

    def item_at(self, y_root: int) -> int | None:
        y = y_root - self.y
        return next((i for i, (top, bottom) in self.rows.items() if top <= y < bottom), None)

    def set_hover(self, index: int | None) -> None:
        if index != self.hover:
            self.hover = index
            self.draw()

    def scroll(self, step: int) -> None:
        if not self.scrolls:
            return
        items = self.menu.items
        room = self.height - 2 * self.pad - 2 * self.arrow
        limit, used = len(items), 0
        while limit > 0 and used + self._height(items[limit - 1]) <= room:
            limit -= 1
            used += self._height(items[limit])
        first = max(0, min(limit, self.first + step))
        if first != self.first:
            self.first = first
            self.draw()

    def reveal(self, index: int) -> None:
        """Прокрутить так, чтобы пункт был виден (движение с клавиатуры)."""
        if not self.scrolls:
            return
        if index < self.first:
            self.first = index
            self.draw()
        while index not in self.rows and self.first < index:
            self.first += 1
            self.draw()


class _Session:
    """Открытое меню со всеми подменю: мышь, клавиши, захват и закрытие."""

    def __init__(self, menu: PopupMenu):
        self.menu = menu
        self.panels: list[_Panel] = []
        self.closed = False
        self._pressed = False
        self._pending: str | None = None
        self._pending_for: tuple | None = None
        self._watch: str | None = None
        self._previous_focus = None
        self._owner: tk.Misc | None = None
        self._owner_geometry: str | None = None

    @property
    def root_window(self) -> tk.Toplevel:
        return self.panels[0].win

    def open(self, x: int, y: int, above: int | None, upward: bool, anchor_right: int | None = None) -> None:
        master = self.menu.master
        with contextlib.suppress(tk.TclError, KeyError):
            self._previous_focus = master.focus_get()
        self._owner = master.winfo_toplevel()
        panel = _Panel(self, self.menu, master)
        self.panels.append(panel)
        left, top, right, bottom = work_area(master, x, y)
        panel.height = min(panel.full_height, bottom - top)
        ceiling = y if above is None else above
        fits_below = y + panel.height <= bottom
        fits_above = ceiling - panel.height >= top
        if (upward and fits_above) or (not fits_below and fits_above):
            y = ceiling - panel.height
        elif not fits_below:
            y = bottom - panel.height
        if anchor_right is not None and x + panel.width > self._owner.winfo_rootx() + self._owner.winfo_width():
            x = anchor_right - panel.width
        x = max(left, min(x, right - panel.width))
        y = max(top, y)
        panel.show(x, y)
        self._bind(panel)
        win = panel.win
        win.bind("<KeyPress>", self._on_key)
        win.bind("<FocusOut>", lambda _e: self._later_check_focus())
        self._owner_geometry = self._geometry()
        self._grab()
        self._watch = win.after(WATCH_MS, self._watch_owner)

    def _grab(self, attempts: int = 20) -> None:
        if self.closed:
            return
        try:
            self.root_window.grab_set()
            self.root_window.focus_force()
        except tk.TclError:          # окно ещё не показано системой
            if attempts > 0:
                self.root_window.after(15, lambda: self._grab(attempts - 1))

    def _bind(self, panel: _Panel) -> None:
        win = panel.win
        win.bind("<Motion>", self._on_motion)
        win.bind("<ButtonPress>", self._on_press)
        win.bind("<ButtonRelease-1>", self._on_release)
        win.bind("<MouseWheel>", lambda e: self._on_wheel(e, -1 if e.delta > 0 else 1))
        win.bind("<Button-4>", lambda e: self._on_wheel(e, -1))
        win.bind("<Button-5>", lambda e: self._on_wheel(e, 1))

    def close(self, restore_focus: bool = True) -> None:
        if self.closed:
            return
        self.closed = True
        if PopupMenu._active is self:
            PopupMenu._active = None
        self._cancel()
        if self.panels:
            win = self.root_window
            with contextlib.suppress(tk.TclError):
                if self._watch is not None:
                    win.after_cancel(self._watch)
            with contextlib.suppress(tk.TclError):
                win.grab_release()
            with contextlib.suppress(tk.TclError):
                win.destroy()
        if restore_focus and self._previous_focus is not None:
            with contextlib.suppress(tk.TclError):
                self._previous_focus.focus_set()

    # ------------------------------------------------------------------ наблюдение за окном и фокусом

    def _geometry(self) -> str | None:
        try:
            return f"{self._owner.winfo_geometry()} {int(self._owner.winfo_viewable())}"
        except (tk.TclError, AttributeError):
            return None

    def _watch_owner(self) -> None:
        if self.closed:
            return
        if self._geometry() != self._owner_geometry:
            self.close(restore_focus=False)
            return
        with contextlib.suppress(tk.TclError):
            self._watch = self.root_window.after(WATCH_MS, self._watch_owner)

    def _later_check_focus(self) -> None:
        if not self.closed:
            with contextlib.suppress(tk.TclError):
                self.root_window.after(60, self._check_focus)

    def _check_focus(self) -> None:
        if self.closed:
            return
        try:
            focus = self.root_window.focus_get()
        except (tk.TclError, KeyError):
            return
        if focus is None or not str(focus).startswith(str(self.root_window)):
            self.close(restore_focus=False)

    # ------------------------------------------------------------------ подменю

    def _cancel(self) -> None:
        if self._pending is not None and self.panels:
            with contextlib.suppress(tk.TclError):
                self.root_window.after_cancel(self._pending)
        self._pending = self._pending_for = None

    def _schedule(self, key: tuple, delay: int, action: Callable) -> None:
        if self._pending_for == key:
            return
        self._cancel()
        self._pending_for = key
        self._pending = self.root_window.after(delay, lambda: (self._forget(), action()))

    def _forget(self) -> None:
        self._pending = self._pending_for = None

    def _close_below(self, level: int) -> None:
        while len(self.panels) > level + 1:
            panel = self.panels.pop()
            with contextlib.suppress(tk.TclError):
                panel.win.destroy()

    def open_submenu(self, level: int, index: int, keyboard: bool = False) -> None:
        if self.closed or level >= len(self.panels):
            return
        parent = self.panels[level]
        item = parent.menu.items[index]
        if item.kind != "cascade" or not item.enabled or item.menu is None or index not in parent.rows:
            return
        opened = self.panels[level + 1] if len(self.panels) > level + 1 else None
        if opened is None or opened.menu is not item.menu:
            self._close_below(level)
            if not item.menu.items:
                return
            panel = _Panel(self, item.menu, self.root_window)
            left, top, right, bottom = work_area(parent.win, parent.x, parent.y)
            panel.height = min(panel.full_height, bottom - top)
            overlap = parent.theme.px(4)
            x = parent.x + parent.width - overlap
            if x + panel.width > right:
                x = parent.x - panel.width + overlap
            x = max(left, min(x, right - panel.width))
            y = parent.y + parent.rows[index][0] - panel.pad
            y = max(top, min(y, bottom - panel.height))
            self.panels.append(panel)
            panel.show(x, y)
            self._bind(panel)
            opened = panel
        parent.set_hover(index)
        if keyboard:
            self._move(opened, 1, start=-1)

    # ------------------------------------------------------------------ мышь

    def _level_at(self, x_root: int, y_root: int) -> int | None:
        for level in range(len(self.panels) - 1, -1, -1):
            if self.panels[level].contains(x_root, y_root):
                return level
        return None

    def _on_motion(self, event) -> None:
        level = self._level_at(event.x_root, event.y_root)
        if level is None:
            if self.panels:
                last = self.panels[-1]
                last.set_hover(None)
            return
        panel = self.panels[level]
        for above in range(level):                     # в родителях подсвечен пункт открытого подменю
            child = self.panels[above + 1].menu
            self.panels[above].set_hover(next((i for i, it in enumerate(self.panels[above].menu.items)
                                               if it.menu is child), None))
        index = panel.item_at(event.y_root)
        if index is None:
            return
        panel.set_hover(index)
        item = panel.menu.items[index]
        opened = self.panels[level + 1] if len(self.panels) > level + 1 else None
        if item.kind == "cascade" and item.enabled:
            if opened is None or opened.menu is not item.menu:
                delay = OPEN_DELAY_MS if opened is None else CLOSE_DELAY_MS
                self._schedule((level, index), delay, lambda: self.open_submenu(level, index))
            else:
                self._cancel()
                self._close_below(level + 1)
        elif opened is not None:
            self._schedule((level, index), CLOSE_DELAY_MS, lambda: self._close_below(level))
        else:
            self._cancel()

    def _on_press(self, event) -> str:
        if getattr(event, "num", 1) in (4, 5):
            return "break"
        level = self._level_at(event.x_root, event.y_root)
        if level is None:
            self.close()
            return "break"
        self._pressed = True
        panel = self.panels[level]
        if panel.scrolls:
            y = event.y_root - panel.y
            if y < panel.pad + panel.arrow:
                panel.scroll(-3)
            elif y >= panel.height - panel.pad - panel.arrow:
                panel.scroll(3)
        index = panel.item_at(event.y_root)
        if index is not None:
            self._cancel()
            panel.set_hover(index)
            self.open_submenu(level, index)
        return "break"

    def _on_release(self, event) -> str:
        pressed, self._pressed = self._pressed, False
        level = self._level_at(event.x_root, event.y_root)
        if pressed and level is not None:
            index = self.panels[level].item_at(event.y_root)
            if index is not None:
                self._choose(self.panels[level], index)
        return "break"

    def _on_wheel(self, event, step: int) -> str:
        level = self._level_at(event.x_root, event.y_root)
        if level is not None:
            self._cancel()
            self._close_below(level)
            self.panels[level].scroll(step)
        return "break"

    def _choose(self, panel: _Panel, index: int) -> None:
        item = panel.menu.items[index]
        if not item.enabled or item.kind == "cascade":
            return
        self.close()
        panel.menu.invoke(index)

    # ------------------------------------------------------------------ клавиатура

    def _move(self, panel: _Panel, step: int, start: int | None = None) -> None:
        items = panel.menu.items
        index = panel.hover if start is None else start
        if index is None:
            index = -1 if step > 0 else len(items)
        for _ in range(len(items)):
            index = (index + step) % len(items)
            if items[index].enabled:
                panel.reveal(index)
                panel.set_hover(index)
                return

    def _on_key(self, event) -> str:
        if self.closed:
            return "break"
        self._cancel()
        panel = self.panels[-1]
        level = len(self.panels) - 1
        key = event.keysym
        if key == "Escape":
            if level:
                self._close_below(level - 1)
            else:
                self.close()
        elif key in ("Down", "Tab", "KP_Down"):
            self._move(panel, 1)
        elif key in ("Up", "ISO_Left_Tab", "KP_Up"):
            self._move(panel, -1)
        elif key in ("Home", "Prior"):
            self._move(panel, 1, start=-1)
        elif key in ("End", "Next"):
            self._move(panel, -1, start=len(panel.menu.items))
        elif key in ("Right", "KP_Right"):
            if panel.hover is not None:
                self.open_submenu(level, panel.hover, keyboard=True)
        elif key in ("Left", "KP_Left"):
            if level:
                self._close_below(level - 1)
        elif key in ("Return", "KP_Enter", "space"):
            if panel.hover is not None:
                if panel.menu.items[panel.hover].kind == "cascade":
                    self.open_submenu(level, panel.hover, keyboard=True)
                else:
                    self._choose(panel, panel.hover)
        return "break"
