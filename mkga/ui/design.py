"""Оформление «Графит»: шрифт, скругления, цвета кнопок и соответствие значков. Палитры цветов в theme.py.

Шрифт Golos Text (SIL OFL) лежит в `assets/fonts`, значки Lucide (ISC) в `lucide.py`; лицензии в
`THIRD_PARTY_NOTICES.md`.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
FONT = "Golos Text"
FONT_STRONG = "Golos Text SemiBold"
RADIUS = 7            # скругление кнопок и полей, «пиксели при 96 DPI»
CARD_RADIUS = 10

# Имена значков кнопок (theme.ICONS) -> значки Lucide
ACTION_ICONS = {
    "refresh": "refresh-cw", "undo": "undo-2", "save": "download", "search": "search", "add": "plus",
    "delete": "trash-2", "view": "eye", "play": "play", "check": "check", "info": "info",
}


@dataclass(frozen=True)
class Button:
    """Вид кнопки: заливка, рамка, заливка при наведении и нажатии, цвет подписи."""

    fill: str
    border: str
    hover: str
    press: str
    text: str


@dataclass(frozen=True)
class Look:
    """Кнопки и рамки одной темы (светлой или тёмной)."""

    primary: Button          # главное действие (и «Обновить» в карточках)
    secondary: Button
    selected: Button         # включённый сегмент переключателя
    ghost_hover: str
    card_border: str
    field_border: str
    star: str = "#D9930D"


LIGHT_LOOK = Look(
    primary=Button("#1C1C20", "#1C1C20", "#34343A", "#000000", "#FFFFFF"),
    secondary=Button("#FFFFFF", "#DCDCE1", "#F3F3F5", "#E9E9EC", "#17171A"),
    selected=Button("#E4E4E8", "#E4E4E8", "#DCDCE1", "#D2D2D8", "#111114"),
    ghost_hover="#ECECEF", card_border="#E5E5E9", field_border="#DCDCE1")

DARK_LOOK = Look(
    primary=Button("#EDEDEF", "#EDEDEF", "#FFFFFF", "#CFCFD4", "#141416"),
    secondary=Button("#1F1F23", "#323238", "#29292E", "#343439", "#EDEDEF"),
    selected=Button("#2A2A2F", "#45454C", "#2A2A2F", "#343439", "#FFFFFF"),
    ghost_hover="#232327", card_border="#27272B", field_border="#35353C")


def look_for(palette) -> Look:
    return DARK_LOOK if palette.dark else LIGHT_LOOK


def load_fonts() -> None:
    """Сделать шрифт из поставки видимым этому процессу (Windows). Вызывать до перечисления шрифтов Tk.

    FR_PRIVATE: шрифт не устанавливается в систему и виден только нашему процессу. Вне Windows (снимки под Xvfb)
    шрифт должен быть установлен заранее; без него тема берёт системный.
    """
    if sys.platform != "win32":
        return
    import ctypes

    for weight in ("Regular", "SemiBold"):
        path = FONT_DIR / f"GolosText-{weight}.ttf"
        if path.is_file():
            ctypes.windll.gdi32.AddFontResourceExW(str(path), 0x10, 0)
