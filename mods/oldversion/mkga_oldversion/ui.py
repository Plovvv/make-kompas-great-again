"""Окно мода «Для старой версии» на :class:`mkga.ui.window.ModWindow`.

Слева файл, версия получателя и папка копии; справа список того, что попадёт в копию. КОМПАС работает только в
рабочем потоке, состав комплекта читается из самих файлов.
"""

from __future__ import annotations

import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mkga.core import oldversion
from mkga.core.api5 import document_path
from mkga.core.oldversion_com import KompasBackend
from mkga.ui.theme import Palette
from mkga.ui.window import ModWindow

KINDS = {".m3d": "Деталь", ".a3d": "Сборка", ".cdw": "Чертёж", ".spw": "Спецификация"}


def active_document_path(kompas) -> str | None:
    """Путь открытого сейчас документа, из которого можно собрать копию."""
    try:
        doc = kompas.app7.ActiveDocument
        path = document_path(doc) if doc is not None else None
    except Exception:  # noqa: BLE001 - КОМПАС может не отдать активный документ
        return None
    return str(path) if path and Path(path).suffix.lower() in oldversion.SUFFIXES else None


class OldVersionWindow(ModWindow):
    #: Подмена в тестах.
    backend_class = KompasBackend

    def __init__(self, ctx, *, version: str = "", palette: Palette | None = None, parent=None):
        self.cancel_event = threading.Event()
        self.plan: oldversion.Plan | None = None
        super().__init__(ctx, "Для старой версии", version=version or _manifest_version(ctx), size=(1100, 700),
                         palette=palette, parent=parent)
        saved = str(ctx.settings.get("version", "24"))
        self.file_var = tk.StringVar()
        self.folder_var = tk.StringVar()
        self.version_var = tk.StringVar(value=saved if saved in oldversion.VERSIONS else "24")
        self._build_params()
        self.register("plan", self.show_plan)
        self.register("done", self._on_done)
        self.check_btn = self._button("Показать, что скопируется", self.check)
        self.run_btn = self._button("Сделать копию", self.start, primary=True)
        self.cancel_btn = ttk.Button(self._actions, text="Отмена", command=self.cancel)
        self.cancel_btn.pack(side="left", padx=(self.theme.pad_small, 0))
        self.cancel_btn.state(["disabled"])
        self.changes_tree.heading("kind", text="ЧТО ЭТО")
        self._changes_hint.configure(text="Нажмите «Показать, что скопируется»")

    def _button(self, text: str, command, *, primary: bool = False) -> ttk.Button:
        button = ttk.Button(self._actions, text=text, style="Primary.TButton" if primary else "TButton",
                            command=command)
        button.pack(side="left", padx=(self.theme.pad_small, 0))
        self._buttons.append(button)
        return button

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
            put(ttk.Label(p, text=text, style="Card.Small.Muted.TLabel", wraplength=t.px(270), justify="left"),
                sticky="w", pady=(t.pad_small, 0))

        def path_field(var, button: str, command) -> None:
            nonlocal row
            ttk.Entry(p, textvariable=var, style="Card.TEntry", width=18).grid(row=row, column=0, sticky="ew")
            ttk.Button(p, text=button, style="Card.TButton", command=command).grid(
                row=row, column=1, padx=(t.pad_small, 0))
            row += 1

        caption("Что передать: сборка, деталь или чертёж (пусто: открытый в КОМПАС)")
        path_field(self.file_var, "Файл…", self._choose_file)
        caption("Какой КОМПАС у получателя")
        for code in oldversion.VERSIONS:
            put(ttk.Radiobutton(p, text=oldversion.version_label(code), value=code, variable=self.version_var,
                                style="Card.TRadiobutton", command=self._reset), sticky="w")
        caption("Папка для копии (пусто: рядом с файлом)")
        path_field(self.folder_var, "Папка…", self._choose_folder)
        caption("Ваши файлы не меняются. Открытие копии в старом КОМПАС проверьте у получателя: "
                "здесь это не проверялось.")

    def _choose_file(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Что передать",
                                          filetypes=[("Файлы КОМПАС", "*.a3d *.m3d *.cdw *.spw")])
        if path:
            self.file_var.set(path)
            self._reset()

    def _choose_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.root, title="Пустая папка для копии")
        if path:
            self.folder_var.set(path)

    def _reset(self) -> None:
        self.plan = None
        self.changes_tree.delete(*self.changes_tree.get_children())
        self._changes_hint.configure(text="Нажмите «Показать, что скопируется»")

    # --- состав ----------------------------------------------------------------------------------
    def check(self) -> None:
        if self._busy:
            return
        self.cancel_event.clear()
        path = self.file_var.get().strip()
        self.run_in_background(lambda ctx: self.post("plan", self._collect(ctx, path)), "Чтение комплекта")

    def _collect(self, ctx, path: str) -> oldversion.Plan:
        path = path or active_document_path(ctx.kompas())
        if not path:
            raise oldversion.OldVersionError("Откройте сборку в КОМПАС или выберите файл")
        return oldversion.collect(path)

    def show_plan(self, plan: oldversion.Plan) -> None:
        self.plan = plan
        self.file_var.set(str(plan.top))
        if not self.folder_var.get().strip():
            self.folder_var.set(str(oldversion.default_folder(plan, self.version_var.get())))
        self.changes_tree.delete(*self.changes_tree.get_children())
        for path in plan.files:
            self.changes_tree.insert("", "end", tags=("create",),
                                     values=(KINDS[path.suffix.lower()], path.name, str(path.parent)))
        self._changes_hint.configure(text=f"Файлов: {len(plan.files)}")
        try:
            plan.check()
        except oldversion.OldVersionError as e:
            self.log(str(e), tag="error")
            return
        self.log(f"Скопируется файлов: {len(plan.files)}. Все окажутся в одной папке.", tag="ok")

    # --- копия -----------------------------------------------------------------------------------
    def start(self) -> None:
        if self._busy:
            return
        self.cancel_event.clear()
        path, folder, version = (self.file_var.get().strip(), self.folder_var.get().strip(),
                                 self.version_var.get())
        self.run_in_background(lambda ctx: self._copy(ctx, path, folder, version), "Копия для старой версии")

    def _copy(self, ctx, path: str, folder: str, version: str) -> None:
        kompas = ctx.kompas()
        if kompas.version[0] not in oldversion.SOURCE_VERSIONS:
            raise oldversion.OldVersionError("Мод пока проверен только из КОМПАС-3D v25")
        plan = self._collect(ctx, path)
        self.post("plan", plan)
        folder = folder or str(oldversion.default_folder(plan, version))
        with ctx.session("Копия для старой версии") as session:
            report = oldversion.run(
                plan, folder, version, self.backend_class(kompas), session, cancelled=self.cancel_event.is_set,
                on_step=lambda n, total, name: self.set_status(f"{n} из {total}: {name}"))
        ctx.settings.set("version", version)
        self.post("done", report)

    def _on_done(self, report: oldversion.Report) -> None:
        name = oldversion.version_label(report.version)
        if report.warnings:
            self.log(f"Копия для {name} сделана, но проверьте:\n" + "\n".join(report.warnings), tag="warn")
        else:
            self.log(f"Готово: копия для {name} в папке {report.folder}. Отдайте получателю всю папку.", tag="ok")
        if self.plan is not None and len({p.parent for p in self.plan.files}) > 1:
            self.log("Файлы были в разных папках: на этом компьютере КОМПАС может открыть деталь из старого места. "
                     "У получателя она возьмётся из папки копии.")

    def cancel(self) -> None:
        self.cancel_event.set()
        self.log("Отмена: остановлюсь после текущего файла.", tag="info")

    def on_busy_changed(self, busy: bool) -> None:
        button = getattr(self, "cancel_btn", None)
        if button is not None:
            button.state(["!disabled"] if busy else ["disabled"])


def _manifest_version(ctx) -> str:
    manifest = getattr(ctx, "manifest", None)
    version = getattr(manifest, "version", "") if manifest is not None else ""
    if version:
        return str(version)
    try:
        return str(json.loads((Path(ctx.mod_dir) / "mkga-mod.json").read_text(encoding="utf-8"))["version"])
    except Exception:  # noqa: BLE001 - версия в шапке не обязательна
        return ""


def run_app(ctx) -> None:
    OldVersionWindow(ctx).mainloop()
