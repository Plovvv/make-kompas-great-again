"""Окно мода «Ведомость и раскрой» на :class:`mkga.ui.window.ModWindow`.

Слева выбор сборки и параметры раскроя, справа вкладки «Покупные и стандартные»,
«Профиль» и «Раскрой». Действия идут в рабочем потоке; из него виджеты не трогаются:
результат передаётся через ``post``. Экспорт сначала показывает изменения dry_run-
сессии, затем пишет файл через ``ctx.session``.
"""

from __future__ import annotations

import math
import re
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, simpledialog, ttk

from mkga.core.api5 import document_path
from mkga.release_stage import label as stage_label
from mkga.ui.scroll import ScrollFrame
from mkga.ui.split import Split
from mkga.ui.theme import LIGHT, Palette
from mkga.ui.window import ModWindow

from . import export
from . import help as help_mod
from .collect import (Bom, ProfileMarks, ProfileRow, collect_assembly, cut_groups,
                      file_key, profile_section_key)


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


def parse_stock(text: str) -> tuple[float, ...]:
    """Остатки «1000; 850,5» -> (1000.0, 850.5)."""
    result = []
    for chunk in re.split(r"[;\s]+", text.strip()):
        if not chunk:
            continue
        try:
            value = float(chunk.replace(",", "."))
        except ValueError:
            continue
        if math.isfinite(value) and value > 0:
            result.append(value)
    return tuple(result)


