"""Окно мода «Переименование» на :class:`mkga.ui.window.ModWindow`."""

from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mkga.ui.theme import LIGHT, Palette
from mkga.ui.window import ModWindow

from . import logic


class RenameWindow(ModWindow):
    def __init__(self, ctx, *, version: str = "", palette: Palette = LIGHT, parent=None):
        super().__init__(ctx, "Переименование", version=version or _manifest_version(ctx),
                         size=(1040, 700), palette=palette, parent=parent)
        self.file_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.folder_var = tk.StringVar()
        self.title_var = tk.StringVar()
        self.marking_var = tk.StringVar()
        self._build_params()
        self.add_action("Предпросмотр", self._preview, icon="view", params=self._values)
        self.add_action("Переименовать", self._execute, primary=True, icon="play", params=self._values)

    def _values(self) -> dict:
        return {"file": self.file_var.get(), "new_name": self.name_var.get(), "folder": self.folder_var.get(),
                "title": self.title_var.get().strip(), "marking": self.marking_var.get().strip()}

    def _build_params(self) -> None:
        t, p = self.theme, self.params
        p.columnconfigure(0, weight=1)
        row = 0

        def field(label: str, var: tk.StringVar, hint: str = "", browse=None) -> None:
            nonlocal row
            ttk.Label(p, text=label, style="Card.Heading.TLabel").grid(row=row, column=0, sticky="w", pady=(t.pad_small, 0))
            line = ttk.Frame(p, style="CardInner.TFrame", padding=0)
            line.grid(row=row + 1, column=0, sticky="ew")
            line.columnconfigure(0, weight=1)
            ttk.Entry(line, textvariable=var, style="Card.TEntry", width=24).grid(row=0, column=0, sticky="ew")
            if browse is not None:
                ttk.Button(line, text="…", style="Card.TButton", width=3, command=browse).grid(
                    row=0, column=1, padx=(t.pad_small, 0))
            row += 2
            if hint:
                ttk.Label(p, text=hint, style="Card.Small.Muted.TLabel", wraplength=t.px(260)).grid(
                    row=row, column=0, sticky="w")
                row += 1

        field("Файл", self.file_var, "Пусто: активная деталь или сборка КОМПАС.", self._choose_file)
        field("Новое имя файла", self.name_var, "Расширение .m3d или .a3d можно не писать.")
        field("Папка поиска сборок", self.folder_var, "Пусто: папка файла. Сборки вне папки не видны.", self._choose_folder)
        ttk.Label(p, text="Внимание: КОМПАС не даёт менять ссылки из программы. Сборки из списка при следующем открытии "
                          "спросят файл: «Для всех», «Заменить...», затем сохранить. Перед переименованием список покажется.",
                  style="Card.Small.Muted.TLabel", wraplength=t.px(260)).grid(row=row, column=0, sticky="w", pady=(t.pad, 0))

    def _choose_file(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Деталь или сборка",
                                          filetypes=[("Деталь или сборка КОМПАС", "*.m3d *.a3d")])
        if path:
            self.file_var.set(path)

    def _choose_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.root, title="Папка проекта")
        if path:
            self.folder_var.set(path)

    def _preview(self, ctx, values: dict) -> None:
        logic.preview(ctx, values, self.log, self.set_changes)

    def _execute(self, ctx, values: dict) -> None:
        logic.execute(ctx, values, self.log, self.set_changes, self.ask)


def _manifest_version(ctx) -> str:
    try:
        return str(json.loads((Path(ctx.mod_dir) / "mkga-mod.json").read_text(encoding="utf-8"))["version"])
    except Exception:  # noqa: BLE001
        return ""


def run_app(ctx) -> None:
    RenameWindow(ctx).mainloop()
