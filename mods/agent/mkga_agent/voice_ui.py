"""Голосовой ввод в окне агента: кнопка микрофона у поля ввода и окно «Голосовой ввод» (скачать, выключить, удалить).

Кнопка видна всегда, а сама функция выключена, пока человек не согласится скачать модель: до этого нажатие на
микрофон открывает окно с предупреждением. Распознанный текст только вставляется в поле:
отправляет человек. Логика без окна: `mkga.ai.voice` и `mkga.ai.microphone`.
"""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from mkga.ai import microphone, voice
from mkga.ui import raster, vector
from mkga.ui.theme import geometry_over

__all__ = ["VoiceControl", "VoiceDialog", "explanation"]

BUTTON_KEY = "voice.button"        # показывать ли кнопку; по умолчанию да
MAX_SECONDS = 120
MIN_SECONDS = 0.4


def explanation(pin: dict | None = None) -> str:
    size = voice.megabytes(voice.download_bytes(pin))
    return ("Голосовой ввод: нажали на микрофон, сказали, нажали ещё раз, и текст окажется "
            "в поле. Отправляете его вы сами.\n\n"
            "Речь распознаётся только на этом компьютере. Запись никуда не отправляется и после распознавания "
            "удаляется. Интернет нужен один раз, чтобы скачать модель. Русский язык.\n\n"
            f"Будет скачано {size} МБ с github.com: модель GigaAM v3 (Сбер) и программа распознавания "
            f"sherpa-onnx. На диске они займут около {voice.megabytes(254_000_000)} МБ в папке\n{voice.voice_dir()}\n\n"
            "Удалить их можно в любой момент в этом же окне.")


class MicButton(tk.Canvas):
    """Кнопка-значок: микрофон, во время записи красный круг с квадратом."""

    def __init__(self, master, theme, *, command, diameter: int = 30):
        self._palette = theme.palette
        self._d = theme.px(diameter)
        super().__init__(master, width=self._d, height=self._d, background=self._palette.surface,
                         highlightthickness=1, highlightbackground=self._palette.surface,
                         highlightcolor=self._palette.accent, borderwidth=0, cursor="hand2", takefocus=1)
        self.mode = "idle"                # idle | recording | busy
        self._hover = False
        self._photos: dict[tuple, tk.PhotoImage] = {}
        for sequence in ("<Button-1>", "<Return>", "<space>"):
            self.bind(sequence, lambda _e: command())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self._draw()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._draw()

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self._draw()

    def _draw(self) -> None:
        key = (self.mode, self._hover)
        photo = self._photos.get(key)
        if photo is None:
            p, d = self._palette, self._d
            img = raster.Image(d, d)
            img.flood(p.surface)
            if self.mode == "recording":
                img.circle(d / 2, d / 2, d / 2 - 0.5, fill=p.error)
                side = d * 0.34
                img.rrect((d - side) / 2, (d - side) / 2, side, side, radius=d * 0.05, fill=p.surface,
                          border=None, border_w=0.0)
            else:
                if self._hover and self.mode == "idle":
                    img.circle(d / 2, d / 2, d / 2 - 0.5, fill=p.accent_soft)
                color = p.disabled_text if self.mode == "busy" else (p.text if self._hover else p.muted)
                size = d * 0.66
                vector.draw_icon(img, "mic", (d - size) / 2, (d - size) / 2, size, color)
            photo = self._photos[key] = tk.PhotoImage(master=self, data=img.to_base64_png())
        self.delete("all")
        self.create_image(1, 1, image=photo, anchor="nw")


