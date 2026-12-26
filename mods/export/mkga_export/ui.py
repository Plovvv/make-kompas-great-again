"""Окно мода «Экспорт сборки» на :class:`mkga.ui.window.ModWindow`.

Слева сборка, папка, форматы и шаблон имени; справа состав с галочками и список файлов, которые будут созданы.
КОМПАС работает только в рабочих потоках; план считается в главном (это только имена и проверка папки).
"""

from __future__ import annotations

import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mkga.core import export
from mkga.core.api5 import document_path
from mkga.core.export_com import KompasExporter
from mkga.ui.popup import PopupMenu
from mkga.ui.theme import Palette
from mkga.ui.window import ModWindow

ON, OFF, NONE = "☑", "☐", "—"
DEFAULT_FORMATS = ("step", "pdf")
STATUS_LABELS = {"create": "Создать", "overwrite": "Перезаписать", "skip": "Пропустить (уже есть)"}


def active_assembly_path(kompas) -> str | None:
    """Путь активного документа-сборки или ``None``."""
    try:
        doc = kompas.app7.ActiveDocument
    except Exception:  # noqa: BLE001 - КОМПАС может не отдать активный документ
        return None
    if doc is None:
        return None
    path = document_path(doc)
    return str(path) if path and str(path).lower().endswith(".a3d") else None


