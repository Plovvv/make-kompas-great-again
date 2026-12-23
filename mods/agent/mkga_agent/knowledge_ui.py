"""Знания предприятия в окне ИИ-агента (задача A35): пункт «Знания» меню «+» и чип «Знания: 3 файла».

Папки и правила чтения: `mkga.ai.company`. Окно только выбирает папки и копирует в них файлы (через сессию отката).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from mkga.ai import company
from mkga.ui.popup import PopupMenu

__all__ = ["KnowledgeControl"]


class KnowledgeControl:
    def __init__(self, window, parent):
        self.window = window
        t = window.theme
        self.var = tk.StringVar(value="")
        self.label = ttk.Label(parent, textvariable=self.var, style="Card.Small.Muted.TLabel", anchor="e")
        self.label.grid(row=0, column=2, sticky="e", pady=(0, t.px(2)))
        self.refresh()

    # ------------------------------------------------------------------ состояние

    def _begin(self, title: str):
        return self.window.ctx.session(title)

    def reset_task(self) -> None:
        """Новое задание: выбор «для этого задания» сбрасывается, «всегда» остаётся."""
        config = company.load_config()
        if config["task"]:
            config["task"] = []
            self._save(config)
        self.refresh()

    def refresh(self) -> None:
        text = company.summary()
        self.var.set(text)
        try:
            if text:
                self.label.grid()
            else:
                self.label.grid_remove()
        except tk.TclError:
            pass

    def _save(self, config: dict) -> None:
        try:
            company.save_config(config, self._begin)
        except Exception as exc:  # noqa: BLE001 - сообщение человеку, окно не падает
            self.window.set_status(f"Знания: не сохранилось ({exc})")

    def _toggle(self, key: str, folder: str) -> None:
        config = company.load_config()
        if folder in config[key]:
            config[key].remove(folder)
        else:
            config[key].append(folder)
        self._save(config)
        self.refresh()

    # ------------------------------------------------------------------ меню

    def add_to_menu(self, menu: PopupMenu) -> None:
        sub = menu.submenu()
        config = company.load_config()
        for folder in company.folders():
            f = sub.submenu()
            f.add_checkbutton(label="Использовать в этом задании", onvalue=True, offvalue=False,
                              variable=tk.BooleanVar(value=folder in config["task"]),
                              command=lambda n=folder: self._toggle("task", n))
            f.add_checkbutton(label="Использовать всегда", onvalue=True, offvalue=False,
                              variable=tk.BooleanVar(value=folder in config["always"]),
                              command=lambda n=folder: self._toggle("always", n))
            f.add_separator()
            f.add_command(label="Добавить файлы…", command=lambda n=folder: self.add_files(n))
            removal = f.submenu()
            for e in company.entries(folder):
                removal.add_command(label=e.name, command=lambda n=folder, x=e.name: self.remove(n, x))
            f.add_cascade(label="Убрать файл", menu=removal,
                          state="normal" if company.entries(folder) else "disabled")
            sub.add_cascade(label=f"{folder} ({len(company.entries(folder))})", menu=f)
        if company.folders():
            sub.add_separator()
        sub.add_command(label="Новая папка знаний…", command=self.new_folder)
        menu.add_cascade(label="Знания", menu=sub)

    def new_folder(self) -> None:
        name = simpledialog.askstring("Знания", "Название папки (например «Стандарты предприятия»):",
                                      parent=self.window.root)
        if not name:
            return
        try:
            folder = company.safe_folder_name(name)
        except company.KnowledgeError as exc:
            messagebox.showerror("Знания", str(exc), parent=self.window.root)
            return
        self.add_files(folder)

    def add_files(self, folder: str) -> None:
        paths = filedialog.askopenfilenames(
            parent=self.window.root, title=f"Файлы для «{folder}»",
            filetypes=[("Документы и картинки", "*.md *.txt *.pdf *.csv *.json *.xml *.png *.jpg *.m3d"),
                       ("Все файлы", "*.*")])
        if not paths:
            return
        try:
            added = company.add_files(folder, list(paths), self._begin)
        except company.KnowledgeError as exc:
            messagebox.showerror("Знания", str(exc), parent=self.window.root)
            return
        config = company.load_config()
        if folder not in config["task"]:
            config["task"].append(folder)
            self._save(config)
        self.window.set_status(f"Знания: добавлено файлов {len(added)} в «{folder}»")
        self.refresh()

    def remove(self, folder: str, name: str) -> None:
        if not messagebox.askyesno("Знания", f"Убрать «{name}» из папки «{folder}»? Файл уйдёт в корзину.",
                                   parent=self.window.root):
            return
        try:
            company.remove_file(folder, name, self._begin)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Знания", str(exc), parent=self.window.root)
            return
        self.refresh()

    # ------------------------------------------------------------------ отправка

    def confirm_cloud(self) -> bool:
        """До первой отправки облачной модели: честное предупреждение. True: можно отправлять."""
        warning = company.cloud_warning()
        if not warning:
            return True
        try:
            return bool(messagebox.askyesno("ИИ-агент: знания предприятия", warning + "\n\nОтправить?",
                                            parent=self.window.root))
        except tk.TclError:
            return False
