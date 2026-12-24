"""Главная страница хаба без интерфейса: карточки модов, избранное, сортировка, тексты.

Состояние главной это обычный словарь, который можно положить в JSON::

    {"pinned": ["components"], "recent": {"components": 1733740000.0}, "opens": {"components": 3},
     "sort": "name", "view": "grid"}

`pinned` это избранное: такие моды всегда стоят первыми. Поиск идёт по id, названию и описанию без учёта
регистра, в том числе русского.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Iterable

from .hub_model import AVAILABLE, UPDATE, parse_version

SORTS: tuple[tuple[str, str], ...] = (
    ("name", "Имя (А–Я)"),
    ("updates", "Сначала обновления"),
    ("usage", "Часто используемые"),
    ("recent", "Недавно открытые"),
    ("date", "Дата обновления"),
)
_MONTHS = ("янв.", "февр.", "мар.", "апр.", "мая", "июн.", "июл.", "авг.", "сент.", "окт.", "нояб.", "дек.")


@dataclass(frozen=True)
class ModCard:
    """Всё, что показывает карточка мода. Пустое поле означает «неизвестно» и в окне не показывается."""

    mod_id: str
    name: str
    description: str = ""
    author: str = ""
    version: str = ""               # установленная версия ("" если не установлен)
    new_version: str = ""           # версия в каталоге или поставке, если её можно поставить
    state: str = "installed"        # AVAILABLE, INSTALLED, UPDATE, LOCAL из hub_model
    size: int | None = None         # байт
    updated: str = ""               # ГГГГ-ММ-ДД
    url: str = ""                   # страница мода (https)
    license: str = ""
    compat: str = ""
    icon: object = ""               # mod_icon.IconChoice или пусто
    favorite: bool = False
    opens: int = 0
    last_opened: float | None = None
    changes: tuple[tuple[str, str], ...] = ()
    short: str = ""                 # «что это» простыми словами из about.md мода

    @property
    def installed(self) -> bool:
        return self.state != AVAILABLE

    @property
    def has_update(self) -> bool:
        return self.state == UPDATE and bool(self.new_version)

    @property
    def summary(self) -> str:
        return self.short or summary(self.description, self.name)

    @property
    def version_text(self) -> str:
        if self.has_update:
            return f"{self.version} → {self.new_version}"
        return self.version or self.new_version

    def new_changes(self) -> tuple[tuple[str, str], ...]:
        """При обновлении только записи новее установленной версии, иначе все известные."""
        if not self.has_update:
            return self.changes
        have = parse_version(self.version)
        if have is None:
            return self.changes
        return tuple(c for c in self.changes if (parse_version(c[0]) or ()) > have)


def summary(description: str, name: str = "") -> str:
    """Короткое «что это»: первая фраза описания (до точки или двоеточия), без повтора названия в начале."""
    text = " ".join(str(description or "").split())
    if name and text.casefold().startswith(name.casefold() + ":"):
        text = text[len(name) + 1:].lstrip()
        text = text[:1].upper() + text[1:]
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif not depth and ch in ".:;" and (i + 1 == len(text) or text[i + 1] == " "):
            return text[:i]
    return text


_PICTURE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$", re.M)


def split_about(text: str) -> tuple[list[tuple[str, str]], str, list[tuple[str, str]]]:
    """Остаток about.md по частям: ([(подпись, файл картинки)], вступление, [(заголовок «## », текст раздела)])."""
    pictures = [(m[1].strip(), m[2]) for m in _PICTURE.finditer(text or "")]
    pieces = re.split(r"^##\s+(.+?)\s*$", _PICTURE.sub("", text or ""), flags=re.M)
    sections = [(title, body.strip()) for title, body in zip(pieces[1::2], pieces[2::2]) if body.strip()]
    return pictures, pieces[0].strip(), sections


def brief_changes(changes: Iterable[tuple[str, str]], name: str = "", versions: int = 3) -> list[tuple[str, str]]:
    """«Что нового» для человека: по одной короткой записи на версию, без названия мода в начале.

    Общие записи сразу про несколько модов берутся, только если своей у версии нет; подробности в CHANGELOG."""
    found: dict[str, list[str]] = {}
    for version, note in changes:
        found.setdefault(version, []).append(str(note or ""))
    out = []
    for version, notes in list(found.items())[:versions]:
        note = min(notes, key=lambda n: len(re.findall(r"\d+\.\d+\.\d+", n)))
        note = " ".join(re.sub(r"[*`]|^\s*[-•]\s+", "", note, flags=re.M).split())
        if name:
            note = re.sub(rf"^{re.escape(name)}\s*[\d.]*\s*:\s*", "", note)
        note = re.sub(r":[^.:]*\d+\.\d+\.\d+(?:[^.]|\.(?=\d))*\.", ".", note, count=1)   # перечень модов и версий
        short = " ".join(re.split(r"(?<=[.!?])\s+(?=[A-ZА-ЯЁ«])", note)[:2])
        if len(short) > 220:
            short = short[:220].rsplit(" ", 1)[0].rstrip(",.;:(") + "…"
        out.append((version, short[:1].upper() + short[1:]))
    return out


def format_date(iso: str) -> str:
    """«2026-12-24» -> «24 дек. 2026»; непонятную строку не показываем."""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    if not match or not 1 <= int(match[2]) <= 12:
        return ""
    return f"{int(match[3])} {_MONTHS[int(match[2]) - 1]} {match[1]}"


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def checked_text(last_check: object, now: float | None = None) -> str:
    """«Обновления проверены 2 минуты назад»; "" если проверки ещё не было."""
    try:
        stamp = float(last_check)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if stamp <= 0:
        return ""
    seconds = max(0.0, (time.time() if now is None else now) - stamp)
    if seconds < 60:
        return "Обновления проверены только что"
    for limit, size, forms in ((3600, 60, ("минуту", "минуты", "минут")),
                               (86400, 3600, ("час", "часа", "часов")),
                               (float("inf"), 86400, ("день", "дня", "дней"))):
        if seconds < limit:
            n = int(seconds // size)
            return f"Обновления проверены {n} {_plural(n, *forms)} назад"
    return ""


def matches(card: ModCard, query: str) -> bool:
    haystack = " ".join((card.mod_id, card.name, card.description, card.author)).casefold()
    return all(word in haystack for word in str(query or "").casefold().split())


def arrange(cards: Iterable[ModCard], sort: str = "name", query: str = "",
            favorites_only: bool = False) -> list[ModCard]:
    """Отобрать и упорядочить карточки: избранное всегда первым, дальше по выбранной сортировке, потом по имени."""
    found = [c for c in cards if matches(c, query) and (c.favorite or not favorites_only)]
    found.sort(key=lambda c: (c.name.casefold(), c.mod_id))
    if sort == "updates":
        found.sort(key=lambda c: not c.has_update)
    elif sort == "usage":
        found.sort(key=lambda c: (-c.opens, -(c.last_opened or 0)))
    elif sort == "recent":
        found.sort(key=lambda c: -(c.last_opened or 0))
    elif sort == "date":
        found.sort(key=lambda c: c.updated, reverse=True)
    found.sort(key=lambda c: not c.favorite)
    return found


def _state_lists(state: dict) -> tuple[list[str], dict]:
    pinned = state.get("pinned")
    if not isinstance(pinned, list):
        pinned = []
        state["pinned"] = pinned
    recent = state.get("recent")
    if not isinstance(recent, dict):
        recent = {}
        state["recent"] = recent
    return pinned, recent


def pin(state: dict, mod_id: str) -> dict:
    """Закрепить мод (без повторов, в конец списка). Возвращает тот же словарь состояния."""
    pinned, _recent = _state_lists(state)
    if mod_id not in pinned:
        pinned.append(mod_id)
    return state


def unpin(state: dict, mod_id: str) -> dict:
    """Открепить мод. Возвращает тот же словарь состояния."""
    pinned, _recent = _state_lists(state)
    pinned[:] = [item for item in pinned if item != mod_id]
    return state


def touch_recent(state: dict, mod_id: str, when: float | None = None, *, timestamp: float | None = None) -> dict:
    """Отметить открытие мода. Время по умолчанию текущее, для тестов его можно передать."""
    _pinned, recent = _state_lists(state)
    moment = timestamp if timestamp is not None else when
    recent[mod_id] = time.time() if moment is None else moment
    opens = state.get("opens")
    if not isinstance(opens, dict):
        opens = state["opens"] = {}
    previous = opens.get(mod_id)
    opens[mod_id] = (previous if isinstance(previous, int) else 0) + 1
    return state
