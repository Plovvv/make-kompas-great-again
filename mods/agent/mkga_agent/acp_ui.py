"""Claude Code, Codex и Antigravity прямо в окне агента (ACP, `mkga.ai.acp`).

Человек выбирает в списке моделей «Claude Code · подписка», «Codex · подписка» или «Antigravity · подписка».
Окно запускает его собственный адаптер ACP (Claude Code и Codex ставят его командой npm) или нативный Antigravity
CLI (`agy acp`): MKGA ничего не скачивает. Вход выполняется в самом агенте, MKGA токенов не видит. Инструменты MKGA
агент получает MCP-сервером, запись файлов идёт через то же окно подтверждения.

Здесь только связка с окном: процесс агента живёт, пока открыт разговор (контекст хранит агент); ход идёт в фоновом
потоке, события приходят в окно через `window.post("agent", ...)`, а запрос разрешения превращается в карточку с
кнопками агента в переписке. Пока человек не ответил, ход стоит.
"""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Callable

from mkga.ai import acp
from mkga.ai import attachments as ai_attachments
from mkga.ai import cad_guard
from mkga.ai import paths as ai_paths
from mkga.ai import answer_style, folder_grant, permission_policy, permission_summary

__all__ = [
    "AcpBridge", "LABEL_SUFFIX", "MODEL_KEY_PREFIX", "label_of", "load_saved_model",
    "model_setting_key", "model_values", "save_model", "work_dir",
    "EFFORT_KEY_PREFIX", "EFFORT_NAMES", "effort_setting_key", "effort_values", "load_saved_effort", "save_effort",
]

LABEL_SUFFIX = " · подписка"

#: подписи кнопок разрешения по виду варианта ACP (если агент прислал пустое имя)
_KIND_LABEL = {
    "allow_once": "Разрешить",
    "allow_always": "Разрешать всегда",
    "reject_once": "Отклонить",
    "reject_always": "Запрещать всегда",
}


def label_of(spec: acp.AgentSpec) -> str:
    return spec.title + LABEL_SUFFIX


MODEL_KEY_PREFIX = "acp_model."


def model_setting_key(agent_id: str) -> str:
    """Ключ настройки выбранной модели агента ACP."""
    return MODEL_KEY_PREFIX + str(agent_id)


def load_saved_model(ctx, agent_id: str) -> str:
    """Сохранённая модель агента ("" если настройки нет или она не строка)."""
    try:
        value = ctx.settings.get(model_setting_key(agent_id), "")
    except Exception:  # noqa: BLE001 - настройка не критична
        return ""
    return str(value or "")


def save_model(ctx, agent_id: str, value: str) -> None:
    """Запомнить модель агента в настройках мода (применится при следующем запуске агента)."""
    ctx.settings.set(model_setting_key(agent_id), str(value or ""))


EFFORT_KEY_PREFIX = "acp_effort."

#: Русские подписи уровней «усилия» (категория ACP `thought_level`); неизвестные уровни показываются как есть.
EFFORT_NAMES = {
    "default": "по умолчанию", "low": "быстро", "medium": "средне", "high": "глубоко",
    "xhigh": "очень глубоко", "max": "максимум",
}


def effort_setting_key(agent_id: str) -> str:
    """Ключ настройки выбранного «усилия» (глубины размышлений) агента ACP."""
    return EFFORT_KEY_PREFIX + str(agent_id)


def load_saved_effort(ctx, agent_id: str) -> str:
    """Сохранённое «усилие» агента ("" если не выбрано: агент работает на своём уровне)."""
    try:
        value = ctx.settings.get(effort_setting_key(agent_id), "")
    except Exception:  # noqa: BLE001 - настройка не критична
        return ""
    return value if isinstance(value, str) else ""


def save_effort(ctx, agent_id: str, value: str) -> None:
    """Запомнить «усилие» агента (применится при следующем запуске агента)."""
    ctx.settings.set(effort_setting_key(agent_id), str(value or ""))


def effort_values(option: dict | None) -> list[tuple[str, str]]:
    """Варианты «усилия»: [(value, подпись)], подписи по-русски, где уровень известен."""
    values = []
    for value, name in model_values(option):
        russian = EFFORT_NAMES.get(value.lower())
        values.append((value, f"{russian} ({name})" if russian and name.lower() != russian else name))
    return values


