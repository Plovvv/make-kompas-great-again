"""Оформление переписки и строки запроса агента (A38): скруглённый «пузырь» сообщения и круглая кнопка.

Tk не умеет скруглять фон текста, поэтому пузырь это маленький `tk.Canvas`, вставленный в переписку: углы
рисует `mkga.ui.raster` (чистый Python, под нужный масштаб экрана), середина заливается прямоугольниками.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from mkga.ui import raster

BUBBLE_RADIUS = 14
BUBBLE_PAD_X = 14
BUBBLE_PAD_Y = 9
BUBBLE_SHARE = 0.86          # ширина пузыря не больше этой доли колонки переписки


def _corner_photos(master, radius: int, fill: str, background: str) -> list[tk.PhotoImage]:
    """Четыре угла скруглённого прямоугольника: [левый верхний, правый верхний, левый нижний, правый нижний]."""
    size = 2 * radius
    img = raster.Image(size, size)
    img.flood(background)
    img.rrect(0, 0, size, size, radius=radius, fill=fill, border=None, border_w=0.0)
    whole = tk.PhotoImage(master=master, data=img.to_base64_png())
    corners = []
    for x0, y0 in ((0, 0), (radius, 0), (0, radius), (radius, radius)):
        corner = tk.PhotoImage(master=master, width=radius, height=radius)
        corner.tk.call(corner, "copy", whole, "-from", x0, y0, x0 + radius, y0 + radius)
        corners.append(corner)
    whole.blank()
    return corners


class UserBubble(tk.Canvas):
    """Сообщение человека: скруглённый пузырь у правого края колонки переписки."""

    def __init__(self, master, theme, text: str, *, column: int):
        palette = theme.palette
        super().__init__(master, background=palette.surface, highlightthickness=0, borderwidth=0,
                         width=column, height=theme.px(40))
        self.theme = theme
        self._text = text
        self._column = column
        self._fill = palette.accent_soft
        self._fg = palette.text
        self._bg = palette.surface
        self._font = tkfont.nametofont("TkTextFont")
        self._photos: list[tk.PhotoImage] = []
        self._photos_size = 0
        self._radius = theme.px(BUBBLE_RADIUS)
        self.redraw(column)

    def redraw(self, column: int) -> None:
        """Перерисовать под ширину колонки: пузырь прижат вправо, текст переносится по его ширине."""
        t = self.theme
        column = max(t.px(120), int(column))
        self._column = column
        pad_x, pad_y, r = t.px(BUBBLE_PAD_X), t.px(BUBBLE_PAD_Y), self._radius
        wrap = max(t.px(80), int(column * BUBBLE_SHARE) - 2 * pad_x)
        self.delete("all")
        item = self.create_text(0, 0, text=self._text, font=self._font, fill=self._fg, anchor="nw", width=wrap)
        left, top, right, bottom = self.bbox(item)
        text_w, text_h = right - left, bottom - top
        bw = min(column, max(text_w + 2 * pad_x, 2 * r))
        bh = max(text_h + 2 * pad_y, 2 * r)
        x0 = column - bw
        self.configure(width=column, height=bh)
        if not self._photos or self._photos_size != r:
            self._photos = _corner_photos(self, r, self._fill, self._bg)
            self._photos_size = r
        nw, ne, sw, se = self._photos
        self.create_image(x0, 0, image=nw, anchor="nw")
        self.create_image(x0 + bw - r, 0, image=ne, anchor="nw")
        self.create_image(x0, bh - r, image=sw, anchor="nw")
        self.create_image(x0 + bw - r, bh - r, image=se, anchor="nw")
        self.create_rectangle(x0 + r, 0, x0 + bw - r, bh, fill=self._fill, outline=self._fill)
        self.create_rectangle(x0, r, x0 + r, bh - r, fill=self._fill, outline=self._fill)
        self.create_rectangle(x0 + bw - r, r, x0 + bw, bh - r, fill=self._fill, outline=self._fill)
        self.coords(item, x0 + pad_x, pad_y)
        self.tag_raise(item)


class RoundButton(tk.Canvas):
    """Круглая кнопка «отправить / остановить» (как в чатах): стрелка вверх или квадрат; настраивается как кнопка ttk.

    Понимает `configure(text=..., state=..., command=...)` и `cget("text"|"state")`: «Стоп» рисует квадрат,
    любой другой текст стрелку. Доступность задаёт цвет круга.
    """

    def __init__(self, master, theme, *, command=None, diameter: int = 34, background: str | None = None):
        palette = theme.palette
        self._d = theme.px(diameter)
        self._bg = background or palette.surface
        super().__init__(master, width=self._d, height=self._d, background=self._bg,
                         highlightthickness=0, borderwidth=0, cursor="hand2")
        self._palette = palette
        self._theme = theme
        self._command = command
        self._state = "normal"
        self._text = "Отправить"
        self._hover = False
        self._photos: dict[str, tk.PhotoImage] = {}
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self._draw()

    # --- как у ttk.Button
    def configure(self, cnf=None, **kw):  # noqa: D401 - совместимость с ttk.Button
        redraw = False
        if cnf:
            kw = {**cnf, **kw}
        for key in ("text", "state", "command"):
            if key in kw:
                value = kw.pop(key)
                if key == "command":
                    self._command = value
                else:
                    setattr(self, "_" + key, str(value))
                    redraw = True
        if kw:
            super().configure(**kw)
        if redraw:
            self._draw()
        return None

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)

    def _set_hover(self, value: bool) -> None:
        self._hover = value and self._state != "disabled"
        self._draw()

    def _on_click(self, _event=None) -> None:
        if self._state != "disabled" and self._command is not None:
            self._command()

    def _circle(self, color: str) -> tk.PhotoImage:
        photo = self._photos.get(color)
        if photo is None:
            img = raster.Image(self._d, self._d)
            img.flood(self._bg)
            img.circle(self._d / 2, self._d / 2, self._d / 2 - 0.5, fill=color)
            photo = tk.PhotoImage(master=self, data=img.to_base64_png())
            self._photos[color] = photo
        return photo

    def _draw(self) -> None:
        p, d = self._palette, self._d
        disabled = self._state == "disabled"
        circle = p.disabled_bg if disabled else (p.accent_hover if self._hover else p.accent)
        glyph = p.disabled_text if disabled else p.on_accent
        self.delete("all")
        self.create_image(0, 0, image=self._circle(circle), anchor="nw")
        c, w = d / 2, max(2, round(d * 0.07))
        if self._text == "Стоп":
            s = d * 0.2
            self.create_rectangle(c - s, c - s, c + s, c + s, fill=glyph, outline=glyph)
        else:
            s = d * 0.22
            self.create_line(c, c + s, c, c - s, fill=glyph, width=w, capstyle="round")
            self.create_line(c - s, c - s * 0.1, c, c - s, c + s, c - s * 0.1, fill=glyph, width=w,
                             capstyle="round", joinstyle="round")
