"""Окно мода «Свои материалы» на :class:`mkga.ui.window.ModWindow`.

Слева список библиотеки с поиском, справа карточка материала и применение: к активной детали
(только в памяти КОМПАС, файл не пишется) и к деталям сборки (на копиях, предпросмотр,
запись через ``ctx.session`` с откатом). Библиотека лежит в папке данных мода (``ctx.data_dir``).
"""

from __future__ import annotations

import tempfile
import uuid
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mkga.core import assembly_bulk as bulk
from mkga.core import materials as M
from mkga.core import printmass as P
from mkga.core.api5 import document_path
from mkga.core.model3d import Part
from mkga.release_stage import label as stage_label
from mkga.ui.scroll import ScrollFrame
from mkga.ui.split import Split
from mkga.ui.theme import LIGHT, Palette
from mkga.ui.window import ModWindow

ALL_GROUPS = "Все группы"
PRINT_FIELDS = (("infill", "Заполнение, %"), ("wall", "Стенки, мм"), ("top_bottom", "Верх и низ, мм"))
PAIRS = {"density": "group", "hatch": "color"}          # поля в одну строку, чтобы карточка была ниже
FIELDS = (("name", "Наименование (как в штампе)"), ("density", "Плотность, г/см³"), ("group", "Группа"),
          ("source", "Источник плотности"), ("note", "Заметка"), ("hatch", "Штриховка (номер стиля)"),
          ("color", "Цвет детали #RRGGBB"))


def active_document(kompas):
    try:
        return kompas.app7.ActiveDocument
    except Exception:  # noqa: BLE001 - КОМПАС может не отдать активный документ
        return None


def active_assembly_path(kompas) -> str | None:
    doc = active_document(kompas)
    path = document_path(doc) if doc is not None else None
    return str(path) if path and str(path).lower().endswith(".a3d") else None