def model_values(option: dict | None) -> list[tuple[str, str]]:
    """Варианты настройки модели: [(value, name)], включая варианты в группах."""
    if not isinstance(option, dict):
        return []
    values: list[tuple[str, str]] = []
    for item in acp.flatten_config_options(option.get("options")):
        value = item.get("value")
        if not isinstance(value, str) or not value:
            continue
        name = item.get("name")
        values.append((value, name if isinstance(name, str) and name else value))
    return values


def work_dir(spec: acp.AgentSpec) -> Path:
    """Рабочая папка агента: своя папка в данных MKGA, а не папка с проектами человека.

    Агенты (Claude Code, Codex, Antigravity) умеют сами править файлы в рабочей папке; детали КОМПАС они создают
    только инструментами MKGA (папка `Документы\\MKGA-AI` или та, что назовёт человек), с окном подтверждения.
    """
    return ai_paths.data_dir().parent / "acp" / spec.id


def prefer_manual(session) -> None:
    """Переключить агента в режим, где чтение не требует вопросов (A22).

    Claude Code стартует в режиме из настроек человека (например «Auto», где решает сам Claude); окно MKGA
    показывает разрешения через карточки. Предпочитаем `default`: вопросы записи остаются, а наши allow-правила
    убирают вопросы чтения. Ошибка переключения ход не останавливает.
    """
    modes = getattr(session, "modes", None) or {}
    mode = permission_policy.pick_default_mode(modes.get("availableModes"))
    if mode is not None and modes.get("currentModeId") != mode:
        try:
            session.set_mode(mode)
        except acp.AcpError:
            pass


