"""Окно ИИ-агента MKGA: переписка, инструменты, расход и провайдеры."""

from __future__ import annotations

import os
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, simpledialog, ttk

from mkga.ai import acp
from mkga.ai import attachments as ai_attachments
from mkga.ai import chat as chat_mod
from mkga.ai import company
from mkga.ai import config as ai_config
from mkga.ai import credentials
from mkga.ai import history as ai_history
from mkga.ai import messages as msg_mod
from mkga.ai import providers
from mkga.ai import result_card as result_card_mod
from mkga.ai.notify_rules import NotifySettings, looks_like_question, message_for, should_notify
from mkga.ui import dock
from mkga.ui import mod_icon
from mkga.core.explain import humanize
from mkga.ui.base import WindowBase
from mkga.ui.notify import Notifier
from mkga.ui.popup import PopupMenu
from mkga.ui.scroll import ScrollFrame
from mkga.ui.split import Split
from mkga.ui.theme import Palette

from . import account_ui
from . import acp_ui
from . import jobs_ui
from .acp_ui import AcpBridge, label_of
from .attach_ui import AttachmentStrip
from .clients_ui import ClientsDialog
from .compose_ui import Chip, FlatButton, RoundButton, autohide
from .connect_ui import ConnectDialog
from .knowledge_ui import KnowledgeControl
from .providers_ui import ProvidersDialog, ask_consent
from .render import TranscriptRenderer
from .voice_ui import VoiceControl

__all__ = ["AgentWindow", "run_app"]

PLACEHOLDER = "Опишите задачу: «сделай втулку 20×6×20»"
HINT = "Enter — отправить, Shift+Enter — новая строка"
DEFAULT_W = 1100
DEFAULT_H = 760


def _fmt(number) -> str:
    try:
        return f"{int(number):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "?"


def _duration(seconds: float) -> str:
    total = max(0, int(round(float(seconds or 0))))
    if total < 60:
        return f"{total} с"
    minutes, sec = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} мин" if not sec else f"{minutes} мин {sec} с"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} ч {minutes} мин" if minutes else f"{hours} ч"


def _cost(provider, usage) -> float | None:
    if provider is None:
        return None
    if provider.price_in is None and provider.price_out is None:
        return None
    return (usage.input_tokens / 1_000_000.0 * (provider.price_in or 0.0)
            + usage.output_tokens / 1_000_000.0 * (provider.price_out or 0.0))


