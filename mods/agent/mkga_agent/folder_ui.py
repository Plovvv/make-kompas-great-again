"""«Разрешить работу в папке» и «Папки агента» в окне агента (A22, часть 2). Логика без окна: `mkga.ai.folder_grant`.

Карточки в переписке, как у остальных разрешений: пояснение простыми словами, кнопки «на этот разговор» и «всегда»,
выбор другой папки. Отзыв одной кнопкой в меню ☰ → «Папки агента…».
"""

from __future__ import annotations

from tkinter import filedialog

from mkga.ai import acp, folder_grant

from .acp_ui import label_of, work_dir

__all__ = ["manage_folders", "offer_folder"]


def _begin(window):
    return lambda title: window.ctx.session(title)


def _agent_id(bridge) -> str | None:
    key = getattr(bridge, "_key", None)
    return key[1] if key else None


def active(bridge) -> list[str]:
    """Папки, где агент сейчас работает без вопросов (разговор и «всегда»)."""
    agent = _agent_id(bridge)
    always = folder_grant.load_always(agent) if agent else []
    return folder_grant.active_folders(bridge.session_allow, always)


def offer_folder(bridge, payload: dict, folder: str | None = None) -> None:
    """Вместо одиночного разрешения показать карточку «разрешить работу в папке»."""
    window = bridge.window
    tool: acp.ToolInfo = payload["tool"]
    reply = payload["reply"]
    agent = _agent_id(bridge)
    cwd = work_dir(acp.agent_spec(agent)) if agent else None
    folder = folder or folder_grant.proposed_folder(tool, cwd)
    problem = folder_grant.too_broad(folder) if folder else "Папка не определена."
    allow_id = folder_grant._allow_once(payload.get("options"))

    def grant(always: bool) -> None:
        try:
            if always:
                folder_grant.add_always(agent, folder, _begin(window))
            else:
                bridge.session_allow.add(folder_grant.session_key(folder))
        except ValueError as exc:
            window.post("acp_note", str(exc))
            bridge.show_permission(payload)
            return
        window.post("acp_note", f"Агенту разрешена работа в папке {folder}"
                                f"{' (всегда)' if always else ' (на этот разговор)'}. Отозвать: меню ☰ → «Папки агента…».")
        reply(allow_id)

    def other() -> None:
        chosen = filedialog.askdirectory(title="Папка для работы агента", initialdir=folder or None)
        if chosen:
            offer_folder(bridge, payload, chosen.replace("/", "\\") if "\\" in (folder or "") else chosen)
        else:
            bridge.show_permission(payload)

    actions = []
    if not problem and allow_id:
        actions.append(("Разрешить в этом разговоре", lambda: grant(False), True))
        actions.append(("Разрешать всегда", lambda: grant(True), False))
    actions.append(("Выбрать другую папку…", other, False))
    actions.append(("Назад", lambda: bridge.show_permission(payload), False))
    note = problem or ""
    text = folder_grant.GRANT_EXPLANATION.format(folder=folder or "…")
    card = window.render.add_actions(text, actions, note=note, warning=f"⚠ {folder_grant.GRANT_WARNING}",
                                     details=folder_grant.GRANT_DETAILS, details_label="Показать подробнее")
    bridge._cards.append(card)
    window.render.scroll_to_end()


def manage_folders(window) -> None:
    """Карточка со списком разрешённых папок и кнопками отзыва."""
    bridge = window.acp
    agent = _agent_id(bridge)
    if agent is None:
        window.post("acp_note", "Агент ещё не запущен: разрешённых папок нет.")
        return
    session_items = folder_grant.session_folders(bridge.session_allow)
    always = folder_grant.load_always(agent)
    if not session_items and not always:
        window.post("acp_note", "Папок, где агент работает без вопросов, нет.")
        return

    def revoke(folder: str) -> None:
        bridge.session_allow.discard(folder_grant.session_key(folder))
        try:
            folder_grant.remove_always(agent, folder, _begin(window))
        except Exception as exc:  # noqa: BLE001 - показать, не падать
            window.post("acp_note", f"Не удалось отозвать: {exc}")
            return
        window.post("acp_note", f"Разрешение на папку {folder} отозвано.")

    def revoke_all() -> None:
        for folder in session_items:
            bridge.session_allow.discard(folder_grant.session_key(folder))
        try:
            folder_grant.remove_always(agent, None, _begin(window))
        except Exception as exc:  # noqa: BLE001
            window.post("acp_note", f"Не удалось отозвать: {exc}")
            return
        window.post("acp_note", "Все разрешения на папки отозваны.")

    actions = []
    for folder in session_items:
        actions.append((f"Отозвать: {folder} (разговор)", lambda f=folder: revoke(f), False))
    for folder in always:
        actions.append((f"Отозвать: {folder} (всегда)", lambda f=folder: revoke(f), False))
    actions.append(("Отозвать все", revoke_all, True))
    actions.append(("Закрыть", lambda: None, False))
    card = window.render.add_actions(f"Папки, где {label_of(acp.agent_spec(agent))} работает без вопросов", actions)
    bridge._cards.append(card)
    window.render.scroll_to_end()