class AcpBridge:
    """Процесс агента ACP для окна и ход разговора в фоновом потоке."""

    def __init__(self, window, *, session_factory=acp.AcpSession, mcp_server=None,
                 launcher=subprocess.Popen, model_getter: Callable[[acp.AgentSpec], str] | None = None,
                 effort_getter: Callable[[acp.AgentSpec], str] | None = None):
        self.window = window
        self.session_factory = session_factory
        self.mcp_server = mcp_server          # None -> acp.mkga_mcp_server()
        self.launcher = launcher
        self.model_getter = model_getter      # сохранённая модель агента: применится после session/new
        self.effort_getter = effort_getter    # сохранённое «усилие»: применится после модели
        self._session: acp.AcpSession | None = None
        self._key: tuple[str, str] | None = None     # (id разговора, id агента)
        self._lock = threading.Lock()
        self._cards: list = []
        self.problem_shown = False      # в этом ходе показана карточка «не установлен» / «нужен вход»
        self._intro_shown_for = None    # id разговора, где уже есть пояснение о разрешениях (A14)
        self.session_allow: set[str] = set()  # групповые разрешения на текущий разговор (A22)

    # ------------------------------------------------------------------ сессия

    def _servers(self) -> list[dict]:
        server = self.mcp_server if self.mcp_server is not None else acp.mkga_mcp_server()
        return [server] if server else []

    def _ensure(self, spec: acp.AgentSpec, conv_id: str) -> tuple[acp.AcpSession, bool]:
        """Живая сессия для разговора; True, если она новая (агент не знает прежней переписки)."""
        with self._lock:
            key = (conv_id, spec.id)
            if self._session is not None and self._key == key and self._session.alive \
                    and self._session.session_id:
                return self._session, False
            if self._key != key:
                self.session_allow.clear()   # другой разговор или агент: групповые разрешения не переносим
            old, self._session, self._key = self._session, None, None
        if old is not None:
            old.close()
        cwd = work_dir(spec)
        cwd.mkdir(parents=True, exist_ok=True)      # служебная папка MKGA, не файлы человека
        session = self.session_factory(spec, cwd=cwd, mcp_servers=self._servers())
        with self._lock:
            self._session, self._key = session, key
        session.start()                              # AcpError уходит наверх (missing / auth / ...)
        prefer_manual(session)
        self._apply_saved_model(session)
        self._apply_saved_effort(session)
        try:
            self.window.post("acp_models", {"spec": spec, "options": list(session.config_options)})
        except Exception:  # noqa: BLE001 - окно могли закрыть
            pass
        return session, True

    def _apply_saved_model(self, session: acp.AcpSession) -> None:
        """Поставить модель, выбранную человеком, в новой сессии (выбор хранится в настройках окна)."""
        if self.model_getter is None:
            return
        try:
            value = str(self.model_getter(session.spec) or "")
        except Exception:  # noqa: BLE001 - настройка не критична
            return
        if not value:
            return
        option = session.model_option()
        if option is None or value not in {item[0] for item in model_values(option)}:
            return
        if str(option.get("currentValue") or "") == value:
            return
        try:
            session.set_config_option(str(option.get("id") or "model"), value)
        except acp.AcpError as exc:
            self.window.post("acp_note", f"Не удалось выбрать модель: {exc}")

    def _apply_saved_effort(self, session: acp.AcpSession) -> None:
        """Поставить «усилие» (категория `thought_level`), выбранное человеком. Модель ставится раньше:
        от неё зависит список уровней. Нет выбора или агент такого уровня не знает: остаётся уровень агента."""
        if self.effort_getter is None:
            return
        try:
            value = str(self.effort_getter(session.spec) or "")
        except Exception:  # noqa: BLE001 - настройка не критична
            return
        finder = getattr(session, "option_by_category", None)
        option = finder("thought_level") if value and callable(finder) else None
        if option is None or value not in {item[0] for item in model_values(option)}:
            return
        if str(option.get("currentValue") or "") == value:
            return
        try:
            session.set_config_option(str(option.get("id") or "effort"), value)
        except acp.AcpError as exc:
            self.window.post("acp_note", f"Не удалось выбрать глубину размышлений: {exc}")

    def close(self) -> None:
        with self._lock:
            session, self._session, self._key = self._session, None, None
        self.session_allow.clear()
        if session is not None:
            session.close()
        self.finish_cards("Разговор закрыт")

    def finish_cards(self, note: str = "") -> None:
        cards, self._cards = self._cards, []
        for card in cards:
            try:
                card.finish(note)
            except Exception:  # noqa: BLE001 - окно могли закрыть
                pass

    # ------------------------------------------------------------------ ход (фоновый поток)

    def turn(self, spec: acp.AgentSpec, conv_id: str, history: list[dict], text: str,
             cancel: threading.Event, attachments: list[dict] | None = None) -> list[dict]:
        """Один ход разговора. События идут в окно; возвращает добавленные сообщения истории.

        attachments: блоки-вложения этого сообщения (копии уже в папке диалога, A17)."""
        post = self.window.post

        def on_event(event: dict) -> None:
            post("agent", event)

        try:
            session, fresh = self._ensure(spec, conv_id)
        except acp.AcpError as exc:
            post("acp_problem", {"spec": spec, "kind": exc.kind, "message": str(exc),
                                 "methods": list(getattr(self._session, "auth_methods", None) or [])})
            on_event({"type": "done"})
            return []
        except OSError as exc:
            on_event({"type": "error", "message": f"Агент не запустился: {exc}", "kind": "other"})
            on_event({"type": "done"})
            return []

        store = self.window.history
        prompt = text
        if fresh:
            earlier = acp.history_preamble(ai_attachments.with_attachment_notes(history, store.attachment_path))
            if earlier:
                prompt = earlier + "\n\n" + text
            if acp.session_meta(spec) is None:   # у Claude Code правило уже в системной подсказке (T17)
                prompt = cad_guard.KOMPAS_ONLY_RULE + " " + answer_style.ANSWER_STYLE_RULE + "\n\n" + prompt
        if attachments:
            prompt = ai_attachments.acp_prompt(prompt, attachments, getattr(session, "prompt_capabilities", None),
                                               store.attachment_path, store.read_attachment)

        def ask(tool: acp.ToolInfo, options: list[dict]) -> str | None:
            return self._ask_permission(tool, options, cancel)

        try:
            return session.prompt(prompt, on_event, ask, cancel)
        except acp.AcpError as exc:          # prompt сам сообщает ошибки событиями; это запасной путь
            on_event({"type": "error", "message": str(exc), "kind": exc.kind})
            on_event({"type": "done"})
            return []

    def _ask_permission(self, tool: acp.ToolInfo, options: list[dict],
                        cancel: threading.Event) -> str | None:
        """Показать карточку с вариантами агента и ждать выбора человека (или отмены хода)."""
        option_id = permission_policy.auto_decision(tool, options, self.session_allow)
        if option_id is not None:
            # Карточки нет, но человек видит, что чтение MKGA разрешено автоматически (A22).
            if permission_policy.is_mkga_read_tool(tool):
                from .render import tool_label

                name = permission_policy.mkga_tool_name(tool)
                self.window.post("acp_note", f"Разрешено автоматически: {tool_label(name).rstrip('…')}")
            return option_id
        agent = self._key[1] if self._key else None
        folders = folder_grant.active_folders(self.session_allow, folder_grant.load_always(agent) if agent else [])
        option_id, note = folder_grant.decide(tool, options, folders)
        if option_id is not None:
            # человек видит каждое решение без карточки; команда целиком остаётся в строке инструмента
            self.window.post("acp_note", f"{note.split(':')[0]}: "
                                         f"{permission_summary.short_label(tool.title or tool.kind, tool.arguments)}")
            return option_id
        answer: dict = {}
        chosen = threading.Event()

        def reply(option_id: str | None) -> None:
            answer["id"] = option_id
            chosen.set()

        self.window.post("acp_permission", {"tool": tool, "options": options, "reply": reply})
        while not chosen.wait(0.2):
            if cancel.is_set():
                return None
        return answer.get("id")

    # ------------------------------------------------------------------ окно (главный поток)

    def show_permission(self, payload: dict) -> None:
        """Карточка «Агент просит …» с кнопками вариантов ACP."""
        tool: acp.ToolInfo = payload["tool"]
        reply = payload["reply"]
        self.window.render.flush_stream()
        self._intro_once()
        summary = self._summary(tool)
        actions = []
        for option in payload.get("options") or []:
            option_id = option.get("optionId")
            # подписи по виду варианта по-русски (Claude Code присылает «Yes» / «No»), неизвестный вид по имени агента
            name = _KIND_LABEL.get(option.get("kind")) or option.get("name") or str(option_id)
            primary = option.get("kind") == "allow_once"
            actions.append((name, lambda oid=option_id: reply(oid), primary))
        if permission_policy.group_key(tool) == permission_policy.MKGA_READ_GROUP:
            def allow_mkga_read() -> None:
                self.session_allow.add(permission_policy.MKGA_READ_GROUP)
                reply(permission_policy.auto_decision(tool, payload.get("options") or [],
                                                      self.session_allow))
            actions.append(("Разрешать чтение файлов в этом разговоре", allow_mkga_read, False))
        if folder_grant.offered(tool):
            from . import folder_ui          # folder_ui сам импортирует этот модуль

            actions.append(("Разрешить работу в папке…", lambda: folder_ui.offer_folder(self, payload), False))
        if not actions:
            reply(None)
            return
        headline, caption, body, lines = summary.title, "", "", list(summary.lines)
        if summary.goal:
            headline, caption, body = f"«{summary.goal}»", "Цель со слов агента", summary.title
        elif summary.wants_goal:
            lines.insert(0, permission_summary.NO_GOAL)
        card = self.window.render.add_actions(headline, actions, headline=True, caption=caption, body=body,
                                              note="\n".join(lines),
                                              warning="\n".join(f"⚠ {text}" for text in summary.warnings),
                                              details=summary.details, details_label=summary.details_label)
        self._cards.append(card)
        self.window.render.scroll_to_end()          # агент ждёт решения: карточка всегда на виду
        self.window.set_status("Агент ждёт вашего решения")
        notify = getattr(self.window, "notify_event", None)
        if callable(notify):
            notify("permission", summary.title)

    def _summary(self, tool: acp.ToolInfo) -> permission_summary.Summary:
        """Запрос обычным языком: разрешёнными считаются выданные папки и своя рабочая папка агента."""
        agent = self._key[1] if self._key else None
        folders = folder_grant.active_folders(self.session_allow, folder_grant.load_always(agent) if agent else [])
        if agent:
            try:
                folders.append(str(work_dir(acp.agent_spec(agent))))
            except KeyError:
                pass
        return permission_summary.describe(tool, folders)

    def _intro_once(self) -> None:
        """Над первой карточкой разрешения в разговоре: почему агент спрашивает и что запоминается (A14)."""
        conversation = getattr(self.window, "conversation", None)
        conv_id = getattr(conversation, "id", None) or ""
        session = self._session
        if session is None or self._intro_shown_for == conv_id:
            return
        self._intro_shown_for = conv_id
        from . import account_ui          # account_ui сам импортирует этот модуль

        try:
            # Папка проекта для набора разрешений (A22): рабочая папка агента.
            if account_ui.first_run_offer(self.window, session.spec, work_dir(session.spec)):
                return
            self.window.render.add_system(account_ui.PERMISSION_NOTE)
        except Exception:  # noqa: BLE001 - пояснение не должно мешать карточке разрешения
            pass

    def show_problem(self, payload: dict) -> None:
        """Агент не установлен или нужен вход: понятная карточка с кнопками."""
        spec: acp.AgentSpec = payload["spec"]
        kind = payload.get("kind")
        render = self.window.render
        render.flush_stream()
        self.problem_shown = True
        self.window._turn_error = True
        notify = getattr(self.window, "notify_event", None)
        if callable(notify):
            notify("error", str(payload.get("message") or f"{spec.title}: {kind}"))
        if kind == "missing":
            if spec.package:
                text = (f"{spec.title} в окне MKGA работает через адаптер ACP. Установите его один раз "
                        f"(нужен Node.js), команда в терминале:\n{spec.install}\n"
                        f"Вход в {spec.title} нужен свой: {spec.account}. Потом отправьте сообщение снова.")
                status = f"{spec.title}: адаптер не установлен"
            else:
                text = (f"{spec.title} в окне MKGA работает через Antigravity CLI, без Node.js и адаптера. "
                        f"Установите его один раз, команда в терминале:\n{spec.install}\n"
                        f"Вход в {spec.title} нужен свой: {spec.account}. Потом отправьте сообщение снова.")
                status = f"{spec.title}: не установлен"
            render.add_actions(text, [("Копировать команду", lambda: self.window.copy_text(spec.install), True)])
            self.window.set_status(status)
            return
        if kind == "auth":
            actions = []
            for method in payload.get("methods") or []:
                actions.append((f"Войти: {method.get('name') or method.get('id')}",
                                lambda m=method: self.login(spec, m), not actions))
            text = f"{spec.title} просит войти ({spec.account}). {spec.login}"
            if actions:
                render.add_actions(text, actions, note="После входа отправьте сообщение снова.")
            else:
                render.add_system(text)
            self.window.set_status(f"{spec.title}: нужен вход")
            return
        render.add_error(str(payload.get("message") or "агент не запустился"), "other")
        render.add_system(f"Если агент просит вход: {spec.login}")

    def login(self, spec: acp.AgentSpec, method: dict) -> None:
        """Вход: терминальный способ открывает окно консоли агента, остальные выполняет сам агент."""
        session = self._session
        if session is None:
            self.window.render.add_system("Отправьте сообщение снова: агент перезапустится и предложит вход.")
            return
        command = session.login_command(method)
        if command is not None:
            env = dict(os.environ)
            env.update({str(k): str(v) for k, v in (method.get("env") or {}).items()})
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            try:
                self.launcher(command, env=env, creationflags=flags)
            except OSError as exc:
                self.window.render.add_error(f"Окно входа не открылось: {exc}", "other")
                return
            self.window.render.add_system("Открыто окно входа агента. Войдите там и отправьте сообщение снова.")
            self.close_session_only()
            return

        def work() -> None:
            try:
                session.authenticate(str(method.get("id")))
                session.new_session()
            except acp.AcpError as exc:
                self.window.post("log", f"Вход не удался: {exc}", "error")
                return
            self.window.post("acp_note", "Вход выполнен, можно писать.")

        threading.Thread(target=work, daemon=True, name="mkga-acp-login").start()

    def close_session_only(self) -> None:
        """Перезапустить агента при следующем сообщении (после входа в отдельном окне)."""
        with self._lock:
            session, self._session, self._key = self._session, None, None
        self.session_allow.clear()
        if session is not None:
            session.close()
