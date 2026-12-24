"""Карточка автоматизации в переписке (A34): «Запустить», «Код», «Экспорт». Только вид и кнопки.

«Запустить» открывает форму полей ввода; «Запустить» в форме ставит запуск фоновым заданием
(`mkga.ai.automation_card.submit_background`), окно агента остаётся свободным, ход виден в «Фоновых заданиях».
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from mkga import automations
from mkga.ai import automation_card
from mkga.core.safe_io import BackupStore
from mkga.ui.theme import geometry_over

__all__ = ["AutomationCard", "RunDialog"]


class RunDialog(tk.Toplevel):
    """Форма полей ввода автоматизации и кнопка «Запустить в фоне»."""

    def __init__(self, owner: tk.Misc, theme: Any, auto: automations.Automation, *,
                 on_submit: Callable[[automations.Automation, dict], Any] | None = None):
        super().__init__(owner)
        self.auto = auto
        self.on_submit = on_submit or automation_card.submit_background
        self.title(f"Запустить «{auto.name}»")
        px = getattr(theme, "px", lambda v: v)
        pad = getattr(theme, "pad", 10)
        self.geometry(geometry_over(owner, px(520), px(120 + 70 * len(auto.params))))
        self.transient(owner.winfo_toplevel())
        body = ttk.Frame(self, padding=pad)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=auto.description or "Описания нет.", wraplength=px(480), justify="left").pack(anchor="w")
        self.vars: dict[str, tk.Variable] = {}
        for p in auto.params:
            ttk.Label(body, text=p.label).pack(anchor="w", pady=(pad // 2, 0))
            if p.type == "bool":
                var: tk.Variable = tk.BooleanVar(value=bool(p.default))
                ttk.Checkbutton(body, variable=var).pack(anchor="w")
            elif p.type == "choice":
                var = tk.StringVar(value=str(p.default if p.default is not None else p.choices[0]))
                ttk.Combobox(body, textvariable=var, values=list(p.choices), state="readonly").pack(fill="x")
            else:
                var = tk.StringVar(value="" if p.default is None else str(p.default))
                row = ttk.Frame(body)
                row.pack(fill="x")
                ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
                if p.type in ("folder", "file"):
                    ttk.Button(row, text="…", width=3, command=lambda v=var, k=p.type: self._pick(v, k)).pack(side="left")
            self.vars[p.name] = var
        ttk.Label(body, text="Скрипт идёт в фоне; файлы он меняет только с откатом (вкладка «История» хаба).",
                  wraplength=px(480), justify="left").pack(anchor="w", pady=(pad, 0))
        self.status = ttk.Label(body, text="", wraplength=px(480), justify="left")
        self.status.pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(anchor="e", pady=(pad, 0))
        self.run_button = ttk.Button(row, text="Запустить в фоне", command=self.submit)
        self.run_button.pack(side="left", padx=(0, pad // 2))
        ttk.Button(row, text="Закрыть", command=self.destroy).pack(side="left")

    @staticmethod
    def _pick(var: tk.Variable, kind: str) -> None:
        path = filedialog.askdirectory() if kind == "folder" else filedialog.askopenfilename()
        if path:
            var.set(path)

    def values(self) -> dict:
        return {k: v.get() for k, v in self.vars.items()}

    def submit(self) -> bool:
        try:
            job = self.on_submit(self.auto, self.values())
        except automations.AutomationError as e:
            self.status.configure(text=str(e))
            return False
        self.status.configure(text=f"Поставлено в очередь (задание {getattr(job, 'id', '')}). "
                                   "Ход виден в меню «Фоновые задания».")
        self.run_button.state(["disabled"])
        return True


class AutomationCard(ttk.Frame):
    """Карточка: имя, описание, поля и три кнопки."""

    def __init__(self, parent: tk.Misc, auto: automations.Automation, theme: Any, *,
                 on_submit: Callable[[automations.Automation, dict], Any] | None = None,
                 store: BackupStore | None = None):
        super().__init__(parent, style="Card.TFrame", padding=theme.pad)
        self.auto = auto
        self.theme = theme
        self.on_submit = on_submit
        self.store = store
        ttk.Label(self, text=auto.name, style="Card.Heading.TLabel", wraplength=theme.px(620),
                  justify="left").grid(row=0, column=0, sticky="w")
        fields = ", ".join(p.label for p in auto.params) or "без полей ввода"
        ttk.Label(self, text=f"{auto.description}\nПоля: {fields}" if auto.description else f"Поля: {fields}",
                  style="Card.Muted.TLabel", wraplength=theme.px(620), justify="left").grid(row=1, column=0, sticky="w")
        buttons = ttk.Frame(self, style="CardInner.TFrame")
        buttons.grid(row=2, column=0, sticky="w", pady=(theme.pad_small, 0))
        self.run_button = ttk.Button(buttons, text="Запустить", style="Card.Primary.TButton", command=self.run)
        self.run_button.pack(side="left", padx=(0, theme.pad_small))
        self.code_button = ttk.Button(buttons, text="Код", style="Card.TButton", command=self.show_code)
        self.code_button.pack(side="left", padx=(0, theme.pad_small))
        self.export_button = ttk.Button(buttons, text="Экспорт", style="Card.TButton", command=self.export)
        self.export_button.pack(side="left")
        self.dialog: RunDialog | None = None

    def run(self) -> None:
        self.dialog = RunDialog(self, self.theme, self.auto, on_submit=self.on_submit)

    def show_code(self) -> None:
        top = tk.Toplevel(self)
        top.title(f"Код: {self.auto.name}")
        p = self.theme.palette
        text = tk.Text(top, width=90, height=30, wrap="none", relief="flat", borderwidth=0, highlightthickness=0,
                       background=p.surface, foreground=p.text, insertbackground=p.text, font=self.theme.font_mono,
                       padx=self.theme.pad, pady=self.theme.pad)
        text.insert("1.0", self.auto.code)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True)
        self.code_window = top

    def export(self) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".zip", initialfile=f"{self.auto.id}.zip")
        if not path:
            return
        try:
            automations.export_zip(self.auto, Path(path), self.store or BackupStore())
        except Exception as e:  # noqa: BLE001 - причина показывается человеку
            messagebox.showerror("Экспорт", str(e), parent=self)
