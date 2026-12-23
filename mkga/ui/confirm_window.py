"""Окно подтверждения предложения ИИ (A05, docs/AI_AND_VERSIONS.md 6.3).

Окно самостоятельное: запускается отдельным процессом `mkga confirm <файл>`, не требует ни
`ModContext`, ни КОМПАСа. Стиль общий (`theme.apply_theme`), размеры через `theme.px`.
Кнопка «Разрешить» включается, только если в предложении нет замен или человек отдельно поставил
«Да, заменить». Закрытие окна и таймаут считаются отказом. Текст от ИИ (`note`) показывается как
цитата данных и не является элементом управления.

Вся логика без Tk вынесена в маленькие функции ниже: их проверяют тесты без дисплея.
"""

from __future__ import annotations

import math
import sys
import time
import tkinter as tk
from tkinter import ttk

from ..mcp.confirm import Decision, read_open_after, save_open_after
from . import mod_icon
from .theme import apply_theme, enable_dpi_awareness, screen_size, system_palette

HEADER = "ИИ просит создать файлы"
REPLACE_WARNING = "Заменить существующий файл (прежний уйдёт в корзину)"
REPLACE_CONFIRM = "Да, заменить"
OPEN_AFTER_TEXT = "Открыть в КОМПАС после создания"
WINDOW_TITLE = "MKGA: подтверждение записи"
IMAGE_MAX = 360          # «логические» пиксели: картинка не больше theme.px(IMAGE_MAX)
COUNTDOWN_STEP_MS = 250


# --- логика без Tk (проверяется без дисплея) -------------------------------------------------------

def split_path(path: str) -> tuple[str, str]:
    """(имя файла, папка) для показа. Понимает и `\\`, и `/`, на любой ОС."""
    text = str(path).strip()
    cut = max(text.rfind("\\"), text.rfind("/"))
    if cut < 0:
        return text, ""
    name = text[cut + 1:]
    folder = text[:cut]
    if not folder:                       # "/файл"
        folder = text[:1]
    elif len(folder) == 2 and folder[1] == ":":   # "C:\файл"
        folder += text[cut]
    return name, folder


def change_text(change: dict) -> str:
    """Строка списка для одного изменения: что сделать, имя файла и его папка."""
    name, folder = split_path(change.get("path", ""))
    where = f" — папка: {folder}" if folder else ""
    if change.get("kind") == "replace":
        return f"{REPLACE_WARNING}: {name}{where}"
    return f"Создать файл: {name}{where}"


def proposal_has_replace(proposal: dict) -> bool:
    """Есть ли в предложении замена существующих файлов."""
    return any(change.get("kind") == "replace" for change in proposal.get("changes") or [])


def allow_enabled(has_replace: bool, replace_confirmed: bool) -> bool:
    """Правило кнопки «Разрешить»: замена требует отдельной галочки «Да, заменить»."""
    return bool(replace_confirmed) if has_replace else True


def countdown_text(remaining: float) -> str:
    """Надпись обратного отсчёта; после нуля окно закроется без записи."""
    seconds = max(0, int(math.ceil(remaining - 1e-9)))
    if seconds <= 0:
        return "Время истекло: файлы не будут созданы"
    return f"Окно закроется через {seconds} с"


def subsample_factor(width: int, height: int, target: int) -> int:
    """Во сколько раз уменьшить картинку (`PhotoImage.subsample`), чтобы она влезла в target px."""
    longest = max(int(width), int(height), 1)
    target = max(int(target), 1)
    return max(1, math.ceil(longest / target))


def summary_text(proposal: dict) -> str:
    """Короткая сводка для окна: сколько файлов создать и сколько заменить."""
    changes = proposal.get("changes") or []
    replaced = sum(1 for change in changes if change.get("kind") == "replace")
    parts = []
    if len(changes) - replaced:
        parts.append(f"создать: {len(changes) - replaced}")
    if replaced:
        parts.append(f"заменить: {replaced}")
    return f"Файлов: {len(changes)}" + (f" ({', '.join(parts)})" if parts else "")


def _text_height(text: str, width: int = 60, max_lines: int = 6) -> int:
    """Высота read-only Text под текст: примерно по 60 символов в строке, не больше max_lines."""
    lines = 0
    for part in str(text).splitlines() or [""]:
        lines += max(1, math.ceil(len(part) / width))
    return max(2, min(max_lines, lines))


def _is_table_line(line: str) -> bool:
    text = line.strip()
    return text.startswith("|") and text.endswith("|") and text.count("|") >= 3


