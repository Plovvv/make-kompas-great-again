"""Прокручиваемая область для блока окна (T14, T16).

    area = ScrollFrame(card, style="CardInner.TFrame")      # в карточке; вне карточки style="TFrame"
    area.grid(row=1, column=0, sticky="nsew")
    ttk.Entry(area.inner, ...).grid(...)                    # содержимое кладётся в area.inner
    area.see(widget)                                        # прокрутить так, чтобы поле было видно

Правила:
- полоса прокрутки появляется только когда содержимое не помещается (по вертикали; по горизонтали, если
  horizontal=True), иначе её нет и место не занято;
- колесо мыши прокручивает область, когда курсор над ней (Windows/macOS `<MouseWheel>`, Linux `<Button-4/5>`).
  Событие дальше не идёт (`break`), поэтому прокрутка всей страницы (`WindowBase._set_scrolling`) не срабатывает
  одновременно. Виджеты со своей прокруткой (Treeview, Text, Listbox, Combobox, Canvas) колесо получают как раньше;
- без horizontal=True ширина содержимого равна ширине области (поля тянутся по ширине, как в обычной рамке);
- содержимое, добавленное позже, подхватывается само (метка колеса ставится при изменении размера inner).

Логика без дисплея (`visible_range`, `scroll_fraction_to_show`) проверяется тестами без Tk.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# классы со своей прокруткой колесом: им метку не ставим, колесо над ними работает как раньше
OWN_WHEEL_CLASSES = ("Treeview", "Text", "Listbox", "TCombobox", "Canvas", "TSpinbox", "Spinbox")


def needs_scroll(content: int, view: int) -> bool:
    """Нужна ли полоса: содержимое больше видимой части (в пикселях)."""
    return content > view + 1


def scroll_fraction_to_show(top: int, bottom: int, content: int, view: int, current: float) -> float | None:
    """Доля прокрутки (для yview_moveto), при которой отрезок [top, bottom] содержимого виден целиком.

    current: текущая доля (первая видимая строка / content). None: уже виден, прокручивать не нужно.
    Если отрезок выше видимой части, он встаёт к верхнему краю, если ниже, к нижнему.
    """
    if content <= view or content <= 0:
        return None
    first = current * content
    last = first + view
    if top >= first and bottom <= last:
        return None
    if top < first or bottom - top >= view:
        new_first = top
    else:
        new_first = bottom - view
    new_first = max(0.0, min(float(content - view), float(new_first)))
    return new_first / content


class ScrollFrame(ttk.Frame):
    """Рамка с прокруткой: содержимое в `inner`, полосы появляются только при нехватке места."""

    def __init__(self, parent: tk.Misc, *, style: str = "TFrame", horizontal: bool = False,
                 height: int | None = None, width: int | None = None, **kw):
        super().__init__(parent, style=style, **kw)
        self.horizontal = horizontal
        bg = self._background(style)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background=bg,
                                height=height if height is not None else 1, width=width if width is not None else 1)
        self.inner = ttk.Frame(self.canvas, style=style, padding=0)
        self._item = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview) if horizontal else None
        self.canvas.configure(yscrollcommand=self._yset)
        if self.hbar is not None:
            self.canvas.configure(xscrollcommand=self._xset)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._tag = f"MkgaScroll{id(self)}"
        self._fixed_height = height
        self.canvas.bind("<Configure>", self._on_resize, add="+")
        self.bind("<Configure>", self._on_resize, add="+")
        self.inner.bind("<Configure>", self._on_inner, add="+")
        self.bind_class(self._tag, "<MouseWheel>", self._on_wheel)
        self.bind_class(self._tag, "<Shift-MouseWheel>", self._on_shift_wheel)
        self.bind_class(self._tag, "<Button-4>", lambda e: self._scroll(-1))
        self.bind_class(self._tag, "<Button-5>", lambda e: self._scroll(1))
        # размер содержимого меняется без события у inner (его размер задан явно), но потомки получают <Configure>
        self.bind_class(self._tag, "<Configure>", self._schedule_layout, add="+")
        self._pending = None
        self._last_state = None
        self._tag_tree(self)

    # --- служебное ---------------------------------------------------------------------------------
    def _background(self, style: str) -> str:
        try:
            bg = ttk.Style(self).lookup(style, "background")
        except tk.TclError:
            bg = ""
        return bg or ttk.Style(self).lookup("TFrame", "background") or "white"

    def _yset(self, first, last) -> None:
        self.vbar.set(first, last)

    def _xset(self, first, last) -> None:
        if self.hbar is not None:
            self.hbar.set(first, last)

    def _decide_bars(self, rw: int, rh: int) -> None:
        """Какие полосы нужны: по размеру всей области (а не холста, который сам меняется от полос), иначе на границе
        полосы включаются и выключаются по кругу."""
        full_w, full_h = self.winfo_width(), self.winfo_height()
        if full_w <= 1 or full_h <= 1:
            return
        bw = self.vbar.winfo_reqwidth()
        bh = self.hbar.winfo_reqheight() if self.hbar is not None else 0
        need_v = rh > full_h
        need_h = self.hbar is not None and rw > full_w - (bw if need_v else 0)
        if need_h and not need_v:
            need_v = rh > full_h - bh
        self._show_bar(self.vbar, need_v, row=0, column=1, sticky="ns")
        if self.hbar is not None:
            self._show_bar(self.hbar, need_h, row=1, column=0, sticky="ew")

    @staticmethod
    def _show_bar(bar: ttk.Scrollbar, show: bool, **grid) -> None:
        if show and not bar.winfo_ismapped():
            bar.grid(**grid)
        elif not show and bar.winfo_manager():
            bar.grid_remove()

    def refresh(self) -> None:
        """Пересчитать область после того, как содержимое скрыли или показали (grid_remove/grid): размер inner
        задан явно, поэтому сам Tk об уменьшении содержимого не сообщает."""
        self._last_state = None
        self._schedule_layout()

    def _schedule_layout(self, _event=None) -> None:
        if self._pending is None:
            self._pending = self.after_idle(self._deferred_layout)

    def _deferred_layout(self) -> None:
        self._pending = None
        try:
            state = (self.canvas.winfo_width(), self.canvas.winfo_height(), self.inner.winfo_reqwidth(),
                     self.inner.winfo_reqheight())
            if state == self._last_state:
                return                              # ничего не поменялось: не зацикливаться на событиях потомков
            self._layout()
            self._tag_tree(self.inner)
        except tk.TclError:
            pass                                    # окно уже закрыто

    def destroy(self) -> None:
        if self._pending is not None:
            try:
                self.after_cancel(self._pending)
            except tk.TclError:
                pass
            self._pending = None
        super().destroy()

    def _on_resize(self, _event=None) -> None:
        self._layout()

    def _on_inner(self, _event=None) -> None:
        self._layout()
        self._tag_tree(self.inner)

    def _layout(self) -> None:
        rw, rh = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
        self._decide_bars(rw, rh)
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        self._last_state = (cw, ch, rw, rh)
        w = max(cw, rw) if self.horizontal else max(cw, 1)
        h = max(ch, rh)
        self.canvas.itemconfigure(self._item, width=w, height=h)
        self.canvas.configure(scrollregion=(0, 0, w, h))
        # содержимое стало короче (закрыли «Размеры»): вид не должен остаться прокрученным за пределы,
        # иначе верх карточки не виден, а колесо уже не крутит (прокручивать «нечего»)
        if rh <= ch:
            self.canvas.yview_moveto(0.0)
        else:
            self.canvas.yview_moveto(self.canvas.yview()[0])
        if not self.horizontal or rw <= cw:
            self.canvas.xview_moveto(0.0)
        if self._fixed_height is None:
            # запрашиваемая ширина области = ширине содержимого (иначе рамка с прокруткой сжимает колонку до 1 px)
            want_w = rw
            if str(self.canvas.cget("width")) != str(want_w):
                self.canvas.configure(width=want_w)

    def _tag_tree(self, widget: tk.Misc) -> None:
        for w in (widget, *self._descendants(widget)):
            if w.winfo_class() in OWN_WHEEL_CLASSES and w is not self.canvas:
                continue
            tags = w.bindtags()
            if self._tag not in tags:
                w.bindtags((self._tag, *tags))

    @staticmethod
    def _descendants(widget: tk.Misc):
        for child in widget.winfo_children():
            yield child
            yield from ScrollFrame._descendants(child)

    def _scroll(self, step: int, horizontal: bool = False):
        if horizontal and self.hbar is not None:
            first, last = self.canvas.xview()
            if first > 0.0 or last < 1.0:
                self.canvas.xview_scroll(step, "units")
                return "break"
            return None
        first, last = self.canvas.yview()
        if first <= 0.0 and last >= 1.0:
            return None          # прокручивать нечего: пусть колесо идёт дальше (страница окна)
        self.canvas.yview_scroll(step, "units")
        return "break"

    def _on_wheel(self, event):
        delta = getattr(event, "delta", 0) or 0
        if delta == 0:
            return None
        return self._scroll(-1 if delta > 0 else 1)

    def _on_shift_wheel(self, event):
        delta = getattr(event, "delta", 0) or 0
        if delta == 0:
            return None
        return self._scroll(-1 if delta > 0 else 1, horizontal=True)

    # --- публичное ----------------------------------------------------------------------------------
    def refresh(self) -> None:
        """Пересчитать размеры и подхватить новые виджеты (обычно не нужно: делается само)."""
        self.update_idletasks()
        self._layout()
        self._tag_tree(self.inner)

    def see(self, widget: tk.Misc) -> None:
        """Прокрутить так, чтобы виджет (потомок inner) был виден целиком."""
        self.update_idletasks()
        self._layout()
        top = widget.winfo_rooty() - self.inner.winfo_rooty()
        bottom = top + widget.winfo_height()
        content = int(float(self.canvas.cget("scrollregion").split()[3])) if self.canvas.cget("scrollregion") else 0
        frac = scroll_fraction_to_show(top, bottom, content, self.canvas.winfo_height(), self.canvas.yview()[0])
        if frac is not None:
            self.canvas.yview_moveto(frac)

    @property
    def scrollable(self) -> bool:
        """Содержимое не помещается по вертикали (полоса видна)."""
        first, last = self.canvas.yview()
        return first > 0.0 or last < 1.0
