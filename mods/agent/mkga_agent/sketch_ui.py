"""Окно наброска поверх снимка вида (задача A37).

Человек рисует на снимке модели: перо, маркер, линия, круг, прямоугольник, метка с подписью, ластик, обрезка,
отмена и повтор. «Приложить» отдаёт PNG с нарисованным и текст к нему (`mkga.ai.sketch.describe`) и закрывает окно.
Фигуры хранятся в пикселях исходного снимка (`mkga.ai.sketch.Sketch`), на экране рисуются в уменьшенном виде:
Tk показывает PNG только целыми кратностями (`subsample`).
"""

from __future__ import annotations

import base64
import math
import tkinter as tk
from tkinter import simpledialog, ttk
from typing import Callable

from mkga import png
from mkga.ai import sketch as sk
from mkga.ui.theme import LIGHT, apply_theme, geometry_over, screen_size

__all__ = ["SketchWindow", "open_sketch"]

TOOLS = [("pen", "Перо"), ("marker", "Маркер"), ("line", "Линия"), ("circle", "Круг"),
         ("rect", "Прямоугольник"), ("label", "Метка"), ("erase", "Ластик"), ("crop", "Обрезка")]
WIDTHS = {"тонко": 3, "обычно": 5, "толсто": 9}


class SketchWindow(tk.Toplevel):
    """`on_done(png_bytes, text)` вызывается по «Приложить»; «Отмена» ничего не отдаёт."""

    def __init__(self, master: tk.Misc, base_png: bytes, view_text: str = "",
                 on_done: Callable[[bytes, str], None] | None = None, theme=None):
        owner = master.winfo_toplevel()
        super().__init__(owner)
        self.theme = (theme or getattr(owner, "theme", None) or getattr(owner, "_mkga_theme", None)
                      or apply_theme(self, LIGHT))
        t, p = self.theme, self.theme.palette
        self.base = base_png
        self.view_text = view_text
        self.on_done = on_done
        self.sketch = sk.Sketch()
        header = png.read_header(base_png)
        self.img_w, self.img_h = header.width, header.height
        self.tool = tk.StringVar(value="pen")
        self.color_name = tk.StringVar(value="красный")
        self.width_name = tk.StringVar(value="обычно")
        self._current: sk.Shape | None = None
        self._start: tuple[float, float] | None = None
        self._temp: list[int] = []
        self._crop_item: int | None = None
        self._photo = tk.PhotoImage(master=self, data=base64.b64encode(base_png).decode("ascii"))
        screen_w, screen_h = screen_size(self)
        max_w, max_h = max(t.px(400), screen_w - t.px(120)), max(t.px(300), screen_h - t.px(380))
        # масштаб показа = zoom / sub: большие снимки уменьшаются, маленькие (284x302 при 110 dpi) растут
        want_w = min(max_w, t.px(560))
        if self.img_w < want_w and self.img_h < max_h:
            self._zoom = max(1, min(int(max_w // self.img_w), int(max_h // self.img_h), math.ceil(want_w / self.img_w), 2))
            self._sub = 1
        else:
            self._zoom, self._sub = 1, max(1, math.ceil(max(self.img_w / max_w, self.img_h / max_h)))
        if self._zoom > 1:
            self._photo = self._photo.zoom(self._zoom, self._zoom)
        if self._sub > 1:
            self._photo = self._photo.subsample(self._sub, self._sub)
        self.scale = self._zoom / self._sub          # пиксель экрана на пиксель снимка
        self.done = False

        self.title("MKGA: набросок на снимке вида")
        self.transient(owner)
        self.configure(background=p.bg)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self._build()
        min_w, min_h = min(t.px(820), screen_w - t.px(40)), min(t.px(420), screen_h - t.px(230))
        width = max(min_w, min(self._photo.width() + t.px(32), screen_w - t.px(40)))
        height = max(min_h, min(self._photo.height() + t.px(150), screen_h - t.px(230)))
        self.minsize(min_w, min_h)
        self.geometry(geometry_over(owner, width, height))
        self.bind("<Control-z>", lambda _e: self.undo())
        self.bind("<Control-y>", lambda _e: self.redo())

    # ------------------------------------------------------------------ построение

    def _build(self) -> None:
        t = self.theme
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        bar = ttk.Frame(self, padding=(t.pad_small, t.pad_small))
        bar.grid(row=0, column=0, sticky="ew")
        self.tool_buttons: dict[str, tk.Radiobutton] = {}
        for key, title in TOOLS:
            p = t.palette
            button = tk.Radiobutton(bar, text=title, value=key, variable=self.tool, indicatoron=False,
                                    command=self._tool_changed, background=p.surface, foreground=p.text,
                                    selectcolor=p.accent_soft, activebackground=p.accent_soft,
                                    activeforeground=p.text, relief="flat", borderwidth=1,
                                    highlightthickness=0, padx=t.px(8), pady=t.px(4))
            button.pack(side="left", padx=(0, t.px(3)))
            self.tool_buttons[key] = button
        bar2 = ttk.Frame(self, padding=(t.pad_small, 0))
        bar2.grid(row=1, column=0, sticky="ew")
        ttk.Label(bar2, text="Цвет").pack(side="left")
        ttk.Combobox(bar2, textvariable=self.color_name, values=list(sk.COLORS), width=9,
                     state="readonly").pack(side="left", padx=(t.px(4), t.pad_small))
        ttk.Label(bar2, text="Толщина").pack(side="left")
        ttk.Combobox(bar2, textvariable=self.width_name, values=list(WIDTHS), width=8,
                     state="readonly").pack(side="left", padx=(t.px(4), t.pad_small))
        self.undo_btn = ttk.Button(bar2, text="Отменить", command=self.undo)
        self.undo_btn.pack(side="left", padx=(0, t.px(4)))
        self.redo_btn = ttk.Button(bar2, text="Повторить", command=self.redo)
        self.redo_btn.pack(side="left", padx=(0, t.px(4)))
        self.clear_crop_btn = ttk.Button(bar2, text="Снять обрезку", command=self.clear_crop)
        self.clear_crop_btn.pack(side="left")
        self.canvas = tk.Canvas(self, width=self._photo.width(), height=self._photo.height(), highlightthickness=0,
                                background=self.theme.palette.surface, cursor="crosshair")
        self.canvas.grid(row=2, column=0, sticky="nsew", padx=t.pad_small, pady=t.pad_small)
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        foot = ttk.Frame(self, padding=(t.pad_small, 0, t.pad_small, t.pad_small))
        foot.grid(row=3, column=0, sticky="ew")
        self.hint = ttk.Label(foot, text="Нарисуйте и нажмите «Приложить».", style="Muted.TLabel")
        self.hint.pack(side="left")
        ttk.Button(foot, text="Отмена", command=self.cancel).pack(side="right")
        self.ok_btn = ttk.Button(foot, text="Приложить", style="Accent.TButton", command=self.apply)
        self.ok_btn.pack(side="right", padx=(0, t.px(6)))
        self._update_buttons()

    # ------------------------------------------------------------------ мышь

    def _img(self, x: float, y: float) -> tuple[float, float]:
        return (max(0.0, min(self.img_w - 1.0, x / self.scale)), max(0.0, min(self.img_h - 1.0, y / self.scale)))

    def _scr(self, point: tuple[float, float]) -> tuple[float, float]:
        return point[0] * self.scale, point[1] * self.scale

    def _color(self) -> tuple[int, int, int]:
        return sk.COLORS.get(self.color_name.get(), (230, 40, 40))

    def _width(self) -> int:
        return WIDTHS.get(self.width_name.get(), 5)

    def _tool_changed(self) -> None:
        tool = self.tool.get()
        texts = {"label": "Щёлкните там, где нужна метка, и введите подпись.",
                 "erase": "Щёлкните по фигуре, чтобы убрать её.",
                 "crop": "Протяните рамку: в задание уйдёт только она."}
        self.hint.configure(text=texts.get(tool, "Нарисуйте и нажмите «Приложить»."))

    def _press(self, event) -> None:
        tool = self.tool.get()
        point = self._img(event.x, event.y)
        if tool == "erase":
            if self.sketch.remove_at(*point, reach=10 / self.scale):
                self._redraw()
            return
        if tool == "label":
            text = simpledialog.askstring("Подпись метки", "Что здесь? (например: отверстие Ø6)", parent=self)
            if text is None:
                return
            self.sketch.add(sk.Shape("label", [point], self._color(), self._width(), text=text.strip()))
            self._redraw()
            return
        self._start = point
        if tool in ("pen", "marker"):
            self._current = sk.Shape(tool, [point], self._color(), self._width())
        else:
            self._current = None

    def _drag(self, event) -> None:
        if self._start is None:
            return
        tool = self.tool.get()
        point = self._img(event.x, event.y)
        if tool in ("pen", "marker") and self._current is not None:
            last = self._current.points[-1]
            self._current.points.append(point)
            color = self._hex(self._color())
            width = self._width() * (3 if tool == "marker" else 1) * self.scale
            self._temp.append(self.canvas.create_line(*self._scr(last), *self._scr(point), fill=color, width=width,
                                                      capstyle="round", stipple="gray50" if tool == "marker" else ""))
            return
        self._clear_temp()
        a, b = self._scr(self._start), self._scr(point)
        if tool == "line":
            self._temp.append(self.canvas.create_line(*a, *b, fill=self._hex(self._color()),
                                                      width=self._width() * self.scale))
        elif tool in ("rect", "circle"):
            make = self.canvas.create_rectangle if tool == "rect" else self.canvas.create_oval
            self._temp.append(make(*a, *b, outline=self._hex(self._color()), width=self._width() * self.scale))
        elif tool == "crop":
            self._temp.append(self.canvas.create_rectangle(*a, *b, outline="#ffffff", dash=(4, 3), width=2))

    def _release(self, event) -> None:
        if self._start is None:
            return
        tool = self.tool.get()
        point = self._img(event.x, event.y)
        start, self._start = self._start, None
        self._clear_temp()
        if tool in ("pen", "marker") and self._current is not None:
            if len(self._current.points) == 1:
                self._current.points.append(point)
            self.sketch.add(self._current)
        elif tool in ("line", "rect", "circle"):
            if abs(point[0] - start[0]) + abs(point[1] - start[1]) >= 4:
                self.sketch.add(sk.Shape(tool, [start, point], self._color(), self._width()))
        elif tool == "crop":
            if abs(point[0] - start[0]) >= 8 and abs(point[1] - start[1]) >= 8:
                self.sketch.crop = (int(min(start[0], point[0])), int(min(start[1], point[1])),
                                    int(max(start[0], point[0])), int(max(start[1], point[1])))
        self._current = None
        self._redraw()

    # ------------------------------------------------------------------ рисование

    @staticmethod
    def _hex(color: tuple[int, int, int]) -> str:
        return "#%02x%02x%02x" % color

    def _clear_temp(self) -> None:
        for item in self._temp:
            self.canvas.delete(item)
        self._temp = []

    def _redraw(self) -> None:
        self.canvas.delete("shape")
        for shape in self.sketch.shapes:
            color = self._hex(shape.color)
            width = shape.width * self.scale
            if shape.kind == "label":
                x, y = self._scr(shape.points[0])
                r = sk.LABEL_RADIUS * self.scale
                self.canvas.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="#ffffff", width=2,
                                        tags="shape")
                self.canvas.create_text(x, y, text=str(shape.number), fill="#ffffff", font=("TkDefaultFont", 10, "bold"),
                                        tags="shape")
                continue
            line = sk._outline(shape)
            coords = [c for point in line for c in self._scr(point)]
            if len(coords) < 4:
                coords += coords
            self.canvas.create_line(*coords, fill=color, width=width * (3 if shape.kind == "marker" else 1),
                                    capstyle="round", joinstyle="round", tags="shape",
                                    stipple="gray50" if shape.kind == "marker" else "")
        self.canvas.delete("crop")
        if self.sketch.crop is not None:
            x1, y1, x2, y2 = self.sketch.crop
            a, b = self._scr((x1, y1)), self._scr((x2, y2))
            self.canvas.create_rectangle(*a, *b, outline="#ffffff", dash=(4, 3), width=2, tags="crop")
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.undo_btn.state(["!disabled"] if self.sketch.shapes else ["disabled"])
        self.redo_btn.state(["!disabled"] if self.sketch._redo else ["disabled"])
        self.clear_crop_btn.state(["!disabled"] if self.sketch.crop else ["disabled"])

    # ------------------------------------------------------------------ действия

    def undo(self) -> None:
        if self.sketch.undo():
            self._redraw()

    def redo(self) -> None:
        if self.sketch.redo():
            self._redraw()

    def clear_crop(self) -> None:
        self.sketch.crop = None
        self._redraw()

    def result(self) -> tuple[bytes, str]:
        """PNG с нарисованным и текст к нему (без закрытия окна: для тестов и «Приложить»)."""
        data = sk.render(self.base, self.sketch.shapes, self.sketch.crop)
        return data, sk.describe(self.sketch, self.view_text)

    def apply(self) -> None:
        data, text = self.result()
        self.done = True
        callback = self.on_done
        self.destroy()
        if callback is not None:
            callback(data, text)

    def cancel(self) -> None:
        self.destroy()


def open_sketch(master: tk.Misc, base_png: bytes, view_text: str = "",
                on_done: Callable[[bytes, str], None] | None = None, theme=None) -> SketchWindow:
    """Открыть окно наброска поверх PNG-снимка."""
    return SketchWindow(master, base_png, view_text, on_done, theme)
