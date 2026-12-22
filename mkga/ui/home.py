"""Домашняя страница хаба: поиск, плитки установленных модов, обновления и служебные ссылки.

Страница собирается в переданном родителе, поэтому позже её можно положить и во вкладку, и в окно:

    page = HomePage(parent, theme, on_open_mod=..., on_open_service=..., on_update=...)
    page.refresh(build_tiles(installed, pinned, recent), updates_line(...))

Щелчок по плитке выбирает мод: справа в панели появляются описание и кнопки «Открыть», «Обновить»,
«Закрепить», «Удалить». Двойной щелчок открывает мод. Сведения для панели даёт `on_details(mod_id)`
(`home_model.HomeDetails`), кнопки вызывают `on_update_mod(mod_id)` и `on_uninstall_mod(mod_id)`.
Панель занимает место всегда: иначе от первого щелчка плитки переезжали бы и второй щелчок двойного
попадал мимо.

Правая кнопка мыши открывает меню «Открыть», «Закрепить»/«Открепить»:
состояние сообщается необязательным callback `on_pin(mod_id, pinned)`, а страница сразу
перерисовывает плитки. Поиск фильтрует уже переданные плитки и дополнительно сообщает запрос
в `on_search(query)`: вызывающий код может пересобрать их через `home_model.build_tiles`.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Iterable

from .. import home_model
from ..home_model import HomeDetails, HomeTile
from ..release_stage import label as stage_label
from . import mod_icon
from .scroll import ScrollFrame
from .theme import LIGHT, Theme

SERVICES: tuple[tuple[str, str], ...] = (
    ("catalog", "Каталог модов"),
    ("history", "История изменений"),
    ("log", "Журнал"),
    ("settings", "Настройки"),
)


class _FallbackTheme:
    """Минимальная тема, если страницу создали без apply_theme (например, отдельная проверка)."""

    def __init__(self, widget: tk.Misc):
        try:
            scale = widget.winfo_fpixels("1i") / 96.0
        except tk.TclError:
            scale = 1.0

        def px(n: float) -> int:
            return max(1, round(n * scale))

        self.px = px
        self.pad = px(16)
        self.pad_small = px(8)
        self.palette = LIGHT
        self.compact = False

    def card(self, parent: tk.Misc, padding: int | None = None, **kw) -> ttk.Frame:
        return ttk.Frame(parent, style="Card.TFrame", padding=self.pad if padding is None else padding, **kw)


def _noop(*_args, **_kwargs) -> None:
    pass


class HomePage(ttk.Frame):
    """Домашняя страница хаба (виджет, не окно)."""

    def __init__(
        self,
        parent: tk.Misc,
        theme: Theme | None = None,
        on_open_mod: Callable[[str], None] | None = None,
        on_open_service: Callable[[str], None] | None = None,
        on_update: Callable[[], None] | None = None,
        *,
        on_pin: Callable[[str, bool], None] | None = None,
        on_search: Callable[[str], None] | None = None,
        on_details: Callable[[str], HomeDetails | None] | None = None,
        on_update_mod: Callable[[str], None] | None = None,
        on_uninstall_mod: Callable[[str], None] | None = None,
        mods_dir: str | Path | None = None,
    ):
        super().__init__(parent)
        self.theme = theme or self._find_theme(parent) or _FallbackTheme(self)
        self.on_open_mod = on_open_mod or _noop
        self.on_open_service = on_open_service or _noop
        self.on_update = on_update or _noop
        self.on_pin = on_pin or _noop
        self.on_search = on_search or _noop
        self.on_details = on_details or (lambda _mod_id: None)
        self.on_update_mod = on_update_mod or _noop
        self.on_uninstall_mod = on_uninstall_mod or _noop
        self.mods_dir = Path(mods_dir) if mods_dir is not None else None
        self.selected: str | None = None
        self._panel_image: tk.PhotoImage | None = None
        self._tiles: list[HomeTile] = []
        self._updates: str | None = None
        self._tile_cards: list[ttk.Frame] = []
        self._images: list[tk.PhotoImage] = []
        self._columns = 0
        self._layout_columns = 0
        self.columns = 0

        t = self.theme
        self.configure(padding=(t.pad, t.pad, t.pad, t.pad_small))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        head = self.head = ttk.Frame(self)      # хаб добавляет сюда плашку КОМПАС (колонки 3 и 4)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_small))
        head.columnconfigure(0, weight=1)
        ttk.Label(head, text="Главная", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(head, text="Поиск", style="Muted.TLabel").grid(row=0, column=1, sticky="e",
                                                                  padx=(0, t.pad_small))
        self.search_var = tk.StringVar(master=self)
        self.search_entry = ttk.Entry(head, textvariable=self.search_var, width=26)
        self.search_entry.grid(row=0, column=2, sticky="e")
        self.search_var.trace_add("write", lambda *_args: self._on_search())

        self.updates_row = ttk.Frame(self)
        self.updates_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, t.pad))
        self.updates_row.columnconfigure(0, weight=1)
        self.updates_label = ttk.Label(self.updates_row, text="", style="PillAccent.TLabel")
        self.updates_label.grid(row=0, column=0, sticky="w")
        self.update_label = self.updates_label          # короткое имя для вызывающего кода
        self.update_button = ttk.Button(self.updates_row, text="Обновить", style="Primary.TButton",
                                        command=self._update_clicked)
        self.update_button.grid(row=0, column=1, sticky="e", padx=(t.pad_small, 0))
        self.update_btn = self.update_button
        self.updates_row.grid_remove()
        # длинная строка (несколько модов) переносится, кнопка «Обновить» остаётся видна
        self.updates_row.bind("<Configure>", self._wrap_updates, add="+")

        self.tiles_frame = ttk.Frame(self)
        self.tiles_frame.grid(row=2, column=0, sticky="nsew")
        self.tiles_grid = self.tiles_frame
        self.tiles_frame.bind("<Configure>", self._on_tiles_configure)

        links = ttk.Frame(self)
        links.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(t.pad, 0))
        self.links: dict[str, ttk.Button] = {}
        self.service_links: dict[str, ttk.Button] = {}
        for i, (key, title) in enumerate(SERVICES):
            button = ttk.Button(links, text=title, style="Ghost.TButton",
                                command=lambda name=title: self._open_service(name))
            button.grid(row=0, column=i, sticky="w", padx=(0 if i == 0 else t.pad_small, 0))
            self.links[title] = button
            self.service_links[key] = button

        self.empty_label = ttk.Label(self.tiles_frame, text="Установленных модов пока нет",
                                     style="Muted.TLabel", anchor="center", justify="center")
        self._build_panel()

    @property
    def tile_frames(self) -> list[ttk.Frame]:
        """Карточки плиток в текущем порядке (для вызывающего кода и проверок)."""
        return list(self._tile_cards)

    # --- тема ---------------------------------------------------------------------------------
    @staticmethod
    def _find_theme(parent: tk.Misc) -> Theme | None:
        try:
            return getattr(parent.winfo_toplevel(), "_mkga_theme", None)
        except (AttributeError, tk.TclError):
            return None

    # --- боковая панель -----------------------------------------------------------------------
    def _build_panel(self) -> None:
        t = self.theme
        width = t.px(250)          # ширина текста внутри панели
        panel = self.panel = t.card(self)
        panel.configure(width=t.px(300))
        panel.grid(row=2, column=1, sticky="nsew", padx=(t.pad_small, 0), pady=t.pad_small // 2)
        panel.grid_propagate(False)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        scroll = self.panel_scroll = ScrollFrame(panel, style="CardInner.TFrame")
        scroll.grid(row=0, column=0, sticky="nsew")
        inner = scroll.inner
        inner.columnconfigure(0, weight=1)

        self.panel_hint = ttk.Label(inner, style="Card.Muted.TLabel", wraplength=width, justify="left",
                                    text="Щёлкните по моду, чтобы увидеть, что он делает.\n\n"
                                         "Двойной щелчок открывает мод.")
        self.panel_hint.grid(row=0, column=0, sticky="nw")

        box = self.panel_box = ttk.Frame(inner, style="CardInner.TFrame")
        box.grid(row=0, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        self.panel_name = ttk.Label(box, style="Card.Heading.TLabel", wraplength=width - t.px(48),
                                    justify="left")
        self.panel_name.grid(row=0, column=0, sticky="w")
        self.panel_version = ttk.Label(box, style="Card.Small.Muted.TLabel", wraplength=width, justify="left")
        self.panel_version.grid(row=1, column=0, sticky="w", pady=(t.pad_small // 2, 0))

        row = ttk.Frame(box, style="CardInner.TFrame")
        row.grid(row=2, column=0, sticky="w", pady=(t.pad_small, 0))
        self.panel_open = ttk.Button(row, text="Открыть", style="Card.Primary.TButton",
                                     command=lambda: self.selected and self._open_mod(self.selected))
        self.panel_open.pack(side="left")
        self.panel_update = ttk.Button(row, text="Обновить", style="Card.TButton",
                                       command=lambda: self.selected and self.on_update_mod(self.selected))

        self.panel_desc = ttk.Label(box, style="Card.TLabel", wraplength=width, justify="left")
        self.panel_desc.grid(row=3, column=0, sticky="w", pady=(t.pad_small, 0))
        self.panel_compat = ttk.Label(box, style="Card.Muted.TLabel", wraplength=width, justify="left")
        self.panel_compat.grid(row=4, column=0, sticky="w", pady=(t.pad_small, 0))

        row = ttk.Frame(box, style="CardInner.TFrame")
        row.grid(row=5, column=0, sticky="w", pady=(t.pad, 0))
        self.panel_pin = ttk.Button(row, text="Закрепить", style="Card.TButton",
                                    command=lambda: self.selected and self._toggle_pin(self.selected))
        self.panel_pin.pack(side="left")
        self.panel_remove = ttk.Button(row, text="Удалить", style="Card.Ghost.TButton",
                                       command=lambda: self.selected and self.on_uninstall_mod(self.selected))
        self.panel_remove.pack(side="left", padx=(t.pad_small, 0))
        box.grid_remove()

    def select(self, mod_id: str | None) -> None:
        """Выбрать мод: подсветить плитку и показать его в панели (плитки не пересоздаются)."""
        self.selected = mod_id
        for card in self._tile_cards:
            card.configure(style="Selected.Card.TFrame" if card.tile.mod_id == mod_id else "Card.TFrame")
        self._show_panel()

    def _show_panel(self) -> None:
        tile = next((item for item in self._tiles if item.mod_id == self.selected), None)
        if tile is None:
            self.selected = None
            self.panel_box.grid_remove()
            self.panel_hint.grid()
            return
        info = self.on_details(tile.mod_id) or HomeDetails(tile.mod_id, tile.name, tile.description)
        self.panel_hint.grid_remove()
        self.panel_box.grid()
        self._panel_image = self._tile_icon(tile, self.theme.px(40), keep=False)
        self.panel_name.configure(text=info.name, image=self._panel_image or "", compound="left")
        version = [f"Версия {stage_label(info.version)}" if info.version else "", info.author]
        if info.update_to:
            version.append(f"Есть новая версия {info.update_to}")
        self.panel_version.configure(text="\n".join(part for part in version if part))
        self.panel_desc.configure(text=info.description)
        self.panel_compat.configure(text=info.compat)
        self.panel_pin.configure(text="Открепить" if tile.pinned else "Закрепить")
        if info.update_to:
            self.panel_update.pack(side="left", padx=(self.theme.pad_small, 0))
        else:
            self.panel_update.pack_forget()

    # --- обновление содержимого ---------------------------------------------------------------
    def refresh(self, tiles: Iterable[HomeTile], updates_line: str | None = None) -> None:
        """Показать плитки и строку обновлений (None или пустая строка: строку скрыть)."""
        self._tiles = [self._coerce_tile(tile) for tile in (tiles or [])]
        self._updates = updates_line
        self._render_tiles()
        self._show_updates(updates_line)

    @staticmethod
    def _coerce_tile(item: object) -> HomeTile:
        if isinstance(item, HomeTile):
            return item
        if isinstance(item, dict):
            mod_id = str(item.get("mod_id", item.get("id", "")))
            return HomeTile(mod_id=mod_id, name=str(item.get("name", mod_id)),
                            description=home_model._one_line(item.get("description", "")),
                            icon=str(item.get("icon", "") or ""), pinned=bool(item.get("pinned", False)),
                            last_opened=item.get("last_opened"))
        return HomeTile(mod_id=str(getattr(item, "mod_id", getattr(item, "id", ""))),
                        name=str(getattr(item, "name", "")),
                        description=home_model._one_line(getattr(item, "description", "")),
                        icon=str(getattr(item, "icon", "") or ""),
                        pinned=bool(getattr(item, "pinned", False)),
                        last_opened=getattr(item, "last_opened", None))

    def _wrap_updates(self, event=None) -> None:
        try:
            width = self.updates_row.winfo_width() - self.update_button.winfo_reqwidth() - self.theme.px(48)
            self.updates_label.configure(wraplength=max(self.theme.px(200), width))
        except (tk.TclError, AttributeError):
            pass

    def _show_updates(self, text: str | None) -> None:
        if text:
            self.updates_label.configure(text=str(text))
            self.updates_row.grid()
        else:
            self.updates_label.configure(text="")
            self.updates_row.grid_remove()

    def visible_tiles(self) -> list[HomeTile]:
        """Плитки, которые должны быть видны при текущем поиске."""
        words = home_model._query_words(self.search_var.get())
        if not words:
            return list(self._tiles)
        return [tile for tile in self._tiles
                if home_model._matches(tile.mod_id, tile.name, tile.description, words)]

    def _on_search(self, _event=None) -> None:
        # on_search может синхронно вызвать refresh(); локальная фильтрация после него не мешает.
        self.on_search(self.search_var.get())
        self._render_tiles()

    def _render_tiles(self) -> None:
        for card in self._tile_cards:
            card.destroy()
        self._tile_cards = []
        self._images = []
        tiles = self.visible_tiles()
        if not tiles:
            self.empty_label.grid(row=0, column=0, sticky="nsew", pady=self.theme.pad)
            self.empty_label.configure(
                text="Ничего не найдено" if self.search_var.get().strip() else "Установленных модов пока нет")
        else:
            self.empty_label.grid_remove()
        for tile in tiles:
            self._tile_cards.append(self._build_tile(tile))
        self._layout_tiles()
        self.select(self.selected)

    def _build_tile(self, tile: HomeTile) -> ttk.Frame:
        t = self.theme
        card = t.card(self.tiles_frame)
        card.configure(width=t.px(220), height=t.px(126))
        card.grid_propagate(False)
        card.columnconfigure(1, weight=1)
        photo = self._tile_icon(tile, t.px(44))
        if photo is not None:
            icon = ttk.Label(card, image=photo, style="Card.TLabel")
            icon.grid(row=0, column=0, rowspan=2, sticky="nw", padx=(0, t.pad_small))
            card.image = photo  # type: ignore[attr-defined]
        name = ttk.Label(card, text=tile.name, style="Card.Heading.TLabel",
                         wraplength=t.px(136), justify="left")
        name.grid(row=0, column=1, sticky="ew")
        description = ttk.Label(card, text=self._one_line(tile.description, t.px(136)),
                                style="Card.Muted.TLabel", justify="left")
        description.grid(row=1, column=1, sticky="new", pady=(t.pad_small // 2, 0))
        if tile.pinned:
            pin = ttk.Label(card, text="Закреплено", style="Card.Small.Muted.TLabel")
            pin.grid(row=2, column=0, columnspan=2, sticky="sw", pady=(t.pad_small, 0))
        else:
            pin = None
        widgets = [card, name, description] + ([pin] if pin is not None else [])
        if photo is not None:
            widgets.append(icon)
        for widget in widgets:
            widget.bind("<Button-1>", lambda _event, mod_id=tile.mod_id: self.select(mod_id))
            widget.bind("<Double-Button-1>", lambda _event, mod_id=tile.mod_id: self._open_mod(mod_id))
            widget.bind("<Button-3>", lambda event, item=tile: self._show_tile_menu(event, item))
            widget.bind("<Button-2>", lambda event, item=tile: self._show_tile_menu(event, item))
        card.tile = tile  # type: ignore[attr-defined]
        return card

    def _one_line(self, text: str, width: int) -> str:
        """Одна строка: слишком длинное описание обрезается с многоточием, а не переносится."""
        if not text:
            return ""
        try:
            fnt = tkfont.nametofont("TkDefaultFont")
            if fnt.measure(text) <= width:
                return text
            ellipsis = "…"
            lo, hi, best = 0, len(text), ellipsis
            while lo <= hi:
                middle = (lo + hi) // 2
                candidate = text[:middle].rstrip() + ellipsis
                if fnt.measure(candidate) <= width:
                    best, lo = candidate, middle + 1
                else:
                    hi = middle - 1
            return best
        except tk.TclError:
            return text

    def _tile_icon(self, tile: HomeTile, size: int, keep: bool = True) -> tk.PhotoImage | None:
        try:
            if isinstance(tile.icon, mod_icon.IconChoice):
                choice = tile.icon
            elif self.mods_dir is not None:
                choice = mod_icon.choose_icon(self.mods_dir / tile.mod_id, tile.mod_id)
            else:
                choice = mod_icon.IconChoice(mod_icon.BADGE, tile.mod_id)
            photo = tk.PhotoImage(master=self, data=mod_icon.base64_png(choice, size))
        except (tk.TclError, ValueError, OSError):
            return None
        if keep:
            self._images.append(photo)
        return photo

    # --- раскладка плиток ---------------------------------------------------------------------
    def _columns_for_width(self, width: int) -> int:
        t = self.theme
        tile = t.px(220) + t.pad_small
        return max(1, int(max(1, width) // max(1, tile)))

    def _on_tiles_configure(self, event=None) -> None:
        width = int(getattr(event, "width", 0) or self.tiles_frame.winfo_width())
        columns = self._columns_for_width(width)
        if columns != self._columns:
            self._columns = columns
            self.columns = columns
            self._layout_tiles()

    def _layout_tiles(self) -> None:
        if not self._tile_cards:
            return
        columns = self._columns or self._columns_for_width(self.tiles_frame.winfo_width())
        self._columns = self.columns = columns
        for column in range(max(self._layout_columns, columns)):   # лишние столбцы больше не растягиваются
            self.tiles_frame.columnconfigure(column, weight=0, uniform="")
        for column in range(columns):
            self.tiles_frame.columnconfigure(column, weight=1, uniform="home-tiles")
        self._layout_columns = columns
        for index, card in enumerate(self._tile_cards):
            card.grid(row=index // columns, column=index % columns, sticky="nsew",
                      padx=self.theme.pad_small // 2, pady=self.theme.pad_small // 2)

    # --- действия -----------------------------------------------------------------------------
    def _open_mod(self, mod_id: str) -> None:
        self.on_open_mod(mod_id)

    def _open_service(self, name: str) -> None:
        self.on_open_service(name)

    def _update_clicked(self) -> None:
        self.on_update()

    def _show_tile_menu(self, event, tile: HomeTile) -> str:
        self.select(tile.mod_id)
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="Открыть", command=lambda: self._open_mod(tile.mod_id))
        menu.add_command(label="Открепить" if tile.pinned else "Закрепить",
                         command=lambda: self._toggle_pin(tile.mod_id))
        self._context_menu = menu
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _toggle_pin(self, mod_id: str) -> None:
        tile = next((item for item in self._tiles if item.mod_id == mod_id), None)
        if tile is None:
            return
        pinned = not tile.pinned
        self._tiles = [HomeTile(mod_id=item.mod_id, name=item.name, description=item.description,
                                icon=item.icon, pinned=pinned if item.mod_id == mod_id else item.pinned,
                                last_opened=item.last_opened) for item in self._tiles]
        self._render_tiles()
        self.on_pin(mod_id, pinned)