"""Главная страница хаба: карточки модов плитками или строками и подробная страница мода.

Что показывать, страница получает готовым (`home_model.ModCard`), сама в сеть и на диск не ходит:

    page = HomePage(parent, theme, on_open_mod=..., on_install=..., ...)
    page.refresh(cards, banner=HubBanner(...), checked="Обновления проверены 2 минуты назад")

Сверху: уведомления и настройки, ниже полоса новой версии хаба («Что нового», «Обновить и перезапустить»), затем
отбор (все или избранное), «Обновить все», сортировка, поиск и вид. Щелчок по карточке открывает подробную страницу.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Iterable

from .. import home_model
from ..hub_model import LOCAL, format_size
from ..release_stage import label as stage_label
from . import markdown, mod_icon
from .popup import PopupMenu
from .scroll import ScrollFrame
from .theme import Theme
from .tooltip import Tooltip

SERVICES: tuple[tuple[str, str], ...] = (
    ("catalog", "Каталог модов"),
    ("history", "История изменений"),
    ("log", "Журнал"),
)
CARD_MIN_WIDTH = 305        # «логических» пикселей


@dataclass(frozen=True)
class HubBanner:
    """Полоса «доступна новая версия хаба»."""

    version: str
    notes: str = ""         # «что нового» из релиза
    url: str = ""           # страница релиза


def _noop(*_args, **_kwargs) -> None:
    pass


class HomePage(ttk.Frame):
    """Главная страница хаба (виджет, не окно)."""

    def __init__(
        self,
        parent: tk.Misc,
        theme: Theme,
        *,
        on_open_mod: Callable[[str], None] = _noop,
        on_install: Callable[[str], None] = _noop,
        on_update_mod: Callable[[str], None] = _noop,
        on_update_all: Callable[[], None] = _noop,
        on_uninstall_mod: Callable[[str], None] = _noop,
        on_favorite: Callable[[str, bool], None] = _noop,
        on_open_service: Callable[[str], None] = _noop,
        on_update_hub: Callable[[], None] = _noop,
        on_skip_hub: Callable[[], None] = _noop,
        on_check: Callable[[], None] = _noop,
        on_open_url: Callable[[str], None] = _noop,
        on_open_folder: Callable[[str], None] = _noop,
        on_view: Callable[[str, str], None] = _noop,
        on_readme: Callable[[str], tuple[str, str]] = lambda _mod_id: ("", ""),
        on_media: Callable[[str, str], bytes] = lambda _mod_id, _name: b"",
        on_section: Callable[[str, bool], None] = _noop,
        sections: dict | None = None,
        sort: str = "name",
        view: str = "grid",
    ):
        super().__init__(parent)
        t = self.theme = theme
        self.on_open_mod, self.on_install, self.on_update_mod = on_open_mod, on_install, on_update_mod
        self.on_update_all, self.on_uninstall_mod, self.on_favorite = on_update_all, on_uninstall_mod, on_favorite
        self.on_open_service, self.on_update_hub, self.on_skip_hub = on_open_service, on_update_hub, on_skip_hub
        self.on_check, self.on_open_url, self.on_open_folder = on_check, on_open_url, on_open_folder
        self.on_view, self.on_readme = on_view, on_readme
        self.on_media, self.on_section = on_media, on_section
        self.sections_open = dict(sections or {})     # раздел страницы мода -> раскрыт ли (выбор человека)
        self.section_headers: dict[str, str] = {}     # раздел -> тег его заголовка в тексте страницы
        self._media_keep: list = []                   # картинки страницы: без ссылки Tk их теряет
        self._animations: list[str] = []
        self.sort = sort if sort in dict(home_model.SORTS) else "name"
        self.view = view if view in ("grid", "list") else "grid"
        self.favorites_only = False
        self.selected: str | None = None        # мод на подробной странице
        self.banner: HubBanner | None = None
        self._release_shown = False             # на подробной странице «что нового» хаба
        self._cards: dict[str, home_model.ModCard] = {}
        self._widgets: list[ttk.Frame] = []
        self._photos: dict[tuple, tk.PhotoImage | None] = {}
        self._headers: list[ttk.Label] = []
        self._drawn: tuple | None = None
        self._detail_drawn: tuple | None = None
        self.columns = 1
        self.notices: list[tuple[str, Callable[[], None]]] = []

        self.configure(padding=(t.pad, t.pad_small, t.pad, 0))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._build_head()
        self._build_banner()
        self.list_view = ttk.Frame(self)
        self.detail_view = ttk.Frame(self)
        for view_frame in (self.list_view, self.detail_view):
            view_frame.grid(row=2, column=0, sticky="nsew")
            view_frame.columnconfigure(0, weight=1)
        self.detail_view.grid_remove()
        self._build_list()
        self._build_detail()

    # --- построение -------------------------------------------------------------------------
    def _decorate(self, button: ttk.Button, icon: str, color: str | None = None, *, text: str | None = None,
                  filled: bool = False) -> None:
        """Заменить подпись или добавить линейный значок к кнопке."""
        t = self.theme
        shown = str(button.cget("text")) if text is None else text
        photo = t.ui_icon(icon, color, 16, filled=filled, gap=6 if shown else 0)
        button.configure(image=photo, text=shown, compound="left" if shown else "image")

    def _build_head(self) -> None:
        t = self.theme
        head = self.head = ttk.Frame(self)      # хаб добавляет сюда плашку КОМПАС (колонки 1 и 2)
        head.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_small))
        head.columnconfigure(0, weight=1)
        self.title_label = ttk.Label(head, text="Мои моды", style="Title.TLabel")
        self.title_label.grid(row=0, column=0, sticky="w")
        self.bell_button = ttk.Button(head, text="Уведомления", style="Ghost.TButton", width=0,
                                      command=self._show_notices)
        self.bell_button.grid(row=0, column=5, padx=(t.pad_small, 0))
        self.settings_button = ttk.Button(head, text="Настройки", style="Ghost.TButton", width=0,
                                          command=lambda: self.on_open_service("Настройки"))
        self.settings_button.grid(row=0, column=6, padx=(t.pad_small, 0))
        # служебные страницы: ссылками в шапке, в узком окне одной кнопкой «Ещё» (отдельной строки внизу нет)
        self.links_frame = ttk.Frame(head)
        self.links_frame.grid(row=0, column=3, sticky="e", padx=(t.pad_small, 0))
        self.links: dict[str, ttk.Button] = {}
        for i, (_key, title) in enumerate(SERVICES):
            button = ttk.Button(self.links_frame, text=title, style="Ghost.TButton", width=0,
                                command=lambda name=title: self.on_open_service(name))
            button.grid(row=0, column=i)
            self.links[title] = button
        self.more_button = ttk.Button(head, text="Ещё ▾", style="Ghost.TButton", width=0,
                                      command=lambda: self.more_menu().popup_under(self.more_button))
        self.more_button.grid(row=0, column=4, padx=(t.pad_small, 0))
        self.more_button.grid_remove()
        muted = t.palette.muted
        for title, icon in zip((title for _key, title in SERVICES), ("layout-grid", "history", "scroll-text")):
            self._decorate(self.links[title], icon, muted)
        self._decorate(self.bell_button, "bell", muted)
        self.settings_button.configure(style="Icon.TButton")
        self._decorate(self.settings_button, "settings", muted, text="")
        Tooltip(self.settings_button, "Настройки", click=False)
        head.bind("<Configure>", self.fit_head, add="+")

    def fit_head(self, _event=None) -> None:
        """Если всё не помещается в строку, ссылки сворачиваются в «Ещё», а плашка КОМПАС уходит на вторую строку."""
        width = self.head.winfo_width()
        if width <= 1:
            return
        t = self.theme
        fixed = (self.title_label, self.bell_button, self.settings_button)
        # плашка и «Проверить», их добавляет хаб
        extras = sorted((w for w in self.head.winfo_children() if w not in (*fixed, self.links_frame, self.more_button)),
                        key=str)
        extras.sort(key=lambda w: w.winfo_class() == "TButton")        # сначала плашка, потом кнопка
        base = sum(w.winfo_reqwidth() + t.pad_small for w in fixed)
        pills = sum(w.winfo_reqwidth() + t.pad_small for w in extras) + (t.pad if extras else 0)
        collapsed = base + pills + self.links_frame.winfo_reqwidth() > width
        if collapsed:
            self.links_frame.grid_remove()
            self.more_button.grid()
        else:
            self.more_button.grid_remove()
            self.links_frame.grid()
        second_row = collapsed and base + pills + self.more_button.winfo_reqwidth() > width
        left = 0
        for column, widget in enumerate(extras, start=1):
            if second_row:
                widget.grid(row=1, column=0, columnspan=7, sticky="w", padx=(left, 0), pady=(t.pad_small, 0))
                left += widget.winfo_reqwidth() + t.pad_small
            else:
                widget.grid(row=0, column=column, columnspan=1, sticky="e", pady=0,
                            padx=(t.pad, t.pad_small) if column == 1 else 0)

    def more_menu(self) -> PopupMenu:
        menu = PopupMenu(self, self.theme)
        for _key, title in SERVICES:
            menu.add_command(label=title, command=lambda name=title: self.on_open_service(name))
        return menu

    def _build_banner(self) -> None:
        t = self.theme
        card = self.banner_card = ttk.Frame(self, style="Banner.TFrame", padding=t.pad_small)
        card.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_small))
        card.columnconfigure(1, weight=1)
        card.bind("<Configure>", self._wrap_banner, add="+")
        ttk.Label(card, image=t.ui_icon("circle-arrow-up", t.palette.accent, 22), style="Banner.TLabel").grid(
            row=0, column=0, padx=t.pad_small)
        self.banner_label = ttk.Label(card, style="Banner.TLabel", justify="left")
        self.banner_label.grid(row=0, column=1, sticky="w")
        self.banner_news = ttk.Button(card, text="Что нового", style="Banner.Ghost.TButton", command=self.show_release)
        self.banner_news.grid(row=0, column=2, padx=(t.pad_small, 0))
        self.banner_update = ttk.Button(card, text="Обновить и перезапустить", style="Banner.Primary.TButton",
                                        command=lambda: self.on_update_hub())
        self.banner_update.grid(row=0, column=3, padx=(t.pad_small, 0))
        self.banner_close = ttk.Button(card, text="✕", style="Banner.Ghost.TButton", command=lambda: self.on_skip_hub())
        self.banner_close.grid(row=0, column=4, padx=(t.pad_small, 0))
        self._decorate(self.banner_close, "x", t.palette.muted, text="")
        card.grid_remove()

    def _wrap_banner(self, event) -> None:
        buttons = (self.banner_news, self.banner_update, self.banner_close)
        taken = sum(b.winfo_reqwidth() + self.theme.pad_small for b in buttons) + self.theme.px(70)
        self.banner_label.configure(wraplength=max(self.theme.px(120), event.width - taken))

    def _build_list(self) -> None:
        t = self.theme
        page = self.list_view
        page.rowconfigure(1, weight=1)
        bar = self.toolbar = ttk.Frame(page)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_small))
        bar.columnconfigure(1, weight=1)
        left = self._bar_left = ttk.Frame(bar)
        left.grid(row=0, column=0, sticky="w")
        self.all_button = ttk.Button(left, text="Все моды", command=lambda: self._set_favorites(False))
        self.all_button.pack(side="left")
        self.favorites_button = ttk.Button(left, text="Избранное", command=lambda: self._set_favorites(True))
        self.favorites_button.pack(side="left", padx=(t.px(2), 0))
        self.check_button = ttk.Button(left, text="↻", style="Tool.TButton", width=3,
                                       command=lambda: self.on_check())
        self.check_button.pack(side="left", padx=(t.pad_small, 0), fill="y")
        self.check_tip = Tooltip(self.check_button, "Проверить обновления", click=False)

        right = self._bar_right = ttk.Frame(bar)
        right.grid(row=0, column=2, sticky="e")
        self.update_all_button = ttk.Button(right, style="Primary.TButton", command=lambda: self.on_update_all())
        self.update_all_button.grid(row=0, column=0, padx=(0, t.pad_small))
        self.sort_box = ttk.Combobox(right, state="readonly", width=17, values=[title for _key, title in home_model.SORTS])
        self.sort_box.set(dict(home_model.SORTS)[self.sort])
        self.sort_box.grid(row=0, column=1, padx=(0, t.pad_small))
        self.sort_box.bind("<<ComboboxSelected>>", self._on_sort)
        self.search_var = tk.StringVar(master=self)
        self.search_entry = ttk.Entry(right, textvariable=self.search_var, width=15)
        self.search_entry.grid(row=0, column=2, padx=(0, t.pad_small))
        self._hint = ttk.Label(self.search_entry, text="Поиск модов", style="Card.Muted.TLabel", cursor="xterm")
        self._hint.place(x=t.px(10), rely=0.5, anchor="w")
        self._hint.bind("<Button-1>", lambda _e: self.search_entry.focus_set())
        self.search_var.trace_add("write", lambda *_args: self._on_search())
        self.grid_button = ttk.Button(right, text="▦", width=3, command=lambda: self.set_view("grid"))
        self.grid_button.grid(row=0, column=3, sticky="ns")
        self.list_button = ttk.Button(right, text="☰", width=3, command=lambda: self.set_view("list"))
        self.list_button.grid(row=0, column=4, padx=(t.px(2), 0), sticky="ns")
        Tooltip(self.grid_button, "Плитками", click=False)
        Tooltip(self.list_button, "Строками", click=False)
        bar.bind("<Configure>", self._on_toolbar, add="+")
        self._decorate(self.check_button, "refresh-cw", t.palette.muted, text="")
        self.search_entry.configure(width=18)
        self._hint.configure(image=t.ui_icon("search", t.palette.muted, 14, gap=6), compound="left")
        self._mark_toggles()

        self.scroll = ScrollFrame(page)
        self.scroll.grid(row=1, column=0, sticky="nsew")
        self.grid_frame = self.scroll.inner
        self.scroll.canvas.bind("<Configure>", self._on_width, add="+")
        self.empty_label = ttk.Label(self.grid_frame, style="Muted.TLabel", anchor="center", justify="center")

    def _on_toolbar(self, event) -> None:
        """Узкое окно: правая часть панели переносится на вторую строку."""
        narrow = self._bar_left.winfo_reqwidth() + self._bar_right.winfo_reqwidth() > event.width
        if narrow:
            self._bar_right.grid(row=1, column=0, columnspan=3, sticky="w", pady=(self.theme.pad_small, 0))
        else:
            self._bar_right.grid(row=0, column=2, columnspan=1, sticky="e", pady=0)

    def _build_detail(self) -> None:
        t = self.theme
        page = self.detail_view
        page.rowconfigure(2, weight=1)
        self.back_button = ttk.Button(page, text="← Все моды", style="Ghost.TButton", command=self.show_list)
        self.back_button.grid(row=0, column=0, sticky="w", pady=(0, t.pad_small))

        head = self.detail_head = t.card(page)
        head.grid(row=1, column=0, sticky="ew")
        head.columnconfigure(1, weight=1)
        self.detail_icon = ttk.Label(head, style="Card.TLabel")
        self.detail_icon.grid(row=0, column=0, rowspan=2, sticky="nw", padx=(0, t.pad))
        self.detail_name = ttk.Label(head, style="Card.Title.TLabel", justify="left")
        self.detail_name.grid(row=0, column=1, sticky="w")
        self.detail_meta = ttk.Label(head, style="Card.Muted.TLabel", justify="left")
        self.detail_meta.grid(row=1, column=1, sticky="w")
        self.detail_actions = ttk.Frame(head, style="CardInner.TFrame")
        self.detail_actions.grid(row=2, column=0, columnspan=2, sticky="w", pady=(t.pad_small, 0))
        self.detail_buttons: dict[str, ttk.Button] = {}

        body = t.card(page, padding=t.pad_small)
        body.grid(row=2, column=0, sticky="nsew", pady=(t.pad_small, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        p = t.palette
        text = self.detail_text = tk.Text(
            body, wrap="word", font="TkTextFont", relief="flat", borderwidth=0, highlightthickness=0,
            background=p.surface, foreground=p.text, padx=t.px(12), pady=t.px(8), height=4, width=20,
            selectbackground=p.accent, selectforeground=p.on_accent, cursor="arrow")
        markdown.configure_tags(text, t)
        text.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(body, orient="vertical", command=text.yview)
        bar.grid(row=0, column=1, sticky="ns")
        text.configure(yscrollcommand=bar.set)
        head.bind("<Configure>", self._wrap_detail, add="+")

    def _wrap_detail(self, event) -> None:
        width = max(self.theme.px(200), event.width - self.theme.px(120))
        self.detail_name.configure(wraplength=width)
        self.detail_meta.configure(wraplength=width)

    # --- содержимое -------------------------------------------------------------------------
    def refresh(self, cards: Iterable[home_model.ModCard], *, banner: HubBanner | None = None,
                checked: str = "") -> None:
        self._cards = {card.mod_id: card for card in cards}
        self.banner = banner
        self._show_banner()
        self.check_tip.text = "\n".join(filter(None, ("Проверить обновления", checked)))
        self._update_bar()
        self._render()
        if self._release_shown:
            if banner is None:
                self.show_list()
        elif self.selected is not None:
            if self.selected in self._cards:
                self._draw_detail()
            else:
                self.show_list()

    def card(self, mod_id: str) -> home_model.ModCard | None:
        return self._cards.get(mod_id)

    def visible_cards(self) -> list[home_model.ModCard]:
        return home_model.arrange(self._cards.values(), self.sort, self.search_var.get(), self.favorites_only)

    def updates(self) -> list[home_model.ModCard]:
        return [c for c in self._cards.values() if c.has_update]

    def _show_banner(self) -> None:
        if self.banner is None:
            self.banner_card.grid_remove()
            return
        self.banner_label.configure(text=f"Доступен MKGA {stage_label(self.banner.version)}")
        self.banner_card.grid()

    def _update_bar(self) -> None:
        due = self.updates()
        if due:
            self.update_all_button.configure(text=f"Обновить все ({len(due)})")
            self.update_all_button.grid()
        else:
            self.update_all_button.grid_remove()
        notices: list[tuple[str, Callable[[], None]]] = []
        if self.banner is not None:
            notices.append((f"Вышла новая версия хаба {stage_label(self.banner.version)}", self.show_release))
        for card in sorted(due, key=lambda c: c.name.casefold()):
            notices.append((f"{card.name}: можно обновить до {card.new_version}",
                            lambda mod_id=card.mod_id: self.show_mod(mod_id)))
        self.notices = notices
        text = "Уведомления"
        self.bell_button.configure(text=f"{text} · {len(notices)}" if notices else text,
                                   style="TButton" if notices else "Ghost.TButton")

    def _notice_menu(self) -> PopupMenu:
        menu = PopupMenu(self, self.theme)
        if not self.notices:
            menu.add_command(label="Новых уведомлений нет", state="disabled")
        for text, action in self.notices:
            menu.add_command(label=text, command=action)
        return menu

    def _show_notices(self) -> None:
        menu = self._context_menu = self._notice_menu()
        menu.popup(self.bell_button.winfo_rootx(), self.bell_button.winfo_rooty() + self.bell_button.winfo_height())

    def _set_favorites(self, on: bool) -> None:
        self.favorites_only = on
        self._mark_toggles()
        self._render()

    def set_view(self, view: str) -> None:
        if view not in ("grid", "list") or view == self.view:
            return
        self.view = view
        self._mark_toggles()
        self._render()
        self.on_view(self.sort, self.view)

    def _on_sort(self, _event=None) -> None:
        by_title = {title: key for key, title in home_model.SORTS}
        self.sort = by_title.get(self.sort_box.get(), "name")
        self.sort_box.selection_clear()
        self._render()
        self.on_view(self.sort, self.view)

    def _mark_toggles(self) -> None:
        for button, active in ((self.all_button, not self.favorites_only), (self.favorites_button, self.favorites_only)):
            button.configure(style="Selected.TButton" if active else "TButton")
        for button, icon, active in ((self.grid_button, "layout-grid", self.view == "grid"),
                                     (self.list_button, "rows-3", self.view == "list")):
            button.configure(style="ToolSelected.TButton" if active else "Tool.TButton")
            color = self.theme.look.selected.text if active else self.theme.palette.muted
            self._decorate(button, icon, color, text="")

    def _on_search(self) -> None:
        if self.search_var.get():
            self._hint.place_forget()
        else:
            self._hint.place(x=self.theme.px(10), rely=0.5, anchor="w")
        self._render()

    # --- карточки ---------------------------------------------------------------------------
    def _columns_for_width(self, width: int) -> int:
        if self.view == "list":
            return 1
        t = self.theme
        return max(1, int(max(1, width) // (t.px(CARD_MIN_WIDTH) + t.pad_small)))

    def _on_width(self, event) -> None:
        width = int(getattr(event, "width", 0) or 0)
        if width > 1:
            self._width = width
            if self._columns_for_width(width) != self.columns or self.view == "list":
                self._render()
            # после сужения и расширения окна на Windows содержимое однажды осталось узким: пересчитать ещё раз
            self.after_idle(self.scroll.refresh)

    def _available_width(self) -> int:
        width = getattr(self, "_width", 0)
        return width or self.theme.px(1000)

    def _render(self) -> None:
        cards = self.visible_cards()
        width = self._available_width()
        columns = self._columns_for_width(width)
        narrow = self.view == "list" and width < self.theme.px(760)
        key = (self.view, columns, narrow, width // self.theme.px(40), tuple(cards))
        if key == self._drawn:
            return
        self._drawn = key
        self.columns = columns
        for widget in (*self._widgets, *self._headers):
            widget.destroy()
        self._widgets, self._headers = [], []
        self.empty_label.grid_forget()
        frame = self.grid_frame
        for column in range(12):
            frame.columnconfigure(column, weight=1 if column < columns else 0,
                                  uniform="mods" if column < columns else "")
        if not cards:
            self.empty_label.configure(
                text="Ничего не найдено" if self.search_var.get().strip() else
                "В избранном пока пусто: нажмите ☆ на карточке мода." if self.favorites_only else "Модов пока нет")
            self.empty_label.grid(row=0, column=0, columnspan=columns, sticky="nsew", pady=self.theme.px(48))
            return
        cell = width // columns - self.theme.pad_small
        row = 0
        installed = [c for c in cards if c.installed]
        others = [c for c in cards if not c.installed]
        for title, group in (("", installed), ("Не установлены", others)):
            if not group:
                continue
            if title:
                header = ttk.Label(frame, text=title, style="Muted.TLabel")
                header.grid(row=row, column=0, columnspan=columns, sticky="w", pady=(self.theme.pad_small, 0))
                self._headers.append(header)
                row += 1
            for index, card in enumerate(group):
                if self.view == "list":
                    widget = self._build_row(card, cell, narrow)
                else:
                    widget = self._build_tile(card, cell)
                half = self.theme.pad_small // 2
                widget.grid(row=row + index // columns, column=index % columns, sticky="nsew",
                            # после последнего столбца зазора нет: сетка доходит до правого края, как шапка
                            padx=(0, 0 if index % columns == columns - 1 else self.theme.pad_small), pady=half)
                self._widgets.append(widget)
            row += (len(group) + columns - 1) // columns
        self.scroll.canvas.yview_moveto(min(self.scroll.canvas.yview()[0], 1.0))

    @property
    def card_widgets(self) -> list[ttk.Frame]:
        return list(self._widgets)

    def _photo(self, card: home_model.ModCard, size: int) -> tk.PhotoImage | None:
        key = (card.mod_id, card.icon, size)
        if key not in self._photos:           # значок рисуется на Python: при каждой перерисовке списка это долго
            self._photos[key] = self._make_photo(card, size)
        return self._photos[key]

    def _make_photo(self, card: home_model.ModCard, size: int) -> tk.PhotoImage | None:
        choice = card.icon if isinstance(card.icon, mod_icon.IconChoice) else mod_icon.IconChoice(mod_icon.BADGE,
                                                                                                    card.mod_id)
        try:
            return tk.PhotoImage(master=self, data=mod_icon.base64_png(choice, size))
        except (tk.TclError, ValueError, OSError):
            return None

    def _fit(self, text: str, width: int, lines: int, font="TkDefaultFont") -> str:
        """Обрезать текст с многоточием, чтобы он занял не больше `lines` строк ширины `width`."""
        fnt = font if isinstance(font, tkfont.Font) else tkfont.nametofont(font)
        used, line, out = 1, "", []
        words = text.split()
        for word in words:
            candidate = f"{line} {word}".strip()
            if fnt.measure(candidate) <= width or not line:
                line = candidate
            elif used < lines:
                used, line = used + 1, word
            else:
                while out and fnt.measure(line + "…") > width:
                    out.pop()
                    line = line.rsplit(" ", 1)[0] if " " in line else ""
                return " ".join(out).rstrip(",.;:") + "…"
            out.append(word)
        return text

    def _meta(self, card: home_model.ModCard) -> str:
        parts = []
        if card.size:
            parts.append(f"Размер: {format_size(card.size)}")
        if home_model.format_date(card.updated):
            parts.append(f"Обновлён: {home_model.format_date(card.updated)}")
        return " · ".join(parts)

    def _bind_card(self, widgets: list[tk.Misc], mod_id: str) -> None:
        for widget in widgets:
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e, m=mod_id: self.show_mod(m))
            widget.bind("<Button-3>", lambda e, m=mod_id: self._show_card_menu(e, m))

    def _link(self, parent: tk.Misc, text: str, command: Callable[[], None]) -> ttk.Label:
        label = ttk.Label(parent, text=text, style="Card.Link.TLabel", cursor="hand2")
        label.bind("<Button-1>", lambda _e: command())
        return label

    def _action_buttons(self, parent: tk.Misc, card: home_model.ModCard) -> tuple[list[ttk.Button], list[ttk.Button]]:
        """(главные, значки): «Открыть»/«Установить», «Обновить» и избранное, «…»."""
        mod_id = card.mod_id
        main: list[ttk.Button] = []
        if card.installed:
            main.append(ttk.Button(parent, text="Открыть", style="Card.Tool.TButton",
                                   command=lambda: self.on_open_mod(mod_id)))
            if card.has_update:
                main.append(ttk.Button(parent, text="Обновить", style="Card.ToolPrimary.TButton",
                                       command=lambda: self.on_update_mod(mod_id)))
        else:
            main.append(ttk.Button(parent, text="Установить", style="Card.ToolPrimary.TButton",
                                   command=lambda: self.on_install(mod_id)))
        star = ttk.Button(parent, text="★" if card.favorite else "☆", style="Card.Tool.TButton",
                          command=lambda: self._toggle_favorite(mod_id))
        more = ttk.Button(parent, text="⋯", style="Card.Tool.TButton")
        more.configure(command=lambda: self._menu_at(more, mod_id))
        t = self.theme
        for button in main:
            if str(button.cget("text")) != "Открыть":
                button.configure(style="Card.Soft.TButton")
        for button in (star, more):
            button.configure(style="Card.Icon.TButton")
        # подпись остаётся в кнопке (по ней кнопки ищут), но видно только значок
        star.configure(image=t.ui_icon("star", t.look.star if card.favorite else t.palette.muted,
                                       filled=card.favorite), compound="image")
        more.configure(image=t.ui_icon("ellipsis", t.palette.muted), compound="image")
        return main, [star, more]

    def _build_tile(self, card: home_model.ModCard, width: int) -> ttk.Frame:
        t = self.theme
        tile = ttk.Frame(self.grid_frame, style="Card.TFrame", padding=t.pad_small + t.px(4))
        tile.card = card  # type: ignore[attr-defined]
        tile.columnconfigure(0, weight=1)
        inner = width - 2 * (t.pad_small + t.px(4))
        inner -= t.px(6)

        top = ttk.Frame(tile, style="CardInner.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)
        version = ttk.Label(top, text=card.version_text,
                            style="Card.Small.Accent.TLabel" if card.has_update else "Card.Small.Muted.TLabel")
        version.grid(row=0, column=0, sticky="w")
        if card.url:
            link = self._link(top, "GitHub ↗", lambda: self.on_open_url(card.url))
            link.configure(foreground=t.palette.muted)
            link.grid(row=0, column=1, sticky="e")
        title = ttk.Frame(tile, style="CardInner.TFrame")
        title.grid(row=2, column=0, sticky="ew")
        title.columnconfigure(1, weight=1)
        size = t.px(44)
        photo = self._photo(card, size)
        icon = ttk.Label(title, image=photo or "", style="Card.TLabel")
        icon.image = photo  # type: ignore[attr-defined]
        icon.grid(row=0, column=0, rowspan=2, sticky="nw", padx=(0, t.pad_small))
        text_width = max(t.px(120), inner - size - t.pad_small)
        name = ttk.Label(title, text=card.name, style="Card.Heading.TLabel", wraplength=text_width, justify="left")
        name.grid(row=0, column=1, sticky="w")
        author = ttk.Label(title, text=f"от {card.author}" if card.author else "", style="Card.Small.Muted.TLabel")
        author.grid(row=1, column=1, sticky="w")

        summary = ttk.Label(tile, text=self._fit(card.summary, inner - t.px(8), 3), style="Card.TLabel",
                            wraplength=inner, justify="left")
        summary.grid(row=3, column=0, sticky="nw", pady=(t.pad_small, 0))
        tile.rowconfigure(4, weight=1)

        status = ttk.Frame(tile, style="CardInner.TFrame")
        status.grid(row=5, column=0, sticky="w", pady=(t.pad_small, 0))
        if card.has_update:
            ttk.Label(status, text="● Доступно обновление", style="Card.Small.Accent.TLabel").pack(side="left")
            if card.new_changes():
                self._link(status, "Что нового", lambda: self.show_mod(card.mod_id)).pack(
                    side="left", padx=(t.pad_small, 0))
        elif card.state == LOCAL:
            ttk.Label(status, text="Свой мод (не из каталога)", style="Card.Small.Muted.TLabel").pack(side="left")
        meta = ttk.Label(tile, text=self._meta(card), style="Card.Small.Muted.TLabel", wraplength=inner,
                         justify="left")
        meta.grid(row=6, column=0, sticky="w", pady=(t.pad_small // 2, 0))

        actions = ttk.Frame(tile, style="CardInner.TFrame")
        actions.grid(row=7, column=0, sticky="ew", pady=(t.pad_small, 0))
        main, tools = self._action_buttons(actions, card)
        for column, button in enumerate(main):
            actions.columnconfigure(column, weight=1, uniform="main")
            button.grid(row=0, column=column, sticky="nsew", padx=(0, t.px(4)))
        for column, button in enumerate(tools, start=len(main)):
            button.grid(row=0, column=column, padx=(0 if column == len(main) else t.px(4), 0))
        tile.buttons = {str(b.cget("text")): b for b in (*main, *tools)}  # type: ignore[attr-defined]
        self._bind_card([tile, version, icon, name, author, summary, meta, title, status], card.mod_id)
        return tile

    def _build_row(self, card: home_model.ModCard, width: int, narrow: bool) -> ttk.Frame:
        t = self.theme
        row = ttk.Frame(self.grid_frame, style="Card.TFrame", padding=t.pad_small)
        row.card = card  # type: ignore[attr-defined]
        row.columnconfigure(1, weight=1)
        size = t.px(36)
        photo = self._photo(card, size)
        icon = ttk.Label(row, image=photo or "", style="Card.TLabel")
        icon.image = photo  # type: ignore[attr-defined]
        icon.grid(row=0, column=0, rowspan=2, padx=(0, t.pad_small))
        actions = ttk.Frame(row, style="CardInner.TFrame")
        main, tools = self._action_buttons(actions, card)
        for button in (*main, *tools):
            button.pack(side="left", padx=(t.px(4), 0))
        version_width = t.px(170)
        if narrow:
            text_width = width - size - t.px(60)
            actions.grid(row=2, column=1, sticky="w", pady=(t.pad_small, 0))
        else:
            actions.grid(row=0, column=3, rowspan=2, sticky="e")
            # ширина по кнопкам: update_idletasks здесь рисовал бы каждую строку недостроенной
            actions_width = sum(b.winfo_reqwidth() + t.px(4) for b in (*main, *tools))
            text_width = width - size - version_width - actions_width - t.px(60)
        text_width = max(t.px(140), text_width)
        head = card.name + (f"  ·  от {card.author}" if card.author else "")
        name = ttk.Label(row, text=self._fit(head, text_width, 1, self.theme.font_heading),
                         style="Card.Heading.TLabel")
        name.grid(row=0, column=1, sticky="w")
        summary = ttk.Label(row, text=self._fit(card.summary, text_width, 1), style="Card.Muted.TLabel")
        summary.grid(row=1, column=1, sticky="w")
        side = ttk.Frame(row, style="CardInner.TFrame", width=version_width)
        version = ttk.Label(side, text=card.version_text,
                            style="Card.Small.Accent.TLabel" if card.has_update else "Card.Small.Muted.TLabel")
        version.pack(anchor="w")
        note = "Доступно обновление" if card.has_update else self._meta(card).split(" · ")[0]
        extra = ttk.Label(side, text=note, style="Card.Small.Muted.TLabel")
        extra.pack(anchor="w")
        if not narrow:
            row.columnconfigure(2, minsize=version_width)
            side.grid(row=0, column=2, rowspan=2, sticky="w", padx=t.pad_small)
        row.buttons = {str(b.cget("text")): b for b in (*main, *tools)}  # type: ignore[attr-defined]
        self._bind_card([row, icon, name, summary, version, extra], card.mod_id)
        return row

    # --- действия ---------------------------------------------------------------------------
    def _toggle_favorite(self, mod_id: str) -> None:
        card = self._cards.get(mod_id)
        if card is not None:
            self.on_favorite(mod_id, not card.favorite)

    def card_menu(self, mod_id: str) -> PopupMenu:
        card = self._cards[mod_id]
        menu = PopupMenu(self, self.theme)
        menu.add_command(label="Подробнее", command=lambda: self.show_mod(mod_id))
        if card.installed:
            menu.add_command(label="Открыть", command=lambda: self.on_open_mod(mod_id))
        else:
            menu.add_command(label="Установить", command=lambda: self.on_install(mod_id))
        if card.has_update:
            menu.add_command(label="Обновить", command=lambda: self.on_update_mod(mod_id))
        menu.add_command(label="Убрать из избранного" if card.favorite else "В избранное",
                         command=lambda: self._toggle_favorite(mod_id))
        if card.url:
            menu.add_command(label="Открыть на GitHub", command=lambda: self.on_open_url(card.url))
        if card.installed:
            menu.add_separator()
            menu.add_command(label="Папка мода", command=lambda: self.on_open_folder(mod_id))
            menu.add_command(label="Удалить…", command=lambda: self.on_uninstall_mod(mod_id))
        return menu

    def _menu_at(self, widget: tk.Misc, mod_id: str) -> None:
        menu = self._context_menu = self.card_menu(mod_id)
        menu.popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def _show_card_menu(self, event, mod_id: str) -> str:
        menu = self._context_menu = self.card_menu(mod_id)
        menu.popup(event.x_root, event.y_root)
        return "break"

    # --- подробная страница -----------------------------------------------------------------
    def show_list(self) -> None:
        self.selected = None
        self._release_shown = False
        self._detail_drawn = None
        self.detail_view.grid_remove()
        self.list_view.grid()

    def show_mod(self, mod_id: str) -> None:
        if mod_id not in self._cards:
            return
        self.selected, self._release_shown = mod_id, False
        self._detail_drawn = None
        self.list_view.grid_remove()
        self.detail_view.grid()
        self._draw_detail()

    def show_release(self) -> None:
        if self.banner is None:
            return
        self.selected, self._release_shown = None, True
        self.list_view.grid_remove()
        self.detail_view.grid()
        self.detail_icon.configure(image="")
        self.detail_name.configure(text=f"MKGA {stage_label(self.banner.version)}")
        self.detail_meta.configure(text="Что нового в хабе")
        actions = [("Обновить и перезапустить", "Card.Primary.TButton", self.on_update_hub)]
        if self.banner.url:
            actions.append(("Открыть на GitHub", "Card.TButton", lambda: self.on_open_url(self.banner.url)))
        self._set_actions(actions)
        self._write(self.banner.notes or "Описание этой версии не приложено.")

    def _set_actions(self, actions: list[tuple[str, str, Callable[[], None]]]) -> None:
        for button in self.detail_buttons.values():
            button.destroy()
        self.detail_buttons = {}
        for column, (text, style, command) in enumerate(actions):
            button = ttk.Button(self.detail_actions, text=text, style=style, command=command)
            button.grid(row=0, column=column, padx=(0, self.theme.pad_small))
            self.detail_buttons[text] = button

    def _write(self, *parts) -> None:
        """Заменить текст подробной страницы. Часть это Markdown, пара (текст, тег), картинка
        `("image", подпись, байты)` или раздел `("section", ключ, заголовок, раскрыт_сначала, части)`."""
        text = self.detail_text
        self._stop_animations()
        self.section_headers = {}
        text.configure(state="normal")
        text.delete("1.0", "end")
        for tag in text.tag_names():
            if tag.startswith(("head:", "body:")):
                text.tag_delete(tag)
        self._media_keep = []
        for part in parts:
            self._write_part(part)
        text.configure(state="disabled")
        text.yview_moveto(0)

    def _write_part(self, part) -> None:
        text = self.detail_text
        if not isinstance(part, tuple):
            if part:
                markdown.insert(text, part)
        elif part[0] == "image":
            self._insert_picture(part[1], part[2])
        elif part[0] == "section":
            _kind, key, title, default, body = part
            opened = bool(self.sections_open.get(key, default))
            head, inner = f"head:{key}", f"body:{key}"
            self.section_headers[key] = head
            text.insert("end", f"{'▾' if opened else '▸'}  {title}\n", ("h2", head))
            start = text.index("end-1c")
            for item in body:
                self._write_part(item)
            text.tag_add(inner, start, "end-1c")
            text.tag_configure(inner, elide=not opened)
            text.tag_bind(head, "<Button-1>", lambda _e, k=key: self.toggle_section(k))
            text.tag_bind(head, "<Enter>", lambda _e: text.configure(cursor="hand2"))
            text.tag_bind(head, "<Leave>", lambda _e: text.configure(cursor="arrow"))
        else:
            text.insert("end", part[0] + "\n", (part[1],))

    def toggle_section(self, key: str) -> None:
        """Раскрыть или скрыть раздел страницы мода; выбор запоминается для всех модов."""
        text, head = self.detail_text, self.section_headers[key]
        opened = str(text.tag_cget(f"body:{key}", "elide")) in ("1", "true")
        text.tag_configure(f"body:{key}", elide=not opened)
        start, end = (str(i) for i in text.tag_ranges(head)[:2])
        line = text.get(f"{start}+1c", end)
        text.configure(state="normal")
        text.delete(start, end)
        text.insert(start, ("▾" if opened else "▸") + line, ("h2", head))
        text.configure(state="disabled")
        self.sections_open[key] = opened
        self.on_section(key, opened)

    def _insert_picture(self, caption: str, data: bytes) -> None:
        """PNG или GIF (гифка проигрывается по кругу); слишком широкая уменьшается в целое число раз."""
        text = self.detail_text
        frames: list[tk.PhotoImage] = []
        try:
            if data[:3] == b"GIF":
                while len(frames) < 60:
                    try:
                        part = tk.PhotoImage(master=self, data=data, format=f"gif -index {len(frames)}")
                    except tk.TclError:
                        break
                    if frames:      # кадр гифки хранит только изменившееся: наложить на предыдущий
                        full = frames[-1].copy()
                        full.tk.call(full, "copy", part)
                        part = full
                    frames.append(part)
            elif data:
                frames.append(tk.PhotoImage(master=self, data=data))
        except tk.TclError:
            return
        if not frames:
            return
        self.update_idletasks()                        # до первого показа ширина текста ещё не известна
        room = max(self.theme.px(320), self.winfo_width() - self.theme.px(110))
        factor = -(-frames[0].width() // room)
        if factor > 1:
            frames = [f.subsample(factor) for f in frames]
        self._media_keep.extend(frames)
        label = tk.Label(text, image=frames[0], borderwidth=0, background=self.theme.palette.surface)
        label.bind("<MouseWheel>", lambda e: text.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        label.bind("<Button-4>", lambda _e: text.yview_scroll(-1, "units"))
        label.bind("<Button-5>", lambda _e: text.yview_scroll(1, "units"))
        text.window_create("end", window=label, padx=self.theme.px(8))
        text.insert("end", "\n", ("p",))
        if caption:
            text.insert("end", caption + "\n", ("muted",))
        if len(frames) > 1:
            self._animate(label, frames, 0, len(self._animations))

    def _animate(self, label: tk.Label, frames: list, index: int, slot: int) -> None:
        if slot == len(self._animations):
            self._animations.append("")
        if not label.winfo_exists():
            return
        label.configure(image=frames[index])
        self._animations[slot] = self.after(1500, self._animate, label, frames, (index + 1) % len(frames), slot)

    def _stop_animations(self) -> None:
        for after_id in self._animations:
            self.after_cancel(after_id)
        self._animations = []
        for child in self.detail_text.winfo_children():
            child.destroy()

    def destroy(self) -> None:
        for after_id in self._animations:
            self.after_cancel(after_id)
        self._animations = []
        super().destroy()

    def _picture(self, mod_id: str, name: str) -> bytes:
        """Картинка мода; при крупном масштабе экрана (от 150 %) берётся вариант `имя@2x`, если он есть."""
        stem, dot, suffix = name.rpartition(".")
        large = self.on_media(mod_id, f"{stem}@2x{dot}{suffix}") if self.theme.px(100) >= 150 else b""
        return large or self.on_media(mod_id, name)

    def _draw_detail(self) -> None:
        card = self._cards[self.selected]  # type: ignore[index]
        if card == self._detail_drawn:
            return
        self._detail_drawn = card
        t = self.theme
        mod_id = card.mod_id
        photo = self._photo(card, t.px(64))
        self.detail_icon.configure(image=photo or "")
        self.detail_icon.image = photo  # type: ignore[attr-defined]
        self.detail_name.configure(text=card.name)
        version = (f"Версия {card.version} → {stage_label(card.new_version)}" if card.has_update else
                   f"Версия {stage_label(card.version or card.new_version)}" if card.version or card.new_version else "")
        self.detail_meta.configure(text=" · ".join(filter(None, (f"от {card.author}" if card.author else "", version))))
        actions = []
        if card.installed:
            actions.append(("Открыть", "Card.Primary.TButton", lambda: self.on_open_mod(mod_id)))
            if card.has_update:
                actions.append(("Обновить", "Card.Primary.TButton", lambda: self.on_update_mod(mod_id)))
        else:
            actions.append(("Установить", "Card.Primary.TButton", lambda: self.on_install(mod_id)))
        actions.append(("★ В избранном" if card.favorite else "☆ В избранное", "Card.TButton",
                        lambda: self._toggle_favorite(mod_id)))
        if card.url:
            actions.append(("GitHub ↗", "Card.TButton", lambda: self.on_open_url(card.url)))
        if card.installed:
            actions.append(("Удалить…", "Card.Ghost.TButton", lambda: self.on_uninstall_mod(mod_id)))
        self._set_actions(actions)

        about, readme = self.on_readme(mod_id)
        pictures, intro, sections = home_model.split_about(about)
        parts: list = [(card.short, "lead") if card.short else card.description]
        shown = [("image", caption, data) for caption, name in pictures if (data := self._picture(mod_id, name))]
        parts += shown[:1]                      # первая картинка видна сразу, остальные в первом разделе под шагами
        parts.append(intro)
        for index, (title, body) in enumerate(sections):
            parts.append(("section", title, title, True, [body, *(shown[1:] if index == 0 else [])]))
        if not sections:
            parts += shown[1:]
        changes = card.new_changes()
        if changes:
            news: list = []
            for version, note in home_model.brief_changes(changes, card.name):
                news += [(f"Версия {version}", "h3"), (note, "p")]
            title = f"Что нового в версии {changes[0][0]}"
            parts.append(("section", "news", title, False, news))
        elif card.has_update:
            parts.append((f"Список изменений версии {card.new_version} не приложен.", "muted"))
        facts = [self._meta(card), f"Лицензия: {card.license}" if card.license else "", card.compat]
        facts = [(line, "p") for line in facts if line]
        if card.short and card.description:
            facts.append((card.description, "p"))
        if facts:
            parts.append(("section", "facts", "Подробности", False, facts))
        if readme:
            parts.append(("section", "readme", "Полная инструкция", False, [readme]))
        self._write(*parts)