class BomWindow(ModWindow):
    def __init__(self, ctx, *, version: str = "", palette: Palette = LIGHT, parent=None):
        self.bom: Bom | None = None
        self.plans: dict = {}
        self.section_settings: dict[str, dict] = {}
        self._settings_section = ""
        self.marks = ProfileMarks(ctx.data_dir)
        self._profile_items: dict[str, tuple] = {}
        self._help_window = None
        self.help_btn = None
        super().__init__(ctx, "Ведомость и раскрой", version=version or _manifest_version(ctx),
                         size=(1220, 780), palette=palette, parent=parent)

        self.assembly_var = tk.StringVar()
        self.bar_var = tk.StringVar(value="6000")
        self.kerf_var = tk.StringVar(value="3")
        self.trim_var = tk.StringVar(value="0")
        self.stock_var = tk.StringVar()
        self.profile_var = tk.BooleanVar(value=False)
        self.section_var = tk.StringVar()
        self.cut_summary_var = tk.StringVar(value="Нажмите «Рассчитать раскрой»")
        self._build_params()
        self._build_tabs()
        self._fix_params_min()
        self.register("collected", self._on_collected)
        self.register("cut", self._on_cut)
        self.add_action("Собрать ведомость", self._collect, primary=True, icon="refresh",
                        params=lambda: {"path": self.assembly_var.get().strip()})
        self.add_action("Рассчитать раскрой", self._run_cut, icon="play", params=self._cut_values)
        # одна кнопка: формат (Excel или CSV) выбирается в окне сохранения (замечание владельца 16.12.2026)
        self.add_action("Скачать…", self._export, icon="save", params=self._export_values)

    # --- каркас окна (переопределён: подвижные границы между блоками, T16) --------------------
    def _build(self, title: str, version: str) -> None:
        t, root, p = self.theme, self.page, self.theme.palette
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        # Шапка: название и версия слева, под ними три шага; справа статус КОМПАСа и «Как пользоваться»
        header = ttk.Frame(root, padding=(t.pad, t.pad, t.pad, t.pad_small))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=title, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text=f"Версия мода {stage_label(version)}" if version else "", style="Small.Muted.TLabel"
                  ).grid(row=1, column=0, sticky="w")
        ttk.Label(header, text=help_mod.STEPS_SUMMARY, style="Small.Muted.TLabel", wraplength=t.px(980),
                  justify="left").grid(row=2, column=0, columnspan=4, sticky="w", pady=(t.pad_small, 0))
        pill, check = self.build_kompas_pill(header)
        pill.grid(row=0, column=1, rowspan=2, sticky="e", padx=(0, t.pad_small))
        check.grid(row=0, column=2, rowspan=2, sticky="e")
        self.help_btn = ttk.Button(header, text=self.label("Как пользоваться", "info"), style="Ghost.TButton",
                                   command=self._toggle_help)
        self.help_btn.grid(row=0, column=3, rowspan=2, sticky="e", padx=(t.pad_small, 0))

        body = ttk.Frame(root, padding=(t.pad, t.pad_small, t.pad, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        settings = getattr(self.ctx, "settings", None)

        # Блоки с подвижными границами: слева параметры, справа (по вертикали) вкладки и журнал
        self.body_split = Split(body, "horizontal", key="bom.main", settings=settings)
        self.body_split.grid(row=0, column=0, sticky="nsew")

        left = t.card(self.body_split)
        ttk.Label(left, text="Параметры", style="Card.Heading.TLabel").pack(anchor="w", pady=(0, t.pad_small))
        self.params_scroll = ScrollFrame(left, style="CardInner.TFrame")
        self.params_scroll.pack(fill="both", expand=True)
        self.params = self.params_scroll.inner
        self.params.configure(width=t.px(280))
        self._params_card = left
        self.body_split.add_pane(left, min_px=t.px(300), weight=0)   # точный минимум: _fix_params_min

        self.right_split = Split(self.body_split, "vertical", key="bom.right", settings=settings)
        changes_card = t.card(self.right_split)
        changes_card.columnconfigure(0, weight=1)
        changes_card.rowconfigure(1, weight=1)
        top = ttk.Frame(changes_card, style="CardInner.TFrame", padding=0)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_small))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Что будет сделано с файлами", style="Card.Heading.TLabel").grid(
            row=0, column=0, sticky="w")
        self._changes_hint = ttk.Label(top, style="Card.Muted.TLabel", text="Нажмите «Предпросмотр», чтобы увидеть")
        self._changes_hint.grid(row=0, column=1, sticky="e")
        self.changes_tree = ttk.Treeview(changes_card, columns=("kind", "name", "folder"), show="headings",
                                         selectmode="browse", height=4)
        self.changes_tree.heading("kind", text="ДЕЙСТВИЕ", anchor="w")
        self.changes_tree.heading("name", text="ФАЙЛ", anchor="w")
        self.changes_tree.heading("folder", text="ПАПКА", anchor="w")
        self.changes_tree.column("kind", width=t.px(150), stretch=False)
        self.changes_tree.column("name", width=t.px(200), stretch=False)
        self.changes_tree.column("folder", width=t.px(300), stretch=True)
        self.changes_tree.tag_configure("create", foreground=p.ok)
        self.changes_tree.tag_configure("delete", foreground=p.error)
        self.changes_tree.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(changes_card, orient="vertical", command=self.changes_tree.yview)
        sb.grid(row=1, column=1, sticky="ns")
        self.changes_tree.configure(yscrollcommand=sb.set)
        self.right_split.add_pane(changes_card, min_px=t.px(220), weight=3)

        self.right_split.add_pane(self.build_log_card(self.right_split), min_px=t.px(140), weight=2)
        self.body_split.add_pane(self.right_split, min_px=t.px(520), weight=1)

        self.build_footer(root).grid(row=2, column=0, sticky="ew")

    def _toggle_help(self) -> None:
        """Открыть справку в неблокирующем окне (одно окно; если уже открыто — поднять)."""
        win = self._help_window
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        self._help_window = help_mod.open_help(self.root, self.theme)

    def params_min_width(self) -> int:
        """Самая узкая ширина блока параметров: обе кнопки источника целиком (одинаковой ширины), поля и отступы."""
        t = self.theme
        widest = max(self.active_btn.winfo_reqwidth(), self.file_btn.winfo_reqwidth())
        buttons = 2 * widest + t.pad_small
        # отступы карточки с двух сторон и место под полосу прокрутки блока
        return buttons + 2 * t.pad + t.px(18)

    def _fix_params_min(self) -> None:
        try:
            self.root.update_idletasks()
            self.body_split.set_min(self._params_card, self.params_min_width())
        except tk.TclError:
            pass

    # --- параметры ---------------------------------------------------------------------------
    def _build_params(self) -> None:
        t, p = self.theme, self.params
        ttk.Label(p, text="Сборка .a3d", style="Card.Heading.TLabel").pack(anchor="w")
        ttk.Entry(p, textvariable=self.assembly_var, style="Card.TEntry").pack(fill="x", pady=(t.pad_small, 0))
        row = ttk.Frame(p, style="CardInner.TFrame", padding=0)
        row.pack(fill="x", pady=(t.pad_small, 0))
        # две одинаковые кнопки, растут вместе с блоком; блок параметров не уже, чем нужно обеим
        # (замечания владельца 16.12.2026: «Файл…» пропадала до «Ф.», «Активный документ» не менялась)
        row.columnconfigure(0, weight=1, uniform="src")
        row.columnconfigure(1, weight=1, uniform="src")
        self.active_btn = ttk.Button(row, text="Активный документ", style="Card.TButton", command=self._use_active)
        self.active_btn.grid(row=0, column=0, sticky="ew")
        self.file_btn = ttk.Button(row, text="Файл…", style="Card.TButton", command=self._choose_assembly)
        self.file_btn.grid(row=0, column=1, sticky="ew", padx=(t.pad_small, 0))
        self._source_row = row
        ttk.Label(p, text="Пусто: взять активную сборку КОМПАС.", style="Card.Small.Muted.TLabel",
                  wraplength=t.px(260), justify="left").pack(anchor="w", pady=(t.pad_small, 0))

        ttk.Label(p, text="Раскрой сечения", style="Card.Heading.TLabel").pack(
            anchor="w", pady=(t.pad, 0))
        ttk.Label(p, text="Сечение выбирается на вкладке «Раскрой».", style="Card.Small.Muted.TLabel",
                  wraplength=t.px(260), justify="left").pack(anchor="w")
        ttk.Label(p, text="Хлыст — длина заготовки (например 6000 мм), пропил — ширина реза пилой (обычно 3 мм).",
                  style="Card.Small.Muted.TLabel", wraplength=t.px(260), justify="left").pack(
            anchor="w", pady=(t.pad_small, 0))
        for title, var in (("Хлыст, мм", self.bar_var), ("Пропил, мм", self.kerf_var),
                           ("Торцовка, мм", self.trim_var), ("Остатки, мм (через ;)", self.stock_var)):
            ttk.Label(p, text=title, style="Card.TLabel").pack(anchor="w", pady=(t.pad_small, 0))
            ttk.Entry(p, textvariable=var, style="Card.TEntry").pack(fill="x")

    def _use_active(self) -> None:
        self.assembly_var.set("")
        self.log("При сборе будет взята активная сборка КОМПАС.", tag="muted")

    def _choose_assembly(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="Сборка КОМПАС", filetypes=[("Сборка КОМПАС", "*.a3d")])
        if path:
            self.assembly_var.set(path)

    # --- вкладки ------------------------------------------------------------------------------
    def _build_tabs(self) -> None:
        card = self.changes_tree.master
        for child in card.winfo_children():
            child.grid_remove()
        notebook = ttk.Notebook(card)
        notebook.grid(row=0, column=0, rowspan=3, columnspan=2, sticky="nsew")
        self.notebook = notebook
        purchased_tab = ttk.Frame(notebook, padding=self.theme.pad_small, style="CardInner.TFrame")
        profile_tab = ttk.Frame(notebook, padding=self.theme.pad_small, style="CardInner.TFrame")
        cutting_tab = ttk.Frame(notebook, padding=self.theme.pad_small, style="CardInner.TFrame")
        notebook.add(purchased_tab, text="Покупные и стандартные")
        notebook.add(profile_tab, text="Профиль")
        notebook.add(cutting_tab, text="Раскрой")

        self.purchased_tree = self._tree(purchased_tab, [
            ("designation", "Обозначение", 150), ("name", "Наименование", 270),
            ("section", "Раздел", 150), ("material", "Материал", 180),
            ("mass", "Масса, кг", 90), ("quantity", "Кол-во", 70), ("file", "Файл", 260)],
            hint="В список попадают покупные и стандартные изделия, профиль и детали. Одинаковые детали "
                 "складываются: деталь в подсборке, которая стоит в изделии дважды, даёт количество 2.")
        self._build_profile_tab(profile_tab)
        self._build_cutting_tab(cutting_tab)

    def _tree(self, parent, columns, hint: str | None = None) -> ttk.Treeview:
        parent.columnconfigure(0, weight=1)
        offset = 0
        if hint:
            offset = 1
            ttk.Label(parent, text=hint, style="Card.Small.Muted.TLabel",
                      wraplength=self.theme.px(760), justify="left").grid(
                row=0, column=0, columnspan=2, sticky="w", pady=(0, self.theme.pad_small))
        parent.rowconfigure(offset, weight=1)
        tree = ttk.Treeview(parent, columns=[key for key, _title, _w in columns],
                            show="headings", selectmode="browse", height=8)
        for key, title, width in columns:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=self.theme.px(width), anchor="w",
                        stretch=key in ("name", "file", "section", "material", "pieces"))
        tree.grid(row=offset, column=0, sticky="nsew")
        ysb = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        ysb.grid(row=offset, column=1, sticky="ns")
        xsb = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        xsb.grid(row=offset + 1, column=0, sticky="ew")
        tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        return tree

    def _build_profile_tab(self, tab) -> None:
        self.profile_tree = self._tree(tab, [
            ("profile", "Профиль", 65), ("section", "Сечение", 220),
            ("length", "Длина, мм", 90), ("quantity", "Кол-во", 65),
            ("total", "Сумма, мм", 100), ("mass", "Масса, кг", 90),
            ("source", "Длина из", 100), ("check", "Проверка", 100), ("file", "Файл", 230)])
        bar = ttk.Frame(tab, style="CardInner.TFrame")
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(self.theme.pad_small, 0))
        self.profile_check = ttk.Checkbutton(bar, text="Это профиль (запомнить)", style="Card.TCheckbutton",
                                             variable=self.profile_var, command=self._toggle_profile)
        self.profile_check.pack(side="left")
        self.length_btn = ttk.Button(bar, text="Указать длину…", style="Card.TButton",
                                     command=self._edit_profile_length)
        self.length_btn.pack(side="left", padx=(self.theme.pad_small, 0))
        self.profile_hint = ttk.Label(bar, text="", style="Card.Small.Muted.TLabel")
        self.profile_hint.pack(side="left", padx=(self.theme.pad_small, 0))
        self.profile_tree.bind("<<TreeviewSelect>>", lambda _e: self._on_profile_select())
        self._set_profile_controls(False)

    def _build_cutting_tab(self, tab) -> None:
        top = ttk.Frame(tab, style="CardInner.TFrame")
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, self.theme.pad_small))
        ttk.Label(top, text="Сечение:", style="Card.TLabel").pack(side="left")
        self.section_box = ttk.Combobox(top, textvariable=self.section_var, state="readonly", width=38)
        self.section_box.pack(side="left", padx=(self.theme.pad_small, 0))
        self.section_box.bind("<<ComboboxSelected>>", lambda _e: self._on_section_changed())
        ttk.Label(top, textvariable=self.cut_summary_var, style="Card.Muted.TLabel").pack(
            side="left", padx=(self.theme.pad, 0))
        ttk.Label(tab, text="Хлыст — заготовка профиля (по умолчанию 6000 мм), рез — ширина пропила (3 мм). "
                            "Длина профиля из наименования каталога, свойства детали или габарита; «Указать длину…» — "
                            "своя длина. Остаток — неиспользованный конец хлыста, отходы — пропилы и торцовка.",
                  style="Card.Small.Muted.TLabel", wraplength=self.theme.px(760), justify="left").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, self.theme.pad_small))
        tab.rowconfigure(2, weight=1)
        tree_box = ttk.Frame(tab, style="CardInner.TFrame")
        tree_box.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.cutting_tree = self._tree(tree_box, [
            ("section", "Сечение", 170), ("bar", "Хлыст", 60), ("source", "Источник", 90),
            ("length", "Длина, мм", 90), ("pieces", "Куски", 360),
            ("kerf", "Пропил", 70), ("trim", "Торцовка", 80), ("remainder", "Остаток", 80)])

    # --- заполнение таблиц (главный поток) -----------------------------------------------------
    def _on_collected(self, bom: Bom) -> None:
        self.bom = bom
        self.plans = {}
        for tree in (self.purchased_tree, self.profile_tree, self.cutting_tree):
            tree.delete(*tree.get_children())
        for row in bom.rows:
            if row.kind not in ("purchased", "standard"):
                continue
            self.purchased_tree.insert("", "end", values=(
                row.designation or "—", row.name or "—", row.section or "—", row.material or "—",
                self._fmt(row.mass_kg), row.quantity, row.file))
        self._fill_profiles()
        keys = sorted({row.section_key for row in bom.profiles})
        self.section_box.configure(values=keys)
        if keys:
            self.section_var.set(keys[0])
            self._settings_section = ""
            self._load_section_settings(keys[0])
        self.cut_summary_var.set("Нажмите «Рассчитать раскрой»")
        for error in bom.errors:
            self.log(error, tag="error")
        self.log(f"Ведомость: {len(bom.rows)} строк, профиля {len(bom.profiles)}.", tag="ok")
        self.set_status("Ведомость собрана")

    def _fill_profiles(self) -> None:
        tree = self.profile_tree
        tree.delete(*tree.get_children())
        self._profile_items.clear()
        if self.bom is None:
            return
        profiles = {file_key(row.file): row for row in self.bom.profiles}
        shown = set()
        for row in self.bom.rows:
            if row.kind in ("assembly", "standard", "purchased"):     # крепёж и покупные на своей вкладке
                continue
            profile = profiles.get(file_key(row.file))
            iid = tree.insert("", "end", values=self._profile_values(row, profile))
            self._profile_items[iid] = (row, profile)
            if profile is not None:
                shown.add(file_key(row.file))
        for key, profile in profiles.items():
            if key in shown:
                continue
            iid = tree.insert("", "end", values=(
                "☑", profile.section_key, self._fmt(profile.length_mm), profile.quantity,
                self._fmt(profile.length_mm * profile.quantity if profile.length_mm is not None else None),
                "—", self._source_text(profile.length_source),
                "проверьте" if profile.needs_check else "", profile.file))
            self._profile_items[iid] = (None, profile)
        self._set_profile_controls(False)

    @staticmethod
    def _fmt(value) -> str:
        if value is None:
            return "—"
        return f"{value:.3f}".rstrip("0").rstrip(".")

    @staticmethod
    def _source_text(source: str) -> str:
        return {"catalog": "каталог", "property": "свойство", "bbox": "габарит"}.get(source, source)

    def _profile_values(self, row, profile: ProfileRow | None) -> tuple:
        if profile is None:
            return ("☐", row.name or row.designation or "—", "—", row.quantity, "—",
                    self._fmt(row.mass_kg), "", "", row.file)
        return ("☑", profile.section_key, self._fmt(profile.length_mm), profile.quantity,
                self._fmt(profile.length_mm * profile.quantity if profile.length_mm is not None else None),
                self._fmt(row.mass_kg), self._source_text(profile.length_source),
                "проверьте" if profile.needs_check else "", profile.file)

    def _selected_profile(self):
        selection = self.profile_tree.selection()
        return self._profile_items.get(selection[0]) if selection else None

    def _on_profile_select(self) -> None:
        item = self._selected_profile()
        if item is None:
            self._set_profile_controls(False)
            return
        _row, profile = item
        self.profile_var.set(profile is not None)
        self._set_profile_controls(True, profile is not None and profile.needs_check)
        self.profile_hint.configure(text=""
                                    if profile is None else
                                    "длина по габариту: проверьте"
                                    if profile.needs_check else "длина задана")

    def _set_profile_controls(self, enabled: bool, can_edit: bool = False) -> None:
        self.profile_check.state(["!disabled"] if enabled else ["disabled"])
        self.length_btn.state(["!disabled"] if enabled and can_edit else ["disabled"])

    def _toggle_profile(self) -> None:
        item = self._selected_profile()
        if item is None or self.bom is None:
            return
        row, profile = item
        checked = bool(self.profile_var.get())
        file = profile.file if profile is not None else (row.file if row is not None else "")
        if not file:
            return
        self.marks.set(file, checked)
        if checked and profile is None and row is not None:
            self.bom.profiles.append(ProfileRow(
                profile_section_key(row.name, file=row.file, designation=row.designation),
                row.material, None, "bbox", True, row.quantity, row.file))
        elif not checked:
            key = file_key(file)
            self.bom.profiles = [p for p in self.bom.profiles if file_key(p.file) != key]
        self._fill_profiles()

    def _edit_profile_length(self) -> None:
        item = self._selected_profile()
        if item is None or self.bom is None:
            return
        _row, profile = item
        if profile is None or not profile.needs_check:
            return
        value = simpledialog.askfloat(
            "Длина профиля", "Длина одного куска, мм:", parent=self.root,
            initialvalue=profile.length_mm or 1000.0, minvalue=0.001)
        if value is None:
            return
        key = file_key(profile.file)
        self.bom.profiles = [replace(p, length_mm=float(value), needs_check=False)
                             if file_key(p.file) == key else p for p in self.bom.profiles]
        self._fill_profiles()

    # --- параметры раскроя --------------------------------------------------------------------
    def _read_settings(self) -> dict | None:
        try:
            bar = float(self.bar_var.get().replace(",", "."))
            kerf = float(self.kerf_var.get().replace(",", "."))
            trim = float(self.trim_var.get().replace(",", "."))
        except ValueError:
            return None
        if not (math.isfinite(bar) and bar > 0 and math.isfinite(kerf) and kerf >= 0
                and math.isfinite(trim) and trim >= 0):
            return None
        return {"bar_length": bar, "kerf": kerf, "trim": trim, "stock": parse_stock(self.stock_var.get())}

    def _remember_fields(self, section: str) -> None:
        if not section:
            return
        settings = self._read_settings()
        if settings is not None:
            self.section_settings[section] = settings

    def _load_section_settings(self, section: str) -> None:
        self._settings_section = section
        settings = self.section_settings.get(section, {})
        self.bar_var.set(str(settings.get("bar_length", 6000)))
        self.kerf_var.set(str(settings.get("kerf", 3)))
        self.trim_var.set(str(settings.get("trim", 0)))
        stock = settings.get("stock", ())
        self.stock_var.set("; ".join(str(int(v)) if float(v).is_integer() else str(v) for v in stock))

    def _on_section_changed(self) -> None:
        self._remember_fields(self._settings_section)
        self._load_section_settings(self.section_var.get())

    def _cut_values(self):
        if self.bom is None:
            return None
        section = self.section_var.get()
        self._remember_fields(section or self._settings_section)
        current = self._read_settings()
        if current is None:
            return None
        keys = {row.section_key for row in self.bom.profiles}
        mapping = {key: self.section_settings.get(key, current) for key in keys}
        if section:
            mapping[section] = self.section_settings.get(section, current)
        return self.bom, mapping

    def _on_cut(self, plans: dict) -> None:
        self.plans = plans
        tree = self.cutting_tree
        tree.delete(*tree.get_children())
        new_bars = 0
        errors = 0
        for section, plan in plans.items():
            new_bars += int(getattr(plan, "new_bars", 0))
            for number, bar in enumerate(getattr(plan, "bars", ()) or (), 1):
                pieces = "; ".join(f"{self._fmt(piece.length)}"
                                   + (f" — {piece.label}" if piece.label else "") for piece in bar.pieces)
                tree.insert("", "end", values=(
                    section, number, "остаток" if bar.from_stock else "новый", self._fmt(bar.length),
                    pieces, self._fmt(bar.kerf_total), self._fmt(bar.trim), self._fmt(bar.remainder)))
            for error in getattr(plan, "errors", ()) or ():
                errors += 1
                tree.insert("", "end", values=(section, "Ошибка", "", "", str(error), "", "", ""))
            for piece in getattr(plan, "unplaced", ()) or ():
                errors += 1
                tree.insert("", "end", values=(section, "Не размещено", "", "",
                                                self._fmt(piece.length), piece.label, "", ""))
        self.cut_summary_var.set(f"Купить хлыстов: {new_bars}" + (f"; ошибок: {errors}" if errors else ""))
        self.set_status("Раскрой рассчитан")

    # --- действия в рабочем потоке --------------------------------------------------------------
    def _collect(self, ctx, values) -> None:
        try:
            path = (values or {}).get("path") or ""
            kompas = ctx.kompas()
            if not path:
                path = active_assembly_path(kompas)
            if not path:
                ctx.log("Нет активной сборки: выберите файл .a3d.", tag="error")
                return
            bom = collect_assembly(kompas, path, data_dir=ctx.data_dir)
            self.post("collected", bom)
        except Exception as exc:  # noqa: BLE001 - понятная ошибка в журнале, окно не падает
            ctx.log(f"Не удалось собрать ведомость: {exc}", tag="error")

    def _run_cut(self, ctx, values) -> None:
        if not values:
            ctx.log("Нет ведомости или неверные параметры раскроя: нажмите «Собрать ведомость» "
                    "и проверьте числа.", tag="error")
            return
        bom, mapping = values
        try:
            plans = cut_groups(bom.profiles, mapping)
        except Exception as exc:  # noqa: BLE001 - включая отсутствие модуля cutting
            ctx.log(f"Раскрой не рассчитан: {exc}", tag="error")
            return
        self.post("cut", plans)
        ctx.log(f"Раскрой: сечений {len(plans)}, новых хлыстов "
                f"{sum(int(getattr(p, 'new_bars', 0)) for p in plans.values())}.", tag="ok")

    EXPORT_TYPES = (("Excel (*.xlsx)", "*.xlsx"), ("CSV, UTF-8 с «;» (*.csv)", "*.csv"))

    def _export_values(self, kind: str | None = None):
        """Окно «Сохранить как»: формат по выбранному типу файла или расширению (.xlsx по умолчанию)."""
        if self.bom is None:
            return None
        types = list(self.EXPORT_TYPES)
        if kind == "csv":
            types.reverse()
        chosen = tk.StringVar(master=self.root, value=types[0][0])
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Скачать ведомость", defaultextension=types[0][1][1:],
            filetypes=types, initialfile="Ведомость", typevariable=chosen)
        if not path:
            return ("xlsx", "", self.bom, dict(self.plans))
        return (*export_target(path, chosen.get()), self.bom, dict(self.plans))

    def _export(self, ctx, values) -> None:
        if not values:
            ctx.log("Сначала соберите ведомость.", tag="error")
            return
        kind, path, bom, plans = values
        if not path:
            ctx.log("Сохранение отменено.", tag="muted")
            return
        try:
            if kind == "csv":
                data = export.to_csv(bom.rows)
                title = "Экспорт ведомости в CSV"
            else:
                data = export.to_xlsx(export.make_sheets(bom, plans))
                title = "Экспорт ведомости в Excel"
            with ctx.session(title, dry_run=True) as preview:
                export.save(preview, path, data)
            self.set_changes(preview.changes)
            plan = "\n".join(f"{change.kind}: {change.path}" for change in preview.changes)
            if not self.ask(f"Будет записан файл:\n{plan}", "Сохранить?"):
                ctx.log("Сохранение отменено.", tag="muted")
                return
            with ctx.session(title) as session:
                export.save(session, path, data)
            self.set_changes(session.changes)
            ctx.log(f"Файл сохранён: {path}", tag="ok")
        except Exception as exc:  # noqa: BLE001 - ошибка записи показывается, окно живёт
            ctx.log(f"Не удалось сохранить файл: {exc}", tag="error")


def export_target(path: str, chosen_type: str = "") -> tuple[str, str]:
    """(формат, путь): по расширению файла, а без него по выбранному в окне типу (расширение добавляется)."""
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        return "csv", path
    if suffix == ".xlsx":
        return "xlsx", path
    kind = "csv" if "csv" in (chosen_type or "").lower() else "xlsx"
    return kind, f"{path}.{kind}"


def _manifest_version(ctx) -> str:
    """Версия из манифеста мода (окно и вкладка показывают ту же версию, что хаб)."""
    manifest = getattr(ctx, "manifest", None)
    version = getattr(manifest, "version", "") if manifest is not None else ""
    if version:
        return str(version)
    try:
        import json
        return str(json.loads((Path(ctx.mod_dir) / "mkga-mod.json").read_text(encoding="utf-8"))["version"])
    except Exception:  # noqa: BLE001 - версия в шапке не обязательна
        return ""


def run_app(ctx) -> None:
    BomWindow(ctx).mainloop()