class ExportWindow(ModWindow):
    #: Подмена в тестах: что делает файлы.
    exporter_class = KompasExporter

    def __init__(self, ctx, *, version: str = "", palette: Palette | None = None, parent=None):
        self.listing: export.Listing | None = None
        self.selection: dict[str, set[str]] = {}
        self.executions: dict[str, int | str] = {}        # выбранные исполнения; нет записи: как сохранено
        self.cancel_event = threading.Event()
        self._rows: dict[str, export.Item] = {}
        super().__init__(ctx, "Экспорт сборки", version=version or _manifest_version(ctx), size=(1220, 780),
                         palette=palette, parent=parent)
        settings = ctx.settings
        saved = settings.get("formats", list(DEFAULT_FORMATS))
        self.assembly_var = tk.StringVar()
        self.folder_var = tk.StringVar(value=str(settings.get("folder", "")))
        self.template_var = tk.StringVar(value=str(settings.get("template", export.DEFAULT_TEMPLATE)))
        self.subfolders_var = tk.BooleanVar(value=bool(settings.get("subfolders", False)))
        self.overwrite_var = tk.BooleanVar(value=False)          # перезапись всегда включают заново
        self.format_vars = {f: tk.BooleanVar(value=f in saved) for f in export.FORMATS}
        self._build_params()
        self._build_tabs()
        self.register("listing", self._on_listing)
        self.register("assembly", self.assembly_var.set)
        self.register("report", self._on_report)
        self.preview_btn = self._footer_button("Предпросмотр", "view", self.preview)
        self.export_btn = self._footer_button("Экспортировать", "play", self.start_export, primary=True)
        self.cancel_btn = ttk.Button(self._actions, text="Отмена", command=self.cancel)
        self.cancel_btn.pack(side="left", padx=(self.theme.pad_small, 0))
        self.cancel_btn.state(["disabled"])

    def _footer_button(self, text: str, icon: str, command, *, primary: bool = False) -> ttk.Button:
        """Кнопка внизу окна, отключаемая на время действия; обработчик выполняется в главном потоке."""
        button = ttk.Button(self._actions, text=self.label(text, icon),
                            style="Primary.TButton" if primary else "TButton", command=command)
        button.pack(side="left", padx=(self.theme.pad_small, 0))
        self._buttons.append(button)
        return button

    # --- параметры -------------------------------------------------------------------------------
    def _build_params(self) -> None:
        t, p = self.theme, self.params
        p.columnconfigure(0, weight=1)
        row = 0

        def put(widget, **grid):
            nonlocal row
            widget.grid(row=row, column=0, columnspan=2, sticky=grid.pop("sticky", "ew"), **grid)
            row += 1
            return widget

        def caption(text: str) -> None:
            put(ttk.Label(p, text=text, style="Card.Small.Muted.TLabel"), sticky="w", pady=(t.pad_small, 0))

        def path_field(var, button: str, command) -> None:
            nonlocal row
            ttk.Entry(p, textvariable=var, style="Card.TEntry", width=18).grid(row=row, column=0, sticky="ew")
            ttk.Button(p, text=button, style="Card.TButton", command=command).grid(
                row=row, column=1, padx=(t.pad_small, 0))
            row += 1

        caption("Сборка .a3d (пусто: активная)")
        path_field(self.assembly_var, "Файл…", self._choose_assembly)
        read = put(ttk.Button(p, text=self.label("Прочитать сборку", "refresh"), style="Card.Primary.TButton",
                              command=self.read_assembly), pady=(t.pad_small, 0))
        self._buttons.append(read)
        self.read_btn = read
        caption("Папка для файлов")
        path_field(self.folder_var, "Папка…", self._choose_folder)
        caption("Что выгружать")
        labels = {"step": "STEP деталей", "stl": "STL деталей", "dxf": "DXF развёрток (листовые)",
                  "pdf": "PDF готовых чертежей"}
        for fmt in export.FORMATS:
            put(ttk.Checkbutton(p, text=labels[fmt], style="Card.TCheckbutton", variable=self.format_vars[fmt],
                                command=lambda f=fmt: self._toggle_format(f)), sticky="w")
        caption("Имя файла")
        put(ttk.Entry(p, textvariable=self.template_var, style="Card.TEntry", width=18))
        put(ttk.Label(p, text="{обозначение} {наименование} {количество} {исполнение} {файл}",
                      style="Card.Small.Muted.TLabel", wraplength=t.px(260), justify="left"), sticky="w")
        put(ttk.Checkbutton(p, text="Разложить по папкам форматов", style="Card.TCheckbutton",
                            variable=self.subfolders_var), sticky="w", pady=(t.pad_small, 0))
        put(ttk.Checkbutton(p, text="Перезаписывать существующие", style="Card.TCheckbutton",
                            variable=self.overwrite_var), sticky="w")
        put(ttk.Label(p, text="Модели и чертежи только читаются. Берётся то, что сохранено на диске.",
                      style="Card.Small.Muted.TLabel", wraplength=t.px(260), justify="left"),
            sticky="w", pady=(t.pad_small, 0))

    def _choose_assembly(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Сборка КОМПАС",
                                          filetypes=[("Сборка КОМПАС", "*.a3d")])
        if path:
            self.assembly_var.set(path)

    def _choose_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.root, title="Папка для файлов")
        if path:
            self.folder_var.set(path)

    # --- состав и список файлов ----------------------------------------------------------------
    def _build_tabs(self) -> None:
        t, p = self.theme, self.theme.palette
        card = self.changes_tree.master
        for child in card.winfo_children():
            child.grid_remove()
        card.rowconfigure(0, weight=1)
        card.rowconfigure(1, weight=0)
        self.notebook = notebook = ttk.Notebook(card)
        notebook.grid(row=0, column=0, rowspan=3, columnspan=2, sticky="nsew")
        parts = ttk.Frame(notebook, padding=t.pad_small, style="CardInner.TFrame")
        files = ttk.Frame(notebook, padding=t.pad_small, style="CardInner.TFrame")
        notebook.add(parts, text="Состав")
        notebook.add(files, text="Файлы")

        parts.columnconfigure(0, weight=1)
        parts.rowconfigure(0, weight=1)
        columns = ("qty", "execution", *export.FORMATS, "drawing")
        self.tree = tree = ttk.Treeview(parts, columns=columns, show="tree headings", selectmode="browse", height=6)
        tree.heading("#0", text="ДЕТАЛЬ", anchor="w")
        tree.column("#0", width=t.px(260), stretch=True)
        for col, text, width in (("qty", "КОЛ-ВО", 76), ("execution", "ИСПОЛНЕНИЕ", 130), ("step", "STEP", 54), ("stl", "STL", 54),
                                 ("dxf", "DXF", 54), ("pdf", "PDF", 54)):
            tree.heading(col, text=text)
            tree.column(col, width=t.px(width), stretch=False, anchor="center")
        tree.heading("drawing", text="ЧЕРТЁЖ", anchor="w")
        tree.column("drawing", width=t.px(180), stretch=True)
        tree.tag_configure("error", foreground=p.error)
        tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(parts, orient="vertical", command=tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=sb.set)
        tree.bind("<Button-1>", self._on_click)
        tree.bind("<Button-3>", self._on_menu)
        bar = ttk.Frame(parts, style="CardInner.TFrame", padding=0)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(t.pad_small, 0))
        ttk.Button(bar, text="Указать чертёж…", style="Card.TButton", command=self._choose_drawing).pack(side="left")
        ttk.Button(bar, text="Без чертежа", style="Card.TButton", command=lambda: self._set_drawing(None)).pack(
            side="left", padx=(t.pad_small, 0))
        ttk.Label(bar, text="Щёлкните по ☐, чтобы включить формат, или по исполнению",
                  style="Card.Small.Muted.TLabel").pack(side="right")

        files.columnconfigure(0, weight=1)
        files.rowconfigure(0, weight=1)
        self.changes_tree = out = ttk.Treeview(files, columns=("kind", "name", "folder"), show="headings",
                                               selectmode="browse", height=6)
        for col, text, width, stretch in (("kind", "ДЕЙСТВИЕ", 170, False), ("name", "ФАЙЛ", 320, True),
                                          ("folder", "ПАПКА", 240, True)):
            out.heading(col, text=text, anchor="w")
            out.column(col, width=t.px(width), stretch=stretch)
        out.tag_configure("create", foreground=p.ok)
        out.tag_configure("skip", foreground=p.error)
        out.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(files, orient="vertical", command=out.yview)
        sb.grid(row=0, column=1, sticky="ns")
        out.configure(yscrollcommand=sb.set)

    def _values(self, item: export.Item) -> tuple:
        chosen = self.selection.get(str(item.path), set())
        marks = [(ON if f in chosen else OFF) if item.available(f) else NONE for f in export.FORMATS]
        return (item.quantity, self._execution_text(item), *marks, item.drawing.name if item.drawing else "")

    def _execution_text(self, item: export.Item) -> str:
        if item.embodiments < 2:
            return ""
        choice = self.executions.get(str(item.path))
        if choice is None:
            return "как в файле ▾"
        if choice == export.ALL_EMBODIMENTS:
            return f"все ({item.embodiments}) ▾"
        return item.embodiment_label(int(choice)) + " ▾"

    def set_execution(self, iid: str, choice: int | str | None) -> None:
        key = str(self._rows[iid].path)
        if choice is None:
            self.executions.pop(key, None)
        else:
            self.executions[key] = choice
        self._refresh_row(iid)

    def _execution_menu(self, iid: str, x: int, y: int) -> None:
        item = self._rows[iid]
        menu = PopupMenu(self.root, self.theme)
        menu.add_command(label="Как сохранено в файле", command=lambda: self.set_execution(iid, None))
        for index in range(item.embodiments):
            menu.add_command(label=item.embodiment_label(index).capitalize(),
                             command=lambda i=index: self.set_execution(iid, i))
        menu.add_command(label="Все исполнения", command=lambda: self.set_execution(iid, export.ALL_EMBODIMENTS))
        menu.popup(x, y)

    def show_listing(self, listing: export.Listing) -> None:
        self.listing = listing
        self.executions = {}
        wanted = {f for f, v in self.format_vars.items() if v.get()}
        self.selection = {str(i.path): {f for f in wanted if i.available(f)} for i in listing.items}
        self.tree.delete(*self.tree.get_children())
        self._rows = {}
        for number, item in enumerate(listing.items):
            iid = str(number)
            self._rows[iid] = item
            text = "    " * item.level + item.label + (" (не читается)" if item.error else "")
            self.tree.insert("", "end", iid=iid, text=text, values=self._values(item),
                             tags=("error",) if item.error else ())
        self._clear_files()

    def _refresh_row(self, iid: str) -> None:
        self.tree.item(iid, values=self._values(self._rows[iid]))
        self._clear_files()

    def _clear_files(self) -> None:
        self.changes_tree.delete(*self.changes_tree.get_children())

    def toggle(self, iid: str, fmt: str) -> None:
        item = self._rows[iid]
        if not item.available(fmt):
            return
        self.selection.setdefault(str(item.path), set()).symmetric_difference_update({fmt})
        self._refresh_row(iid)

    def _toggle_format(self, fmt: str) -> None:
        on = self.format_vars[fmt].get()
        for iid, item in self._rows.items():
            chosen = self.selection.setdefault(str(item.path), set())
            if on and item.available(fmt):
                chosen.add(fmt)
            else:
                chosen.discard(fmt)
            self._refresh_row(iid)

    def _on_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        iid, column = self.tree.identify_row(event.y), self.tree.identify_column(event.x)
        names = ("qty", "execution", *export.FORMATS, "drawing")
        index = int(column[1:]) - 1 if column.startswith("#") else -1
        if not iid or not 0 <= index < len(names):
            return
        if names[index] in export.FORMATS:
            self.toggle(iid, names[index])
        elif names[index] == "execution" and self._rows[iid].embodiments > 1:
            self._execution_menu(iid, event.x_root, event.y_root)

    def _on_menu(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        menu = PopupMenu(self.root, self.theme)
        for path in self._rows[iid].drawing_candidates:
            menu.add_command(label=path.name, command=lambda p=path: self._set_drawing(p))
        menu.add_command(label="Указать чертёж…", command=self._choose_drawing)
        menu.add_command(label="Без чертежа", command=lambda: self._set_drawing(None))
        menu.popup(event.x_root, event.y_root)

    def _selected(self) -> str | None:
        sel = self.tree.selection()
        if not sel:
            self.log("Сначала выберите строку в составе.", tag="error")
            return None
        return sel[0]

    def _choose_drawing(self) -> None:
        iid = self._selected()
        if iid is None:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Чертёж КОМПАС",
                                          initialdir=str(self._rows[iid].path.parent),
                                          filetypes=[("Чертёж КОМПАС", "*.cdw")])
        if path:
            self._set_drawing(Path(path))

    def _set_drawing(self, path: Path | None) -> None:
        iid = self._selected()
        if iid is None:
            return
        item = self._rows[iid]
        item.drawing = path
        chosen = self.selection.setdefault(str(item.path), set())
        if path is not None and self.format_vars["pdf"].get():
            chosen.add("pdf")
        elif path is None:
            chosen.discard("pdf")
        self._refresh_row(iid)

    # --- чтение сборки --------------------------------------------------------------------------
    def read_assembly(self) -> None:
        if self._busy:
            return
        path = self.assembly_var.get().strip()
        self._start(lambda ctx: self._read(ctx, path), "Чтение сборки")

    def _read(self, ctx, path: str) -> None:
        kompas = ctx.kompas()
        path = path or active_assembly_path(kompas)
        if not path:
            raise export.ExportError("Откройте сборку в КОМПАС или выберите файл .a3d")
        self.post("assembly", path)
        listing = export.read_items(kompas, path, cancelled=self.cancel_event.is_set,
                                    on_step=lambda name: self.set_status(f"Читаю {name}…"))
        self.post("listing", listing)

    def _on_listing(self, listing: export.Listing) -> None:
        self.show_listing(listing)
        if not self.folder_var.get().strip():
            self.folder_var.set(str(listing.top.parent / "Экспорт"))
        for text in listing.warnings:
            self.log(text, tag="warn")
        parts = sum(1 for i in listing.items if i.kind == "part")
        self.log(f"{listing.top.name}: деталей {parts}, сборок {len(listing.items) - parts}.", tag="ok")
        self.notebook.select(0)

    # --- план и экспорт -------------------------------------------------------------------------
    def plan(self) -> list[export.Job] | None:
        """План по настройкам окна; ошибки пишутся в журнал."""
        if self.listing is None:
            self.log("Сначала нажмите «Прочитать сборку».", tag="error")
            return None
        try:
            jobs = export.make_plan(self.listing.items, self.selection, self.folder_var.get().strip(),
                                    self.template_var.get(), subfolders=self.subfolders_var.get(),
                                    overwrite=self.overwrite_var.get(), executions=self.executions)
        except (export.ExportError, OSError) as e:
            self.log(str(e), tag="error")
            return None
        if not jobs:
            self.log("Не выбрано ни одного файла: отметьте форматы в составе.", tag="error")
            return None
        return jobs

    def preview(self) -> list[export.Job] | None:
        jobs = self.plan()
        if jobs is None:
            return None
        self._clear_files()
        for job in jobs:
            self.changes_tree.insert("", "end", tags=(job.status,),
                                     values=(STATUS_LABELS[job.status], job.target.name, str(job.target.parent)))
        skipped = sum(j.status == "skip" for j in jobs)
        renamed = sum(j.renamed for j in jobs)
        self._changes_hint.configure(text=f"Файлов: {len(jobs) - skipped}")
        if renamed:
            self.log(f"Одинаковых имён: {renamed}, к ним добавлен номер. Проверьте шаблон имени.", tag="warn")
        if skipped:
            self.log(f"Уже есть в папке: {skipped}. Они будут пропущены.", tag="warn")
        self.notebook.select(1)
        return jobs

    def start_export(self) -> None:
        if self._busy:
            return
        jobs = self.preview()
        if jobs is None:
            return
        settings = self.ctx.settings
        settings.set("folder", self.folder_var.get().strip())
        settings.set("template", self.template_var.get())
        settings.set("subfolders", bool(self.subfolders_var.get()))
        settings.set("formats", [f for f, v in self.format_vars.items() if v.get()])
        self._start(lambda ctx: self._export(ctx, jobs), "Экспорт")

    def _export(self, ctx, jobs: list[export.Job]) -> None:
        overwrite = sum(j.status == "overwrite" for j in jobs)
        if overwrite and not self.ask(f"Будет перезаписано файлов: {overwrite}. Прежние можно вернуть откатом.",
                                      "Перезаписать?"):
            self.log("Экспорт не запускался: файлы не менялись.", tag="info")
            return
        exporter = self.exporter_class(ctx.kompas())
        with ctx.session("Экспорт сборки") as session:
            report = export.run_jobs(
                jobs, exporter, session, cancelled=self.cancel_event.is_set,
                on_step=lambda n, total, job: self.set_status(f"{n} из {total}: {job.target.name}"))
        self.post("report", report)

    def _on_report(self, report: export.Report) -> None:
        head, *failed = report.lines()
        tag = "warn" if failed and report.saved else "error" if failed else "info" if report.cancelled else "ok"
        self.log(head, tag=tag)
        for line in failed:
            self.log(line, tag="error")
        self._clear_files()
        for job in report.saved:
            self.changes_tree.insert("", "end", tags=("create",),
                                     values=("Сохранён", job.target.name, str(job.target.parent)))
        for job, _why in report.failed:
            self.changes_tree.insert("", "end", tags=("skip",),
                                     values=("Не получился", job.target.name, str(job.target.parent)))

    # --- отмена --------------------------------------------------------------------------------
    def _start(self, fn, title: str) -> None:
        self.cancel_event.clear()
        self.run_in_background(fn, title)

    def cancel(self) -> None:
        self.cancel_event.set()
        self.log("Отмена: остановлюсь после текущего файла.", tag="info")

    def on_busy_changed(self, busy: bool) -> None:
        button = getattr(self, "cancel_btn", None)
        if button is not None:
            button.state(["!disabled"] if busy else ["disabled"])


def _manifest_version(ctx) -> str:
    """Версия из манифеста мода (окно и вкладка показывают ту же версию, что хаб)."""
    manifest = getattr(ctx, "manifest", None)
    version = getattr(manifest, "version", "") if manifest is not None else ""
    if version:
        return str(version)
    try:
        return str(json.loads((Path(ctx.mod_dir) / "mkga-mod.json").read_text(encoding="utf-8"))["version"])
    except Exception:  # noqa: BLE001 - версия в шапке не обязательна
        return ""


def run_app(ctx) -> None:
    ExportWindow(ctx).mainloop()