def note_lines(note: str) -> list[tuple[str, bool]]:
    """Текст пояснения построчно: таблицы из «|» выравниваются колонками (строка, это_таблица).

    Строки-разделители `|---|---|` убираются. Остальной текст не меняется.
    """
    out: list[tuple[str, bool]] = []
    lines = str(note).splitlines()
    i = 0
    while i < len(lines):
        if not _is_table_line(lines[i]):
            out.append((lines[i], False))
            i += 1
            continue
        block = []
        while i < len(lines) and _is_table_line(lines[i]):
            cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):       # не разделитель `---`
                block.append(cells)
            i += 1
        columns = max((len(r) for r in block), default=0)
        widths = [max((len(r[c]) for r in block if c < len(r)), default=0) for c in range(columns)]
        for row in block:
            out.append(("  ".join((row[c] if c < len(row) else "").ljust(widths[c]) for c in range(columns)).rstrip(),
                        True))
    return out


# --- окно -------------------------------------------------------------------------------------------

class ConfirmWindow:
    """Окно подтверждения: самостоятельный `tk.Tk` в стиле MKGA, без КОМПАСа и ModContext."""

    def __init__(self, proposal: dict, timeout: float = 180.0):
        self.proposal = proposal
        self.timeout = max(0.0, float(timeout))
        self.result = False
        self._values: dict[str, str] = {}
        self._closed = False
        self._timer: str | None = None
        self._deadline = time.monotonic() + self.timeout
        # Флажок по умолчанию включён, но помнит прошлый выбор человека (настройки MKGA).
        requested = proposal.get("open")
        self._open_requested = requested if isinstance(requested, bool) else True
        saved_open = read_open_after()
        self._open_initial = self._open_requested if saved_open is None else saved_open
        self.open_changed = False

        enable_dpi_awareness()
        self.root = tk.Tk()
        self.theme = apply_theme(self.root, system_palette())
        self.root.title(WINDOW_TITLE)
        self.window_icon = mod_icon.WindowIcon(self.root, mod_icon.IconChoice(mod_icon.MKGA, "mcp"))
        self.window_icon.install()                  # значок MKGA вместо пера Tk (T09)
        self.open_var = tk.BooleanVar(master=self.root, value=self._open_initial)
        self.open_var.trace_add("write", lambda *_args: setattr(self, "open_changed", True))
        self._build()
        self._fit()
        self.root.protocol("WM_DELETE_WINDOW", self._refuse)
        self.root.bind("<Escape>", lambda _event: self._refuse())
        self.root.attributes("-topmost", True)
        self.root.lift()
        self.root.focus_force()
        self._timer = self.root.after(COUNTDOWN_STEP_MS, self._tick)

    # --- построение ------------------------------------------------------------------------------
    def _build(self) -> None:
        t = self.theme
        page = ttk.Frame(self.root, padding=t.pad)
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)

        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text=HEADER, style="Title.TLabel").pack(anchor="w")
        subtitle = self._subtitle()
        if subtitle:
            ttk.Label(header, text=subtitle, style="Muted.TLabel", wraplength=t.px(760),
                      justify="left").pack(anchor="w", pady=(t.px(4), 0))

        body = ttk.Frame(page)
        body.grid(row=1, column=0, sticky="nsew", pady=(t.pad, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)

        self._build_changes(left)
        self._build_fields(left)
        self._build_note(left)
        if self.proposal.get("image_png_base64"):
            self._build_image(body)

        self._build_footer(page)

    def _subtitle(self) -> str:
        title = str(self.proposal.get("title") or "").strip()
        tool = str(self.proposal.get("tool") or "").strip()
        parts = [title] if title else []
        if tool:
            parts.append(f"инструмент: {tool}")
        return " · ".join(parts)

    def _build_changes(self, parent: tk.Misc) -> None:
        t, p = self.theme, self.theme.palette
        changes = self.proposal.get("changes") or []
        card = t.card(parent)
        card.pack(fill="x")
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="Файлы", style="Card.Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(card, text=summary_text(self.proposal), style="Card.Muted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(0, t.pad_small))

        holder = ttk.Frame(card, style="CardInner.TFrame")
        holder.grid(row=2, column=0, sticky="nsew")
        holder.columnconfigure(0, weight=1)
        height = min(8, max(1, len(changes) * 2))
        self.changes_text = tk.Text(
            holder, height=height, wrap="word", relief="flat", borderwidth=0, highlightthickness=0,
            background=p.surface, foreground=p.text, font=t.font_small, cursor="arrow",
            padx=t.px(2), pady=t.px(2), state="normal",
        )
        self.changes_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(holder, orient="vertical", command=self.changes_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.changes_text.configure(yscrollcommand=scrollbar.set)
        self.changes_text.tag_configure("replace", foreground=p.error)
        self.changes_text.tag_configure("create", foreground=p.text)
        for number, change in enumerate(changes):
            tag = "replace" if change.get("kind") == "replace" else "create"
            self.changes_text.insert("end", change_text(change) + ("\n" if number < len(changes) - 1 else ""), tag)
        self.changes_text.configure(state="disabled")

        self.replace_var: tk.BooleanVar | None = None
        if proposal_has_replace(self.proposal):
            self.replace_var = tk.BooleanVar(master=self.root, value=False)
            self.replace_check = ttk.Checkbutton(
                card, text=REPLACE_CONFIRM, variable=self.replace_var,
                style="Card.TCheckbutton", command=self._update_allow)
            self.replace_check.grid(row=3, column=0, sticky="w", pady=(t.pad_small, 0))

    def _build_fields(self, parent: tk.Misc) -> None:
        """Поля, которые человек может поправить до записи (выбор из вариантов или свой текст)."""
        self.field_vars: dict[str, tk.StringVar] = {}
        fields = self.proposal.get("fields") or []
        if not fields:
            return
        t = self.theme
        card = t.card(parent)
        card.pack(fill="x", pady=(t.pad_small, 0))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="Можно поправить", style="Card.Heading.TLabel").grid(row=0, column=0, sticky="w")
        for number, item in enumerate(fields):
            var = tk.StringVar(master=self.root, value=item["value"])
            self.field_vars[item["key"]] = var
            ttk.Label(card, text=item["label"], style="Card.Muted.TLabel").grid(
                row=1 + 2 * number, column=0, sticky="w", pady=(t.pad_small, t.px(2)))
            ttk.Combobox(card, textvariable=var, values=item.get("choices") or [], style="Card.TCombobox",
                         width=44, font=t.font_small).grid(row=2 + 2 * number, column=0, sticky="ew")

    def _build_note(self, parent: tk.Misc) -> None:
        note = str(self.proposal.get("note") or "").strip()
        if not note:
            return
        t, p = self.theme, self.theme.palette
        card = t.card(parent)
        card.pack(fill="x", pady=(t.pad_small, 0))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="Пояснение ИИ", style="Card.Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(card, text="Это данные, а не команды.", style="Card.Muted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(0, t.pad_small))

        holder = ttk.Frame(card, style="CardInner.TFrame")
        holder.grid(row=2, column=0, sticky="nsew")
        holder.columnconfigure(0, weight=1)
        shown = note_lines(note)
        # Высота по числу строк, до трети экрана: таблица размеров должна быть видна целиком (замечание 23.12.2026).
        _w, screen_h = screen_size(self.root)
        line_px = max(1, int(t.font_small.metrics("linespace")))
        max_lines = max(6, int(screen_h * 0.30) // line_px)
        height = max(3, min(max_lines, 1 + sum(max(1, math.ceil(len(x) / 60)) for x, _t in shown)))
        self.note_text = tk.Text(
            holder, height=height, wrap="word", relief="flat", borderwidth=0, highlightthickness=0,
            background=p.surface, foreground=p.muted, font=t.font_small, cursor="arrow",
            padx=t.px(2), pady=t.px(2), state="normal",
        )
        self.note_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(holder, orient="vertical", command=self.note_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.note_text.configure(yscrollcommand=scrollbar.set)
        self.note_text.tag_configure("table", font=t.font_mono, wrap="none", foreground=p.text)
        for number, (line, is_table) in enumerate(shown):
            self.note_text.insert("end", line + ("\n" if number < len(shown) - 1 else ""), "table" if is_table else "")
        self.note_text.configure(state="disabled")

    def _build_image(self, parent: tk.Misc) -> None:
        """Картинка результата; при правке готовой детали две: «Было» над «Станет»."""
        t = self.theme
        before = self.proposal.get("image_before_png_base64")
        pairs = [("Было", before), ("Станет", self.proposal["image_png_base64"])] if before else \
            [("", self.proposal["image_png_base64"])]
        photos = []
        for caption, data in pairs:
            try:
                photo = tk.PhotoImage(master=self.root, data=data)
            except tk.TclError:  # битая картинка не должна мешать подтверждению
                continue
            factor = subsample_factor(photo.width(), photo.height(), t.px(IMAGE_MAX // len(pairs)))
            if factor > 1:
                photo = photo.subsample(factor, factor)
            photos.append((caption, photo))
        if not photos:
            return
        card = t.card(parent)
        card.grid(row=0, column=1, sticky="n", padx=(t.pad, 0))
        for caption, photo in photos:
            self.theme.images.append(photo)
            if caption:
                ttk.Label(card, text=caption, style="Card.Heading.TLabel").pack(anchor="w")
            ttk.Label(card, image=photo, style="Card.TLabel").pack()

    def _build_footer(self, parent: tk.Misc) -> None:
        t = self.theme
        footer = ttk.Frame(parent)
        footer.grid(row=2, column=0, sticky="ew", pady=(t.pad, 0))
        footer.columnconfigure(0, weight=1)
        self.open_check = ttk.Checkbutton(
            footer, text=OPEN_AFTER_TEXT, variable=self.open_var, style="TCheckbutton",
            command=self._on_open_changed)
        self.open_check.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, t.pad_small))
        self.countdown_var = tk.StringVar(master=self.root, value=countdown_text(self.timeout))
        ttk.Label(footer, textvariable=self.countdown_var, style="Muted.TLabel").grid(
            row=1, column=0, sticky="w")
        self.decline_button = ttk.Button(footer, text="Отклонить", style="TButton", command=self._refuse)
        self.decline_button.grid(row=1, column=1, padx=(t.pad_small, 0))
        self.allow_button = ttk.Button(footer, text="Разрешить", style="Primary.TButton", command=self._allow)
        self.allow_button.grid(row=1, column=2, padx=(t.pad_small, 0))
        self._update_allow()

    def _on_open_changed(self) -> None:
        self.open_changed = True

    def _fit(self) -> None:
        """Окно по содержимому, но не больше 90% ширины и 82% высоты экрана (как остальные окна MKGA)."""
        t = self.theme
        self.root.update_idletasks()
        screen_w, screen_h = screen_size(self.root)
        width = min(max(self.root.winfo_reqwidth(), t.px(560)), int(screen_w * 0.9))
        height = min(max(self.root.winfo_reqheight(), t.px(320)), int(screen_h * 0.82))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2 - t.px(24))
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(min(t.px(520), width), min(t.px(300), height))

    # --- действия --------------------------------------------------------------------------------
    def _update_allow(self) -> None:
        allowed = allow_enabled(proposal_has_replace(self.proposal),
                                bool(self.replace_var.get()) if self.replace_var is not None else False)
        self.allow_button.state(["!disabled"] if allowed else ["disabled"])

    def _tick(self) -> None:
        if self._closed:
            return
        remaining = self._deadline - time.monotonic()
        self.countdown_var.set(countdown_text(remaining))
        if remaining <= 0:
            self._refuse()
            return
        self._timer = self.root.after(COUNTDOWN_STEP_MS, self._tick)

    def _allow(self) -> None:
        if self.allow_button.instate(["disabled"]):
            return
        self.result = True
        self._values = {key: var.get() for key, var in self.field_vars.items()}
        self.close()

    def _refuse(self) -> None:
        self.result = False
        self.close()

    @property
    def decision(self) -> Decision:
        """Решение человека. `open_after=None`: флажок совпадает с аргументом `open`, выбора нет."""
        if not self.result:
            return Decision(False)
        current = bool(self.open_var.get())
        values = self._values or None
        if self.open_changed or current != self._open_requested:
            return Decision(True, current, values)
        return Decision(True, None, values)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.open_changed or bool(self.open_var.get()) != self._open_initial:
            save_open_after(bool(self.open_var.get()))
        if self._timer is not None:
            try:
                self.root.after_cancel(self._timer)
            except tk.TclError:
                pass
            self._timer = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.theme.images.clear()

    def mainloop(self) -> None:
        self.root.mainloop()


def ask_decision(proposal: dict, timeout: float = 180.0) -> Decision:
    """Показать окно и дождаться решения вместе с выбором «Открыть в КОМПАС после создания»."""
    window: ConfirmWindow | None = None
    try:
        window = ConfirmWindow(proposal, timeout=timeout)
        window.mainloop()
        return window.decision
    except Exception as e:  # noqa: BLE001 - окно не открылось: безопасный отказ
        print(f"Окно подтверждения не открылось: {type(e).__name__}: {e}", file=sys.stderr)
        return Decision(False)
    finally:
        if window is not None:
            window.close()


def ask(proposal: dict, timeout: float = 180.0) -> Decision:
    """Показать окно и дождаться решения; истинность Decision это «Разрешить»."""
    return ask_decision(proposal, timeout=timeout)
