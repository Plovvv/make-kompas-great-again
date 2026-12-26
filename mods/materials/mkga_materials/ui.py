"""Окно мода «Свои материалы»: три шага.

1. Что открыто в КОМПАС (деталь или сборка), к этому и применится материал.
2. Выбор материала из своего списка.
3. Одна главная кнопка с понятным действием и масса «было → станет».

Открытая деталь меняется только в памяти КОМПАС (файл не пишется). Детали сборки меняются на копиях, запись
в файлы после подтверждения и через ``ctx.session`` с откатом. Всё редкое убрано в меню «Ещё».
"""

from __future__ import annotations

import contextlib
import re
import tempfile
import threading
import tkinter as tk
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from mkga.core import assembly_bulk as bulk
from mkga.core import constants as C
from mkga.core import dnsfile
from mkga.core import materials as M
from mkga.core import printmass as P
from mkga.core.api5 import document_path
from mkga.core.model3d import Part
from mkga.release_stage import label as stage_label
from mkga.ui.base import com_thread
from mkga.ui.popup import PopupMenu
from mkga.ui.scroll import ScrollFrame
from mkga.ui.theme import Palette
from mkga.core.explain import explain
from mkga.ui.window import ModWindow

ALL_GROUPS = "Все разделы"
SEED_NOTE = "Добавлено готовых материалов"
PRINT_FIELDS = (("infill", "Заполнение, %"), ("wall", "Толщина стенок, мм"), ("top_bottom", "Крышки и дно, мм"))
# какая ось детали смотрит вверх -> как это называется для человека (плоскости как в дереве КОМПАС)
SIDES = {"Z": "плоскостью XY (так деталь ляжет в слайсере из STL)", "Y": "плоскостью ZX (горизонтальная в КОМПАС)",
         "X": "плоскостью ZY (боковая)"}
WIDE_FROM = 820             # от этой ширины шаги 2 и 3 стоят рядом, уже — все три один под другим
WINDOW_SIZE = (480, 860)    # отдельное окно поверх КОМПАС
POLL_MS = 2000
SEED_VERSION = 2            # растёт, когда в готовый список добавлены материалы: они один раз дописываются людям


@dataclass
class Target:
    """Что сейчас открыто в КОМПАС (или выбранный файл сборки)."""

    kind: str                              # "part", "assembly", "other", "none", "no_kompas"
    title: str = ""
    path: str = ""
    material: str = ""
    mass_g: float | None = None
    volume_mm3: float = 0.0
    areas: dict = field(default_factory=dict)     # ось -> (горизонтальные грани, остальные), мм²
    note: str = ""


def active_document(kompas):
    try:
        return kompas.app7.ActiveDocument
    except Exception:  # noqa: BLE001 - КОМПАС может не отдать активный документ
        return None


def read_target(kompas) -> Target:
    """Прочитать открытый документ (рабочий поток). Ничего не меняет."""
    doc = active_document(kompas)
    if doc is None:
        return Target("none")
    path = str(document_path(doc) or "")
    try:
        kind = doc.DocumentType
    except Exception:  # noqa: BLE001
        kind = None
    title = Path(path).name if path else str(getattr(doc, "Name", "") or "без имени")
    if kind == C.ksDocumentAssembly or path.lower().endswith(".a3d"):
        return Target("assembly", title, path, note="" if path else "Сначала сохраните сборку в КОМПАС.")
    if not (kind == C.ksDocumentPart or path.lower().endswith(".m3d")):
        return Target("other", title)
    part = Part.existing(kompas, doc)
    target = Target("part", title, path, material=str(getattr(part.top, "Material", "") or ""))
    try:
        target.mass_g = part.mass_g
        target.volume_mm3 = part.volume_mm3
        target.areas = {axis: P.split_areas(part, axis) for axis in P.AXES}
    except Exception:  # noqa: BLE001 - пустая деталь: массы и граней нет, материал поставить всё равно можно
        target.areas = {}
    return target


def mass_text(value) -> str:
    if value is None:
        return "—"
    if value >= 1000:
        return f"{value / 1000:.2f} кг".replace(".", ",")
    return (f"{value:.2f}" if value < 10 else f"{value:.1f}").replace(".", ",") + " г"


def _number(value: float) -> str:
    return f"{value:g}".replace(".", ",")