class MaterialsWindow(ModWindow):
    def __init__(self, ctx, *, version: str = "", palette: Palette = LIGHT, parent=None):
        self.library = M.Library(Path(ctx.data_dir) / "materials" / "library.json")
        self._editing: str | None = None
        super().__init__(ctx, "Свои материалы", version=version or _manifest_version(ctx),
                         size=(1180, 760), palette=palette, parent=parent)
        self._refresh()
        if self.library.load_note:
            self.log(self.library.load_note, tag="error")

    # --- каркас ---------------------------------------------------------------------------------
    def _build(self, title: str, version: str) -> None:
        t, root = self.theme, self.page
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=(t.pad, t.pad, t.pad, t.pad_small))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=title, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text=f"Версия мода {stage_label(version)}" if version else "",
                  style="Small.Muted.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Label(header, text="Выберите материал, поставьте его детали или деталям сборки. Файлы меняются только "
                  "после предпросмотра и с откатом.", style="Small.Muted.TLabel", wraplength=t.px(900),
                  justify="left").grid(row=2, column=0, columnspan=3, sticky="w", pady=(t.pad_small, 0))
        pill, check = self.build_kompas_pill(header)
        pill.grid(row=0, column=1, rowspan=2, sticky="e", padx=(0, t.pad_small))
        check.grid(row=0, column=2, rowspan=2, sticky="e")

        body = ttk.Frame(root, padding=(t.pad, t.pad_small, t.pad, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.columns = Split(body, "horizontal", key="materials.columns", settings=getattr(self.ctx, "settings", None))
        self.columns.grid(row=0, column=0, sticky="nsew")
        self.columns.add_pane(self._build_list(self.columns), min_px=t.px(360), weight=1)
        right = Split(self.columns, "vertical", key="materials.right", settings=getattr(self.ctx, "settings", None))
        right.add_pane(self._build_form(right), min_px=t.px(300), weight=6)
        right.add_pane(self.build_log_card(right), min_px=t.px(90), weight=1)
        self.columns.add_pane(right, min_px=t.px(420), weight=2)
        self.right_split = right
        self.build_footer(root).grid(row=2, column=0, sticky="ew")

        self.search_var.trace_add("write", lambda *_: self._refresh())
        self.group_var.trace_add("write", lambda *_: self._refresh())
        self.add_action("Поставить открытой детали", self._apply_open, primary=True, icon="play",
                        params=lambda: (self._current_material(), *self._printing_for_apply()))
        self.add_action("Масса печати", self._estimate_open,
                        params=lambda: (self._current_material(), self._print_settings()))
        self.add_action("Предпросмотр для сборки", self._apply_assembly, icon="view",
                        params=lambda: self._assembly_values(False))
        self.add_action("Применить к сборке", self._apply_assembly, icon="save",
                        params=lambda: self._assembly_values(True))

    def _build_list(self, parent) -> ttk.Frame:
        t = self.theme
        card = t.card(parent)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)
        ttk.Label(card, text="Библиотека", style="Card.Heading.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        bar = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(t.pad_small, t.pad_small))
        bar.columnconfigure(0, weight=1)
        self.search_var = tk.StringVar()
        self.group_var = tk.StringVar(value=ALL_GROUPS)
        ttk.Label(bar, text="Поиск", style="Card.Small.Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(bar, text="Группа", style="Card.Small.Muted.TLabel").grid(row=0, column=1, sticky="w",
                                                                              padx=(t.pad_small, 0))
        ttk.Entry(bar, textvariable=self.search_var, style="Card.TEntry").grid(row=1, column=0, sticky="ew")
        self.group_box = ttk.Combobox(bar, textvariable=self.group_var, state="readonly", width=14)
        self.group_box.grid(row=1, column=1, padx=(t.pad_small, 0))
        self.tree = ttk.Treeview(card, columns=("name", "density", "group"), show="headings", selectmode="browse")
        for col, text, width in (("name", "МАТЕРИАЛ", 200), ("density", "г/см³", 70), ("group", "ГРУППА", 110)):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=t.px(width), stretch=col == "name")
        self.tree.grid(row=2, column=0, sticky="nsew")
        sb = ttk.Scrollbar(card, orient="vertical", command=self.tree.yview)
        sb.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        row = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(t.pad_small, 0))
        row.columnconfigure((0, 1), weight=1, uniform="lib")
        ttk.Button(row, text="Добавить стартовый набор", style="Card.TButton", command=self._add_seed).grid(
            row=0, column=0, columnspan=2, sticky="ew")
        for i, (text, fn) in enumerate((("Импорт…", self._import), ("Экспорт…", self._export))):
            ttk.Button(row, text=text, style="Card.TButton", command=fn).grid(
                row=1, column=i, sticky="ew", padx=(0 if i == 0 else t.pad_small, 0), pady=(t.pad_small, 0))
        return card

    def _build_form(self, parent) -> ttk.Frame:
        t = self.theme
        outer = t.card(parent)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)
        self.notebook = ttk.Notebook(outer)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        tabs = []
        for text in ("Материал", "3D-печать", "Сборка"):
            tab = ttk.Frame(self.notebook, padding=t.pad_small, style="CardInner.TFrame")
            tab.columnconfigure(0, weight=1)
            tab.rowconfigure(0, weight=1)
            scroll = ScrollFrame(tab, style="CardInner.TFrame")
            scroll.grid(row=0, column=0, sticky="nsew")
            self.notebook.add(tab, text=text)
            tabs.append((tab, scroll.inner))
        (material_tab, card), (_t, printing), (_t2, assembly) = tabs
        card.columnconfigure((0, 1), weight=1, uniform="field")
        self.vars = {key: tk.StringVar() for key, _ in FIELDS}
        row, column = 1, 0
        for key, label in FIELDS:
            paired = key in PAIRS or key in PAIRS.values()
            column = 1 if key in PAIRS.values() else 0
            span = 1 if paired else 2
            pad = (t.pad_small if column else 0, 0)
            ttk.Label(card, text=label, style="Card.Small.Muted.TLabel").grid(
                row=row, column=column, columnspan=span, sticky="w", padx=pad, pady=(t.px(6), 0))
            if key == "group":
                widget = ttk.Combobox(card, textvariable=self.vars[key], values=list(M.GROUPS), width=14)
            else:
                widget = ttk.Entry(card, textvariable=self.vars[key], style="Card.TEntry", width=14)
            widget.grid(row=row + 1, column=column, columnspan=span, sticky="ew", padx=pad)
            if key not in PAIRS:
                row += 2
        buttons = ttk.Frame(material_tab, style="CardInner.TFrame", padding=0)  # вне прокрутки: всегда на виду
        buttons.grid(row=1, column=0, sticky="ew", pady=(t.pad_small, 0))
        for i, (text, fn) in enumerate((("Новый", self._new), ("Сохранить", self._save), ("★", self._star),
                                         ("Удалить", self._delete))):
            buttons.columnconfigure(i, weight=1, uniform="form")
            ttk.Button(buttons, text=text, style="Card.TButton", command=fn).grid(
                row=0, column=i, sticky="ew", padx=(0 if i == 0 else t.pad_small, 0))
        self._build_print(printing)
        self._build_assembly(assembly)
        return outer

    def _build_assembly(self, card) -> None:
        t = self.theme
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="Материал из формы получат детали сборки. Сначала «Предпросмотр для сборки», потом "
                  "«Применить к сборке».", style="Card.Small.Muted.TLabel", wraplength=t.px(420),
                  justify="left").grid(row=0, column=0, sticky="w", pady=(0, t.pad_small))
        ttk.Label(card, text="Сборка .a3d (пусто: активная)", style="Card.Small.Muted.TLabel").grid(
            row=1, column=0, sticky="w")
        self.asm_var = tk.StringVar()
        self.filter_var = tk.StringVar()
        entry = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        entry.grid(row=2, column=0, sticky="ew")
        entry.columnconfigure(0, weight=1)
        ttk.Entry(entry, textvariable=self.asm_var, style="Card.TEntry").grid(row=0, column=0, sticky="ew")
        ttk.Button(entry, text="Файл…", style="Card.TButton", command=self._choose_assembly).grid(
            row=0, column=1, padx=(t.pad_small, 0))
        ttk.Label(card, text="Только детали по имени (регулярное выражение)", style="Card.Small.Muted.TLabel").grid(
            row=3, column=0, sticky="w", pady=(t.px(6), 0))
        ttk.Entry(card, textvariable=self.filter_var, style="Card.TEntry").grid(row=4, column=0, sticky="ew")


    def _build_print(self, card) -> None:
        """Вкладка «3D-печать»: настройки оценки массы."""
        t = self.theme
        defaults = P.PrintSettings()
        settings = getattr(self.ctx, "settings", None)
        saved = (lambda key, value: settings.get(f"print.{key}", value)) if settings else (lambda _k, value: value)
        self.print_vars = {key: tk.StringVar(value=f"{float(saved(key, getattr(defaults, key))):g}".replace(".", ","))
                           for key, _ in PRINT_FIELDS}
        self.axis_var = tk.StringVar(value=saved("axis", defaults.axis))
        self.use_print_var = tk.BooleanVar(value=bool(saved("use", False)))

        card.columnconfigure((0, 1), weight=1, uniform="print")
        labels = (*PRINT_FIELDS, ("axis", "Ось детали вверх"))
        for i, (key, label) in enumerate(labels):
            row, column = 2 * (i // 2), i % 2
            pad = (t.pad_small if column else 0, 0)
            ttk.Label(card, text=label, style="Card.Small.Muted.TLabel").grid(
                row=row, column=column, sticky="w", padx=pad, pady=(t.px(6) if row else 0, 0))
            if key == "axis":
                widget = ttk.Combobox(card, textvariable=self.axis_var, values=list(P.AXES), state="readonly",
                                      width=14)
            else:
                widget = ttk.Entry(card, textvariable=self.print_vars[key], style="Card.TEntry", width=14)
            widget.grid(row=row + 1, column=column, sticky="ew", padx=pad)
        ttk.Checkbutton(card, text="Писать в деталь плотность с учётом заполнения", variable=self.use_print_var,
                        style="Card.TCheckbutton").grid(row=4, column=0, columnspan=2, sticky="w",
                                                        pady=(t.pad_small, 0))
        ttk.Label(card, text="Тогда КОМПАС покажет массу напечатанной детали в свойствах, штампе и спецификации. "
                  "Кнопка «Масса печати» только считает и ничего не меняет. Это оценка: точную массу покажет "
                  "слайсер, поддержки и кайма не учтены.", style="Card.Small.Muted.TLabel", wraplength=t.px(420),
                  justify="left").grid(row=5, column=0, columnspan=2, sticky="w", pady=(t.px(6), 0))

    def _print_settings(self) -> P.PrintSettings | None:
        """Настройки печати из полей (главный поток); None и строка в журнале, если введена ерунда."""
        try:
            values = {key: M.parse_number(var.get()) for key, var in self.print_vars.items()}
            result = P.PrintSettings(axis=self.axis_var.get(), **values).validate()
        except (M.MaterialError, P.PrintError):
            self.log("Настройки печати: заполнение 0-100 %, толщины в мм числом (например 0,8).", tag="error")
            return None
        settings = getattr(self.ctx, "settings", None)
        if settings:
            for key in (*values, "axis"):
                settings.set(f"print.{key}", getattr(result, key))
            settings.set("print.use", bool(self.use_print_var.get()))
        return result

    def _printing_for_apply(self):
        """(настройки или None, можно ли продолжать)."""
        if not self.use_print_var.get():
            settings = getattr(self.ctx, "settings", None)
            if settings:
                settings.set("print.use", False)
            return None, True
        result = self._print_settings()
        return result, result is not None

    # --- список и форма ---------------------------------------------------------------------------
    def _refresh(self) -> None:
        self.group_box.configure(values=[ALL_GROUPS, *self.library.groups()])
        self.tree.delete(*self.tree.get_children())
        for m in self.library.search(self.search_var.get(), "" if self.group_var.get() == ALL_GROUPS else self.group_var.get()):
            self.tree.insert("", "end", iid=m.key, values=(("★ " if m.favorite else "") + m.name,
                                                           f"{m.density:g}".replace(".", ","), m.group))

    def _on_select(self) -> None:
        sel = self.tree.selection()
        m = self.library.get(sel[0]) if sel else None
        if m is None:
            return
        self._editing = m.name
        for key, _ in FIELDS:
            value = getattr(m, key)
            self.vars[key].set(f"{value:g}".replace(".", ",") if key == "density" else value)

    def _form_material(self) -> M.Material:
        data = {key: var.get() for key, var in self.vars.items()}
        old = self.library.get(self._editing) if self._editing else None
        return M.validate(M.Material(favorite=bool(old and old.favorite), **data))

    def _current_material(self) -> M.Material | None:
        try:
            return self._form_material()
        except M.MaterialError as e:
            self.log(str(e), tag="error")
            return None

    def _new(self) -> None:
        self._editing = None
        self.tree.selection_remove(*self.tree.selection())
        for var in self.vars.values():
            var.set("")
        self.vars["group"].set("Прочее")

    def _save(self) -> None:
        try:
            m = self.library.upsert(self._form_material(), replace_name=self._editing)
        except M.MaterialError as e:
            self.log(str(e), tag="error")
            return
        self._editing = m.name
        self._refresh()
        self.log(f"Сохранено: «{m.name}», {m.density:g} г/см³.", tag="ok")

    def _star(self) -> None:
        old = self.library.get(self._editing) if self._editing else None
        if old is None:
            self.log("Сначала сохраните материал.", tag="error")
            return
        self.library.upsert(M.Material(**{**old.as_dict(), "favorite": not old.favorite}))
        self._refresh()

    def _delete(self) -> None:
        if self._editing and self.library.get(self._editing):
            if self.ask(f"Удалить «{self._editing}» из библиотеки?", "Удалить?"):
                self.library.remove(self._editing)
                self._new()
                self._refresh()

    def _add_seed(self) -> None:
        plan = self.library.plan_import(M.SEED)
        self.library.apply_import(plan)
        self._refresh()
        self.log(f"Стартовый набор: {plan.summary()}. Источник плотности записан у каждого материала.", tag="ok")

    # --- обмен --------------------------------------------------------------------------------------
    def _import(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Импорт материалов",
                                          filetypes=[("JSON или CSV", "*.json *.csv"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            items, problems = M.parse_exchange(Path(path).read_text(encoding="utf-8-sig"))
        except (M.MaterialError, OSError, UnicodeError) as e:
            self.log(f"Импорт не удался: {e}", tag="error")
            return
        plan = self.library.plan_import(items, problems)
        for text in plan.problems:
            self.log(text, tag="error")
        overwrite = False
        if plan.conflicts:
            names = ", ".join(new.name for _old, new in plan.conflicts[:8])
            overwrite = self.ask(f"{plan.summary()}.\nС тем же именем, но другими данными: {names}.\n"
                                 "Заменить их данными из файла?", "Импорт")
        count = self.library.apply_import(plan, overwrite=overwrite)
        self._refresh()
        self.log(f"Импорт: {plan.summary()}; изменено записей: {count}.", tag="ok")

    def _export(self) -> None:
        types = [("JSON", "*.json"), ("CSV для Excel", "*.csv")]
        path = filedialog.asksaveasfilename(parent=self.root, title="Экспорт материалов", filetypes=types,
                                            defaultextension=".json", initialfile="materials")
        if not path:
            return
        items = self.library.items()
        data = M.to_csv(items) if path.lower().endswith(".csv") else M.to_json(items).encode("utf-8")
        try:
            with self.ctx.session("Экспорт библиотеки материалов") as session:
                session.write_bytes(path, data)
        except Exception as exc:  # noqa: BLE001 - ошибка записи показывается, окно живёт
            self.log(f"Не удалось сохранить файл: {exc}", tag="error")
            return
        self.log(f"Экспортировано материалов: {len(items)} → {path}", tag="ok")

    def _choose_assembly(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Сборка КОМПАС",
                                          filetypes=[("Сборка КОМПАС", "*.a3d")])
        if path:
            self.asm_var.set(path)

    def _show_changes(self, changes) -> None:
        """В этом окне нет карточки «Изменения»: список файлов показываем в журнале (в базовом окне дерево)."""
        if getattr(self, "changes_tree", None) is not None:
            return super()._show_changes(changes)
        for c in changes:
            self.log(f"Файл: {Path(c.path).name} ({c.kind})", tag="muted")

    # --- применение (рабочий поток) ---------------------------------------------------------------
    def _assembly_values(self, write: bool):
        printing, ok = self._printing_for_apply()
        material = self._current_material() if ok else None
        return (material, printing, self.asm_var.get().strip(), self.filter_var.get().strip(), write)

    def _estimate_open(self, ctx, values) -> None:
        material, printing = values
        if material is None or printing is None:
            return
        try:
            kompas = ctx.kompas()
            doc = active_document(kompas)
            if doc is None or not str(document_path(doc) or "").lower().endswith(".m3d"):
                ctx.log("Откройте деталь в КОМПАС: активный документ не деталь.", tag="error")
                return
            result = P.estimate_part(Part.existing(kompas, doc), material.density, printing)
            ctx.log(f"«{material.name}», заполнение {printing.infill:g} %: {result.text()}. Это оценка, "
                    "точную массу покажет слайсер. В детали ничего не изменено.", tag="ok")
        except Exception as exc:  # noqa: BLE001 - понятная ошибка в журнале
            ctx.log(f"Не удалось оценить массу: {exc}", tag="error")

    def _apply_open(self, ctx, values) -> None:
        material, printing, ok = values
        if material is None:
            ctx.log("Выберите или заполните материал.", tag="error")
            return
        if not ok:
            return
        try:
            kompas = ctx.kompas()
            doc = active_document(kompas)
            if doc is None or not str(document_path(doc) or "").lower().endswith(".m3d"):
                ctx.log("Откройте деталь в КОМПАС: активный документ не деталь.", tag="error")
                return
            report = M.apply_to_open_part(kompas, doc, material, printing)
            estimate = report["estimate"]
            if estimate:
                ctx.log(f"Заполнение {printing.infill:g} %: {estimate.text()}. В деталь записана эффективная плотность "
                        f"{estimate.effective_density:.3f} г/см³ (у самого пластика {material.density:g}). После "
                        "изменения формы детали поставьте материал ещё раз.", tag="ok")
            ctx.log(f"«{material.name}» ({material.density:g} г/см³) поставлен открытой детали: было "
                    f"«{report['old_material'] or '—'}», масса {_g(report['mass_before_g'])} → "
                    f"{_g(report['mass_after_g'])}. Изменено в памяти КОМПАС: сохраните деталь сами, "
                    "отмена: закрыть без сохранения.", tag="ok")
        except Exception as exc:  # noqa: BLE001 - понятная ошибка в журнале
            ctx.log(f"Не удалось поставить материал: {exc}", tag="error")

    def _apply_assembly(self, ctx, values) -> None:
        material, printing, path, name_filter, write = values
        if material is None:
            ctx.log("Выберите или заполните материал.", tag="error")
            return
        work = Path(tempfile.gettempdir()) / f"mkga-materials-{uuid.uuid4().hex[:10]}"   # build_material_copies сама убирает
        try:
            kompas = ctx.kompas()
            path = path or active_assembly_path(kompas)
            if not path:
                ctx.log("Нет активной сборки: выберите файл .a3d.", tag="error")
                return
            found = bulk.walk(kompas, path)
            chosen = bulk.select(found.parts.values(), name=name_filter or None)
            if not chosen:
                ctx.log("Под фильтр не подошла ни одна деталь.", tag="error")
                return
            density = material.density if printing is None else (
                lambda part: P.estimate_part(part, material.density, printing).effective_density)
            done, skipped = bulk.build_material_copies(kompas, work, chosen, material.name, density)
            for info, _data, report, _stamp in done:
                ctx.log(f"«{info.name}» × {info.quantity}: {report['old_material'] or '—'} → {material.name}, "
                        f"масса {_g(report['mass_before_g'])} → {_g(report['mass_after_g'])}", tag="muted")
            for text in skipped + found.errors:
                ctx.log(f"Пропущено: {text}", tag="error")
            if not done:
                ctx.log("Менять нечего.", tag="muted")
                return
            with ctx.session(f"Материал «{material.name}» для {len(done)} деталей", dry_run=True) as preview:
                for info, data, _r, _s in done:
                    preview.write_bytes(info.path, data)
            self.set_changes(preview.changes)
            if not write:
                ctx.log(f"Предпросмотр: изменится {len(done)} деталей. Нажмите «Применить к сборке».", tag="ok")
                return
            if not self.ask(f"Материал «{material.name}» получат деталей: {len(done)}. Откат одной кнопкой в "
                            "«Истории изменений» хаба.", "Применить?"):
                ctx.log("Применение отменено.", tag="muted")
                return
            for info, _d, _r, stamp in done:
                now = info.path.stat()
                if (now.st_mtime_ns, now.st_size) != (stamp.st_mtime_ns, stamp.st_size):
                    ctx.log(f"Файл {info.path.name} изменился, пока шёл предпросмотр: повторите.", tag="error")
                    return
            with ctx.session(f"Материал «{material.name}» для {len(done)} деталей") as session:
                for info, data, _r, _s in done:
                    session.write_bytes(info.path, data)
            self.set_changes(session.changes)
            ctx.log(f"Материал «{material.name}» записан в деталей: {len(done)}.", tag="ok")
        except Exception as exc:  # noqa: BLE001 - ошибка показывается, окно живёт
            ctx.log(f"Не удалось применить материал: {exc}", tag="error")


def _g(value) -> str:
    return "—" if value is None else f"{value:.1f} г"


def _manifest_version(ctx) -> str:
    manifest = getattr(ctx, "manifest", None)
    return getattr(manifest, "version", "") if manifest is not None else ""


def run_app(ctx) -> None:
    MaterialsWindow(ctx).mainloop()
