"""Отдельное окно мода поверх КОМПАС: полоса «Держать поверх КОМПАС / Вернуть в хаб».

Подключается само (`WindowBase.mainloop`) всем модам с ``"window": true`` в манифесте; коду мода ничего
делать не нужно. Два необязательных метода окна: ``leave_reason()`` — почему сейчас нельзя переехать
(пустая строка: можно), ``save_choices()`` — сохранить выбранное перед переездом.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk

from .. import overlay
from ..manifest import ManifestError, load_manifest
from ..single_instance import InstanceServer
from . import dock

POP_OUT_TEXT = "Открыть поверх КОМПАС"
POP_OUT_HINT = "Маленькое окно, которое не прячется за КОМПАС"
RETURN_TEXT = "Вернуть в хаб"
TOPMOST_TEXT = "Держать поверх КОМПАС"


def supported(ctx) -> bool:
    try:
        return load_manifest(ctx.mod_dir).window
    except (ManifestError, OSError, TypeError, AttributeError):
        return False


def leave_reason(mod) -> str:
    ask = getattr(mod, "leave_reason", None)
    return str(ask() or "") if callable(ask) else ""


def save_choices(mod) -> None:
    save = getattr(mod, "save_choices", None)
    if callable(save):
        save()


class Overlay:
    """Полоса и сервер команд одного отдельного окна. `serve=False`: только вид (снимки, тесты)."""

    def __init__(self, window, *, serve: bool = True):
        self.window = window
        self.server: InstanceServer | None = None
        t, root = window.theme, window.root
        window._page_row = 1                                    # страница окна уезжает под полосу
        root.rowconfigure(0, weight=0)
        root.rowconfigure(1, weight=1)
        window.page.grid_configure(row=1)
        self.bar = ttk.Frame(root, padding=(t.pad, t.pad_small, t.pad, 0))
        self.bar.grid(row=0, column=0, sticky="ew")
        self.bar.columnconfigure(0, weight=1)
        settings = window.ctx.settings
        self.topmost_var = tk.BooleanVar(master=root, value=bool(settings.get("window.topmost", True)))
        ttk.Checkbutton(self.bar, text=TOPMOST_TEXT, variable=self.topmost_var,
                        command=self._toggle_topmost).grid(row=0, column=0, sticky="w")
        self.return_button = ttk.Button(self.bar, text=RETURN_TEXT, command=self.return_to_hub)
        self.return_button.grid(row=0, column=1, sticky="e")
        window.register("overlay_command", self._on_command)
        self._apply_topmost()
        if serve:
            try:
                self.server = InstanceServer(lambda cmd: window.post("overlay_command", str(cmd.get("cmd"))),
                                             overlay.window_info_path(window.ctx.data_dir))
            except OSError as exc:
                window.log(f"Второй запуск не сможет найти это окно: {exc}", tag="muted")

    def _toggle_topmost(self) -> None:
        self.window.ctx.settings.set("window.topmost", bool(self.topmost_var.get()))
        self._apply_topmost()

    def _apply_topmost(self) -> None:
        self.window.root.attributes("-topmost", bool(self.topmost_var.get()))

    def _on_command(self, cmd: str) -> None:
        if cmd == "show":
            self.show()
        elif cmd == "close" and not leave_reason(self.window):
            self.window.close()

    def show(self) -> None:
        root = self.window.root
        if root.state() in ("iconic", "withdrawn"):
            root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.focus_force()
        root.after(1200, self._apply_topmost)

    def return_to_hub(self) -> None:
        reason = leave_reason(self.window)
        if reason:
            messagebox.showinfo("Пока нельзя", reason, parent=self.window.root)
            return
        save_choices(self.window)
        ctx = self.window.ctx
        self.stop()                                             # иначе хаб нашёл бы это окно и показал его
        overlay.remember_mode(ctx.data_dir, overlay.TAB)        # и дальше мод открывается вкладкой
        try:
            overlay.return_to_hub(ctx.mod_dir.parent, ctx.mod_id)
        except OSError as exc:
            messagebox.showerror("Хаб не открылся", str(exc), parent=self.window.root)
            return
        self.window.close()

    def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None

    def place_near_kompas(self) -> None:
        """Встать в правый верхний угол окна КОМПАС (только Windows; сам КОМПАС не двигается)."""
        if os.name != "nt":
            return
        window = self.window
        try:
            api = dock.Win32()
            hwnd = api.find_kompas()
            if not hwnd or api.is_minimized(hwnd):
                return
            frame = api.frame_rect(hwnd)
            window.root.update_idletasks()
            x = frame.right - window.root.winfo_width() - window.theme.px(24)
            y = frame.top + window.theme.px(96)
            y = min(y, window.root.winfo_screenheight() - window.root.winfo_height() - window.theme.px(72))
            window.root.geometry(f"+{max(frame.left, x)}+{max(0, y)}")
        except OSError as exc:
            window.log(f"Не удалось поставить окно рядом с КОМПАС: {exc}", tag="muted")