class MaterialsWindow(ModWindow):
    show_result_bar = False        # итог пишется рядом с кнопкой (`result_label`)

    def __init__(self, ctx, *, version: str = "", palette: Palette | None = None, parent=None):
        path = Path(ctx.data_dir) / "materials" / "library.json"
        first_run = not path.exists()
        self.library = M.Library(path)
        self.target = Target("none")
        self._selected: str | None = None
        self._file_assembly = ""
        self._reading = False
        self._narrow: bool | None = None
        self._watching = False
        self._seen: tuple | None = None
        self.dialog = None
        super().__init__(ctx, "Свои материалы", version=version or _manifest_version(ctx),
                         size=WINDOW_SIZE, min_size=(420, 520), palette=palette, parent=parent)
        self.register("changed", self.refresh_target)
        self.register("target", self._show_target)
        self.register("result", self._show_result)
        self._seed_library(first_run)
        self._refresh()
        self._show_target(self.target)
        if self.library.load_note:
            self._show_result("error", self.library.load_note, "")
        self._away = False
        self.root.bind("<FocusOut>", lambda _e: self.root.after(150, self._check_away), add="+")
        self.root.bind("<FocusIn>", self._on_focus, add="+")
        self.root.after(200, self.refresh_target)

    def _setting(self, key, default):
        settings = getattr(self.ctx, "settings", None)
        return settings.get(key, default) if settings else default

    def _remember(self, key, value) -> None:
        settings = getattr(self.ctx, "settings", None)
        if settings:
            settings.set(key, value)

    def _seed_library(self, first_run: bool) -> None:
        """Готовый список материалов: при первом запуске целиком, после обновления только новые."""
        if not first_run and self._setting("seed_version", 1) >= SEED_VERSION:
            return
        self.library.apply_import(self.library.plan_import(M.SEED))
        self._remember("seed_version", SEED_VERSION)

    # --- каркас ---------------------------------------------------------------------------------
    def _build(self, title: str, version: str) -> None:
        t, root, p = self.theme, self.page, self.theme.palette
        style = ttk.Style(self.root)
        small = style.lookup("Card.Small.Muted.TLabel", "font")
        style.configure("Materials.Ok.TLabel", background=p.surface, foreground=p.ok, font=t.font_heading)
        style.configure("Materials.Error.TLabel", background=p.surface, foreground=p.error)
        style.configure("Materials.Small.TLabel", background=p.surface, foreground=p.muted, font=small)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = self.header = ttk.Frame(root, padding=(t.pad, t.pad, t.pad, t.pad_small))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=title, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        intro = ttk.Label(header, text="Поставьте материал своей детали, и КОМПАС посчитает её массу.",
                          style="Muted.TLabel", justify="left")
        intro.grid(row=1, column=0, columnspan=2, sticky="w")
        header.bind("<Configure>", lambda e: intro.configure(wraplength=max(t.px(200), e.width - 2 * t.pad)), add="+")
        ttk.Label(header, text=f"Версия мода {stage_label(version)}" if version else "",
                  style="Small.Muted.TLabel").grid(row=0, column=1, sticky="e")

        body = ttk.Frame(root, padding=(t.pad, t.pad_small, t.pad, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.scroll = ScrollFrame(body)
        self.scroll.grid(row=0, column=0, sticky="nsew")
        column = self.scroll.inner
        self.target_card = self._build_target(column)
        self.list_card = self._build_list(column)
        self.apply_card = self._build_steps(column)
        self.log_card = self.build_log_card(column)       # подробности: скрыты, открываются из «Ещё»
        self._log_shown = False
        self._arrange(not self.embedded)                  # отдельное окно маленькое, вкладка обычно широкая
        self.scroll.bind("<Configure>", lambda e: self._arrange(e.width < t.px(WIDE_FROM)), add="+")
        self.scroll.canvas.bind("<Configure>", lambda _e: self.root.after_idle(self._fit_list), add="+")
        self.footer = self.build_footer(root)
        self.footer.grid(row=2, column=0, sticky="ew")
        self._trim()

        self.search_var.trace_add("write", lambda *_: self._refresh())
        self.group_var.trace_add("write", lambda *_: self._refresh())
        for var in (self.axis_var, self.use_print_var, *self.print_vars.values()):
            var.trace_add("write", lambda *_: self._show_result("ok", "", ""))

    def _arrange(self, narrow: bool) -> None:
        """Шаг 1 сверху; шаги 2 и 3 рядом, а в узком окне один под другим. Виджеты не пересоздаются."""
        if narrow == self._narrow:
            return
        self._narrow = narrow
        t, column = self.theme, self.scroll.inner
        column.columnconfigure(0, weight=1 if narrow else 2, minsize=0 if narrow else t.px(340))
        column.columnconfigure(1, weight=0 if narrow else 3, minsize=0 if narrow else t.px(420))
        column.rowconfigure(2, weight=0 if narrow else 1)
        gap = t.pad_small
        self.target_card.grid(row=0, column=0, columnspan=1 if narrow else 2, sticky="ew", pady=(0, gap))
        if narrow:
            self.list_card.grid(row=1, column=0, rowspan=1, sticky="ew", padx=0, pady=(0, gap))
            self.apply_card.grid(row=2, column=0, sticky="ew", pady=(0, gap))
            self.log_card.grid(row=3, column=0, sticky="ew", pady=(0, gap))
        else:
            self.list_card.grid(row=1, column=0, rowspan=2, sticky="nsew", padx=(0, gap), pady=(0, gap))
            self.apply_card.grid(row=1, column=1, sticky="new", pady=(0, gap))
            self.log_card.grid(row=2, column=1, sticky="new", pady=(0, gap))
        if not self._log_shown:
            self.log_card.grid_remove()
        if not getattr(self, "_selected", None):
            self.choice_label.configure(text=self._pick_hint())
        self.tree.configure(height=6)
        self._trim()
        self.scroll.refresh()

    def _fit_list(self) -> None:
        """Узкое окно: лишнюю высоту отдать списку материалов (не меньше 6 строк); широкому хватает растяжения."""
        if self._closing or not hasattr(self, "footer"):
            return
        rows = 6
        if self._narrow:
            self.page.update_idletasks()
            row = int(ttk.Style(self.root).lookup("Treeview", "rowheight") or self.theme.px(26))
            spare = self.scroll.canvas.winfo_height() - self.scroll.inner.winfo_reqheight()
            rows = max(6, min(14, int(self.tree.cget("height")) + spare // row))
        if int(self.tree.cget("height")) != rows:
            self.tree.configure(height=rows)

    def _trim(self) -> None:
        """Отдельное узкое окно низкое: название уже стоит в заголовке окна, а нижняя строка нужна только по делу."""
        compact = bool(self._narrow) and not self.embedded
        footer = getattr(self, "footer", None)
        for part, hide in ((self.header, compact), (footer, compact and not self._busy)):
            if part is not None:
                if hide:
                    part.grid_remove()
                else:
                    part.grid()

    def _build_list(self, parent) -> ttk.Frame:
        t = self.theme
        card = t.card(parent)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)
        t.step_heading(card, 2, "Выберите материал").grid(
            row=0, column=0, columnspan=2, sticky="w")
        bar = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(t.pad_small, t.pad_small))
        bar.columnconfigure(0, weight=1)
        self.search_var = tk.StringVar()
        self.group_var = tk.StringVar(value=ALL_GROUPS)
        ttk.Label(bar, text="Поиск по названию", style="Card.Small.Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(bar, text="Раздел", style="Card.Small.Muted.TLabel").grid(row=0, column=1, sticky="w",
                                                                              padx=(t.pad_small, 0))
        ttk.Entry(bar, textvariable=self.search_var, style="Card.TEntry").grid(row=1, column=0, sticky="ew")
        self.group_box = ttk.Combobox(bar, textvariable=self.group_var, state="readonly", width=13)
        self.group_box.grid(row=1, column=1, padx=(t.pad_small, 0))
        self.tree = ttk.Treeview(card, columns=("name", "density"), show="headings", selectmode="browse", height=6)
        for col, text, width in (("name", "МАТЕРИАЛ", 240), ("density", "г/см³", 70)):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=t.px(width), stretch=col == "name")
        self.tree.grid(row=2, column=0, sticky="nsew")
        sb = ttk.Scrollbar(card, orient="vertical", command=self.tree.yview)
        sb.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.tree.bind("<Double-1>", lambda _e: self._edit())
        row = ttk.Frame(card, style="CardInner.TFrame", padding=0)
        row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(t.pad_small, 0))
        row.columnconfigure((0, 1), weight=1, uniform="lib")
        ttk.Button(row, text="Свой материал", style="Card.TButton", command=self._new).grid(
            row=0, column=0, sticky="ew")
        self.more_button = ttk.Button(row, text="Ещё…", style="Card.TButton", command=self._more)
        self.more_button.grid(row=0, column=1, sticky="ew", padx=(t.pad_small, 0))
        for button, icon, label in zip(row.grid_slaves(row=0)[::-1], ("plus", "ellipsis"), ("Свой материал", "Ещё")):
            button.configure(text=label, image=t.ui_icon(icon, t.palette.text, gap=6), compound="left")
        return card

    def _build_target(self, parent) -> ttk.Frame:
        t = self.theme
        card = t.card(parent)
        card.columnconfigure(0, weight=1)
        t.step_heading(card, 1, "Что открыто в КОМПАС").grid(row=0, column=0, sticky="w")
        self.refresh_button = ttk.Button(card, text="Обновить", style="Card.Ghost.TButton",
                                         command=self._refresh_clicked)
        self.refresh_button.configure(image=t.ui_icon("refresh-cw", t.palette.muted, gap=6), compound="left")
        self.refresh_button.grid(row=0, column=1, sticky="e")
        self.target_label = ttk.Label(card, style="Card.TLabel", justify="left")
        self.target_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(t.pad_small, 0))
        self.target_hint = ttk.Label(card, style="Materials.Small.TLabel", justify="left")
        self.target_hint.grid(row=2, column=0, columnspan=2, sticky="w")

        def rewrap(event) -> None:
            for label in (self.target_label, self.target_hint):
                label.configure(wraplength=max(t.px(200), event.width - 2 * t.pad - t.px(12)))

        card.bind("<Configure>", rewrap, add="+")
        return card

    def _build_steps(self, parent) -> ttk.Frame:
        t = self.theme
        wrap = t.px(360)

        third = t.card(parent)
        third.columnconfigure(0, weight=1)
        t.step_heading(third, 3, "Поставьте материал").grid(row=0, column=0, sticky="w")
        self.choice_label = ttk.Label(third, style="Card.TLabel", wraplength=wrap, justify="left")
        self.choice_label.grid(row=1, column=0, sticky="w", pady=(t.pad_small, 0))

        self.filter_box = ttk.Frame(third, style="CardInner.TFrame", padding=0)
        self.filter_box.grid(row=2, column=0, sticky="ew", pady=(t.pad_small, 0))
        self.filter_box.columnconfigure(0, weight=1)
        self.filter_var = tk.StringVar()
        ttk.Label(self.filter_box, text="Только деталям, в названии которых есть (пусто: всем)",
                  style="Card.Small.Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.filter_box, textvariable=self.filter_var, style="Card.TEntry").grid(row=1, column=0,
                                                                                            sticky="ew")

        defaults = P.PrintSettings()
        self.print_vars = {key: tk.StringVar(value=_number(float(self._setting(f"print.{key}", getattr(defaults, key)))))
                           for key, _ in PRINT_FIELDS}
        self.axis_var = tk.StringVar(value=self._setting("print.axis", defaults.axis))
        self.use_print_var = tk.BooleanVar(value=bool(self._setting("print.use", False)))
        ttk.Checkbutton(third, text="Деталь будет напечатана на 3D-принтере (внутри не сплошная)",
                        variable=self.use_print_var, style="Card.TCheckbutton").grid(
            row=3, column=0, sticky="w", pady=(t.pad_small, 0))
        self.print_box = ttk.Frame(third, style="CardInner.TFrame", padding=0)
        self.print_box.grid(row=4, column=0, sticky="ew", pady=(t.px(6), 0))
        for i, (key, label) in enumerate(PRINT_FIELDS):
            r, c = 2 * (i // 2), i % 2
            self.print_box.columnconfigure(c, weight=1, uniform="print")
            pad = (t.pad_small if c else 0, 0)
            ttk.Label(self.print_box, text=label, style="Card.Small.Muted.TLabel").grid(
                row=r, column=c, sticky="w", padx=pad, pady=(t.px(4) if r else 0, 0))
            widget = ttk.Entry(self.print_box, textvariable=self.print_vars[key], style="Card.TEntry", width=10)
            widget.grid(row=r + 1, column=c, sticky="ew", padx=pad)
        self.print_note = ttk.Label(self.print_box, text="Возьмите те же числа, что в слайсере. Это оценка: точную "
                                    "массу даст слайсер.", style="Materials.Small.TLabel", wraplength=wrap,
                                    justify="left")
        self.print_note.grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(t.px(4), 0))

        self.side_button = ttk.Button(self.print_box, text="Подробнее…", style="Card.Ghost.TButton",
                                      command=self._toggle_side)
        self.side_button.grid(row=3, column=1, sticky="sw", padx=(t.pad_small, 0))
        self.side_box = ttk.Frame(self.print_box, style="CardInner.TFrame", padding=0)
        self.side_box.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(t.px(4), 0))
        self.side_box.columnconfigure(0, weight=1)
        ttk.Label(self.side_box, text="Какой стороной деталь стоит на столе принтера",
                  style="Card.Small.Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.side_var = tk.StringVar(value=SIDES.get(self.axis_var.get(), SIDES["Z"]))
        side = ttk.Combobox(self.side_box, textvariable=self.side_var, values=list(SIDES.values()), state="readonly")
        side.grid(row=1, column=0, sticky="ew")
        side.bind("<<ComboboxSelected>>", lambda _e: self.axis_var.set(
            next(axis for axis, text in SIDES.items() if text == self.side_var.get())))
        if self.axis_var.get() == "Z":
            self.side_box.grid_remove()

        self.forecast_label = ttk.Label(third, style="Card.Heading.TLabel", wraplength=wrap, justify="left")
        self.forecast_label.grid(row=5, column=0, sticky="w", pady=(t.pad, t.pad_small))
        self.apply_button = ttk.Button(third, style="Card.Primary.TButton", command=self._apply)
        self.apply_button.grid(row=6, column=0, sticky="ew")
        self._buttons.append(self.apply_button)
        self.result_label = ttk.Label(third, style="Materials.Ok.TLabel", wraplength=wrap, justify="left")
        self.result_label.grid(row=7, column=0, sticky="w", pady=(t.pad, 0))
        self.result_hint = ttk.Label(third, style="Materials.Small.TLabel", wraplength=wrap, justify="left")
        self.result_hint.grid(row=8, column=0, sticky="w")

        texts = (self.choice_label, self.print_note, self.forecast_label,
                 self.result_label, self.result_hint)

        def rewrap(event) -> None:
            for label in texts:
                label.configure(wraplength=max(t.px(200), event.width - 2 * t.pad - t.px(12)))

        third.bind("<Configure>", rewrap, add="+")
        return third

    def _toggle_side(self) -> None:
        if self.side_box.winfo_manager():
            self.side_box.grid_remove()
        else:
            self.side_box.grid()

    # --- что открыто ----------------------------------------------------------------------------
    def refresh_target(self) -> None:
        """Прочитать открытый документ в отдельном потоке (кнопки не блокируются)."""
        if self._closing or self._busy or self._reading:
            return
        self._reading = True

        def work() -> None:
            with com_thread():
                try:
                    self._read(self.ctx)
                finally:
                    self.ctx.reset_kompas()
                    self._reading = False

        threading.Thread(target=work, daemon=True).start()

    def _read(self, ctx) -> None:
        try:
            target = read_target(ctx.kompas())
        except Exception as exc:  # noqa: BLE001 - КОМПАС не запущен или занят
            target = Target("no_kompas", note=str(exc))
        self.post("target", target)

    def _check_away(self) -> None:
        with contextlib.suppress(tk.TclError, KeyError):
            if not self._closing and self.root.focus_get() is None:
                self._away = True              # человек ушёл в другую программу

    def _on_focus(self, _event) -> None:
        if self._away:                         # вернулись из КОМПАС в окно: там могли открыть другое
            self._away = False
            if self.library.reload_if_changed():   # список могли поменять в другой вкладке
                self._refresh()
            self.refresh_target()

    def start_watching(self) -> None:
        """Отдельное окно всегда на виду: следить, какой документ открыт в КОМПАС (читается только имя)."""
        self.root.after(POLL_MS, self._watch)

    def _watch(self) -> None:
        if self._closing:
            return
        self.root.after(POLL_MS, self._watch)
        if self._busy or self._reading or self._watching:
            return
        self._watching = True

        def work() -> None:
            with com_thread():
                try:
                    doc = active_document(self.ctx.kompas())
                    seen = ("", "") if doc is None else (str(document_path(doc) or ""), str(getattr(doc, "Name", "")))
                except Exception:  # noqa: BLE001 - КОМПАС закрыт или занят
                    seen = None
                finally:
                    self.ctx.reset_kompas()
            if seen != self._seen:
                self._seen = seen
                self.post("changed")
            self._watching = False

        threading.Thread(target=work, daemon=True).start()

    # --- переезд между вкладкой и своим окном ----------------------------------------------------
    def leave_reason(self) -> str:
        if self._busy:
            return "Идёт действие с деталями. Дождитесь, пока оно закончится."
        if self.dialog is not None and self.dialog.top.winfo_exists():
            return "Сначала сохраните или закройте окошко своего материала."
        return ""

    def save_choices(self) -> None:
        settings = self._print_settings()
        if settings is not None:
            for key in ("infill", "wall", "top_bottom", "axis"):
                self._remember(f"print.{key}", getattr(settings, key))
        self._remember("print.use", bool(self.use_print_var.get()))

    def _refresh_clicked(self) -> None:
        self._forget_seed_note()
        self._file_assembly = ""
        self.refresh_target()

    def _show_target(self, target: Target) -> None:
        if self._file_assembly:
            target = Target("assembly", Path(self._file_assembly).name, self._file_assembly)
        if (target.kind, target.path, target.title) != (self.target.kind, self.target.path, self.target.title):
            self._show_result("ok", "", "")
        self.target = target
        hint = ""
        if target.kind == "part":
            text = f"Деталь «{target.title}»"
            hint = f"Сейчас: материал «{target.material or 'не задан'}», масса {mass_text(target.mass_g)}."
        elif target.kind == "assembly":
            text = f"Сборка «{target.title}»"
            hint = target.note or ("Сборка состоит из нескольких деталей. Выбранный материал получит КАЖДАЯ её "
                                   "деталь. Перед записью покажем, сколько их, и спросим.")
        elif target.kind == "other":
            text = f"Открыт «{target.title}»: это не деталь и не сборка."
            hint = "Откройте 3D-деталь или сборку, потом вернитесь в это окно."
        elif target.kind == "no_kompas":
            text = "КОМПАС не найден."
            hint = "Запустите КОМПАС, откройте деталь и нажмите «Обновить»."
        else:
            text = "Начните отсюда: откройте в КОМПАС деталь или сборку."
            hint = "Потом вернитесь в это окно: оно само увидит, что открыто."
        self.target_label.configure(text=text)
        self.target_hint.configure(text=hint)
        self._update_action()

    def _print_settings(self) -> P.PrintSettings | None:
        try:
            values = {key: M.parse_number(var.get()) for key, var in self.print_vars.items()}
            return P.PrintSettings(axis=self.axis_var.get(), **values).validate()
        except (M.MaterialError, P.PrintError):
            return None

    def _pick_hint(self) -> str:
        """Подсказка шага 3, пока материал не выбран: в узком окне список сверху, в широком слева."""
        return f"Сначала выберите материал в списке {'выше' if self._narrow else 'слева'}."

    def _update_action(self) -> None:
        """Подпись и доступность главной кнопки и прогноз массы по выбранному."""
        material = self.library.get(self._selected) if self._selected else None
        target = self.target
        printed = bool(self.use_print_var.get())
        if printed:
            self.print_box.grid()
        else:
            self.print_box.grid_remove()
        if target.kind == "assembly":
            self.filter_box.grid()
        else:
            self.filter_box.grid_remove()
        self.choice_label.configure(text=f"{material.name}, {_number(material.density)} г/см³" if material
                                    else self._pick_hint())
        settings = self._print_settings() if printed else None
        forecast = ""
        if printed and settings is None:
            forecast = "Проверьте числа для 3D-печати: заполнение от 0 до 100, толщины в миллиметрах."
        elif material and target.kind == "part" and target.volume_mm3 > 0:
            mass = target.volume_mm3 * material.density / 1000.0
            if settings is not None:
                try:
                    estimate = P.estimate(target.volume_mm3, *target.areas[settings.axis], material.density, settings)
                    forecast = (f"Масса станет около {mass_text(estimate.printed_g)} "
                                f"(сплошная была бы {mass_text(estimate.solid_g)}).")
                except (P.PrintError, KeyError):
                    forecast = ""
            else:
                forecast = f"Масса станет {mass_text(mass)}."
        self.forecast_label.configure(text=forecast)
        if forecast and not self.result_label.cget("text"):
            self.forecast_label.grid()
        else:
            self.forecast_label.grid_remove()
            self.apply_button.grid_configure(pady=(self.theme.pad, 0))
        if target.kind == "assembly":
            text = "Поставить на все детали сборки"
        elif target.kind == "part":
            text = "Поставить на эту деталь"
        else:
            text = "Откройте деталь или сборку в КОМПАС"
        ready = (material is not None and target.kind in ("part", "assembly") and not target.note
                 and (not printed or settings is not None))
        if self.forecast_label.winfo_manager():
            self.apply_button.grid_configure(pady=0)
        self.apply_button.configure(text=text)
        self.apply_button.state(["!disabled"] if ready and not self._busy else ["disabled"])
        self.scroll.refresh()

    def _set_busy(self, busy: bool) -> None:
        super()._set_busy(busy)
        self._trim()
        if not self._busy:
            self._update_action()

    def _forget_seed_note(self) -> None:
        """«Добавлено готовых материалов» относится к одному действию: после следующего убрать."""
        if str(self.result_label.cget("text")).startswith(SEED_NOTE):
            self._show_result("ok", "", "")

    def _show_result(self, kind: str, text: str, hint: str) -> None:
        self.result_label.configure(text=text, style="Materials.Error.TLabel" if kind == "error"
                                    else "Materials.Ok.TLabel")
        self.result_hint.configure(text=hint)
        self._update_action()

    def _fail(self, ctx, text: str) -> None:
        ctx.log(text, tag="error")
        self.post("result", "error", text, "")

    # --- применение -----------------------------------------------------------------------------
    def _apply(self) -> None:
        material = self.library.get(self._selected) if self._selected else None
        if material is None or self.target.kind not in ("part", "assembly"):
            return
        printing = None
        if self.use_print_var.get():
            printing = self._print_settings()
            if printing is None:
                return
            for key in ("infill", "wall", "top_bottom", "axis"):
                self._remember(f"print.{key}", getattr(printing, key))
        self._remember("print.use", bool(self.use_print_var.get()))
        self._show_result("ok", "", "")
        if self.target.kind == "part":
            values = (material, printing, self.target.path, self.target.title)
            self.run_in_background(lambda ctx: self._apply_part(ctx, values), "Ставлю материал")
        else:
            values = (material, printing, self.target.path, self.filter_var.get().strip())
            self.run_in_background(lambda ctx: self._apply_assembly(ctx, values), "Готовлю детали сборки")

    def _apply_part(self, ctx, values) -> None:
        material, printing, path, title = values
        try:
            kompas = ctx.kompas()
            doc = active_document(kompas)
            now = read_target(kompas)
            if doc is None or now.kind != "part" or (now.path, now.title) != (path, title):
                self.post("target", now)
                self._fail(ctx, "В КОМПАС открыто уже другое. Проверьте шаг 1 и нажмите кнопку ещё раз.")
                return
            report = M.apply_to_open_part(kompas, doc, material, printing)
            estimate = report["estimate"]
            text = (f"Готово: масса была {mass_text(report['mass_before_g'])}, стала "
                    f"{mass_text(report['mass_after_g'])}.")
            hint = "Сохраните деталь в КОМПАС. Чтобы отменить, закройте её без сохранения."
            if estimate:
                hint += (" Изменили форму: нажмите кнопку ещё раз. Нужна сплошная масса: снимите галочку и "
                         "нажмите снова.")
                ctx.log(f"{estimate.text()}; в деталь записана плотность {estimate.effective_density:.3f} г/см³.")
            ctx.log(f"«{material.name}»: {text}", tag="ok")
            self.post("result", "ok", text, hint)
            self.post("target", read_target(kompas))
        except Exception as exc:  # noqa: BLE001 - понятная ошибка в окне
            self._fail(ctx, f"Не удалось поставить материал. {explain(exc)}")

    def _apply_assembly(self, ctx, values) -> None:
        material, printing, path, part_of_name = values
        work = Path(tempfile.gettempdir()) / f"mkga-materials-{uuid.uuid4().hex[:10]}"   # build_material_copies сама убирает
        try:
            kompas = ctx.kompas()
            found = bulk.walk(kompas, path)
            chosen = bulk.select(found.parts.values(), name=re.escape(part_of_name) if part_of_name else None)
            if not chosen:
                unread = found.errors + [f"{i.path.name}: {i.error}" for i in found.parts.values() if i.error]
                if unread:
                    self._fail(ctx, "Не получилось прочитать детали сборки: " + "; ".join(unread[:3]))
                else:
                    self._fail(ctx, "Нет деталей с таким названием." if part_of_name else
                               "В сборке не нашлось деталей.")
                return
            files = [info.path for info in chosen if not info.error]
            opened = bulk.open_assemblies_using(kompas, files)
            unsaved = [item for item in opened if item.changed]
            density = material.density if printing is None else (
                lambda part: P.estimate_part(part, material.density, printing).effective_density)
            done, skipped = bulk.build_material_copies(kompas, work, chosen, material.name, density)
            for info, _data, report, _stamp in done:
                ctx.log(f"«{info.name}» × {info.quantity}: {report['old_material'] or '—'} → {material.name}, "
                        f"масса {mass_text(report['mass_before_g'])} → {mass_text(report['mass_after_g'])}",
                        tag="muted")
            problems = skipped + found.errors
            for text in problems:
                ctx.log(f"Пропущено: {text}", tag="error")
            if not done:
                self._fail(ctx, "Менять нечего: " + "; ".join(problems[:3]) if problems else "Менять нечего.")
                return
            before = sum((r["mass_before_g"] or 0) * i.quantity for i, _d, r, _s in done)
            after = sum((r["mass_after_g"] or 0) * i.quantity for i, _d, r, _s in done)
            question = (f"Материал «{material.name}» получат деталей: {len(done)}. Их общая масса: "
                        f"{mass_text(before)} → {mass_text(after)}.\nФайлы деталей будут перезаписаны; вернуть "
                        "можно в хабе MKGA, раздел «История изменений».")
            if unsaved:
                names = ", ".join(f"«{item.path.name}»" for item in unsaved)
                question += (f"\nВ открытой сборке {names} есть несохранённые изменения: перед записью она сохранится. "
                             "Если отказаться, ничего не сохранится и не изменится.")
            if opened:
                question += "\nОткрытая сборка на несколько секунд закроется и откроется уже с новым материалом."
            if problems:
                question += f"\nНе получится изменить: {len(problems)} ({'; '.join(problems[:3])})."
            if not self.ask(question, "Записать?"):
                self.post("result", "ok", "Отменено: ничего не сохранялось и не менялось.", "")
                return
            for info, _d, _r, stamp in done:
                now = info.path.stat()
                if (now.st_mtime_ns, now.st_size) != (stamp.st_mtime_ns, stamp.st_size):
                    self._fail(ctx, f"Файл {info.path.name} изменился, пока шла подготовка: нажмите ещё раз.")
                    return
            opened = bulk.open_assemblies_using(kompas, files)      # пока спрашивали, могли открыть ещё или изменить
            unsaved = [item for item in opened if item.changed]
            if unsaved:
                if "перед записью она сохранится" not in question:
                    self._fail(ctx, "Пока шёл вопрос, в открытой сборке появились изменения: нажмите кнопку ещё раз.")
                    return
                with ctx.session("Сохранение сборки перед сменой материала") as session:
                    for item in unsaved:
                        bulk.save_open_assembly(session, item, files)
                if any((i.path.stat().st_mtime_ns, i.path.stat().st_size) != (st.st_mtime_ns, st.st_size)
                       for i, _d, _r, st in done):                  # сохранение сборки переписало и детали
                    done, _skipped = bulk.build_material_copies(kompas, work.with_name(work.name + "-2"),
                                                                [i for i, *_ in done], material.name, density)
            with bulk.closed_while_writing(kompas, opened):
                with ctx.session(f"Материал «{material.name}» для {len(done)} деталей") as session:
                    for info, data, _r, _s in done:
                        session.write_bytes(info.path, data)
            text = f"Готово: деталей {len(done)}, общая масса была {mass_text(before)}, стала {mass_text(after)}."
            ctx.log(text, tag="ok")
            hint = "Открытая сборка уже показывает новый материал, работайте и сохраняйте как обычно." if opened else ""
            if problems:
                hint += f" Пропущено деталей: {len(problems)}."
            self.post("result", "ok", text, hint.strip())
            self.post("target", read_target(kompas))
        except Exception as exc:  # noqa: BLE001 - ошибка показывается, окно живёт
            self._fail(ctx, f"Не удалось поставить материал. {explain(exc)}")

    def _choose_assembly(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Сборка КОМПАС",
                                          filetypes=[("Сборка КОМПАС", "*.a3d")])
        if path:
            self._file_assembly = str(Path(path))
            self._show_target(self.target)

    # --- список материалов ------------------------------------------------------------------------
    def _refresh(self) -> None:
        self._forget_seed_note()
        self.group_box.configure(values=[ALL_GROUPS, *self.library.groups()])
        self.tree.delete(*self.tree.get_children())
        group = "" if self.group_var.get() == ALL_GROUPS else self.group_var.get()
        for m in sorted(self.library.search(self.search_var.get(), group), key=lambda m: not m.favorite):
            self.tree.insert("", "end", iid=m.key,
                             values=(("★ " if m.favorite else "") + m.name, _number(m.density)))
        wanted = self._selected or self._setting("material", "")
        if wanted and self.tree.exists(wanted.strip().casefold()):
            self._select(wanted)
        if self.library.get(self._selected or "") is None:
            self._selected = None
        self._update_action()

    def _select(self, name: str) -> None:
        key = name.strip().casefold()
        self._selected = key
        if self.tree.exists(key):
            self.tree.selection_set(key)
            self.tree.see(key)
        self._update_action()

    def _on_select(self) -> None:
        sel = self.tree.selection()
        if sel and sel[0] != self._selected:
            self._selected = sel[0]
            self._remember("material", sel[0])
            self._show_result("ok", "", "")
            self._update_action()
            if self._narrow:                   # в низком окне шаг 3 может быть ниже края: показать кнопку
                self.root.after_idle(lambda: self.scroll.see(self.apply_button))

    def _menu(self) -> PopupMenu:
        current = self.library.get(self._selected) if self._selected else None
        chosen = "normal" if current else "disabled"
        menu = PopupMenu(self.root, self.theme)
        menu.add_command(label="Выбрать сборку из файла…", command=self._choose_assembly)
        menu.add_separator()
        menu.add_command(label="Изменить выбранный…", command=self._edit, state=chosen)
        menu.add_command(label="Убрать из избранного" if current and current.favorite else "В избранное (наверх)",
                         command=self._star, state=chosen)
        menu.add_command(label="Удалить из списка", command=self._delete, state=chosen)
        menu.add_separator()
        menu.add_command(label="Вернуть готовые материалы", command=self._add_seed)
        menu.add_command(label="Загрузить список из файла…", command=self._import)
        menu.add_command(label="Сохранить список в файл…", command=self._export)
        self._add_dns_items(menu)
        menu.add_separator()
        menu.add_command(label="Скрыть подробности" if self._log_shown else "Показать подробности",
                         command=self._toggle_log)
        return menu

    def _more(self) -> None:
        self._menu().popup_under(self.more_button, upward=True)

    def _toggle_log(self) -> None:
        self._log_shown = not self._log_shown
        if self._log_shown:
            self.log_card.grid()
        else:
            self.log_card.grid_remove()
        self.scroll.refresh()

    # --- список плотностей самого КОМПАС (по желанию) ------------------------------------------------
    def _add_dns_items(self, menu) -> None:
        files = dnsfile.find_files()
        if not files:
            return
        written = False
        for path in files.values():
            with contextlib.suppress(OSError, dnsfile.DnsError):
                written = written or bool(dnsfile.our_names(path))
        menu.add_separator()
        menu.add_command(label="Обновить их в списке КОМПАС…" if written else "Добавить в список самого КОМПАС…",
                         command=lambda: self._kompas_list(remove=False))
        if written:
            menu.add_command(label="Убрать из списка КОМПАС…", command=lambda: self._kompas_list(remove=True))

    def _kompas_list(self, *, remove: bool) -> None:
        items = [] if remove else dnsfile.writable(self.library.items())
        if not remove and not items:
            self._show_result("error", "В вашем списке нет материалов.", "")
            return
        what = ("Из списка плотностей КОМПАС пропадёт раздел «Свои материалы MKGA». Ваш список в этом окне и "
                "детали не изменятся." if remove else
                f"В окне выбора плотности КОМПАС появится раздел «{dnsfile.TITLE}»: материалов {len(items)}.\n"
                "Изменится файл самого КОМПАС (GRAPHIC.DNS), прежний сохранится в копии. Убрать раздел можно здесь "
                "же, в меню «Ещё». После обновления КОМПАС добавьте заново.")
        question = (what + "\n\nКОМПАС должен быть закрыт. Windows может спросить разрешение администратора "
                    "для «Обработчика команд Windows»: это копирование файла.")
        if not messagebox.askyesno("Список КОМПАС", question, parent=self.root):
            return
        self._show_result("ok", "", "")
        self.run_in_background(lambda ctx: self._write_kompas_list(ctx, items), "Меняю список КОМПАС")

    def _write_kompas_list(self, ctx, items) -> None:
        done, failed = [], []
        for version, path in dnsfile.find_files().items():
            try:
                dnsfile.apply(path, items, version=version, store=ctx.store())
                done.append(version)
            except Exception as exc:  # noqa: BLE001 - причина показывается в окне
                failed.append(f"КОМПАС {version}: {explain(exc)}")
        if failed:
            self._fail(ctx, "Список КОМПАС не изменён. " + "; ".join(failed)
                       + (f" Изменён в версиях: {', '.join(done)}." if done else ""))
            return
        text = "Готово: из списка КОМПАС убрано." if not items else f"Готово: в списке КОМПАС материалов {len(items)}."
        ctx.log(text, tag="ok")
        self.post("result", "ok", text, "Запустите КОМПАС: раздел появится в окне выбора плотности."
                  if items else "")

    def _new(self) -> None:
        MaterialDialog(self, None)

    def _edit(self) -> None:
        current = self.library.get(self._selected) if self._selected else None
        if current:
            MaterialDialog(self, current)

    def save_material(self, material: M.Material, *, replace_name: str | None = None) -> None:
        saved = self.library.upsert(material, replace_name=replace_name)
        self.search_var.set("")
        self.group_var.set(ALL_GROUPS)
        self._selected = saved.key
        self._remember("material", saved.key)
        self._refresh()

    def _star(self) -> None:
        current = self.library.get(self._selected) if self._selected else None
        if current:
            self.library.upsert(replace(current, favorite=not current.favorite))
            self._refresh()

    def _delete(self) -> None:
        current = self.library.get(self._selected) if self._selected else None
        if current and messagebox.askyesno("Удалить?", f"Убрать «{current.name}» из вашего списка? Детали, которым "
                                           "он уже поставлен, не изменятся.", parent=self.root):
            self.library.remove(current.name)
            self._selected = None
            self._refresh()

    def _add_seed(self) -> None:
        plan = self.library.plan_import(M.SEED)
        self.library.apply_import(plan)
        self._refresh()
        if plan.add:
            self._show_result("ok", f"{SEED_NOTE}: {len(plan.add)}.", "")

    def _import(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Загрузить список материалов",
                                          filetypes=[("JSON или CSV", "*.json *.csv"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            items, problems = M.parse_exchange(Path(path).read_text(encoding="utf-8-sig"))
        except (M.MaterialError, OSError, UnicodeError) as e:
            self._show_result("error", f"Не удалось загрузить список. {explain(e)}", "")
            return
        plan = self.library.plan_import(items, problems)
        for text in plan.problems:
            self.log(text, tag="error")
        overwrite = False
        if plan.conflicts:
            names = ", ".join(new.name for _old, new in plan.conflicts[:8])
            overwrite = messagebox.askyesno("Загрузка списка", f"Эти материалы у вас уже есть, но с другими "
                                            f"данными: {names}.\nЗаменить их данными из файла?", parent=self.root)
        count = self.library.apply_import(plan, overwrite=overwrite)
        self._refresh()
        self._show_result("ok", f"Загружено материалов: {count}.", "")

    def _export(self) -> None:
        types = [("Файл MKGA (JSON)", "*.json"), ("Таблица для Excel (CSV)", "*.csv")]
        path = filedialog.asksaveasfilename(parent=self.root, title="Сохранить список материалов", filetypes=types,
                                            defaultextension=".json", initialfile="materials")
        if not path:
            return
        items = self.library.items()
        data = M.to_csv(items) if path.lower().endswith(".csv") else M.to_json(items).encode("utf-8")
        try:
            with self.ctx.session("Экспорт библиотеки материалов") as session:
                session.write_bytes(path, data)
        except Exception as exc:  # noqa: BLE001 - ошибка записи показывается, окно живёт
            self._show_result("error", f"Не удалось сохранить файл. {explain(exc)}", "")
            return
        self._show_result("ok", f"Сохранено материалов: {len(items)}.", path)


class MaterialDialog:
    """Маленькое окно «свой материал»: название, плотность и откуда она."""

    FIELDS = (("name", "Название (так будет в чертеже и спецификации)"), ("density", "Плотность, г/см³"),
              ("group", "Раздел"), ("source", "Откуда плотность (паспорт, стандарт)"), ("note", "Заметка"))

    def __init__(self, owner: MaterialsWindow, material: M.Material | None):
        self.owner, self.material = owner, material
        t = owner.theme
        self.top = tk.Toplevel(owner.root)
        self.top.title("Изменить материал" if material else "Свой материал")
        self.top.configure(background=t.palette.surface)
        self.top.transient(owner.root)
        card = ttk.Frame(self.top, style="CardInner.TFrame", padding=t.pad)
        card.pack(fill="both", expand=True)
        card.columnconfigure((0, 1), weight=1, uniform="dlg")
        self.vars = {}
        for i, (key, label) in enumerate(self.FIELDS):
            value = getattr(material, key) if material else ("Прочее" if key == "group" else "")
            var = self.vars[key] = tk.StringVar(value=_number(value) if key == "density" and material else value)
            ttk.Label(card, text=label, style="Card.Small.Muted.TLabel").grid(
                row=2 * i, column=0, columnspan=2, sticky="w", pady=(t.px(6), 0))
            if key == "group":
                widget = ttk.Combobox(card, textvariable=var, values=owner.library.groups(), width=44)
            else:
                widget = ttk.Entry(card, textvariable=var, style="Card.TEntry", width=46)
            widget.grid(row=2 * i + 1, column=0, columnspan=2, sticky="ew")
        self.error = ttk.Label(card, style="Materials.Error.TLabel", wraplength=t.px(420), justify="left")
        self.error.grid(row=20, column=0, columnspan=2, sticky="w", pady=(t.pad_small, 0))
        ttk.Button(card, text="Отмена", style="Card.TButton", command=self.top.destroy).grid(
            row=21, column=0, sticky="ew")
        ttk.Button(card, text="Сохранить", style="Card.Primary.TButton", command=self.save).grid(
            row=21, column=1, sticky="ew", padx=(t.pad_small, 0))
        self.top.bind("<Escape>", lambda _e: self.top.destroy())
        self.top.bind("<Return>", lambda _e: self.save())
        owner.dialog = self

    def save(self) -> None:
        data = {key: var.get() for key, var in self.vars.items()}
        old = self.material
        if old:                        # штриховка, цвет и избранное в окне не правятся, но не теряются
            data.update(hatch=old.hatch, color=old.color, favorite=old.favorite)
        try:
            self.owner.save_material(M.Material(**data), replace_name=old.name if old else None)
        except M.MaterialError as e:
            self.error.configure(text=str(e))
            return
        self.top.destroy()


def _manifest_version(ctx) -> str:
    manifest = getattr(ctx, "manifest", None)
    return getattr(manifest, "version", "") if manifest is not None else ""


def run_app(ctx) -> None:
    window = MaterialsWindow(ctx)
    window.start_watching()
    window.mainloop()
