"""Полоса результата в окнах модов (вместо журнала): получилось или нет, почему и что делать.

Виды: ok (зелёная), error (красная), warn (жёлтая: сделано не всё), info (нейтральная: отменено, нечего делать).
Технический журнал не показывается, он открывается кнопкой «Подробности».
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

TITLES = {"ok": "Готово", "error": "Не получилось", "warn": "Обратите внимание", "info": "Сообщение"}
MAX_LINES = 5


class ResultBar:
    """Скрыта, пока нечего сказать. Размещается вызывающим через grid (`frame`)."""

    def __init__(self, theme, parent: tk.Misc, details: Callable[[], str]):
        t = self.theme = theme
        self._details = details
        self.kind = ""
        self.title = ""
        self.lines: list[str] = []
        self.window: tk.Toplevel | None = None
        self.frame = ttk.Frame(parent, style="ResultOk.TFrame", padding=(t.px(12), t.px(8)))
        self.frame.columnconfigure(0, weight=1)
        self.title_label = ttk.Label(self.frame, style="ResultOk.Title.TLabel", justify="left")
        self.title_label.grid(row=0, column=0, sticky="w")
        self.text_label = ttk.Label(self.frame, style="ResultOk.TLabel", justify="left")
        self.text_label.grid(row=1, column=0, columnspan=3, sticky="w")
        self.more = ttk.Button(self.frame, text="Подробности", style="ResultOk.TButton", command=self.show_details)
        self.more.grid(row=0, column=1, padx=(t.pad_small, 0))
        self.close = ttk.Button(self.frame, text="✕", width=3, style="ResultOk.TButton", command=self.hide)
        self.close.grid(row=0, column=2, padx=(t.px(4), 0))
        self.frame.bind("<Configure>", self._wrap, add="+")

    def _wrap(self, event) -> None:
        width = max(self.theme.px(160), event.width - self.theme.px(28))
        self.text_label.configure(wraplength=width)
        self.title_label.configure(wraplength=max(self.theme.px(120), width - self.theme.px(180)))

    def show(self, kind: str, title: str = "", lines: list[str] | None = None) -> None:
        self.kind, self.title = kind, title or TITLES[kind]
        self.lines = [line for line in (lines or []) if line.strip()]
        style = f"Result{kind.capitalize()}"
        self.frame.configure(style=f"{style}.TFrame")
        self.title_label.configure(text=self.title, style=f"{style}.Title.TLabel")
        shown = self.lines[:MAX_LINES]
        if len(self.lines) > MAX_LINES:
            shown.append(f"И ещё {len(self.lines) - MAX_LINES}: см. «Подробности».")
        self.text_label.configure(text="\n".join(shown), style=f"{style}.TLabel")
        if shown:
            self.text_label.grid()
        else:
            self.text_label.grid_remove()
        for button in (self.more, self.close):
            button.configure(style=f"{style}.TButton")
        self.frame.grid()

    def hide(self) -> None:
        self.kind, self.title, self.lines = "", "", []
        self.frame.grid_remove()

    @property
    def text(self) -> str:
        """Всё, что сейчас написано на полосе (для тестов)."""
        return "\n".join([self.title, *self.lines]) if self.kind else ""

    def show_details(self) -> None:
        if self.window is not None and self.window.winfo_exists():
            self.window.destroy()
        t, p = self.theme, self.theme.palette
        top = self.window = tk.Toplevel(self.frame.winfo_toplevel())
        top.title("Подробности для разбора ошибок")
        top.configure(background=p.bg)
        top.transient(self.frame.winfo_toplevel())
        top.columnconfigure(0, weight=1)
        top.rowconfigure(0, weight=1)
        text = tk.Text(top, width=90, height=20, wrap="word", font=t.font_mono, relief="flat", borderwidth=0,
                       background=p.log_bg, foreground=p.log_text, highlightthickness=0, padx=t.px(10), pady=t.px(8))
        text.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=t.pad, pady=t.pad)
        content = self._details().strip() or "Подробностей нет."
        text.insert("end", content)
        text.see("end")
        text.configure(state="disabled")

        def copy() -> None:
            top.clipboard_clear()
            top.clipboard_append(content)

        ttk.Button(top, text="Скопировать", command=copy).grid(row=1, column=0, sticky="w", padx=t.pad,
                                                              pady=(0, t.pad))
        ttk.Button(top, text="Закрыть", command=top.destroy).grid(row=1, column=1, sticky="e", padx=t.pad,
                                                                  pady=(0, t.pad))
        top.bind("<Escape>", lambda _e: top.destroy())