class VoiceControl:
    """Всё о голосовом вводе в одном окне агента. `window` это `AgentWindow`."""

    def __init__(self, window, button_parent, status_parent):
        self.window = window
        self.recorder_factory = microphone.Recorder
        self.transcribe = voice.transcribe
        self.button = MicButton(button_parent, window.theme, command=self.toggle)
        self.button.grid(row=0, column=1, sticky="w", padx=(window.theme.px(2), 0))
        self.status = ttk.Label(status_parent, style="Card.Small.Muted.TLabel", anchor="w", justify="left")
        self.status.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(window.theme.px(4), 0))
        self.status.bind("<Configure>", lambda e: self.status.configure(wraplength=max(1, e.width)))
        self.status.grid_remove()
        self._recorder = None
        self._started = 0.0
        self._after = None
        self._result: list = []
        self._dialog = None
        window.input.bind("<Escape>", lambda _e: self.cancel(), add="+")
        self.button.bind("<Escape>", lambda _e: self.cancel())
        self.refresh()

    # --- кнопка -----------------------------------------------------------------------------------
    @property
    def button_wanted(self) -> bool:
        settings = getattr(self.window.ctx, "settings", None)
        return bool(settings.get(BUTTON_KEY, True)) if settings is not None else True

    def show_button(self, value: bool) -> None:
        self.window.ctx.settings.set(BUTTON_KEY, bool(value))
        if not value:
            self.cancel()
        self.refresh()

    def refresh(self) -> None:
        """Кнопка видна везде, где голосовой ввод возможен, пока человек сам её не убрал."""
        if self.button_wanted and voice.supported() is None:
            self.button.grid()
        else:
            self.button.grid_remove()

    def add_to_menu(self, menu) -> None:
        menu.add_command(label="Голосовой ввод…", command=self.open_dialog)

    def open_dialog(self) -> None:
        if self._dialog is not None and self._dialog.winfo_exists():
            self._dialog.lift()
            return
        self._dialog = VoiceDialog(self)

    @property
    def busy(self) -> bool:
        return self.button.mode != "idle"

    # --- запись и распознавание -------------------------------------------------------------------
    def say(self, text: str, *, error: bool = False) -> None:
        if not text:
            self.status.grid_remove()
            return
        self.status.configure(text=text, foreground=self.window.theme.palette.error if error else "")
        self.status.grid()

    def toggle(self) -> None:
        if self.button.mode == "idle":
            if voice.is_installed():
                self.start()
            else:
                self.open_dialog()          # сначала предупреждение и согласие на скачивание
        elif self.button.mode == "recording":
            self.finish()

    def start(self) -> None:
        try:
            recorder = self.recorder_factory()
            recorder.start()
        except voice.VoiceError as exc:
            self.say(str(exc), error=True)
            return
        self._recorder = recorder
        self._started = time.monotonic()
        self.button.set_mode("recording")
        self._tick()

    def _tick(self) -> None:
        self._after = None
        seconds = int(time.monotonic() - self._started)
        if seconds >= MAX_SECONDS:
            self.finish()
            return
        self.say(f"Слушаю… {seconds // 60}:{seconds % 60:02d}. Нажмите квадрат, когда закончите (Esc отменит).")
        self._after = self.window.root.after(250, self._tick)

    def _stop_timer(self) -> None:
        if self._after is not None:
            try:
                self.window.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def cancel(self) -> None:
        """Прервать запись без распознавания (Esc, выключение, закрытие окна)."""
        if self.button.mode != "recording":
            return
        self._stop_timer()
        self._recorder.stop()
        self._recorder = None
        self.button.set_mode("idle")
        self.say("Запись отменена.")

    def finish(self) -> None:
        self._stop_timer()
        pcm, self._recorder = self._recorder.stop(), None
        self.button.set_mode("idle")
        if len(pcm) < MIN_SECONDS * voice.RATE * 2:
            self.say("Запись слишком короткая. Нажмите микрофон, скажите фразу и нажмите квадрат.", error=True)
            return
        if microphone.peak(pcm) < microphone.SILENCE_PEAK:
            self.say("Микрофон молчит. Проверьте, что он не выключен и что в Параметрах Windows → "
                     "Конфиденциальность → Микрофон разрешён доступ классическим приложениям.", error=True)
            return
        self.button.set_mode("busy")
        self.say("Распознаю…")
        result = self._result = []

        def work() -> None:
            try:
                result.append((self.transcribe(pcm), None))
            except Exception as exc:  # noqa: BLE001 - причину показываем в окне
                result.append((None, str(exc)))

        threading.Thread(target=work, name="mkga-voice", daemon=True).start()
        self._poll()

    def _poll(self) -> None:
        self._after = None
        if not self._result:
            self._after = self.window.root.after(100, self._poll)
            return
        text, problem = self._result.pop()
        self.button.set_mode("idle")
        if problem:
            self.say(problem, error=True)
        elif not text:
            self.say("Ничего не расслышал. Скажите ещё раз, ближе к микрофону.", error=True)
        else:
            self.insert(text)
            self.say("Текст добавлен в поле. Проверьте его и отправьте.")

    def insert(self, text: str) -> None:
        """Вставить в позицию курсора, не склеивая со словами рядом."""
        window = self.window
        if window._placeholder_on:
            window._clear_input()
        before = window.input.get("insert -1c", "insert")
        after = window.input.get("insert", "insert +1c")
        if before and not before.isspace():
            text = " " + text
        if after and not after.isspace():
            text = text + " "
        window.input.insert("insert", text)
        window.input.see("insert")
        window.input.focus_set()
        window._update_send_state()
        window._autosize_input()

    def close(self) -> None:
        self.cancel()
        self._stop_timer()


