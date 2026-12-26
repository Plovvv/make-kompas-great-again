"""Окно мода «Обозреватель проекта» на :class:`mkga.ui.window.ModWindow`.

Слева папка, поиск и тип; справа таблица документов. Файлы читаются в рабочем потоке без КОМПАС; КОМПАС нужен
только для «Открыть в КОМПАС» и «Прочитать через КОМПАС».
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mkga.core.docinfo import KINDS, DocInfo
from mkga.ui.theme import Palette
from mkga.ui.window import ModWindow

from . import table
from .kompas_read import read_with_kompas

#: Ширина колонок в точках при 96 DPI.
_WIDTHS = {"file": 260, "kind": 116, "designation": 130, "name": 245, "material": 210, "mass": 84, "format": 74,
           "sheets": 60, "version": 70, "modified": 130, "folder": 180, "note": 320}
_ANCHORS = {"mass": "e", "format": "center", "sheets": "center"}


class ExplorerWindow(ModWindow):
    def __init__(self, ctx, *, version: str = "", palette: Palette | None = None, parent=None):
        self.cancel_event = threading.Event()
        self.folder: Path | None = None          # папка, чья таблица на экране
        self.documents: list[DocInfo] = []
        self._rows: list[dict[str, str]] = []
        self._sort = ("file", False)
        super().__init__(ctx, "Обозреватель проекта", version=version or _manifest_version(ctx), size=(1220, 760),
                         palette=palette, parent=parent)
        settings = ctx.settings
        self.folder_var = tk.StringVar(value=str(settings.get("folder", "")))
        self.subfolders_var = tk.BooleanVar(value=bool(settings.get("subfolders", True)))
        self.query_var = tk.StringVar()
        self.kind_var = tk.StringVar(value=table.ALL_KINDS)
        self._build_params()
        self._build_table()
        self.register("scanned", self._on_scanned)
        self.register("row", self._on_row)
        self.open_btn = self._footer_button("Открыть в КОМПАС", "play", self.open_selected, primary=True)
        self.show_btn = self._footer_button("Показать в папке", "view", self.show_in_folder)
        self.save_btn = self._footer_button("Сохранить таблицу", "save", self.save_table)
        self.kompas_btn = self._footer_button("Прочитать через КОМПАС", "refresh", self.read_missing)
        self.kompas_btn.pack_forget()            # появляется, только когда есть непрочитанные файлы
        self.stop_btn = ttk.Button(self._actions, text="Остановить", command=self.cancel)
        self.query_var.trace_add("write", lambda *_: self.refresh_table())
        self.kind_var.trace_add("write", lambda *_: self.refresh_table())
        if self.folder_var.get() and Path(self.folder_var.get()).is_dir():
            self.root.after(50, self.scan_folder)

    def _footer_button(self, text: str, icon: str, command, *, primary: bool = False) -> ttk.Button:
        button = ttk.Button(self._actions, text=self.label(text, icon),
                            style="Primary.TButton" if primary else "TButton", command=command)
        button.pack(side="left", padx=(self.theme.pad_small, 0))
        self._buttons.append(button)
        return button

    # --- построение -----------------------------------------------------------------------------
    def _build_params(self) -> None:
        t, p = self.theme, self.params
        p.columnconfigure(0, weight=1)

        def caption(text: str, row: int) -> None:
            ttk.Label(p, text=text, style="Card.Small.Muted.TLabel").grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(t.pad_small, 0))

        caption("Папка проекта", 0)
        entry = ttk.Entry(p, textvariable=self.folder_var, style="Card.TEntry", width=18)
        entry.grid(row=1, column=0, sticky="ew")
        entry.bind("<Return>", lambda _e: self.scan_folder())
        ttk.Button(p, text="Выбрать…", style="Card.TButton", command=self.choose_folder).grid(
            row=1, column=1, padx=(t.pad_small, 0))
        ttk.Checkbutton(p, text="Вместе с вложенными папками", style="Card.TCheckbutton",
                        variable=self.subfolders_var).grid(row=2, column=0, columnspan=2, sticky="w",
                                                           pady=(t.pad_small, 0))
        self.scan_btn = ttk.Button(p, text="Показать документы", style="Card.Primary.TButton",
                                   command=self.scan_folder)
        self.scan_btn.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(t.pad_small, 0))
        self._buttons.append(self.scan_btn)
        caption("Поиск по любой колонке", 4)
        ttk.Entry(p, textvariable=self.query_var, style="Card.TEntry", width=18).grid(
            row=5, column=0, columnspan=2, sticky="ew")
        caption("Тип документа", 6)
        ttk.Combobox(p, textvariable=self.kind_var, state="readonly", style="Card.TCombobox", width=16,
                     values=[table.ALL_KINDS, *KINDS.values()]).grid(row=7, column=0, columnspan=2, sticky="ew")
        ttk.Label(p, text="Файлы только читаются. Видно то, что сохранено на диске.",
                  style="Card.Small.Muted.TLabel", wraplength=t.px(260), justify="left").grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(t.pad, 0))

    def _build_table(self) -> None:
        t, p = self.theme, self.theme.palette
        card = self.changes_tree.master
        for child in card.winfo_children():
            child.grid_remove()
        card.rowconfigure(0, weight=0)
        card.rowconfigure(1, weight=1)
        top = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_small))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Документы", style="Card.Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.count_label = ttk.Label(top, text="Выберите папку проекта", style="Card.Muted.TLabel")
        self.count_label.grid(row=0, column=1, sticky="e")
        keys = [key for key, _title in table.COLUMNS]
        self.tree = tree = ttk.Treeview(card, columns=keys, show="headings", selectmode="browse", height=8)
        for key, title in table.COLUMNS:
            anchor = _ANCHORS.get(key, "w")
            tree.heading(key, text=title, anchor=anchor, command=lambda k=key: self.sort_by(k))
            tree.column(key, width=t.px(_WIDTHS[key]), minwidth=t.px(50), stretch=False, anchor=anchor)
        tree.heading("file", text="Файл ▲")
        tree.tag_configure("problem", foreground=p.error)
        tree.grid(row=1, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(card, orient="horizontal", command=tree.xview)
        horizontal.grid(row=2, column=0, sticky="ew")
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.bind("<Double-1>", self._on_double_click)
        tree.bind("<Return>", lambda _e: self.open_selected())

    # --- чтение папки ----------------------------------------------------------------------------
    def choose_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.root, title="Папка проекта",
                                       initialdir=self.folder_var.get() or None)
        if path:
            self.folder_var.set(os.path.normpath(path))
            self.scan_folder()

    def scan_folder(self) -> None:
        if self._busy:
            return
        text = self.folder_var.get().strip().strip('"')
        if not text:
            self.log("Сначала выберите папку проекта: кнопка «Выбрать…».", tag="error")
            return
        folder = Path(text)
        if not folder.is_dir():
            self.log(f"Такой папки нет: {folder}. Выберите другую.", tag="error")
            return
        subfolders = bool(self.subfolders_var.get())
        self.ctx.settings.set("folder", str(folder))
        self.ctx.settings.set("subfolders", subfolders)

        def work(_ctx) -> None:
            rows, truncated = table.scan(
                folder, subfolders, cancelled=self.cancel_event.is_set,
                on_step=lambda done, total: self.set_status(f"Прочитано {done} из {total}"))
            self.post("scanned", folder, rows, truncated, self.cancel_event.is_set())

        self._start(work, "Чтение папки")

    def _on_scanned(self, folder: Path, rows: list[DocInfo], truncated: bool, cancelled: bool) -> None:
        self.folder, self.documents = folder, rows
        self.refresh_table()
        self._update_kompas_button()
        missing = sum(d.needs_kompas for d in rows)
        if cancelled:
            self.log(f"Остановлено. Показано документов: {len(rows)}.", tag="warn")
        elif truncated:
            self.log(f"Показаны первые {len(rows)} документов. Выберите папку поменьше.", tag="warn")
        elif not rows:
            self.log("В этой папке нет документов КОМПАС.", tag="info")
        elif missing:
            self.log(f"Документов: {len(rows)}. Не все свойства прочитаны, таких файлов: {missing}. Они выделены "
                     "красным.", tag="warn")
        else:
            self.log(f"Прочитано документов: {len(rows)}.", tag="ok")

    # --- таблица ---------------------------------------------------------------------------------
    def refresh_table(self) -> None:
        selected = self._selected_index()
        self.tree.delete(*self.tree.get_children())
        if self.folder is None:
            return
        self._rows = [table.cells(d, self.folder) for d in self.documents]
        query, kind = self.query_var.get(), self.kind_var.get()
        shown = [i for i, row in enumerate(self._rows) if table.matches(row, query, kind)]
        column, reverse = self._sort
        keys = {i: table.sort_key(self.documents[i], self._rows[i], column) for i in shown}
        filled = sorted((i for i in shown if not keys[i][0]), key=lambda i: keys[i][1], reverse=reverse)
        shown = filled + [i for i in shown if keys[i][0]]        # пустые всегда внизу
        for index in shown:
            row = self._rows[index]
            if not row["name"] and row["note"]:          # причина видна сразу, без прокрутки к «Примечанию»
                row = {**row, "name": row["note"]}
            self.tree.insert("", "end", iid=str(index), values=[row[k] for k, _t in table.COLUMNS],
                             tags=("problem",) if self.documents[index].needs_kompas else ())
        if selected is not None and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected))
        total = len(self.documents)
        self.count_label.configure(text=f"{total}" if len(shown) == total else f"Найдено {len(shown)} из {total}")

    def sort_by(self, column: str) -> None:
        current, reverse = self._sort
        self._sort = (column, not reverse if column == current else False)
        for key, title in table.COLUMNS:
            mark = (" ▼" if self._sort[1] else " ▲") if key == column else ""
            self.tree.heading(key, text=title + mark)
        self.refresh_table()

    def shown_rows(self) -> list[dict[str, str]]:
        """Строки таблицы в том порядке и с тем фильтром, что на экране."""
        return [self._rows[int(iid)] for iid in self.tree.get_children()]

    def _selected_index(self) -> int | None:
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def _selected(self) -> DocInfo | None:
        index = self._selected_index()
        if index is None:
            self.log("Сначала щёлкните по строке в таблице.", tag="error")
            return None
        return self.documents[index]

    def _on_double_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) == "cell":
            self.open_selected()

    # --- действия --------------------------------------------------------------------------------
    def open_selected(self) -> None:
        if self._busy:
            return
        info = self._selected()
        if info is None:
            return

        def work(ctx) -> None:
            ctx.kompas().open_document(info.path)
            ctx.log(f"Открыт в КОМПАС: {info.path.name}", tag="ok")

        self._start(work, "Открытие в КОМПАС")

    def show_in_folder(self) -> None:
        info = self._selected()
        if info is None:
            return
        if not info.path.exists():
            self.log("Файла уже нет на месте. Нажмите «Показать документы» ещё раз.", tag="error")
        elif os.name != "nt":
            self.log("Показать файл в папке можно только в Windows.", tag="error")
        else:
            subprocess.Popen(["explorer", f"/select,{info.path}"], shell=False)  # mkga: allow-unsafe-io (только показать файл)

    def save_table(self) -> None:
        if self._busy:
            return
        rows = self.shown_rows()
        if not rows:
            self.log("Таблица пустая, сохранять нечего.", tag="error")
            return
        target = filedialog.asksaveasfilename(
            parent=self.root, title="Сохранить таблицу", defaultextension=".csv",
            initialfile=f"Документы {self.folder.name}.csv", filetypes=[("Таблица для Excel (CSV)", "*.csv")])
        if not target:
            return
        try:
            with self.ctx.session("Таблица документов") as session:
                session.write_bytes(target, table.csv_bytes(rows))
        except OSError as e:
            self.log(f"Не получилось сохранить {Path(target).name}: возможно, файл открыт в Excel. {e}", tag="error")
            return
        self.log(f"Таблица сохранена: {target} (строк: {len(rows)}).", tag="ok")

    def read_missing(self) -> None:
        if self._busy:
            return
        todo = [(i, d) for i, d in enumerate(self.documents) if d.needs_kompas]
        if not todo:
            return
        folder = self.folder

        def work(ctx) -> None:
            kompas = ctx.kompas()
            done, failed = 0, 0
            for number, (index, info) in enumerate(todo, 1):
                if self.cancel_event.is_set():
                    break
                self.set_status(f"{number} из {len(todo)}: {info.path.name}")
                try:
                    self.post("row", folder, index, read_with_kompas(kompas, info))
                    done += 1
                except Exception as e:  # noqa: BLE001 - один плохой файл не останавливает остальные
                    ctx.log(f"{info.path.name}: {e}", tag="muted")
                    failed += 1
            if failed:
                ctx.log(f"Через КОМПАС прочитано: {done}, не получилось: {failed}. Причины в «Подробностях».",
                        tag="warn" if done else "error")
            else:
                ctx.log(f"Через КОМПАС прочитано: {done}.", tag="ok")

        self._start(work, "Чтение через КОМПАС")

    def _on_row(self, folder: Path, index: int, info: DocInfo) -> None:
        if folder != self.folder:
            return
        self.documents[index] = info
        self.refresh_table()
        self._update_kompas_button()

    def _update_kompas_button(self) -> None:
        if any(d.needs_kompas for d in self.documents):
            self.kompas_btn.pack(side="left", padx=(self.theme.pad_small, 0))
        else:
            self.kompas_btn.pack_forget()

    # --- остановка -------------------------------------------------------------------------------
    def _start(self, fn, title: str) -> None:
        self.cancel_event.clear()
        self.run_in_background(fn, title)

    def cancel(self) -> None:
        self.cancel_event.set()
        self.set_status("Останавливаюсь…")

    def on_busy_changed(self, busy: bool) -> None:
        button = getattr(self, "stop_btn", None)
        if button is None:
            return
        if busy:
            button.pack(side="left", padx=(self.theme.pad_small, 0))
        else:
            button.pack_forget()


def _manifest_version(ctx) -> str:
    try:
        return str(json.loads((Path(ctx.mod_dir) / "mkga-mod.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return ""


def run_app(ctx) -> None:
    ExplorerWindow(ctx).mainloop()
