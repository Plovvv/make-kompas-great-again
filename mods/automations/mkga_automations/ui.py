"""Окно «Мои автоматизации» на :class:`mkga.ui.window.ModWindow` (A34).

Слева поиск, список и форма полей выбранной автоматизации; справа журнал. Кнопки: «Запустить» (после показа
кода и параметров; запись файлов скриптом только через сессию отката), «Код», «Экспорт», «Импорт» (чужой скрипт
сначала показывается кодом и результатом стража), «Удалить». Логика без интерфейса: `mkga.automations`.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mkga import automations as A
from mkga.release_stage import label as stage_label
from mkga.ui.theme import LIGHT, Palette
from mkga.ui.window import ModWindow

ALL = "Все категории"


class AutomationsWindow(ModWindow):
    def __init__(self, ctx, *, version: str = "", palette: Palette = LIGHT, parent=None):
        self.items: list[A.Automation] = []
        self.shown: list[A.Automation] = []
        self.vars: dict[str, tk.Variable] = {}
        super().__init__(ctx, "Мои автоматизации", version=version, palette=palette, parent=parent)
        self.register("code", self._show_code)
        self.register("refresh", self.refresh)
        self._build_body()
        self.add_action("Запустить", self._run_selected_bg, primary=True, icon="play", params=self._collect)
        self.add_action("Код", self._show_code_bg, params=self._ask_current)
        self.add_action("Экспорт", self._export, params=self._ask_export_path)
        self.add_action("Импорт", self._import, params=self._ask_import_path)
        self.add_action("Удалить", self._delete, params=self._ask_current)
        self._changes_hint.configure(text="Файлы меняет только скрипт и только через откат")
        self.root.after(300, self._give_form_room)
        self.refresh()

    def _give_form_room(self) -> None:
        """Форме полей четыре пятых высоты, журналу остальное (человек потом двигает границу сам)."""
        try:
            if self.right_split.saved() is None and self.right_split.total() > 1:
                self.right_split.set_positions([int(self.right_split.total() * 0.80)])
        except tk.TclError:
            pass

    # --- построение -------------------------------------------------------------------------
    def _build_body(self) -> None:
        t = self.theme
        box = self.params
        self.query = tk.StringVar()
        self.category = tk.StringVar(value=ALL)
        ttk.Label(box, text="Поиск", style="Card.TLabel").pack(anchor="w")
        ttk.Entry(box, textvariable=self.query).pack(fill="x", pady=(0, t.pad_small))
        self.query.trace_add("write", lambda *_: self._render())
        self.category_box = ttk.Combobox(box, textvariable=self.category, state="readonly", values=[ALL])
        self.category_box.pack(fill="x", pady=(0, t.pad_small))
        self.category_box.bind("<<ComboboxSelected>>", lambda _e: self._render())
        self.tree = ttk.Treeview(box, columns=("name", "cat"), show="headings", selectmode="browse", height=4)
        self.tree.heading("name", text="НАЗВАНИЕ", anchor="w")
        self.tree.heading("cat", text="КАТЕГОРИЯ", anchor="w")
        self.tree.column("name", width=t.px(190))
        self.tree.column("cat", width=t.px(100))
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.info = ttk.Label(box, style="Card.Muted.TLabel", wraplength=t.px(300), justify="left")
        self.info.pack(fill="x", pady=t.pad_small)
        # Форма полей живёт справа, на месте таблицы файлов (у скрипта файлы заранее не известны): в узкой левой
        # колонке при 200% она не вмещалась и «Папка» обрезалась.
        card = self.changes_tree.master
        for child in card.winfo_children():
            if isinstance(child, ttk.Frame):
                for label in child.winfo_children():
                    if str(label.cget("text")).startswith("Что будет"):
                        label.configure(text="Поля ввода")
            elif child is not None:
                child.grid_remove()
        self.form = ttk.Frame(card, style="CardInner.TFrame")
        self.form.grid(row=1, column=0, columnspan=2, sticky="new")

    def refresh(self) -> None:
        self.items = A.list_all(on_error=self.log)
        cats = sorted({a.category for a in self.items})
        self.category_box.configure(values=[ALL, *cats])
        if self.category.get() not in (ALL, *cats):
            self.category.set(ALL)
        self._render()

    def _render(self) -> None:
        cat = "" if self.category.get() == ALL else self.category.get()
        self.shown = A.search(self.items, self.query.get(), cat)
        self.tree.delete(*self.tree.get_children())
        for i, a in enumerate(self.shown):
            self.tree.insert("", "end", iid=str(i), values=(a.name, a.category))
        if self.shown:
            self.tree.selection_set("0")
        else:
            self.info.configure(text="Автоматизаций пока нет. Попросите ИИ-агента сделать и сохранить задание "
                                     "или нажмите «Импорт».")
            self._build_form(None)

    def _current(self) -> A.Automation | None:
        sel = self.tree.selection()
        return self.shown[int(sel[0])] if sel else None

    def _on_select(self) -> None:
        a = self._current()
        if a:
            self.info.configure(text=a.description or "Описания нет.")
        self._build_form(a)

    def _build_form(self, auto: A.Automation | None) -> None:
        for child in self.form.winfo_children():
            child.destroy()
        self.vars = {}
        if auto is None:
            return
        for p in auto.params:
            ttk.Label(self.form, text=p.label, style="Card.TLabel").pack(anchor="w")
            if p.type == "bool":
                var: tk.Variable = tk.BooleanVar(value=bool(p.default))
                ttk.Checkbutton(self.form, variable=var, style="Card.TCheckbutton").pack(anchor="w")
            elif p.type == "choice":
                var = tk.StringVar(value=str(p.default if p.default is not None else p.choices[0]))
                ttk.Combobox(self.form, textvariable=var, values=list(p.choices), state="readonly").pack(fill="x")
            else:
                var = tk.StringVar(value="" if p.default is None else str(p.default))
                row = ttk.Frame(self.form, style="CardInner.TFrame")
                row.pack(fill="x")
                ttk.Entry(row, textvariable=var, width=12).pack(side="left", fill="x", expand=True)
                if p.type in ("folder", "file"):
                    ttk.Button(row, text="…", width=3, command=lambda v=var, k=p.type: self._pick(v, k)).pack(side="left")
            self.vars[p.name] = var

    def _pick(self, var: tk.Variable, kind: str) -> None:
        path = filedialog.askdirectory() if kind == "folder" else filedialog.askopenfilename()
        if path:
            var.set(path)

    # --- значения (главный поток) ----------------------------------------------------------
    def _collect(self) -> dict:
        return {"auto": self._current(), "values": {k: v.get() for k, v in self.vars.items()}}

    def _ask_current(self) -> dict:
        return {"auto": self._current()}

    def _ask_export_path(self) -> dict:
        a = self._current()
        path = filedialog.asksaveasfilename(defaultextension=".zip", initialfile=f"{a.id}.zip") if a else ""
        return {"auto": a, "path": path}

    def _ask_import_path(self) -> dict:
        return {"path": filedialog.askopenfilename(filetypes=[("Автоматизация MKGA", "*.zip")])}

    # --- действия (рабочий поток) ------------------------------------------------------------
    def _run_selected_bg(self, ctx, data) -> None:
        a = data["auto"]
        if a is None:
            self.log("Выберите автоматизацию в списке.")
            return
        try:
            params = A.resolve_params(a, data["values"])
            A.check_code(a.code)
        except A.AutomationError as e:
            self.log(str(e), "error")
            return
        shown = "\n".join(f"  {k} = {v}" for k, v in params.items()) or "  (полей нет)"
        if not self.ask(f"Запустить «{a.name}»?\n\nПараметры:\n{shown}\n\nКод можно посмотреть кнопкой «Код». "
                        "Файлы скрипт меняет только с откатом (вкладка «История» хаба).", "Запуск"):
            self.log("Запуск отменён.")
            return
        run_ctx = A.make_context(a, log=self.log, store=ctx.store(), connect=ctx.kompas if a.needs_kompas else None)
        try:
            value = A.run(a, params, run_ctx)
        except Exception as e:  # noqa: BLE001 - любая ошибка скрипта показывается человеку
            self.log(f"«{a.name}» остановлена: {type(e).__name__}: {e}", "error")
            return
        self.log(f"Готово: «{a.name}»." + (f" Результат: {value}" if value else ""), "ok")

    def _show_code_bg(self, ctx, data) -> None:
        a = data["auto"]
        if a is not None:
            self.post("code", a.name, a.code, "")

    def _export(self, ctx, data) -> None:
        if not data["auto"] or not data["path"]:
            return
        A.export_zip(data["auto"], Path(data["path"]), ctx.store())
        self.log(f"Экспортировано: {data['path']}", "ok")

    def _import(self, ctx, data) -> None:
        if not data["path"]:
            return
        try:
            auto = A.read_zip(Path(data["path"]))
        except A.AutomationError as e:
            self.log(f"Импорт отклонён: {e}", "error")
            return
        auto.id = A.unique_id(auto.id)
        if not self.ask(f"Чужой скрипт «{auto.name}» ({auto.category}). Страж проверил код: записи в обход "
                        f"сессии отката нет. Прочитайте код до запуска.\n\n{auto.code[:1500]}\n\nСохранить?", "Импорт"):
            self.log("Импорт отменён.")
            return
        A.save(auto, ctx.store())
        self.log(f"Сохранено: «{auto.name}». Запускайте после чтения кода.", "ok")
        self.post("refresh")

    def _delete(self, ctx, data) -> None:
        a = data["auto"]
        if a is None:
            return
        if self.ask(f"Удалить автоматизацию «{a.name}»? Файлы уйдут в корзину, откат в «Истории».", "Удаление"):
            A.delete(a, ctx.store())
            self.log(f"Удалено: «{a.name}».", "ok")
            self.post("refresh")

    # --- главный поток -------------------------------------------------------------------------
    def _show_code(self, name: str, code: str, _note: str) -> None:
        top = tk.Toplevel(self.root)
        top.title(f"Код: {name}")
        p = self.theme.palette
        text = tk.Text(top, width=90, height=30, wrap="none", relief="flat", borderwidth=0, highlightthickness=0,
                       background=p.surface, foreground=p.text, insertbackground=p.text, font=self.theme.font_mono,
                       padx=self.theme.pad, pady=self.theme.pad)
        text.insert("1.0", code)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True)


def run_app(ctx) -> None:
    AutomationsWindow(ctx).mainloop()