class VoiceDialog(tk.Toplevel):
    """«Голосовой ввод»: что это и сколько весит; скачать, показать или убрать кнопку, удалить модель."""

    def __init__(self, control: VoiceControl):
        window = control.window
        super().__init__(window.root)
        self.control, self.theme = control, window.theme
        self.title("Голосовой ввод")
        self.transient(window.root.winfo_toplevel())
        self.resizable(False, False)
        self._cancel = threading.Event()
        self._thread = None
        self._state: dict = {}
        self._after = None
        t = self.theme
        self.body = ttk.Frame(self, padding=t.pad * 2)
        self.body.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.render()
        self._place(window)

    def _place(self, window) -> None:
        self.update_idletasks()
        self.geometry(geometry_over(window.root, self.winfo_reqwidth(), self.winfo_reqheight()))

    def _label(self, text: str, style: str = "TLabel", **grid) -> ttk.Label:
        label = ttk.Label(self.body, text=text, style=style, justify="left", wraplength=self.theme.px(460))
        label.grid(sticky="w", **grid)
        return label

    def render(self, message: str = "", *, error: bool = False) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        t = self.theme
        self.buttons: dict[str, ttk.Button] = {}
        problem = voice.supported()
        installed = voice.is_installed()
        if installed:
            size = voice.megabytes(voice.installed_bytes())
            self._label(f"Модель распознавания установлена и занимает {size} МБ.\nРечь распознаётся на этом "
                        "компьютере и никуда не отправляется.")
            self.button_var = tk.BooleanVar(master=self, value=self.control.button_wanted)
            ttk.Checkbutton(self.body, text="Показывать кнопку микрофона у поля ввода", variable=self.button_var,
                            command=lambda: self.control.show_button(self.button_var.get())).grid(
                sticky="w", pady=(t.pad, 0))
        else:
            self._label(problem or explanation())
        self.message = self._label(message, pady=(t.pad, 0))
        if error:
            self.message.configure(foreground=t.palette.error)
        if not message:
            self.message.grid_remove()
        self.progress = ttk.Progressbar(self.body, mode="determinate", maximum=100)
        row = self.row = ttk.Frame(self.body)
        row.grid(sticky="e", pady=(t.pad * 2, 0))

        def button(key, text, command, style="TButton"):
            self.buttons[key] = ttk.Button(row, text=text, style=style, command=command)
            self.buttons[key].pack(side="left", padx=(t.pad, 0))

        if installed:
            button("remove", "Удалить модель", self.remove)
            button("close", "Готово", self.close, "Primary.TButton")
        else:
            button("close", "Не сейчас", self.close)
            if not problem:
                if voice.voice_dir().exists():          # остатки повреждённой или прежней установки
                    button("remove", "Удалить скачанное", self.remove)
                button("install", f"Скачать {voice.megabytes(voice.download_bytes())} МБ и включить",
                       self.install, "Primary.TButton")

    # --- действия ----------------------------------------------------------------------------------
    def install(self) -> None:
        self._cancel = threading.Event()
        state = self._state = {"stage": "Скачиваю", "done": 0, "total": voice.download_bytes(), "end": None}

        def work() -> None:
            try:
                voice.install(progress=lambda done, total: state.update(done=done, total=total),
                              stage=lambda text: state.update(stage=text), cancel=self._cancel)
                state["end"] = ("ok", "")
            except voice.Cancelled:
                state["end"] = ("cancelled", "Установка отменена, скачанное удалено.")
            except Exception as exc:  # noqa: BLE001 - причину показываем в окне
                state["end"] = ("error", str(exc))

        self.buttons["install"].configure(state="disabled")
        if "remove" in self.buttons:
            self.buttons["remove"].configure(state="disabled")
        self.buttons["close"].configure(text="Отмена")
        self.message.grid()
        message_row = self.message.grid_info()["row"]
        self.progress.grid(row=message_row + 1, column=0, sticky="ew", pady=(self.theme.pad, 0))
        self.row.grid_configure(row=message_row + 2)      # кнопки под полосой, а не в одной с ней строке
        self._thread = threading.Thread(target=work, name="mkga-voice-install", daemon=True)
        self._thread.start()
        self._poll()
        self._place(self.control.window)

    def _poll(self) -> None:
        self._after = None
        state = self._state
        if state["end"] is None:
            done, total = state["done"], state["total"]
            self.progress["value"] = 100 * done / max(total, 1)
            self.message.configure(text=f"{state['stage']}… {done // (1024 * 1024)} из {voice.megabytes(total)} МБ. "
                                        "Распаковка занимает около минуты.")
            self._after = self.after(200, self._poll)
            return
        self._thread = None
        kind, text = state["end"]
        if kind == "ok":
            self.control.show_button(True)
            self.control.say("")
            self.render("Готово: нажмите на микрофон у поля ввода и говорите.")
        else:
            self.render(text, error=kind == "error")
        self._place(self.control.window)

    def remove(self) -> None:
        if self.control.busy:
            self.render("Сначала закончите запись.", error=True)
            return
        size = voice.megabytes(voice.installed_bytes())
        if not messagebox.askyesno("Удалить модель", f"Удалить модель распознавания? Освободится {size} МБ. "
                                   "Скачать её снова можно в любой момент.", parent=self):
            return
        try:
            voice.remove()
        except voice.VoiceError as exc:
            self.control.refresh()
            self.render(str(exc), error=True)
            return
        self.control.say("")
        self.render(f"Модель удалена, освобождено {size} МБ.")
        self._place(self.control.window)

    def close(self) -> None:
        if self._thread is not None:          # идёт установка: «Отмена» прерывает, окно остаётся с результатом
            self._cancel.set()
            return
        self.destroy()
