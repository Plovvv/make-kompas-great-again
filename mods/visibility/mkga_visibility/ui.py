"""Окно мода «Показать только выбранное»: три кнопки поверх КОМПАС.

Раз в секунду с небольшим окно читает открытую сборку и выделенное и пишет, сколько компонентов будет
скрыто. Чтение и действия идут в рабочих потоках со своим подключением к КОМПАСу; виджеты трогает только
главный поток.
"""

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import ttk

from mkga.core import visibility as V
from mkga.core.kompas import KompasError, KompasVersionError, com_thread
from mkga.release_stage import label as stage_label
from mkga.ui import dock
from mkga.ui.base import WindowBase
from mkga.ui.theme import LIGHT, Palette

POLL_MS = 1500
TITLE = "Показать только выбранное"
FASTENER_CHOICES = ((V.FASTENERS_SAME, "как всё остальное"), (V.FASTENERS_KEEP, "не трогать"),
                    (V.FASTENERS_HIDE, "скрывать весь"))


class VisibilityWindow(WindowBase):
    def __init__(self, ctx, *, version: str = "", palette: Palette = LIGHT, parent=None):
        self.snapshots = None
        self.fastener_cache: dict[str, bool] = {}
        self._polling = False
        self._poll_blocked = False
        self._poll_id = None
        super().__init__(ctx, f"{TITLE}: MKGA", size=(440, 640), min_size=(360, 520), palette=palette, parent=parent)
        self.snapshots = V.Snapshots(ctx.data_dir, log=self.log)
        settings = ctx.settings
        saved = settings.get("fasteners", V.FASTENERS_SAME)
        self.fastener_var = tk.StringVar(value=saved if saved in dict(FASTENER_CHOICES) else V.FASTENERS_SAME)
        self.topmost_var = tk.BooleanVar(value=bool(settings.get("topmost", True)))
        self.register("state", self._show_state)
        self._build(version or "0.1.0")
        self._apply_topmost()

    # --- построение -------------------------------------------------------------------------------
    def _build(self, version: str) -> None:
        t, root = self.theme, self.page
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)
        header = ttk.Frame(root, padding=(t.pad, t.pad, t.pad, t.pad_small))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=TITLE, style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text=f"Версия мода {stage_label(version)}", style="Small.Muted.TLabel").grid(
            row=1, column=0, sticky="w")

        card = t.card(root)
        card.grid(row=1, column=0, sticky="ew", padx=t.pad)
        card.columnconfigure(0, weight=1)
        self.doc_var = tk.StringVar(value="Ищу открытую сборку…")
        self.count_var = tk.StringVar(value="")
        self.only_var = tk.StringVar(value="Выделите компоненты в КОМПАС")
        self.hide_var = tk.StringVar(value="")
        self.back_var = tk.StringVar(value="")
        wrap = t.px(360)

        def label(row, var, style, pady=0):
            item = ttk.Label(card, textvariable=var, style=style, wraplength=wrap, justify="left")
            item.grid(row=row, column=0, sticky="w", pady=pady)

            def show(*_args) -> None:       # пустая подпись не должна оставлять дыру между кнопками
                if var.get():
                    item.grid()
                else:
                    item.grid_remove()

            var.trace_add("write", show)
            show()
            return item

        label(0, self.doc_var, "Card.Heading.TLabel")
        label(1, self.count_var, "Card.Muted.TLabel", (0, t.pad_small))
        self.only_button = self._button(card, 2, "Оставить только выделенное", "Card.Primary.TButton",
                                        V.MODE_ONLY)
        label(3, self.only_var, "Card.Small.Muted.TLabel", (t.px(2), t.pad_small))
        self.hide_button = self._button(card, 4, "Скрыть выделенное", "Card.TButton", V.MODE_HIDE)
        label(5, self.hide_var, "Card.Small.Muted.TLabel", (t.px(2), t.pad_small))
        self.back_button = self._button(card, 6, "Вернуть как было", "Card.TButton", None)
        label(7, self.back_var, "Card.Small.Muted.TLabel", (t.px(2), t.pad_small))

        ttk.Separator(card).grid(row=8, column=0, sticky="ew", pady=(0, t.pad_small))
        ttk.Label(card, text="Крепёж (раздел «Стандартные изделия»)", style="Card.TLabel").grid(
            row=9, column=0, sticky="w")
        choices = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        choices.grid(row=10, column=0, sticky="w")
        for value, text in FASTENER_CHOICES:
            ttk.Radiobutton(choices, text=text, value=value, variable=self.fastener_var, style="Card.TRadiobutton",
                            command=self._save_settings).pack(anchor="w")
        ttk.Checkbutton(card, text="Окно поверх остальных", variable=self.topmost_var, style="Card.TCheckbutton",
                        command=self._save_settings).grid(row=11, column=0, sticky="w", pady=(t.pad_small, 0))

        log_card = self.build_log_card(root, height=4)
        self.log_text.configure(width=40)          # иначе поле журнала диктует ширину маленького окна
        log_card.grid(row=2, column=0, sticky="nsew", padx=t.pad, pady=t.pad)
        self._set_enabled(None)

    def _button(self, parent, row: int, text: str, style: str, mode: str | None) -> ttk.Button:
        command = self.restore if mode is None else (lambda: self.hide(mode))
        button = ttk.Button(parent, text=text, style=style, command=command)
        button.grid(row=row, column=0, sticky="ew", pady=(0, self.theme.px(2)))
        return button

    # --- настройки и положение окна ---------------------------------------------------------------
    def _save_settings(self) -> None:
        self.ctx.settings.set("fasteners", self.fastener_var.get())
        self.ctx.settings.set("topmost", bool(self.topmost_var.get()))
        self._apply_topmost()

    def _apply_topmost(self) -> None:
        if not self.embedded:
            self.root.attributes("-topmost", bool(self.topmost_var.get()))

    def place_near_kompas(self) -> None:
        """Встать в правый верхний угол окна КОМПАС (только Windows; сам КОМПАС не двигается)."""
        if self.embedded or os.name != "nt":
            return
        try:
            api = dock.Win32()
            hwnd = api.find_kompas()
            if not hwnd or api.is_minimized(hwnd):
                return
            frame = api.frame_rect(hwnd)
            self.root.update_idletasks()
            x = frame.right - self.root.winfo_width() - self.theme.px(24)
            y = frame.top + self.theme.px(160)
            self.root.geometry(f"+{max(frame.left, x)}+{max(0, y)}")
        except OSError as exc:
            self.log(f"Не удалось поставить окно рядом с КОМПАС: {exc}", tag="muted")

    # --- опрос ------------------------------------------------------------------------------------
    def start_polling(self) -> None:
        self._tick()

    def _tick(self) -> None:
        if self._closing:
            return
        self.poll()
        self._poll_id = self.root.after(POLL_MS, self._tick)

    def poll(self) -> None:
        """Прочитать сборку в отдельном потоке (если не идёт действие и прошлое чтение закончилось)."""
        if self._busy or self._polling or self._poll_blocked:
            return
        self._polling = True
        mode = self.fastener_var.get()

        def work() -> None:
            with com_thread():
                try:
                    self.post("state", self._read_state(mode))
                except V.NoAssembly as exc:
                    self.post("state", str(exc))
                except KompasVersionError as exc:
                    self._poll_blocked = True
                    self.post("state", str(exc))
                except Exception as exc:  # noqa: BLE001 - КОМПАС закрыт или занят: спросим позже
                    self.post("state", f"КОМПАС не отвечает: {exc}" if isinstance(exc, KompasError)
                              else "КОМПАС не подключён")
                finally:
                    self.ctx.reset_kompas()

        threading.Thread(target=work, daemon=True).start()

    def _read_state(self, mode: str) -> V.Preview:
        view = V.read(self.ctx.kompas(), light=True)
        found = set()
        if mode != V.FASTENERS_SAME:
            found = V.fasteners(self.ctx.kompas(), view, self.fastener_cache, open_files=False)
        return V.preview(view, mode, found, self.snapshots.get(view.key) is not None)

    def _show_state(self, state) -> None:
        self._polling = False
        if isinstance(state, str):
            self.doc_var.set("Нет открытой сборки")
            self.count_var.set(state)
            self.only_var.set("")
            self.hide_var.set("")
            self.back_var.set("")
            self._set_enabled(None)
            return
        p = state
        approx = "" if self.fastener_var.get() == V.FASTENERS_SAME else "примерно "
        self.doc_var.set(p.title)
        self.count_var.set(f"Компонентов: {p.total}, скрыто сейчас: {p.hidden}, выделено: {p.selected}")
        if p.selected:
            self.only_var.set(f"Будет скрыто {approx}{p.hide_only} из {p.total}")
            self.hide_var.set(f"Будет скрыто {approx}{p.hide_selected} из {p.total}")
        else:
            self.only_var.set("Выделите компоненты на виде или в дереве")
            self.hide_var.set("")
        self.back_var.set("Вернёт видимость, какой она была до первого нажатия" if p.has_snapshot
                          else "Мод пока ничего не скрывал")
        self._set_enabled(p)

    def _set_enabled(self, state: V.Preview | None) -> None:
        free = not self._busy
        for button, on in ((self.only_button, bool(state and state.selected)),
                           (self.hide_button, bool(state and state.selected)),
                           (self.back_button, bool(state and state.has_snapshot))):
            button.state(["!disabled"] if on and free else ["disabled"])

    def on_busy_changed(self, busy: bool) -> None:
        if not hasattr(self, "back_button"):
            return
        if busy:
            self._set_enabled(None)
        else:
            self.poll()

    # --- действия (рабочий поток) -----------------------------------------------------------------
    def hide(self, mode: str) -> None:
        fastener_mode = self.fastener_var.get()

        def action(ctx) -> None:
            kompas = ctx.kompas()
            view = V.read(kompas)
            found = set()
            if fastener_mode != V.FASTENERS_SAME:
                found = V.fasteners(kompas, view, self.fastener_cache)
                ctx.log(f"Крепёж в сборке: {len(found)}", tag="muted")
            result = V.apply(view, mode, self.snapshots, fastener_mode, found)
            if result.hidden or result.shown:
                shown = f", показано: {result.shown}" if result.shown else ""
                ctx.log(f"Скрыто: {result.hidden} из {result.total}{shown}.", tag="ok")
            elif not result.failed:
                ctx.log("Менять нечего: вид уже такой.", tag="muted")
            self._report(ctx, result)

        self.run_in_background(action, "Видимость")

    def restore(self) -> None:
        def action(ctx) -> None:
            view = V.read(ctx.kompas())
            result = V.restore(view, self.snapshots)
            ctx.log(f"Видимость возвращена: показано {result.shown}, скрыто обратно {result.hidden}.", tag="ok")
            if result.missing:
                ctx.log(f"Не найдено компонентов из снимка: {result.missing} (удалены или заменены). "
                        "Их снимок сохранён.", tag="error")
            self._report(ctx, result)

        self.run_in_background(action, "Возврат видимости")

    def _report(self, ctx, result: V.Result) -> None:
        if result.failed:
            ctx.log(f"КОМПАС не сменил видимость у {len(result.failed)}: {', '.join(result.failed[:5])}",
                    tag="error")
        if result.became_changed:
            ctx.log("КОМПАС теперь считает сборку изменённой. Мод её не сохраняет: решаете вы.", tag="muted")

    # --- закрытие ---------------------------------------------------------------------------------
    def _on_close(self) -> None:
        self.close()                    # без вопроса «закрыть всё равно?»: во время действия не закрываем

    def close(self) -> bool:
        if self._busy:
            # поток действия мог выключить перерисовку окна КОМПАС: дать ему закончить и включить обратно
            self.log("Идёт смена видимости: закройте окно, когда она закончится.", tag="muted")
            return False
        if self._poll_id is not None and not self._closing:
            try:
                self.root.after_cancel(self._poll_id)
            except tk.TclError:
                pass
            self._poll_id = None
        return super().close()


def run_app(ctx) -> None:
    window = VisibilityWindow(ctx)
    window.fit_min_size()
    window.place_near_kompas()
    window.start_polling()
    window.mainloop()