def _shorten(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _limit_lines(limits) -> list[str]:
    """Строки лимитов из ответа провайдера (пусто, если он их не сообщил)."""
    if limits is None:
        return []
    parts: list[str] = []
    if limits.requests_remaining is not None:
        if limits.requests_limit:
            parts.append(f"Запросов осталось {limits.requests_remaining} "
                         f"из {limits.requests_limit}")
        else:
            parts.append(f"Запросов осталось {limits.requests_remaining}")
    if limits.tokens_remaining is not None:
        text = f"Токенов осталось {_fmt(limits.tokens_remaining)}"
        if limits.tokens_limit:
            text += f" из {_fmt(limits.tokens_limit)}"
        if limits.reset_seconds is not None:
            text += f" · сброс через {_duration(limits.reset_seconds)}"
        parts.append(text)
    elif limits.reset_seconds is not None:
        parts.append(f"Сброс через {_duration(limits.reset_seconds)}")
    return parts


class _DirectWorker:
    """Запасной «рабочий поток»: выполняет функцию сразу (не Windows или тестовые инструменты)."""

    class _Call:
        def __init__(self, fn):
            self._fn = fn

        def result(self):
            return self._fn()

    def submit(self, fn):
        return self._Call(fn)

    def shutdown(self) -> None:
        pass


START_TITLE = "Что построим?"
START_HINT = ("Опишите деталь, сборку или чертёж. Агент видит КОМПАС и каталог через инструменты MKGA; "
              "записать файл он может только после вашего «Разрешить».")
#: примеры-кнопки на стартовом экране (заполняют строку запроса, не отправляют сами)
EXAMPLES = ("Фланец с отверстиями", "Вал по чертежу", "Сборка с крепежом")
CONNECT_LABEL = "＋ Подключить ИИ…"
NO_MODEL_LABEL = "ИИ не подключён"


class AgentWindow(WindowBase):
    show_result_bar = False      # итоги и ошибки пишутся прямо в переписку

    """Окно агента: слева история, в центре переписка и ввод, справа расход."""

    TITLE = "ИИ-агент: MKGA"

    def __init__(self, ctx, *, palette: Palette | None = None, config=None, history=None, keys=None,
                 client_factory=None, tools=None, auto_kompas: bool = True, parent=None):
        super().__init__(ctx, self.TITLE, size=(DEFAULT_W, DEFAULT_H), min_size=(360, 480),
                         palette=palette, parent=parent)
        t = self.theme
        self._config_error = ""
        if config is not None:
            self.config = config
        else:
            try:
                self.config = ai_config.Config().load()
            except ai_config.ConfigError as exc:
                self.config = ai_config.Config()
                self._config_error = str(exc)
        self.history = history if history is not None else ai_history.HistoryStore()
        self.keys = keys if keys is not None else credentials.default_store()
        self.client_factory = client_factory or providers.make_client
        self._tools_custom = tools is not None
        self._tools_cache = list(tools) if tools is not None else None
        self._com_worker = None
        self._cancel = threading.Event()
        self._running = False
        self._steps = 0
        self._limits = None
        self._kompas_connected = False
        self._kompas_version = ""
        self._kompas_edition = ""
        self._doc_name = ""
        self._selector_state: tuple | None = None
        self._show_start = False
        self._wide: bool | None = None
        self._resize_after = None
        self._placeholder_on = False
        self._model_map: dict[str, tuple] = {}
        self._provider = None
        self._model = ""
        self._acp_spec: acp.AgentSpec | None = None     # Claude Code / Codex / Antigravity по ACP
        self._acp_config_options: list[dict] = []
        self._acp_model_names: dict[str, str] = {}     # подпись в списке -> value настройки
        self._acp_model_name = ""
        self._acp_effort_names: dict[str, str] = {}    # подпись «усилия» -> value настройки
        self.acp = AcpBridge(self, model_getter=self._saved_acp_model, effort_getter=self._saved_acp_effort)
        self._account_var = None
        self.conversation = None
        try:
            saved = str(getattr(ctx, "settings", {}).get("acp_agent", "") or "")
            self._acp_spec = acp.agent_spec(saved) if saved else None
        except (KeyError, AttributeError, TypeError):
            self._acp_spec = None

        self._build()
        self.notify_settings = NotifySettings.from_dict(self.ctx.settings.get("notify", {}))
        # на старом хабе notify_identity нет: мод должен открываться и там
        extra = {"identity": self.notify_identity()} if hasattr(self, "notify_identity") else {}
        self.notifier = Notifier(self.root, sound=self.notify_settings.sound, **extra)
        self._turn_error = False
        self._turn_cancelled = False
        self.render = TranscriptRenderer(self.text, t)
        self.render.attachment_loader = getattr(self.history, "read_attachment", None)
        self.render.path_dirs = self._path_link_dirs
        self.render.open_path_callback = self.open_created_path
        self.render.copy_path_callback = self.copy_text
        self.render.message_actions_callback = self._message_action
        self.register("agent", self._on_agent_event)
        self.register("agent_finished", self._on_agent_finished)
        self.register("account", self._on_account)
        self.register("account_error", self._on_account_error)
        self.register("log", self._on_log)
        self.register("acp_permission", self.acp.show_permission)
        self.register("acp_problem", self.acp.show_problem)
        self.register("acp_models", self._on_acp_models)
        self.register("acp_note", self.render_note)
        self.register("kompas_link", self._on_kompas_link)
        self.register("append_selection", self._on_append_selection)
        self.register("open_sketch", self._on_open_sketch)
        self._refresh_models()
        self._refresh_list()
        self.new_conversation()
        if self._config_error:
            self.render.add_system(f"Настройки провайдеров: {self._config_error}")
        if not self.embedded:
            self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.attachments.enable_drop()          # перетаскивание файлов в окно (Windows)
        self._apply_layout(t.px(DEFAULT_W))
        self.root.after(60, self._show_placeholder)
        if auto_kompas:
            self.root.after(400, self.check_kompas)
        self.root.after(3000, self._watch_jobs)

    # ------------------------------------------------------------------ построение

    def _build(self) -> None:
        t, p = self.theme, self.theme.palette
        self._chat_styles()
        page = self.page
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)

        # --- подвижные границы (T16): главные блоки окна в контейнерах Split
        settings = getattr(self.ctx, "settings", None)
        self.split_wide = Split(page, "horizontal", key="agent.wide", settings=settings)
        self.split_wide.grid(row=0, column=0, sticky="nsew")
        self._sidebar_pane = ttk.Frame(self.split_wide)
        self._center_pane = ttk.Frame(self.split_wide)
        self._info_pane = ttk.Frame(self.split_wide)
        for pane in (self._sidebar_pane, self._center_pane, self._info_pane):
            pane.columnconfigure(0, weight=1)
            pane.rowconfigure(0, weight=1)
        # боковая панель и «Расход» видны только в широкой раскладке (_sync_wide_panes)
        self.split_wide.add_pane(self._sidebar_pane, min_px=t.px(240), weight=0)
        self.split_wide.add_pane(self._center_pane, min_px=t.px(340), weight=1)
        self.split_wide.add_pane(self._info_pane, min_px=t.px(260), weight=0)

        # --- левая панель: список разговоров
        self.sidebar = ttk.Frame(self._sidebar_pane, padding=(t.pad, t.pad))
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.columnconfigure(0, weight=1)
        self.sidebar.rowconfigure(1, weight=1)

        self.new_btn = ttk.Button(self.sidebar, text="Новый диалог", style="Primary.TButton",
                                  command=self.new_conversation)
        self.new_btn.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_small))
        self._buttons.append(self.new_btn)

        tree_box = ttk.Frame(self.sidebar)
        tree_box.grid(row=1, column=0, sticky="nsew")
        tree_box.columnconfigure(0, weight=1)
        tree_box.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(tree_box, show="tree", selectmode="browse", height=5, style="Chats.Treeview")
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll = ttk.Scrollbar(tree_box, orient="vertical", style="Chat.Vertical.TScrollbar",
                                    command=self.tree.yview)
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=autohide(tree_scroll))
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Button-3>", self._on_tree_menu)

        bottom = ttk.Frame(self.sidebar)
        bottom.grid(row=2, column=0, sticky="ew", pady=(t.pad_small, 0))
        bottom.columnconfigure(0, weight=1)
        self.connect_btn = ttk.Button(bottom, text="Подключить ИИ", style="Ghost.TButton",
                                      command=self.open_connect)
        self.connect_btn.grid(row=0, column=0, sticky="ew")
        self.beside_btn = ttk.Button(bottom, text=self._beside_text(), style="Ghost.TButton",
                                     command=self.place_beside)
        self.beside_btn.grid(row=2, column=0, sticky="ew")
        self._buttons.extend([self.connect_btn, self.beside_btn])
        # --- центр
        self.center = ttk.Frame(self._center_pane, padding=(t.pad_small, t.pad))
        self.center.grid(row=0, column=0, sticky="nsew")
        self.center.columnconfigure(0, weight=1)
        self.center.rowconfigure(1, weight=1)

        self.header = ttk.Frame(self.center)
        self.header.grid(row=0, column=0, sticky="ew")
        self.header.columnconfigure(1, weight=1)

        # компактная «гамбургер»-кнопка: заголовок идёт сразу за ней
        self.hamburger = ttk.Button(self.header, text="☰", style="Ghost.TButton", width=3,
                                    padding=t.px(2), command=self._show_menu)
        self.hamburger.grid(row=0, column=0, sticky="w")

        self.title_var = tk.StringVar(value="Новый диалог")
        self.title_label = ttk.Label(self.header, textvariable=self.title_var,
                                     style="Heading.TLabel")
        self.title_label.grid(row=0, column=1, sticky="w", padx=(t.px(4), t.pad_small))

        # Шапка, вторая строка (A38): точка связи с КОМПАС, активный документ и расход/лимиты.
        self.status_row = ttk.Frame(self.header)
        self.status_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(t.px(4), 0))
        self.status_row.columnconfigure(3, weight=1)
        self.status_row.bind("<Configure>", lambda _e: self._update_doc_label(), add="+")
        self.kompas_dot = tk.Label(self.status_row, text="●", font=("TkDefaultFont", 12, "bold"),
                                   foreground=p.muted, background=p.bg, cursor="hand2")
        self.kompas_dot.grid(row=0, column=0, sticky="w")
        self.kompas_dot.bind("<Button-1>", self._show_kompas_menu)
        self.doc_var = tk.StringVar(value="КОМПАС не подключён")
        self.doc_label = ttk.Label(self.status_row, textvariable=self.doc_var, style="Small.Muted.TLabel",
                                   anchor="w")
        self.doc_label.grid(row=0, column=1, sticky="w", padx=(t.px(6), t.pad_small))
        self.refresh_btn = ttk.Button(self.status_row, text="Обновить", style="Ghost.TButton",
                                      command=self.check_kompas)
        self.refresh_btn.grid(row=0, column=2, sticky="w")
        self._buttons.append(self.refresh_btn)
        self._usage_var = tk.StringVar(value="")
        self.usage_label = ttk.Label(self.status_row, textvariable=self._usage_var,
                                     style="Small.Muted.TLabel", anchor="e", justify="right")
        self.usage_label.grid(row=0, column=3, sticky="e", padx=(t.pad_small, 0))
        self.usage_label.configure(cursor="hand2")
        self.usage_label.bind("<Button-1>", self._show_usage_menu)

        # --- переписка и ввод: вертикальный Split, ввод можно сделать выше (T16)
        self.chat_split = Split(self.center, "vertical", key="agent.chat", settings=settings)
        self.chat_split.grid(row=1, column=0, sticky="nsew")
        self._transcript_pane = ttk.Frame(self.chat_split)
        self._input_pane = ttk.Frame(self.chat_split)
        for pane in (self._transcript_pane, self._input_pane):
            pane.columnconfigure(0, weight=1)
            pane.rowconfigure(0, weight=1)
        self.chat_split.add_pane(self._transcript_pane, min_px=t.px(100), weight=1)
        # минимум блока ввода = его содержимое: кнопки и выбор модели не должны обрезаться
        self.chat_split.add_pane(self._input_pane, min_px=None, weight=0)

        # переписка без своей рамки: один фон с окном, полоса прокрутки только когда есть что прокручивать
        self.transcript_card = ttk.Frame(self._transcript_pane)
        self.transcript_card.grid(row=0, column=0, sticky="nsew", pady=(t.pad_small, 0))
        self.transcript_card.columnconfigure(0, weight=1)
        self.transcript_card.rowconfigure(0, weight=1)
        self.text = tk.Text(self.transcript_card, wrap="word", height=5, width=2, relief="flat",
                            borderwidth=0, highlightthickness=0, background=p.bg,
                            foreground=p.text, insertbackground=p.text,
                            selectbackground=p.accent_soft, selectforeground=p.text,
                            padx=t.px(8), pady=t.px(8), state="disabled", cursor="arrow",
                            font=tkfont.nametofont("TkTextFont"))
        self.text.grid(row=0, column=0, sticky="nsew")
        self.text_sb = ttk.Scrollbar(self.transcript_card, orient="vertical", style="Chat.Vertical.TScrollbar",
                                     command=self.text.yview)
        self.text_sb.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=autohide(self.text_sb))

        self._build_start_card()

        self.input_card = ttk.Frame(self._input_pane, style="Card.TFrame", padding=t.pad_small)
        # поле ввода растёт вместе с блоком ввода (границу «переписка / ввод» можно тянуть вверх)
        self.input_card.grid(row=0, column=0, sticky="nsew", pady=(t.pad_small, 0))
        self.input_card.columnconfigure(1, weight=1)
        self.input_card.rowconfigure(2, weight=1)
        self.input_card.bind("<Configure>", lambda e: self._place_selectors(e.width), add="+")

        # строка «Выделено: …» над запросом (A27): обновляется вместе с проверкой КОМПАС.
        self.selection_var = tk.StringVar(value="")
        self.selection_label = ttk.Label(self.input_card, textvariable=self.selection_var,
                                         style="Card.Small.Muted.TLabel", anchor="w")
        self.selection_label.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, t.px(2)))
        self.selection_label.grid_remove()   # видна только когда КОМПАС подключён и что-то выделено
        self.knowledge = KnowledgeControl(self, self.input_card)   # чип «Знания: N файлов» (A35)

        # поле без своей рамки: рамкой служит карточка, под полем «+», модель и «Отправить»
        self.input = tk.Text(self.input_card, height=3, width=2, wrap="word", relief="flat",
                             borderwidth=0, background=p.surface, foreground=p.text,
                             insertbackground=p.text, highlightthickness=0,
                             padx=t.px(4), pady=t.px(4),
                             font=tkfont.nametofont("TkTextFont"), undo=True)
        self.input.grid(row=2, column=0, columnspan=3, sticky="nsew")
        self.input.bind("<Return>", self._on_return)
        self.input.bind("<Shift-Return>", self._on_shift_return)
        self.input.bind("<KeyPress>", self._on_input_keypress, add="+")
        self.input.bind("<KeyRelease>", self._on_input_key, add="+")
        self.input.bind("<FocusIn>", self._on_input_focus_in, add="+")
        self.input.bind("<FocusOut>", self._on_input_focus_out, add="+")

        # вложения (A17): миниатюры над полем ввода, Ctrl+V с картинкой, перетаскивание
        self.attachments = AttachmentStrip(self, self.input_card)
        self.attachments.on_change = self._on_attachments_change
        self.attachments.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, t.pad_small))
        self.input.bind("<Control-KeyPress>", self.attachments.on_ctrl_key, add="+")

        # «+» слева под полем: вложения и выделенное (A38); «Знания», «Набросок», «Автоматизация» появятся с A34-A37
        # слева в нижней строке свой контейнер: «+» и место для других кнопок слева (например, разрешение на папку)
        self.compose_left = ttk.Frame(self.input_card, style="CardInner.TFrame")
        self.compose_left.grid(row=3, column=0, sticky="w", pady=(t.pad_small, 0))
        self.plus_btn = FlatButton(self.compose_left, t, text="+", command=self._show_plus_menu)
        self.plus_btn.grid(row=0, column=0, sticky="w")
        # микрофон рядом с «+»: до согласия на скачивание открывает окно с предупреждением; строка состояния под кнопками
        self.voice = VoiceControl(self, self.compose_left, self.input_card)

        # выбор модели рядом с «Отправить»; когда не помещается, уезжает отдельной строкой ниже (_place_selectors)
        self.model_frame = ttk.Frame(self.input_card, style="CardInner.TFrame")
        self.model_frame.columnconfigure(0, weight=0)
        self.model_frame.columnconfigure(1, weight=0)
        self.model_frame.columnconfigure(2, weight=0)
        self._model_var = tk.StringVar()
        self.model_box = Chip(self.model_frame, t, textvariable=self._model_var, max_chars=30)
        self.model_box.grid(row=0, column=0, sticky="e")
        self.model_box.bind("<<ComboboxSelected>>", self._on_model_selected)

        # Модель агента ACP: у Claude Code, Codex и Antigravity она отдельная (configOptions, категория model).
        self._acp_model_var = tk.StringVar()
        self.acp_model_box = Chip(self.model_frame, t, textvariable=self._acp_model_var, max_chars=20)
        self.acp_model_box.grid(row=0, column=1, sticky="e")
        self.acp_model_box.bind("<<ComboboxSelected>>", self._on_acp_model_selected)
        self.acp_model_note = ttk.Label(self.model_frame, text="модель выбирает агент",
                                        style="Card.Small.Muted.TLabel")
        self.acp_model_note.grid(row=0, column=1, sticky="e", padx=(t.px(4), 0))
        self.acp_model_box.grid_remove()
        self.acp_model_note.grid_remove()

        # «Усилие» агента ACP (категория thought_level): глубже думает дольше. Виден, если агент его предлагает.
        self._acp_effort_var = tk.StringVar()
        self.acp_effort_box = Chip(self.model_frame, t, textvariable=self._acp_effort_var, max_chars=18)
        self.acp_effort_box.grid(row=0, column=2, sticky="e")
        self.acp_effort_box.bind("<<ComboboxSelected>>", self._on_acp_effort_selected)
        self.acp_effort_box.grid_remove()

        # круглая кнопка: стрелка «отправить», во время работы квадрат «стоп»; текст «Отправить»/«Стоп» остаётся
        # для настройки и тестов (как у ttk.Button)
        self.send_btn = RoundButton(self.input_card, t, command=self._on_send)
        self.send_btn.configure(state="disabled")
        self.send_btn.grid(row=3, column=2, sticky="e", pady=(t.pad_small, 0))
        self.model_frame.grid(row=3, column=1, sticky="e", padx=t.pad_small, pady=(t.pad_small, 0))

        self.hint = ttk.Label(self.input_card, text=HINT, style="Card.Small.Muted.TLabel",
                              wraplength=t.px(520))
        self.hint.grid(row=5, column=0, columnspan=3, sticky="w", pady=(t.px(4), 0))

        # --- правая панель: расход
        self.info = ttk.Frame(self._info_pane, style="Card.TFrame", padding=t.pad)
        self.info.grid(row=0, column=0, sticky="nsew")
        self.info.columnconfigure(0, weight=1)
        self.info.rowconfigure(8, weight=1)
        ttk.Label(self.info, text="Расход", style="Card.Heading.TLabel").grid(
            row=0, column=0, sticky="w")
        self._ctx_var = tk.StringVar(value="")
        self.ctx_bar = ttk.Progressbar(self.info, style="Card.Horizontal.TProgressbar",
                                       mode="determinate", maximum=100)
        self.ctx_bar.grid(row=1, column=0, sticky="ew", pady=(t.px(6), t.px(4)))
        ttk.Label(self.info, textvariable=self._ctx_var, style="Card.Small.Muted.TLabel",
                  wraplength=t.px(228), justify="left").grid(row=2, column=0, sticky="w")
        self._dialog_var = tk.StringVar(value="")
        ttk.Label(self.info, textvariable=self._dialog_var, style="Card.Small.Muted.TLabel",
                  wraplength=t.px(228), justify="left").grid(row=3, column=0, sticky="w",
                                                             pady=(t.px(4), 0))
        self._cost_var = tk.StringVar(value="")
        ttk.Label(self.info, textvariable=self._cost_var, style="Card.Small.Muted.TLabel",
                  wraplength=t.px(228), justify="left").grid(row=4, column=0, sticky="w")
        self._limits_var = tk.StringVar(value="")
        ttk.Label(self.info, textvariable=self._limits_var, style="Card.Small.Muted.TLabel",
                  wraplength=t.px(228), justify="left").grid(row=5, column=0, sticky="w",
                                                             pady=(t.px(4), 0))
        # строка баланса нужна только провайдеру с методом account() — см. _update_account_row
        self.account_row = ttk.Frame(self.info, style="CardInner.TFrame")
        self.account_row.grid(row=6, column=0, sticky="ew", pady=(t.px(6), 0))
        self.account_row.columnconfigure(0, weight=1)
        self._account_var = tk.StringVar(value="Баланс счёта")
        ttk.Label(self.account_row, textvariable=self._account_var,
                  style="Card.Small.Muted.TLabel", wraplength=t.px(160),
                  justify="left").grid(row=0, column=0, sticky="w")
        self.account_btn = ttk.Button(self.account_row, text="Обновить",
                                      style="Card.Ghost.TButton",
                                      command=self._refresh_account)
        self.account_btn.grid(row=0, column=1, sticky="e")
        self._steps_var = tk.StringVar(value="Шагов в ответе: 0")
        ttk.Label(self.info, textvariable=self._steps_var, style="Card.Small.Muted.TLabel").grid(
            row=7, column=0, sticky="w", pady=(t.px(6), 0))

        # --- нижняя строка состояния
        self._status_var = tk.StringVar(value="Готово")
        self.status_label = ttk.Label(page, textvariable=self._status_var,
                                      style="Small.Muted.TLabel", padding=(t.pad, 2))
        self.status_label.grid(row=1, column=0, sticky="ew")

    def _update_hint(self) -> None:
        """Подсказка под полем: только в широком окне и пока в поле пусто (как печатать, человек уже знает)."""
        try:
            empty = not self.input.get("1.0", "end-1c").strip()
            if self._wide and empty and not self._running:
                self.hint.grid()
            else:
                self.hint.grid_remove()
        except (tk.TclError, AttributeError):
            pass

    def _show_usage_menu(self, event=None) -> None:
        """Подробности расхода по нажатию на строку в шапке (раньше это была отдельная колонка справа)."""
        menu = PopupMenu(self.root, self.theme)
        for var in (self._ctx_var, self._dialog_var, self._cost_var, self._limits_var, self._steps_var):
            text = var.get().strip()
            for line in text.splitlines() or [text]:
                if line.strip():
                    menu.add_command(label=line.strip(), state="disabled")
        if self._show_usage() and self._preset_has_account(self._provider):
            menu.add_separator()
            menu.add_command(label=f"{self._account_var.get()}: обновить", command=self._refresh_account)
        x = event.x_root if event is not None else self.usage_label.winfo_rootx()
        y = event.y_root if event is not None else self.usage_label.winfo_rooty() + self.usage_label.winfo_height()
        menu.popup(x, y)

    def _chat_styles(self) -> None:
        """Стили списка диалогов и полосы прокрутки на фоне окна (а не белой карточки)."""
        p = self.theme.palette
        style = ttk.Style(self.root)
        style.configure("Chats.Treeview", background=p.bg, fieldbackground=p.bg, foreground=p.text)
        style.map("Chats.Treeview", background=[("selected", p.accent_soft)], foreground=[("selected", p.text)])
        try:
            style.layout("Chat.Vertical.TScrollbar", style.layout("Vertical.TScrollbar"))
            style.configure("Chat.Vertical.TScrollbar", troughcolor=p.bg, background=p.bg, borderwidth=0)
        except tk.TclError:
            pass

    def _build_start_card(self) -> None:
        """Стартовый экран нового диалога (A38): значок мода, «Что построим?», подсказка и примеры-кнопки."""
        t, p = self.theme, self.theme.palette
        # в прокручиваемой области: при низком блоке переписки примеры не обрезаются (замечание 16.12.2026)
        self.start_scroll = ScrollFrame(self._transcript_pane)
        self.start_scroll.inner.columnconfigure(0, weight=1)
        self.start_scroll.inner.rowconfigure(0, weight=1)
        self.start_card = ttk.Frame(self.start_scroll.inner, padding=t.pad)
        self.start_card.grid(row=0, column=0, sticky="nsew")
        self.start_card.columnconfigure(0, weight=1)
        self.start_card.rowconfigure(0, weight=1)
        self.start_card.rowconfigure(6, weight=1)

        choice = mod_icon.choose_for_context(self.ctx)
        photo = self.icon_photo(choice, 56)
        icon = tk.Label(self.start_card, background=p.bg, borderwidth=0)
        if photo is not None:
            icon.configure(image=photo)
        icon.grid(row=1, column=0, pady=(0, t.pad_small))
        self.start_icon = icon

        tk.Label(self.start_card, text=START_TITLE, background=p.bg, foreground=p.text,
                 font=t.font_title).grid(row=2, column=0, pady=(0, t.pad_small))
        start_hint = ttk.Label(self.start_card, text=START_HINT, style="Muted.TLabel",
                               wraplength=t.px(380), justify="center")
        start_hint.grid(row=3, column=0, pady=(0, t.pad))
        self.start_scroll.bind("<Configure>", lambda e: start_hint.configure(
            wraplength=max(t.px(200), min(t.px(380), e.width - 4 * t.pad))), add="+")

        self.examples_frame = ttk.Frame(self.start_card)
        self.examples_frame.grid(row=4, column=0)
        for index, example in enumerate(EXAMPLES):
            ttk.Button(self.examples_frame, text=example, style="TButton",
                       command=lambda text=example: self._use_example(text)).grid(
                row=index, column=0, sticky="ew", padx=t.px(4), pady=t.px(2))

        self.start_connect_btn = ttk.Button(self.start_card, text="Подключить ИИ",
                                            style="Primary.TButton", command=self.open_connect)
        self.start_connect_btn.grid(row=5, column=0, pady=(0, t.pad))

    def _show_start_screen(self) -> None:
        """Показать стартовый экран вместо переписки (пустой диалог); примеры или кнопка подключения."""
        t = self.theme
        self._show_start = True
        self.render.clear()
        if self._ready():
            self.start_connect_btn.grid_remove()
            self.examples_frame.grid()
        else:
            self.examples_frame.grid_remove()
            self.start_connect_btn.grid()
        self._side_connect(self._ready())          # без ИИ «Подключить ИИ» уже есть в середине окна
        try:
            self.transcript_card.grid_remove()
            self.start_scroll.grid(row=0, column=0, sticky="nsew", pady=(t.pad_small, 0))
        except tk.TclError:
            pass

    def _hide_start_screen(self) -> None:
        """Скрыть стартовый экран и вернуть переписку (первое сообщение в диалоге)."""
        t = self.theme
        self._show_start = False
        self._side_connect(True)
        try:
            self.start_scroll.grid_remove()
            self.transcript_card.grid(row=0, column=0, sticky="nsew", pady=(t.pad_small, 0))
        except tk.TclError:
            pass

    def _side_connect(self, show: bool) -> None:
        """Кнопка «Подключить ИИ» внизу списка диалогов: не показывать вторую такую же на пустом экране."""
        try:
            if show:
                self.connect_btn.grid()
            else:
                self.connect_btn.grid_remove()
        except tk.TclError:
            pass

    def _use_example(self, text: str) -> None:
        """Кнопка-пример: заполняет строку запроса (человек правит и отправляет сам)."""
        self._fill_input(text)
        try:
            self.input.focus_set()
        except tk.TclError:
            pass

    def _show_plus_menu(self) -> None:
        """Меню «+» у строки запроса (A38, A27): способы добавить контекст к заданию.

        Точка расширения: сюда добавятся «Знания» (A35) и «Автоматизация» (A34), когда их инструменты будут
        построены; «Набросок на виде» (A37) уже здесь.
        """
        menu = PopupMenu(self.root, self.theme)
        menu.add_command(label="Прикрепить файл", command=self.attachments.choose)
        menu.add_command(label="Приложить выделенное", command=self._append_selection)
        menu.add_command(label="Набросок на виде", command=self._start_sketch)
        self.knowledge.add_to_menu(menu)
        self.voice.add_to_menu(menu)
        menu.add_separator()
        menu.add_command(label="Сделать автоматизацию", command=self._automation_make)
        from mkga import automations as automations_mod
        items = self._automations()
        refine = menu.submenu()
        merge = menu.submenu()
        for a in items:
            refine.add_command(label=a.name, command=lambda a=a: self._automation_refine(a))
        for a in items:
            sub = merge.submenu()
            for b in items:
                if b.id != a.id:
                    sub.add_command(label=b.name, command=lambda a=a, b=b: self._automation_merge(a, b))
            merge.add_cascade(label=a.name, menu=sub)
        back = menu.submenu()
        has_back = False
        for a in items:
            old = automations_mod.list_versions(a)
            if not old:
                continue
            sub = back.submenu()
            for n in reversed(old):
                sub.add_command(label=f"Версия {n}", command=lambda a=a, n=n: self._automation_restore(a, n))
            back.add_cascade(label=a.name, menu=sub)
            has_back = True
        menu.add_cascade(label="Доработать автоматизацию", menu=refine, state="normal" if items else "disabled")
        menu.add_cascade(label="Объединить автоматизации", menu=merge,
                         state="normal" if len(items) > 1 else "disabled")
        menu.add_cascade(label="Вернуть прежнюю версию", menu=back,
                         state="normal" if has_back else "disabled")
        self._popup_under(menu, self.plus_btn, upward=True)

    @staticmethod
    def _popup_under(menu: PopupMenu, widget, *, upward: bool = False) -> None:
        """Открыть меню у кнопки: под ней, а если не помещается (или `upward`), над ней."""
        top = widget.winfo_rooty()
        menu.popup(widget.winfo_rootx(), top + widget.winfo_height() + menu.theme.px(4),
                   above=top - menu.theme.px(4), upward=upward, right=widget.winfo_rootx() + widget.winfo_width())

    @staticmethod
    def _automations() -> list:
        from mkga import automations
        try:
            return automations.list_all()
        except Exception:  # noqa: BLE001 - меню не должно падать из-за чужого файла
            return []

    def _put_prompt(self, text: str) -> None:
        existing = self._input_text().strip()
        self._fill_input(f"{existing}\n\n{text}" if existing else text)
        try:
            self.input.focus_set()
            self.input.mark_set("insert", "1.0 lineend")
        except tk.TclError:
            pass

    def _automation_make(self) -> None:
        from mkga.ai import automation_prompts
        self._put_prompt(automation_prompts.make_prompt())

    def _automation_refine(self, auto) -> None:
        from mkga.ai import automation_prompts
        self._put_prompt(automation_prompts.refine_prompt(auto))

    def _automation_restore(self, auto, number: int) -> None:
        from mkga.ai import automation_prompts
        self._put_prompt(automation_prompts.restore_prompt(auto, number))

    def _automation_merge(self, first, second) -> None:
        from mkga.ai import automation_prompts
        self._put_prompt(automation_prompts.merge_prompt(first, second))

    def _append_selection(self) -> None:
        """«Приложить выделенное»: прочитать выделение в активном 3D-документе и добавить его описание в задание."""
        def read(ctx) -> None:
            try:
                from mkga.core.selection import read_selection
                k = ctx.kompas()
                doc = k.active_document
                if doc is None:
                    self.post("acp_note", "Нет активного документа: откройте деталь или сборку.")
                    return
                items = read_selection(k, doc)
            except Exception as exc:  # noqa: BLE001 - без КОМПАСа/не 3D: честное сообщение
                self.post("acp_note", f"Выделение недоступно: {exc}")
                return
            if not items:
                self.post("acp_note", "Ничего не выделено: выделите объект в активном документе.")
                return
            from mkga.mcp.read_tools import describe_selection
            self.post("append_selection", describe_selection(items))

        self.run_in_background(read, "Чтение выделения")

    def _on_append_selection(self, text: str) -> None:
        """Событие из рабочего потока: добавить описание выделения к тексту задания (A27)."""
        existing = self._input_text().strip()
        value = f"{existing}\n{text}" if existing else str(text)
        self._fill_input(value)
        try:
            self.input.focus_set()
        except tk.TclError:
            pass

    def _start_sketch(self) -> None:
        """«Набросок на виде» (A37): снимок текущего вида активного документа, затем окно наброска."""
        def read(ctx) -> None:
            try:
                from mkga.core.viewshot import snapshot_active, view_text
                shot = snapshot_active(ctx.kompas())
            except Exception as exc:  # noqa: BLE001 - без КОМПАСа/не 3D: честное сообщение
                self.post("acp_note", f"Снимок вида недоступен: {exc}")
                return
            self.post("open_sketch", (shot.png, view_text(shot)))

        self.run_in_background(read, "Снимок вида")

    def _on_open_sketch(self, payload) -> None:
        """Событие из рабочего потока: открыть окно наброска поверх снимка (A37)."""
        from .sketch_ui import open_sketch
        data, view_text = payload
        open_sketch(self.root, data, view_text, self._sketch_done, self.theme)

    def _sketch_done(self, data: bytes, text: str) -> None:
        """Набросок готов: картинка идёт вложением, описание в текст задания."""
        try:
            attachment = ai_attachments.from_bytes("набросок.png", data)
        except ai_attachments.AttachmentError as exc:
            self.set_status(str(exc))
            return
        self.attachments.add(attachment)
        self._on_append_selection(text)

    def _beside_text(self) -> str:
        return "Рядом с КОМПАС" if os.name == "nt" else "Доступно только в Windows"

    # ------------------------------------------------------------------ размеры и раскладка

    def fit_min_size(self) -> None:
        """Не даём широкой раскладке раздуть минимальный размер окна."""
        if self.embedded:
            return
        self.root.minsize(self.theme.px(360), self.theme.px(480))

    def _on_root_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        width = int(event.width)
        if width <= 1:
            return
        wide = width >= self.theme.px(900)
        if self._wide is None or wide != self._wide:
            self._apply_layout(width)
            return
        if self._resize_after is not None:
            try:
                self.root.after_cancel(self._resize_after)
            except tk.TclError:
                pass
        self._resize_after = self.root.after(
            80, lambda: self._apply_layout(self.root.winfo_width()))

    def _apply_layout(self, width: int) -> None:
        t = self.theme
        self._resize_after = None
        if width <= 1:
            width = t.px(DEFAULT_W)
        wide = width >= t.px(900)
        self._wide = wide

        show_info = False        # «Расход» ушёл в шапку: подробности по нажатию на строку расхода (_show_usage_menu)
        self._sync_wide_panes(show_sidebar=wide, show_info=show_info)

        if wide:
            self.hamburger.grid_remove()
        else:
            self.hamburger.grid(row=0, column=0, sticky="w")
        self._update_hint()

        try:
            self.acp_model_box.configure(width=14 if wide else 7)
            self.acp_effort_box.configure(width=12 if wide else 7)
        except tk.TclError:
            pass
        self._selector_state = None
        self._place_selectors()

        self._update_title()
        self._update_usage()

    def _place_selectors(self, width: int = 0) -> None:
        """Нижняя строка запроса всегда одна: «+», модель (и модель/глубина агента), круглая «Отправить».

        Списки узкие по заказу и сжимаются вместе с окном (веса колонок), поэтому строка не прыгает вниз,
        а в окне рядом с КОМПАС умещается целиком.
        """
        t = self.theme
        try:
            width = width or self.input_card.winfo_width()
            if width <= 1:
                return
            self.hint.configure(wraplength=max(t.px(200), width - 2 * t.pad_small))
            extra = [w for w in (self.acp_model_box, self.acp_model_note, self.acp_effort_box) if w.grid_info()]
            narrow = width < t.px(520)
            state = (narrow, tuple(str(w) for w in extra))
            if state == self._selector_state:
                return
            self._selector_state = state
            self.model_box._max_chars = (12 if extra else 16) if narrow else 30
            self.acp_model_box._max_chars = 10 if narrow else 20
            for chip in (self.model_box, self.acp_model_box):
                chip._sync()
            for widget in extra:
                column = 2 if widget is self.acp_effort_box else 1
                widget.grid(row=0, column=column, sticky="e", pady=0)
            self._refit_input()
        except (tk.TclError, AttributeError):
            pass

    def _sync_wide_panes(self, show_sidebar: bool, show_info: bool) -> None:
        """Показать/скрыть боковую панель и «Расход» без пересоздания виджетов (T16)."""
        self.split_wide.set_visible(self._sidebar_pane, show_sidebar)
        self.split_wide.set_visible(self._info_pane, show_info)

    def _show_usage(self) -> bool:
        return bool(self._provider is not None and getattr(self._provider, "show_usage", True))

    # ------------------------------------------------------------------ провайдер и модель

    def _refresh_models(self) -> None:
        self._model_map = {}
        values: list[str] = []
        hidden = account_ui.hidden_agents(self.ctx)          # «Убрать из MKGA» (A15)
        for spec in acp.AGENTS:
            # агент в списке, только если он установлен (или уже выбран): неготовое не предлагаем
            selected = bool(self._acp_spec and self._acp_spec.id == spec.id)
            if (acp.resolve_command(spec) is None or spec.id in hidden) and not selected:
                continue
            self._model_map[label_of(spec)] = ("acp", spec)
            values.append(label_of(spec))
        for provider in self.config.providers:
            models = list(provider.models)
            if provider.model and provider.model not in models:
                models.insert(0, provider.model)
            if not models:
                models = [""]
            for model in models:
                label = f"{provider.name} · {model}" if model else provider.name
                self._model_map[label] = (provider, model)
                values.append(label)
        self._model_map[CONNECT_LABEL] = ("connect", None)
        values.append(CONNECT_LABEL)
        self.model_box.configure(values=values)
        if self._acp_spec is not None:
            self._provider = None
            self._model = ""
            self._model_var.set(label_of(self._acp_spec))
            self._refresh_acp_model_box()
            return
        provider = self._provider if self._provider is not None else self.config.active_provider()
        if provider is None or self.config.get(provider.name) is None:
            self._provider = None
            self._model = ""
            self._model_var.set(NO_MODEL_LABEL)     # кнопка «Подключить ИИ» уже в середине окна, не повторять её
            self._refresh_acp_model_box()
            return
        model = self._model or provider.model
        label = f"{provider.name} · {model}" if model else provider.name
        if label not in self._model_map:
            self._model_map[label] = (provider, model)
            values.insert(len(values) - 1, label)
            self.model_box.configure(values=values)
        self._provider = provider
        self._model = model
        self._model_var.set(label)
        self._refresh_acp_model_box()

    def _on_model_selected(self, _event=None) -> None:
        pair = self._model_map.get(self._model_var.get())
        if pair is None:
            return
        provider, model = pair
        if provider == "connect":
            self._model_var.set(self._current_label() or NO_MODEL_LABEL)
            self.open_connect()
            return
        if provider == "acp":
            self._select_acp(model)
            return
        if self._acp_spec is not None:
            self.acp.session_allow.clear()
        self._acp_spec = None
        self._remember_acp("")
        self._acp_config_options = []
        self._acp_model_name = ""
        self._provider = provider
        self._model = model or provider.model
        if self.conversation is not None:
            self.conversation.provider = provider.name
            self.conversation.model = self._model
        if self.config.active != provider.name:
            self.config.active = provider.name
            try:
                self.config.save()
            except ai_config.ConfigError as exc:
                self.log(f"Настройки не сохранены: {exc}", tag="error")
        self._refresh_acp_model_box()
        self._update_title()
        self._update_usage()

    def _current_label(self) -> str:
        if self._acp_spec is not None:
            return label_of(self._acp_spec)
        if self._provider is not None:
            model = self._model or self._provider.model
            return f"{self._provider.name} · {model}" if model else self._provider.name
        return ""

    def _saved_acp_model(self, spec: acp.AgentSpec) -> str:
        return acp_ui.load_saved_model(self.ctx, spec.id)

    def _saved_acp_effort(self, spec: acp.AgentSpec) -> str:
        return acp_ui.load_saved_effort(self.ctx, spec.id)

    def _acp_model_option(self) -> dict | None:
        for option in self._acp_config_options:
            if isinstance(option, dict) and option.get("category") == "model":
                return option
        return None

    def _current_acp_model_name(self) -> str:
        if self._acp_spec is None:
            return ""
        if self._acp_model_name:
            return self._acp_model_name
        return acp_ui.load_saved_model(self.ctx, self._acp_spec.id)

    def _on_acp_models(self, payload: dict) -> None:
        """Агент при запуске сообщил свои configOptions (в главном потоке)."""
        spec = payload.get("spec") if isinstance(payload, dict) else None
        if self._acp_spec is None or not isinstance(spec, acp.AgentSpec) \
                or spec.id != self._acp_spec.id:
            return
        options = payload.get("options")
        self._acp_config_options = [option for option in options if isinstance(option, dict)] \
            if isinstance(options, list) else []
        self._refresh_acp_model_box()

    def _refresh_acp_model_box(self) -> None:
        self._fill_acp_model_box()
        if getattr(self, "model_frame", None) is not None:
            self.model_frame.update_idletasks()
            self._place_selectors()

    def _fill_acp_model_box(self) -> None:
        """Список моделей работающего агента: скрыт для провайдера, подпись, если моделей агент не дал."""
        box = getattr(self, "acp_model_box", None)
        if box is None:
            return
        self._refresh_acp_effort_box()
        if self._acp_spec is None:
            box.grid_remove()
            self.acp_model_note.grid_remove()
            self._acp_model_name = ""
            return
        option = self._acp_model_option()
        choices = acp_ui.model_values(option)
        if not choices:
            box.grid_remove()
            self.acp_model_note.configure(text="модель выбирает агент")
            self.acp_model_note.grid()
            if not self._acp_model_name:
                self._acp_model_name = acp_ui.load_saved_model(self.ctx, self._acp_spec.id)
            self._update_title()
            return
        self.acp_model_note.grid_remove()
        box.grid()
        self._acp_model_names = {}
        labels: list[str] = []
        for value, name in choices:
            label = name
            if label in self._acp_model_names and self._acp_model_names[label] != value:
                label = f"{name} ({value})"
            self._acp_model_names[label] = value
            labels.append(label)
        box.configure(values=labels)
        saved = acp_ui.load_saved_model(self.ctx, self._acp_spec.id)
        values = {value for value, _name in choices}
        current = saved if saved in values else str(option.get("currentValue") or "")
        selected = next((label for label, value in self._acp_model_names.items() if value == current),
                        labels[0])
        self._acp_model_var.set(selected)
        self._acp_model_name = selected
        self._update_title()

    def _api_effort_key(self) -> str:
        return "api:" + (self._provider.name if self._provider is not None else "")

    def _api_effort_choices(self) -> list[tuple[str, str]]:
        """Глубина размышлений API-провайдера: только если пресет и модель её принимают (иначе выбор не показываем)."""
        if self._acp_spec is not None or self._provider is None:
            return []
        spec = providers.effort_spec(self._provider, self._model or self._provider.model)
        if not spec:
            return []
        return [(level, providers.EFFORT_NAMES.get(level, level)) for level in spec["levels"]]

    def _refresh_acp_effort_box(self) -> None:
        """Список «глубины» под полем: у агента ACP, если он её дал; у API-провайдера, если пресет её принимает."""
        box = getattr(self, "acp_effort_box", None)
        if box is None:
            return
        option = None
        if self._acp_spec is not None:
            for candidate in self._acp_config_options:
                if isinstance(candidate, dict) and candidate.get("category") == "thought_level":
                    option = candidate
                    break
            choices = acp_ui.effort_values(option)
            agent_id = self._acp_spec.id
        else:
            choices = self._api_effort_choices()
            agent_id = self._api_effort_key()
        if not choices:
            box.grid_remove()
            return
        box.grid()
        self._acp_effort_names = {}
        labels: list[str] = []
        for value, name in choices:
            label = name if name not in self._acp_effort_names else f"{name} ({value})"
            self._acp_effort_names[label] = value
            labels.append(label)
        box.configure(values=labels)
        saved = acp_ui.load_saved_effort(self.ctx, agent_id)
        values = {value for value, _name in choices}
        default = str(option.get("currentValue") or "") if option else ("medium" if "medium" in values else "")
        current = saved if saved in values else default
        selected = next((label for label, value in self._acp_effort_names.items() if value == current),
                        labels[0])
        self._acp_effort_var.set(selected)

    def _saved_api_effort(self) -> str:
        """Выбранная глубина для API-провайдера ("" — не передавать)."""
        values = {value for value, _name in self._api_effort_choices()}
        saved = acp_ui.load_saved_effort(self.ctx, self._api_effort_key()) if values else ""
        return saved if saved in values else ""

    def _on_acp_effort_selected(self, _event=None) -> None:
        """Выбор глубины запоминается: агент получит её при следующем запуске (как и модель), API — со следующим вопросом."""
        label = self._acp_effort_var.get()
        value = self._acp_effort_names.get(label)
        if value is None:
            return
        agent_id = self._acp_spec.id if self._acp_spec is not None else self._api_effort_key()
        try:
            acp_ui.save_effort(self.ctx, agent_id, value)
        except Exception as exc:  # noqa: BLE001 - настройка не критична
            self.log(f"Глубина размышлений не сохранена: {exc}", tag="error")
            return
        if self._acp_spec is None:
            self.set_status(f"Глубина размышлений: {label}")
        else:
            self.set_status(f"{self._acp_spec.title} · глубина «{label}»: применится при следующем запуске агента")

    def _on_acp_model_selected(self, _event=None) -> None:
        """Выбор запоминается; агент получит его при следующем запуске (session/new)."""
        if self._acp_spec is None:
            return
        label = self._acp_model_var.get()
        value = self._acp_model_names.get(label)
        if value is None:
            return
        self._acp_model_name = label
        try:
            acp_ui.save_model(self.ctx, self._acp_spec.id, value)
        except Exception as exc:  # noqa: BLE001 - настройка не критична
            self.log(f"Модель не сохранена: {exc}", tag="error")
        self._update_title()
        self.set_status(f"{self._acp_spec.title} · {label}: применится при следующем запуске агента")

    def _select_acp(self, spec: acp.AgentSpec) -> None:
        """Выбран Claude Code, Codex или Antigravity: провайдер и расход токенов не нужны (вход в самом агенте)."""
        changed = self._acp_spec is None or self._acp_spec.id != spec.id
        if self._acp_spec is not None and self._acp_spec.id != spec.id:
            self.acp.close_session_only()
        if changed:
            self._acp_config_options = []
            self._acp_model_name = ""
        self._acp_spec = spec
        self._provider = None
        self._model = ""
        self._remember_acp(spec.id)
        if self.conversation is not None and not self.conversation.messages and not self._running:
            self._show_welcome()                 # был «Подключите ИИ»: теперь обычное приветствие
        if self.conversation is not None:
            self.conversation.provider = "acp:" + spec.id
            self.conversation.model = ""
        self._refresh_acp_model_box()
        self._apply_layout(self.root.winfo_width())

    def select_acp(self, spec: acp.AgentSpec) -> None:
        """Выбрать агента ACP из окна «По подписке» (тот же путь, что выбор в списке моделей)."""
        account_ui.set_hidden(self.ctx, spec.id, False)
        self._select_acp(spec)
        self._refresh_models()
        self._model_var.set(label_of(spec))
        self._refresh_acp_model_box()
        self._update_title()
        self.set_status(f"{spec.title}: пишите в чат")

    def _remember_acp(self, agent_id: str) -> None:
        try:
            self.ctx.settings.set("acp_agent", agent_id)
        except Exception:  # noqa: BLE001 - настройка не критична
            pass

    def forget_acp(self, spec: acp.AgentSpec) -> None:
        """«Убрать из MKGA» (A15): агент остаётся установленным и с входом, но пропадает из списка над чатом."""
        account_ui.set_hidden(self.ctx, spec.id, True)
        if self._acp_spec is not None and self._acp_spec.id == spec.id:
            self.acp.close_session_only()
            self._acp_spec = None
            self._remember_acp("")
        self.on_providers_changed()

    def provider_removed(self, name: str) -> None:
        """Подключение удалено в «Подключить ИИ» (A15): модель пропадает из списка, открытые диалоги остаются."""
        if self._provider is not None and self._provider.name == name:
            self._provider = None
            self._model = ""
        self.on_providers_changed()

    def manage_agent_folders(self) -> None:
        """Папки, где агент работает без вопросов, и отзыв разрешений (A22)."""
        from . import folder_ui

        folder_ui.manage_folders(self)

    def reset_agent_permissions(self) -> None:
        """Меню: «Сбросить разрешения агента» (A14), через сессию отката."""
        if self._running:
            self.set_status("Дождитесь ответа агента или нажмите «Стоп»")
            return
        text = account_ui.reset_permissions(self)
        if text:
            self.set_status(text)

    def on_providers_changed(self) -> None:
        self._refresh_models()
        self._update_usage()
        if self.conversation is not None and not self.conversation.messages and not self._running:
            self._show_start_screen()             # пустой диалог: убрать «Подключите ИИ», если уже подключено

    # ------------------------------------------------------------------ разговоры

    def new_conversation(self) -> None:
        if self._running:
            return
        provider = self._provider
        self.acp.close_session_only()
        try:
            self.conversation = self.history.new(
                provider=provider.name if provider else "",
                model=(self._model if provider else ""))
        except Exception:  # noqa: BLE001 - история не должна мешать новому диалогу
            self.conversation = ai_history.Conversation()
        self.render.clear()
        self._steps = 0
        self._limits = None
        self._knowledge_warned = False
        self.knowledge.reset_task()
        self._update_title()
        self._update_usage()
        self._show_start_screen()
        try:
            selection = self.tree.selection()
            if selection:
                self.tree.selection_remove(*selection)
        except tk.TclError:
            pass

    def _ready(self) -> bool:
        """Есть, с кем говорить: выбран агент ACP или подключён провайдер."""
        return bool(self._acp_spec is not None or self.config.providers)

    def _show_welcome(self) -> None:
        """Пустой диалог: стартовый экран (примеры или кнопка «Подключить ИИ»)."""
        self._show_start_screen()

    def open_conversation(self, conv_id: str) -> None:
        if self._running:
            messagebox.showinfo("ИИ-агент",
                                "Агент ещё работает. Дождитесь ответа или нажмите «Стоп».",
                                parent=self.root)
            return
        try:
            conversation = self.history.load(conv_id)
        except ai_history.HistoryError as exc:
            self.set_status(str(exc))
            return
        self.conversation = conversation
        self.acp.close_session_only()
        self._steps = 0
        self._limits = None
        self.render.clear()
        if conversation.messages or conversation.plan:
            self._hide_start_screen()
            self.render.render_conversation(conversation.messages)
            if conversation.plan:
                self.render.add_plan(conversation.plan)
        else:
            self._show_start_screen()
        self._update_title()
        self._update_usage()

    def _refresh_list(self) -> None:
        try:
            self.tree.delete(*self.tree.get_children(""))
        except tk.TclError:
            return
        try:
            items = self.history.list()
        except Exception as exc:  # noqa: BLE001
            self.log(f"История недоступна: {exc}", tag="error")
            return
        current = self.conversation.id if self.conversation is not None else ""
        for info in items:
            try:
                self.tree.insert("", "end", iid=info.id,
                                 text=_shorten(info.title or "Без названия", 40))
            except tk.TclError:
                continue
            if info.id == current:
                try:
                    self.tree.selection_set(info.id)
                    self.tree.see(info.id)
                except tk.TclError:
                    pass

    def _on_tree_select(self, _event=None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        conv_id = selection[0]
        if self.conversation is not None and conv_id == self.conversation.id:
            return
        self.open_conversation(conv_id)

    def _on_tree_menu(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if not row:
            return
        try:
            self.tree.selection_set(row)
        except tk.TclError:
            return
        menu = PopupMenu(self.root, self.theme)
        menu.add_command(label="Переименовать", command=lambda: self._rename(row))
        menu.add_command(label="Удалить", command=lambda: self._delete(row))
        menu.popup(event.x_root, event.y_root)

    def _title_of(self, conv_id: str) -> str:
        try:
            for info in self.history.list():
                if info.id == conv_id:
                    return info.title or ""
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _rename(self, conv_id: str) -> None:
        if not conv_id:
            return
        title = simpledialog.askstring("Переименовать", "Название разговора:",
                                       initialvalue=self._title_of(conv_id), parent=self.root)
        if not title:
            return
        try:
            self.history.set_title(conv_id, title)
        except ai_history.HistoryError as exc:
            self.set_status(str(exc))
            return
        if self.conversation is not None and self.conversation.id == conv_id:
            self.conversation.title = " ".join(title.split())[:120]
            self._update_title()
        self._refresh_list()

    def _delete(self, conv_id: str) -> None:
        if not conv_id:
            return
        if not messagebox.askyesno("Удалить разговор",
                                   "Удалить разговор? Файл будет перемещён в корзину.",
                                   parent=self.root):
            return
        try:
            self.history.delete(conv_id)
        except Exception as exc:  # noqa: BLE001
            self.set_status(f"Не удалось удалить: {exc}")
            return
        if self.conversation is not None and self.conversation.id == conv_id:
            self.new_conversation()
        self._refresh_list()

    def _update_title(self) -> None:
        if self.conversation is None:
            base = "Новый диалог"
        else:
            base = self.conversation.title or "Новый диалог"
        title = base
        if self._wide is False:
            width = self.root.winfo_width()
            if width <= 1:
                width = self.theme.px(400)
            chars = max(10, int((width - self.theme.px(90)) / max(1, self.theme.px(8))))
            title = _shorten(base, chars)
        model = self._current_acp_model_name()
        if model:
            title = f"{title} · {model}"
        try:
            self.title_var.set(title)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ ввод

    def _input_text(self) -> str:
        try:
            raw = self.input.get("1.0", "end-1c")
        except tk.TclError:
            return ""
        if raw.startswith(PLACEHOLDER):
            raw = raw[len(PLACEHOLDER):]
        return raw

    def _show_placeholder(self) -> None:
        try:
            if self.root.focus_get() is self.input:
                return
            if self.input.get("1.0", "end-1c").strip():
                return
            self.input.delete("1.0", "end")
            self.input.insert("1.0", PLACEHOLDER, ("placeholder",))
            self.input.tag_configure("placeholder", foreground=self.theme.palette.muted)
            self._placeholder_on = True
        except (tk.TclError, KeyError):
            pass
        self._update_send_state()

    def _clear_input(self) -> None:
        try:
            self.input.delete("1.0", "end")
        except tk.TclError:
            pass
        self._placeholder_on = False

    def _on_input_keypress(self, _event=None) -> None:
        if self._placeholder_on:
            self._clear_input()

    def _on_input_key(self, event=None) -> None:
        self._update_send_state()
        if event is not None and event.keysym in ("Return", "Shift_L", "Shift_R"):
            return
        self._autosize_input()

    def _on_input_focus_in(self, _event=None) -> None:
        if self._placeholder_on:
            self._clear_input()
        self._update_send_state()

    def _on_input_focus_out(self, _event=None) -> None:
        try:
            if not self.input.get("1.0", "end-1c").strip():
                self._show_placeholder()
        except tk.TclError:
            pass
        self._update_send_state()

    def _on_return(self, event):
        if event.state & 0x0001:  # Shift: новая строка
            return None
        self._on_send()
        return "break"

    def _on_shift_return(self, _event=None):
        return None

    def _autosize_input(self) -> None:
        try:
            result = self.input.count("1.0", "end-1c", "displaylines", return_ints=True)
        except (tk.TclError, TypeError):
            return
        if isinstance(result, (tuple, list)):
            lines = int(result[0]) if result else 1
        elif result is None:
            lines = 1
        else:
            lines = int(result)
        lines = max(3, min(8, lines))
        try:
            if int(self.input.cget("height")) != lines:
                self.input.configure(height=lines)
        except (tk.TclError, ValueError):
            pass

    def _on_attachments_change(self) -> None:
        self._update_send_state()
        self._refit_input()

    def _refit_input(self) -> None:
        """Содержимое строки запроса стало выше или ниже: пересчитать границу «переписка / ввод»."""
        try:
            self.input_card.update_idletasks()
            self.chat_split.refresh_request()
        except (tk.TclError, AttributeError):
            pass

    def _update_send_state(self) -> None:
        self._update_hint()
        try:
            if self._running:
                self.send_btn.configure(text="Стоп", state="normal")
            else:
                has = bool(self._input_text().strip()) or bool(self.attachments.items)
                self.send_btn.configure(text="Отправить",
                                        state="normal" if has else "disabled")
        except tk.TclError:
            pass

    def _set_running(self, running: bool) -> None:
        self._running = bool(running)
        if running:
            self._steps = 0
            self._limits = None
        self._update_send_state()
        self._update_usage()

    # ------------------------------------------------------------------ отправка

    def _on_send(self) -> None:
        if self._running:
            self._cancel.set()
            self.set_status("Останавливаю…")
            return
        text = self._input_text().strip()
        if not text and not self.attachments.items:
            return
        if self._acp_spec is not None:
            self._send_acp(self._acp_spec, text)
            return
        provider = self._provider
        if provider is None:
            self.set_status("Сначала подключите ИИ")
            self.open_connect()
            return
        if not self._consent_ok(provider):
            return
        key = None
        try:
            key = self.keys.get(provider.name)
        except credentials.KeyStoreError as exc:
            self.render.add_error(str(exc), "auth")
            return
        if not key and self._needs_key(provider):
            self.render.add_system(
                f"Для «{provider.name}» не сохранён ключ. Откройте «Провайдеры…».")
            self.set_status("Нужен ключ API")
            self.open_providers()
            return
        try:
            client = self.client_factory(provider, key)
        except Exception as exc:  # noqa: BLE001 - ошибка клиента показывается в переписке
            self.render.add_error(str(exc), getattr(exc, "kind", "other"))
            return
        try:
            client.effort = self._saved_api_effort()
        except Exception:  # noqa: BLE001 - глубина не критична, подставной клиент может не принимать атрибут
            pass
        caps = ai_attachments.model_caps(provider, self._model or provider.model)
        if (ai_config.needs_consent(provider) and not getattr(self, "_knowledge_warned", False)
                and company.cloud_warning()):
            if not self.knowledge.confirm_cloud():
                self.set_status("Отправка отменена: знания предприятия")
                return
            self._knowledge_warned = True
        if self.attachments.items:
            lines = ai_attachments.send_warnings(self.attachments.items, caps, self._model or provider.model)
            if lines and not self._confirm_attachments(lines):
                self.set_status("Отправка отменена, вложения остались")
                return
        blocks = self._store_attachments()
        if blocks is None:
            return

        self._clear_input()
        message = ai_attachments.user_message(text, blocks)
        self._hide_start_screen()
        self.render.add_user(text, attachments=blocks, message=message)
        self.render.scroll_to_end()
        self.conversation.messages.append(message)
        self.conversation.provider = provider.name
        self.conversation.model = self._model or provider.model
        self._steps = 0
        self._limits = None
        self._cancel = threading.Event()
        cancel = self._cancel
        self._set_running(True)
        self._turn_error = self._turn_cancelled = False

        messages = list(self.conversation.messages)
        model = self.conversation.model
        tools = self._get_tools()
        try:
            runner = self._build_runner()
        except Exception as exc:  # noqa: BLE001
            self.render.add_error(f"Инструменты недоступны: {exc}", "other")
            self._set_running(False)
            return

        read_attachment = getattr(self.history, "read_attachment", None)

        def _knowledge_block() -> str:
            block = company.prompt_block()
            return "\n\n" + block if block else ""

        def work() -> None:
            nonlocal messages
            try:
                if read_attachment is not None:     # копии вложений -> картинки, PDF и текст для модели
                    messages = ai_attachments.expand_for_model(messages, read_attachment, caps)
                agent = chat_mod.Agent(client, tools, runner, model=model or None,
                                       system=chat_mod.SYSTEM_PROMPT + _knowledge_block())
                added = agent.run(messages,
                                  on_event=lambda event: self.post("agent", event),
                                  cancel=cancel)
            except Exception as exc:  # noqa: BLE001 - окно не должно падать из-за агента
                self.post("agent", {"type": "error", "message": str(exc), "kind": "other"})
                self.post("agent", {"type": "done"})
                added = []
            self.post("agent_finished", added)

        threading.Thread(target=work, daemon=True, name="mkga-agent").start()

    def _send_acp(self, spec: acp.AgentSpec, text: str) -> None:
        """Ход Claude Code / Codex / Antigravity по ACP: агент свой, MKGA только показывает переписку."""
        blocks = self._store_attachments()
        if blocks is None:
            return
        self._clear_input()
        message = ai_attachments.user_message(text, blocks)
        self._hide_start_screen()
        self.render.add_user(text, attachments=blocks, message=message)
        self.render.scroll_to_end()
        history = list(self.conversation.messages)
        self.conversation.messages.append(message)
        self.conversation.provider = "acp:" + spec.id
        self.conversation.model = ""
        conv_id = self.conversation.id
        self._cancel = threading.Event()
        cancel = self._cancel
        self._set_running(True)
        self._turn_error = self._turn_cancelled = False
        self.acp.problem_shown = False
        model = self._current_acp_model_name()
        self.set_status(f"{spec.title}{' · ' + model if model else ''} работает…")
        bridge = self.acp

        def work() -> None:
            try:
                added = bridge.turn(spec, conv_id, history, text, cancel, attachments=blocks)
            except Exception as exc:  # noqa: BLE001 - окно не должно падать из-за агента
                self.post("agent", {"type": "error", "message": str(exc), "kind": "other"})
                self.post("agent", {"type": "done"})
                added = []
            self.post("agent_finished", added)

        threading.Thread(target=work, daemon=True, name="mkga-acp").start()

    def _store_attachments(self) -> list[dict] | None:
        """Копии вложений в папку диалога (A17). None: не удалось, вложения остаются в полосе, ничего не отправлено."""
        items = list(self.attachments.items)
        if not items:
            return []
        blocks: list[dict] = []
        for item in items:
            try:
                file = self.history.add_attachment(self.conversation.id, item.name, item.data)
            except (ai_history.HistoryError, AttributeError) as exc:
                self.render.add_error(f"Вложение «{item.name}» не сохранено: {exc}", "other")
                self.set_status("Вложения не сохранены, сообщение не отправлено")
                return None
            blocks.append(item.block(file))
        self.attachments.take()
        return blocks

    def _confirm_attachments(self, lines: list[str]) -> bool:
        """Честное предупреждение до отправки: что модель не примет. True: отправить (без того, что не примет)."""
        try:
            return bool(messagebox.askyesno(
                "ИИ-агент: вложения", "\n\n".join(lines) + "\n\nОтправить сообщение?", parent=self.root))
        except tk.TclError:
            return False

    def copy_text(self, text: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.set_status("Скопировано")
        except tk.TclError:
            pass

    def render_note(self, text: str) -> None:
        # Системная строка не должна исчезнуть при следующем flush_stream (A22: авто-разрешение чтения).
        if self._acp_spec is not None:
            self.render.flush_stream()
        self.render.add_system(str(text or ""))

    # ------------------------------------------------------------------ уведомления (A21)

    def open_jobs(self) -> None:
        """Окно «Фоновые задания» (A36)."""
        existing = getattr(self, "_jobs_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.lift()
                return
        except tk.TclError:
            pass
        self._jobs_dialog = jobs_ui.JobsDialog(self.root, self.theme)

    def _watch_jobs(self) -> None:
        """Раз в несколько секунд: закончившееся фоновое задание даёт уведомление (A21) и пометку на диске."""
        try:
            from mkga import jobs
            store = jobs.JobStore()
            for job in jobs.unnotified_final(store):
                store.mark_notified(job.id)
                self.notify_event("job", jobs.summary_line(job))
        except Exception:  # noqa: BLE001 - слежение не должно мешать окну
            pass
        try:
            self.root.after(3000, self._watch_jobs)
        except tk.TclError:
            pass

    def notify_event(self, kind, detail="") -> None:
        """Уведомить о событии, если окно не активно и настройка это разрешает."""
        if not should_notify(kind, self.notify_settings, self.notifier.is_active()):
            return
        title, text = message_for(kind, detail)
        self.notifier.sound = self.notify_settings.sound
        self.notifier.notify(title, text, self._reveal_from_notification)

    def _reveal_from_notification(self) -> None:
        """Щелчок по уведомлению: поднять окно и показать карточку разрешения или конец ответа."""
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            return
        for card in reversed(getattr(self.acp, "_cards", [])):
            if not getattr(card, "done", True):
                self.render.scroll_to_card(card)
                return
        self.render.scroll_to_end()

    def _set_notify_option(self, field, value) -> None:
        setattr(self.notify_settings, field, bool(value))
        self.notifier.sound = self.notify_settings.sound
        try:
            self.ctx.settings.set("notify", self.notify_settings.to_dict())
        except Exception as exc:  # noqa: BLE001
            self.log(f"Настройки уведомлений не сохранены: {exc}", tag="error")

    # ------------------------------------------------------------------ открытие созданного (A23)

    def _path_link_dirs(self) -> list:
        """Папки, в которых путь к документу в ответе агента становится ссылкой."""
        folders = []
        project = getattr(self, "project_dir", None)
        if project:
            folders.append(project)
        try:
            from mkga.mcp.tools import default_output_dir
            folders.append(default_output_dir())
        except Exception:  # noqa: BLE001 - без MCP остаётся рабочая папка агента
            pass
        if self._acp_spec is not None:
            folders.append(acp_ui.work_dir(self._acp_spec))
        return folders

    def open_created_path(self, path) -> None:
        """Открыть созданный документ в КОМПАС: COM вызывается только в рабочем потоке окна."""
        def work():
            try:
                message = result_card_mod.open_in_kompas(self.ctx.kompas(), path)
            except Exception as exc:  # noqa: BLE001 - сообщение показывается в переписке
                message = f"Не удалось открыть в КОМПАС: {exc}"
            finally:
                # подключение принадлежит потоку ComWorker: не оставлять его в ctx для других потоков окна
                self.ctx.reset_kompas()
            self.post("acp_note", message)

        self._worker().submit(work)

    def _consent_ok(self, provider) -> bool:
        if not ai_config.needs_consent(provider):
            return True
        address = ai_config.consent_address(provider)
        state = ai_config.consent_state(address)
        if state is None:
            try:
                allowed = ask_consent(self.root, provider, self._preset(provider))
            except Exception:  # noqa: BLE001 - не показали окно, значит не разрешаем
                allowed = False
            try:
                ai_config.set_consent(address, allowed)
            except ai_config.ConfigError as exc:
                self.log(f"Согласие не сохранено: {exc}", tag="error")
            state = allowed
        if state:
            return True
        self.render.add_system(
            "Отправка этому провайдеру запрещена (Провайдеры… чтобы изменить)")
        return False

    def _preset(self, provider) -> dict | None:
        preset_id = getattr(provider, "preset", "") or ""
        if not preset_id:
            return None
        try:
            for preset in ai_config.load_presets():
                if preset.get("id") == preset_id:
                    return preset
        except ai_config.ConfigError:
            return None
        return None

    def _preset_has_account(self, provider) -> bool:
        """Умеет ли провайдер отдавать баланс (поле account в описании пресета)."""
        preset = self._preset(provider)
        return bool(preset is not None and preset.get("account") is not None)

    def _needs_key(self, provider) -> bool:
        preset = self._preset(provider)
        if preset is not None:
            return bool(preset.get("needs_key"))
        return not ai_config.is_local(provider.base_url)

    # ------------------------------------------------------------------ инструменты

    def _get_tools(self):
        if self._tools_cache is not None:
            return self._tools_cache
        try:
            from mkga.mcp.tools import all_tools, window_tools
            self._tools_cache = list(all_tools()) + list(window_tools())
        except Exception as exc:  # noqa: BLE001 - без инструментов чат тоже работает
            self.log(f"Инструменты недоступны: {exc}", tag="error")
            self._tools_cache = []
        return self._tools_cache

    def _kompas_getter(self):
        holder: dict = {}

        def get():
            if "value" not in holder:
                connect = getattr(self.ctx, "connect", None)
                if connect is not None:
                    holder["value"] = connect()
                else:
                    from mkga.core.kompas import connect as kompas_connect
                    holder["value"] = kompas_connect()
            return holder["value"]

        return get

    def _tool_env(self):
        from mkga.mcp import confirm
        from mkga.mcp import tools as tools_module

        kwargs = {
            "source": "chat",
            "confirm": confirm.request_confirmation,
            "kompas": self._kompas_getter(),
        }
        env_class = tools_module.ToolEnv
        try:
            return env_class(**kwargs)
        except TypeError:
            import dataclasses

            if dataclasses.is_dataclass(env_class):
                names = {field.name for field in dataclasses.fields(env_class)}
                return env_class(**{key: value for key, value in kwargs.items() if key in names})
            raise

    def _worker(self):
        if self._com_worker is not None:
            return self._com_worker
        try:
            from mkga.mcp.worker import ComWorker
            self._com_worker = ComWorker()
        except Exception as exc:  # noqa: BLE001 - COM доступен только в Windows
            self.log(f"Рабочий поток КОМПАСа недоступен: {exc}", tag="muted")
            self._com_worker = _DirectWorker()
        return self._com_worker

    def _build_runner(self):
        env = None
        try:
            env = self._tool_env()
        except Exception as exc:  # noqa: BLE001
            self.log(f"Окружение инструментов: {exc}", tag="error")
        if os.name != "nt" or self._tools_custom:
            tools = self._get_tools()

            def run_direct(name: str, arguments: dict):
                return chat_mod.call_tool(env, tools, name, arguments)

            return run_direct
        return chat_mod.tool_runner(env, self._get_tools(), self._worker())

    def _shutdown_worker(self) -> None:
        worker, self._com_worker = self._com_worker, None
        if worker is None:
            return
        try:
            worker.shutdown()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ события агента

    def _on_log(self, text: str, tag: str = "") -> None:
        if tag == "error":
            self.render.add_error(humanize(str(text)), "other")

    def _store_plan(self, entries) -> None:
        """Запомнить последний план в разговоре (A24): при открытии диалога он виден."""
        if self.conversation is not None:
            self.conversation.plan = [dict(entry) for entry in entries]

    def _apply_plan_arguments(self, arguments) -> None:
        """Инструмент plan_update (свой чат): список шагов -> тот же блок плана, что у ACP."""
        steps = arguments.get("steps") if isinstance(arguments, dict) else None
        entries = []
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict) or not str(step.get("content") or "").strip():
                    continue
                entries.append({"content": str(step["content"]).strip(),
                                "status": step.get("status") or "pending",
                                "priority": ""})
        self._store_plan(entries)
        self.render.add_plan(entries)

    def _on_agent_event(self, event: dict) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if self._acp_spec is not None and kind not in ("text", "thought", "usage", "step", "done", "mode"):
            # агент ACP перемежает текст с инструментами: пришедший текст оформляем до следующей строки
            self.render.flush_stream()
            if kind == "assistant":
                return
        if kind == "text":
            self.render.append_delta(str(event.get("delta") or ""))
        elif kind == "assistant":
            self.render.finish_assistant(event.get("message") or {})
        elif kind == "tool_start":
            name = str(event.get("name") or "")
            if name == "plan_update":
                self._apply_plan_arguments(event.get("arguments") or {})
            else:
                self.render.add_tool_start(str(event.get("id") or ""), name,
                                           event.get("arguments") or {})
        elif kind == "tool_result":
            name = str(event.get("name") or "")
            if name != "plan_update":
                self.render.add_tool_result(str(event.get("id") or ""), name,
                                            bool(event.get("is_error")),
                                            event.get("message") or {})
        elif kind == "usage":
            usage = event.get("usage")
            if usage is not None and self.conversation is not None:
                self.conversation.usage.add(usage)
                self.conversation.last_input_tokens = usage.input_tokens
            self._limits = event.get("limits")
            self._update_usage()
        elif kind == "step":
            self._steps = int(event.get("n") or 0)
            self._update_usage()
        elif kind == "error":
            self._turn_error = True
            self.notify_event("error", str(event.get("message") or "неизвестная ошибка"))
            self.render.add_error(str(event.get("message") or "неизвестная ошибка"),
                                  str(event.get("kind") or "other"))
        elif kind == "limit":
            # у своего цикла текст «достигнут предел шагов» приходит обычным ответом модели — второй раз в
            # переписке его не пишем; агент ACP присылает только событие
            self.set_status(str(event.get("message") or ""))
            if self._acp_spec is not None:
                self.render.add_system(str(event.get("message") or ""))
        elif kind == "cancelled":
            self._turn_cancelled = True
            self.acp.finish_cards("Отменено")
            self.render.add_system("Остановлено")
        elif kind == "thought":
            self.set_status("Агент думает…")
        elif kind == "plan":
            entries = [entry for entry in (event.get("entries") or []) if isinstance(entry, dict)]
            self._store_plan(entries)
            self.render.add_plan(entries)
        elif kind == "blocked":
            self.render.add_system(str(event.get("message") or "Вызов агента отклонён"))
        elif kind == "refusal":
            self.render.add_system(str(event.get("message") or "Агент отказался отвечать"))
        elif kind == "done":
            self.acp.finish_cards()

    def _on_agent_finished(self, added) -> None:
        if added and self.conversation is not None:
            self.conversation.messages.extend(added)
        if self.conversation is not None and not self.conversation.title:
            first = ""
            for message in self.conversation.messages:
                if isinstance(message, dict) and message.get("role") == "user":
                    first = msg_mod.message_text(message)
                    if first:
                        break
            title = ai_history.auto_title(first)
            if title:
                self.conversation.title = title
        self._set_running(False)
        if self._acp_spec is not None and not self.acp.problem_shown:
            model = self._current_acp_model_name()
            self.set_status(f"{self._acp_spec.title}{' · ' + model if model else ''}: готово")
        self._save_conversation()
        self._update_title()
        self._update_usage()
        if self._turn_error or self._turn_cancelled or (
                self._acp_spec is not None and self.acp.problem_shown):
            return
        last = ""
        for message in reversed(self.conversation.messages if self.conversation else []):
            if isinstance(message, dict) and message.get("role") == "assistant":
                last = msg_mod.message_text(message)
                break
        self.notify_event("question" if looks_like_question(last) else "finished", last)

    def _save_conversation(self) -> None:
        if self.conversation is None:
            return
        try:
            self.history.save(self.conversation)
        except ai_history.HistoryError as exc:
            self.set_status(f"Не удалось сохранить разговор: {exc}")
            self.render.add_system(f"Не удалось сохранить разговор: {exc}")
        self._refresh_list()

    # ------------------------------------------------------------------ расход и счёт

    def _update_usage(self) -> None:
        conversation = self.conversation
        usage = msg_mod.Usage() if conversation is None else conversation.usage
        last = 0 if conversation is None else conversation.last_input_tokens
        provider = self._provider
        window = getattr(provider, "context_window", None) if provider else None
        percent = 0
        if window:
            percent = max(0, min(100, int(round(last * 100.0 / window))))
        try:
            self.ctx_bar.configure(value=percent)
        except tk.TclError:
            pass
        if window:
            ctx_text = f"{_fmt(last)} из {_fmt(window)} токенов ({percent}%)"
        elif last:
            ctx_text = f"{_fmt(last)} токенов (окно контекста неизвестно)"
        else:
            ctx_text = "Контекст: нет данных"
        dialog_text = (f"За диалог: вход {_fmt(usage.input_tokens)}, "
                       f"выход {_fmt(usage.output_tokens)}")
        cost = _cost(provider, usage)
        cost_text = f"Стоимость ≈ {cost:.4f}" if cost is not None else ""
        limits_text = self._limits_text(self._limits)
        for var, text in ((self._ctx_var, ctx_text), (self._dialog_var, dialog_text),
                          (self._cost_var, cost_text), (self._limits_var, limits_text),
                          (self._steps_var, f"Шагов в ответе: {self._steps}")):
            try:
                var.set(text)
            except tk.TclError:
                pass
        bits: list[str] = []
        narrow_header = 1 < self.root.winfo_width() < self.theme.px(460)
        if window and not narrow_header:
            bits.append(f"Контекст {percent}%")
        if usage.total:
            bits.append(f"{_fmt(usage.total)} ток.")
        if cost is not None:
            bits.append(f"{cost:.3f}")
        try:
            self._usage_var.set(" · ".join(bits))
        except tk.TclError:
            pass
        self._update_account_row()

    def _update_account_row(self) -> None:
        """Строку баланса показываем только провайдеру с методом account()."""
        visible = bool(self._show_usage() and self._preset_has_account(self._provider))
        try:
            if visible:
                self.account_row.grid()
            else:
                self.account_row.grid_remove()
        except tk.TclError:
            pass

    @staticmethod
    def _limits_text(limits) -> str:
        """Строки лимитов провайдера; если их нет — короткое пояснение."""
        if limits is None:
            return ""
        parts = _limit_lines(limits)
        if not parts:
            # Limits.known() is False: провайдер лимиты не сообщает
            return "Лимиты: провайдер их не сообщает"
        return "\n".join(parts)

    def _refresh_account(self) -> None:
        provider = self._provider
        if provider is None:
            self._account_var.set("Выберите провайдера")
            return
        if not getattr(provider, "show_usage", True):
            return
        if not self._preset_has_account(provider):
            return
        self._account_var.set("Баланс: запрос…")
        try:
            key = self.keys.get(provider.name)
        except credentials.KeyStoreError:
            key = None
        factory = self.client_factory

        def work() -> None:
            try:
                client = factory(provider, key)
                info = client.account()
                text = info.text if info is not None else None
                self.post("account", text)
            except Exception as exc:  # noqa: BLE001
                self.post("account_error", str(exc))

        threading.Thread(target=work, daemon=True, name="mkga-account").start()

    def _on_account(self, text) -> None:
        self._account_var.set(text or "Баланс: нет данных")

    def _on_account_error(self, text: str) -> None:
        self._account_var.set(f"Баланс: {text}")

    # ------------------------------------------------------------------ меню и КОМПАС

    def check_kompas(self) -> None:
        """Проверить КОМПАС и показать точку связи, версию и активный документ в шапке (не блокируя окно)."""
        def probe(ctx) -> None:
            k = ctx.kompas()
            edition = "учебная" if k.is_study else "домашняя" if k.is_home else "полная"
            doc = k.active_document
            version = ".".join(map(str, k.version))
            selection_text = ""
            if doc is not None:
                try:
                    from mkga.core.selection import read_selection, summary
                    items = read_selection(k, doc)
                    if items:
                        selection_text = summary(items)
                except Exception:  # noqa: BLE001 - не 3D/нет выделения: строки нет
                    selection_text = ""
            self.post("kompas", f"●  КОМПАС-3D v{version} ({edition})", "ok", k.version)
            self.post("kompas_link", {"connected": True, "version": version, "edition": edition,
                                      "document": doc.Name if doc else "", "selection": selection_text})
            ctx.log(f"Активный документ: {doc.Name}" if doc else "Активного документа нет", tag="muted")

        def failed(ctx) -> None:
            try:
                probe(ctx)
            except Exception:
                self.post("kompas", "●  КОМПАС не подключён", "error", None)
                self.post("kompas_link", {"connected": False, "version": "", "edition": "",
                                          "document": ""})
                raise

        self.run_in_background(failed, "Проверка КОМПАСа")

    def _on_kompas_link(self, payload: dict) -> None:
        """Событие «kompas_link» из рабочего потока: точка связи и документ в шапке."""
        if not isinstance(payload, dict):
            return
        connected = bool(payload.get("connected"))
        self._kompas_connected = connected
        self._kompas_version = str(payload.get("version") or "")
        self._kompas_edition = str(payload.get("edition") or "")
        try:
            self.kompas_dot.configure(
                foreground=self.theme.palette.ok if connected else self.theme.palette.muted)
        except tk.TclError:
            pass
        self._doc_name = str(payload.get("document") or "")
        self._update_doc_label()
        selection = str(payload.get("selection") or "")
        try:
            if connected and selection:
                self.selection_var.set(selection)
                self.selection_label.grid()
            else:
                self.selection_var.set("")
                self.selection_label.grid_remove()
        except tk.TclError:
            pass
        self._refit_input()

    def _update_doc_label(self) -> None:
        """Имя активного документа в шапке, сокращённое под ширину (полное видно по клику на точку связи)."""
        try:
            width = self.status_row.winfo_width()
            if width <= 1:
                width = self.theme.px(600)
            taken = (self.kompas_dot.winfo_reqwidth() + self.refresh_btn.winfo_reqwidth()
                     + self.usage_label.winfo_reqwidth() + self.theme.px(30))
            chars = max(8, int((width - taken) / max(1, self.theme.px(8))))
            if self._doc_name:
                text = _shorten(self._doc_name, chars)
            else:
                text = "—" if self._kompas_connected else "КОМПАС не подключён"
            self.doc_var.set(text)
        except tk.TclError:
            pass

    def _agent_state_text(self) -> str:
        if self._acp_spec is not None:
            return f"Агент: {self._acp_spec.title}"
        if self._provider is not None:
            model = self._model or self._provider.model
            return f"Модель: {self._provider.name}" + (f" · {model}" if model else "")
        return "ИИ не подключён"

    def _show_kompas_menu(self, _event=None) -> None:
        """Клик по точке связи: версия КОМПАС, документ, состояние агента и «Переподключить»."""
        menu = PopupMenu(self.root, self.theme)
        if self._kompas_connected:
            menu.add_command(label=f"КОМПАС-3D v{self._kompas_version} ({self._kompas_edition})",
                             state="disabled")
        else:
            menu.add_command(label="КОМПАС не подключён", state="disabled")
        doc = self._doc_name
        menu.add_command(label=f"Документ: {doc}" if doc else "Активного документа нет",
                         state="disabled")
        menu.add_separator()
        menu.add_command(label=self._agent_state_text(), state="disabled")
        menu.add_separator()
        menu.add_command(label="Переподключить", command=self.check_kompas)
        self._popup_under(menu, self.kompas_dot)

    def _fill_input(self, text: str) -> None:
        self._clear_input()
        try:
            self.input.insert("1.0", text)
        except tk.TclError:
            pass
        self._update_send_state()

    def _send_text(self, text: str) -> None:
        """Отправить текст, как если бы его набрали в строке (для «Повторить» и примеров-отправок)."""
        if self._running:
            return
        self._fill_input(text)
        self._on_send()

    def _last_user_text(self) -> str:
        for message in reversed(self.conversation.messages if self.conversation else []):
            if isinstance(message, dict) and message.get("role") == "user":
                return msg_mod.message_text(message).strip()
        return ""

    def _message_action(self, message, action: str) -> None:
        """Действие над сообщением (A38): Копировать / Повторить / Изменить и отправить."""
        if not isinstance(message, dict):
            return
        text = msg_mod.message_text(message).strip()
        if action == "copy":
            if text:
                self.copy_text(text)
        elif action == "edit":
            self._fill_input(text)
            try:
                self.input.focus_set()
            except tk.TclError:
                pass
        elif action == "repeat":
            if message.get("role") == "user":
                self._send_text(text)
            else:
                last = self._last_user_text()
                if last:
                    self._send_text(last)

    def _show_menu(self) -> None:
        menu = PopupMenu(self.root, self.theme)
        menu.add_command(label="Новый диалог", command=self.new_conversation)
        history_menu = menu.submenu()
        try:
            items = self.history.list()[:15]
        except Exception:  # noqa: BLE001
            items = []
        if items:
            for info in items:
                history_menu.add_command(
                    label=_shorten(info.title or "Без названия", 50),
                    command=lambda conv_id=info.id: self.open_conversation(conv_id))
        else:
            history_menu.add_command(label="Пусто", state="disabled")
        menu.add_cascade(label="История…", menu=history_menu)
        menu.add_separator()
        menu.add_command(label="Подключить ИИ…", command=self.open_connect)
        menu.add_command(label="Фоновые задания…", command=self.open_jobs)
        menu.add_command(label="Сбросить разрешения агента…", command=self.reset_agent_permissions)
        menu.add_command(label="Папки агента…", command=self.manage_agent_folders)
        menu.add_command(label=self._beside_text(), command=self.place_beside)
        menu.add_command(label="Проверить КОМПАС", command=self.check_kompas)
        notify_menu = menu.submenu()
        self._notify_vars = {}
        for label, field in (("Разрешения", "permissions"), ("Вопросы", "questions"),
                             ("Конец ответа", "finished"), ("Ошибки", "errors"),
                             ("Звук", "sound")):
            var = tk.BooleanVar(value=getattr(self.notify_settings, field))
            self._notify_vars[field] = var
            notify_menu.add_checkbutton(
                label=label, variable=var,
                command=lambda f=field, v=var: self._set_notify_option(f, v.get()))
        menu.add_cascade(label="Уведомления", menu=notify_menu)
        self._popup_under(menu, self.hamburger)

    def open_connect(self, start: str | None = None) -> None:
        """Одно окно для всех способов подключить ИИ (подписка, ключ API, своя модель, окно приложения)."""
        ConnectDialog(self, start)

    def open_clients(self) -> None:
        """Подключить MKGA к Claude Desktop, Claude Code, Codex, Antigravity (без ключа API)."""
        ClientsDialog(self)

    def open_providers(self) -> None:
        dialog = ProvidersDialog(self, select=self._provider.name if self._provider else None)
        try:
            self.root.wait_window(dialog)
        except tk.TclError:
            pass
        self._refresh_models()
        self._refresh_list()
        self._update_usage()

    def place_beside(self) -> None:
        if os.name != "nt":
            message = "Доступно только в Windows"
            self.set_status(message)
            self.render.add_system("Разместить окно рядом с КОМПАС можно только в Windows")
            return
        t = self.theme
        width = self.root.winfo_width()
        screen = self.root.winfo_screenwidth()
        if not (t.px(340) <= width <= screen // 2):
            # окно сейчас широкое: берём запомненную ширину агента (логические px) или 460
            try:
                remembered = int(self.ctx.settings.get("dock_width", 460))
            except (TypeError, ValueError, AttributeError):
                remembered = 460
            width = t.px(min(max(remembered, 340), 900))
        try:
            handle = dock.tk_hwnd(self.root)
            error = dock.place_beside_kompas(handle, width, "right")
        except Exception as exc:  # noqa: BLE001 - текст ошибки показываем пользователю
            error = f"Не удалось расположить окна рядом: {exc}"
        if error:
            self.set_status(error)
            self.render.add_system(error)
            return
        try:
            self.ctx.settings.set("dock_width", round(width / max(t.px(100) / 100, 0.01)))   # в логических px
        except Exception:  # noqa: BLE001 - настройка не критична
            pass
        self.set_status("Окно размещено рядом с КОМПАС")

    # ------------------------------------------------------------------ закрытие

    def _on_close(self) -> None:
        if self._running:
            if not messagebox.askyesno("Закрыть окно",
                                       "Агент ещё работает. Остановить и закрыть?",
                                       parent=self.root):
                return
            self._cancel.set()
        self.close()

    # ------------------------------------------------------------------ контракт вкладки (TabMod)
    @property
    def widget(self):
        return self.page

    def state(self) -> dict:
        return {}

    def restore(self, state: dict) -> None:
        pass

    def close(self) -> bool:
        if self.embedded and (self._running or self._busy):      # вкладку не закрываем посреди ответа
            return False
        try:
            self._cancel.set()
        except Exception:  # noqa: BLE001
            pass
        self.voice.close()
        self._shutdown_worker()
        try:
            self.acp.close()
        except Exception:  # noqa: BLE001 - процесс агента мог уже завершиться
            pass
        try:
            self.notifier.close()
        except Exception:  # noqa: BLE001 - уведомления могли быть не созданы
            pass
        super().close()
        return True


def run_app(ctx) -> None:
    """Открыть окно агента (точка входа мода)."""
    window = AgentWindow(ctx)
    window.mainloop()

