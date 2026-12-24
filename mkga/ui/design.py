"""Три направления оформления MKGA на выбор владельца (24.12.2026). Включаются переменной `MKGA_DESIGN=a|b|c`.

Пока выбор не сделан, без переменной всё выглядит как раньше. После выбора остаётся один вариант по умолчанию,
остальные и этот переключатель убираются.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
ENV = "MKGA_DESIGN"


@dataclass(frozen=True)
class Button:
    """Вид кнопки: (заливка, рамка) по состояниям и цвет подписи."""

    fill: str
    border: str
    hover: str
    press: str
    text: str


@dataclass(frozen=True)
class Look:
    """Цвета и кнопки одной темы (светлой или тёмной)."""

    colors: dict                       # поля theme.Palette, которые меняются
    primary: Button
    secondary: Button
    soft: Button                       # «Обновить» в карточках: заметна, но не кричит
    selected: Button                   # включённый сегмент переключателя
    ghost_hover: str
    card_border: str
    field_border: str
    chrome: dict = None                # палитра полосы вкладок, если отличается
    star: str = "#D9930D"


@dataclass(frozen=True)
class Design:
    key: str
    title: str
    font: str
    font_strong: str
    font_file: str                     # основа имени файлов в assets/fonts
    radius: int
    card_radius: int
    shadow: int                        # мягкая тень карточек, «пиксели при 96 DPI» (0: без тени)
    tiles: str                         # значки модов: "ink" (тёмные), "tint" (пастельные), "color" (градиент)
    light: Look
    dark: Look


def _b(fill, border, hover, press, text) -> Button:
    return Button(fill, border, hover, press, text)


GRAPHITE = Design(
    key="a", title="Графит", font="Golos Text", font_strong="Golos Text SemiBold", font_file="GolosText",
    radius=7, card_radius=10, shadow=0, tiles="ink",
    light=Look(
        colors=dict(bg="#F6F6F7", surface="#FFFFFF", border="#E7E7EA", border_strong="#D9D9DE", text="#17171A",
                    muted="#6E6E77", accent="#3552C8", accent_hover="#2C45AD", accent_press="#243993",
                    accent_soft="#EEF1FC", on_accent="#FFFFFF", disabled_bg="#F1F1F3", disabled_text="#A2A2AB"),
        primary=_b("#1C1C20", "#1C1C20", "#34343A", "#000000", "#FFFFFF"),
        secondary=_b("#FFFFFF", "#DCDCE1", "#F3F3F5", "#E9E9EC", "#17171A"),
        soft=_b("#1C1C20", "#1C1C20", "#34343A", "#000000", "#FFFFFF"),
        selected=_b("#E4E4E8", "#E4E4E8", "#DCDCE1", "#D2D2D8", "#111114"),
        ghost_hover="#ECECEF", card_border="#E5E5E9", field_border="#DCDCE1"),
    dark=Look(
        colors=dict(bg="#101012", surface="#18181B", border="#27272B", border_strong="#38383F", text="#EDEDEF",
                    muted="#ABABB4", accent="#8EA3F5", accent_hover="#A5B6F8", accent_press="#7A91EA",
                    accent_soft="#222638", on_accent="#101012", disabled_bg="#1F1F23", disabled_text="#5F5F68"),
        primary=_b("#EDEDEF", "#EDEDEF", "#FFFFFF", "#CFCFD4", "#141416"),
        secondary=_b("#1F1F23", "#323238", "#29292E", "#343439", "#EDEDEF"),
        soft=_b("#EDEDEF", "#EDEDEF", "#FFFFFF", "#CFCFD4", "#141416"),
        selected=_b("#2A2A2F", "#45454C", "#2A2A2F", "#343439", "#FFFFFF"),
        ghost_hover="#232327", card_border="#27272B", field_border="#35353C"))

AIR = Design(
    key="b", title="Воздух", font="Onest", font_strong="Onest SemiBold", font_file="Onest",
    radius=12, card_radius=18, shadow=6, tiles="tint",
    light=Look(
        colors=dict(bg="#F3F2F8", surface="#FFFFFF", border="#ECEAF3", border_strong="#DDDAEA", text="#1D1B2A",
                    muted="#706D85", accent="#5B45D6", accent_hover="#4C38BF", accent_press="#4130A6",
                    accent_soft="#EEEBFD", on_accent="#FFFFFF", disabled_bg="#F3F2F7", disabled_text="#A5A2B5"),
        primary=_b("#5B45D6", "#5B45D6", "#4C38BF", "#4130A6", "#FFFFFF"),
        secondary=_b("#F1F0F7", "#F1F0F7", "#E8E6F2", "#DEDBEC", "#1D1B2A"),
        soft=_b("#EEEBFD", "#EEEBFD", "#E3DEFB", "#D6CFF8", "#4A35C2"),
        selected=_b("#E9E5FC", "#E9E5FC", "#E3DEFB", "#D6CFF8", "#4A35C2"),
        ghost_hover="#EAE8F3", card_border="#EFEDF6", field_border="#E2DFEE"),
    dark=Look(
        colors=dict(bg="#121119", surface="#1C1B26", border="#2A2837", border_strong="#3B3849", text="#EDECF4",
                    muted="#B0ADC3", accent="#A18FFF", accent_hover="#B3A4FF", accent_press="#8D7AF0",
                    accent_soft="#2B2648", on_accent="#15122A", disabled_bg="#23222E", disabled_text="#66637A"),
        primary=_b("#8D78F5", "#8D78F5", "#9F8DFF", "#7A64E6", "#120F24"),
        secondary=_b("#282636", "#282636", "#322F43", "#3A374D", "#EDECF4"),
        soft=_b("#2E2850", "#2E2850", "#39325F", "#433B6E", "#C3B8FF"),
        selected=_b("#332C59", "#332C59", "#39325F", "#433B6E", "#D5CDFF"),
        ghost_hover="#252332", card_border="#262433", field_border="#37344A"))

_NAVY = dict(bg="#121A2B", surface="#1B2640", border="#2A3652", border_strong="#3A486A", text="#F2F5FB",
             muted="#98A4BE", accent="#F0A23C", accent_soft="#223052")

COBALT = Design(
    key="c", title="Кобальт", font="IBM Plex Sans", font_strong="IBM Plex Sans SemiBold", font_file="IBMPlexSans",
    radius=5, card_radius=7, shadow=0, tiles="color",
    light=Look(
        colors=dict(bg="#EDF0F4", surface="#FFFFFF", border="#D9DFE8", border_strong="#C3CCDA", text="#141C2C",
                    muted="#5A667C", accent="#1651B8", accent_hover="#12449C", accent_press="#0E3882",
                    accent_soft="#E5EDFB", on_accent="#FFFFFF", disabled_bg="#EEF0F4", disabled_text="#98A2B5"),
        primary=_b("#1651B8", "#1651B8", "#12449C", "#0E3882", "#FFFFFF"),
        secondary=_b("#FFFFFF", "#C3CCDA", "#EFF3F9", "#E3E9F3", "#141C2C"),
        soft=_b("#E5EDFB", "#B5C9EE", "#D7E3F8", "#C8D8F5", "#12449C"),
        selected=_b("#1B2640", "#1B2640", "#26355A", "#121A2B", "#FFFFFF"),
        ghost_hover="#E0E5EE", card_border="#D9DFE8", field_border="#C3CCDA", chrome=_NAVY, star="#C9820A"),
    dark=Look(
        colors=dict(bg="#0E1421", surface="#161E30", border="#26304A", border_strong="#36425F", text="#E9EDF6",
                    muted="#A9B4CC", accent="#6FA0F5", accent_hover="#8AB3F8", accent_press="#5B8CE0",
                    accent_soft="#1E2D4C", on_accent="#0B1020", disabled_bg="#1B2336", disabled_text="#5B6681"),
        primary=_b("#2F6BD8", "#2F6BD8", "#3F7BE8", "#2458B8", "#FFFFFF"),
        secondary=_b("#1C2539", "#33405E", "#242F48", "#2D3956", "#E9EDF6"),
        soft=_b("#1E2D4C", "#35508A", "#263A62", "#2E4574", "#B9D0FB"),
        selected=_b("#2B3A60", "#3F5288", "#2B3A60", "#36477A", "#FFFFFF"),
        ghost_hover="#1F2940", card_border="#26304A", field_border="#36425F",
        chrome=dict(_NAVY, bg="#0E1421", surface="#080C15", border="#26304A"), star="#F0A23C"))

# Пробы по мотивам библиотеки 21ar/open-ui (24.12.2026): только общие приёмы, без чужих логотипов, шрифтов и картинок.
MIDNIGHT = Design(
    key="d", title="Полночь", font="IBM Plex Sans", font_strong="IBM Plex Sans SemiBold", font_file="IBMPlexSans",
    radius=6, card_radius=10, shadow=0, tiles="tint",
    light=GRAPHITE.light,
    dark=Look(
        colors=dict(bg="#08090B", surface="#0F1013", border="#1E2025", border_strong="#2A2D34", text="#F4F5F8",
                    muted="#8B8F9A", accent="#8B8CF8", accent_hover="#A2A3FA", accent_press="#7677E6",
                    accent_soft="#17182A", on_accent="#FFFFFF", disabled_bg="#14151A", disabled_text="#4E515B"),
        primary=_b("#5E60CE", "#7476E0", "#6B6DDB", "#5052BC", "#FFFFFF"),
        secondary=_b("#15161A", "#262830", "#1B1D22", "#23252B", "#E4E6EC"),
        soft=_b("#191A2E", "#34365E", "#202240", "#292B52", "#C4C5FF"),
        selected=_b("#1D1F25", "#31343D", "#1D1F25", "#262931", "#FFFFFF"),
        ghost_hover="#16171C", card_border="#1E2025", field_border="#262830"))

PAPER = Design(
    key="e", title="Бумага", font="Onest", font_strong="Onest SemiBold", font_file="Onest",
    radius=8, card_radius=8, shadow=0, tiles="plain",
    light=Look(
        colors=dict(bg="#FBFAF7", surface="#FBFAF7", border="#E8E4DC", border_strong="#D8D3C8", text="#2B2824",
                    muted="#7A756B", accent="#A4512B", accent_hover="#8F4523", accent_press="#7B3A1D",
                    accent_soft="#F2ECE3", on_accent="#FFFFFF", disabled_bg="#F2F0EA", disabled_text="#ABA69B"),
        primary=_b("#2B2824", "#2B2824", "#45413A", "#171512", "#FFFFFF"),
        secondary=_b("#F1EEE7", "#F1EEE7", "#E9E5DC", "#E0DBD0", "#2B2824"),
        soft=_b("#F5E6DC", "#F5E6DC", "#EFD9CB", "#E8CCBA", "#8F4523"),
        selected=_b("#EBE7DE", "#EBE7DE", "#E4DFD4", "#DBD5C8", "#2B2824"),
        ghost_hover="#F1EEE7", card_border="#E8E4DC", field_border="#DDD8CD", star="#B7791F"),
    dark=AIR.dark)

MONO = Design(
    key="f", title="Монохром", font="Golos Text", font_strong="Golos Text SemiBold", font_file="GolosText",
    radius=15, card_radius=4, shadow=0, tiles="ink",
    light=Look(
        colors=dict(bg="#FFFFFF", surface="#FFFFFF", border="#E6E6E6", border_strong="#D4D4D4", text="#000000",
                    muted="#666666", accent="#000000", accent_hover="#333333", accent_press="#000000",
                    accent_soft="#F4F4F4", on_accent="#FFFFFF", disabled_bg="#F4F4F4", disabled_text="#A3A3A3"),
        primary=_b("#000000", "#000000", "#333333", "#000000", "#FFFFFF"),
        secondary=_b("#FFFFFF", "#D4D4D4", "#F4F4F4", "#EAEAEA", "#000000"),
        soft=_b("#000000", "#000000", "#333333", "#000000", "#FFFFFF"),
        selected=_b("#000000", "#000000", "#333333", "#000000", "#FFFFFF"),
        ghost_hover="#F4F4F4", card_border="#E2E2E2", field_border="#D4D4D4"),
    dark=GRAPHITE.dark)

DESIGNS = {d.key: d for d in (GRAPHITE, AIR, COBALT, MIDNIGHT, PAPER, MONO)}


def current() -> Design | None:
    return DESIGNS.get(os.environ.get(ENV, "").strip().lower())


def look_for(design: Design, palette):
    """(Look, палитра направления) для светлой или тёмной темы."""
    look = design.dark if palette.dark else design.light
    return look, replace(palette, **look.colors)


def load_fonts(design: Design) -> None:
    """Сделать шрифты из поставки видимыми этому процессу (Windows). Вызывать до перечисления шрифтов Tk.

    FR_PRIVATE: шрифт не устанавливается в систему и виден только нашему процессу. Вне Windows (снимки под Xvfb)
    шрифт должен быть установлен заранее; без него тема берёт системный.
    """
    if sys.platform != "win32":
        return
    import ctypes

    for weight in ("Regular", "SemiBold"):
        path = FONT_DIR / f"{design.font_file}-{weight}.ttf"
        if path.is_file():
            ctypes.windll.gdi32.AddFontResourceExW(str(path), 0x10, 0)


GLYPHS = {"components": "bolt", "versions": "git-branch", "bom": "list-checks", "agent": "sparkles",
          "automations": "workflow", "materials": "layers", "visibility": "eye", "export": "upload"}
# свой оттенок каждому моду: (насыщенный, светлый фон, тёмный фон)
HUES = {"components": ("#0E7C66", "#DDF3EC", "#14322C"), "versions": ("#C4531D", "#FBE9DF", "#3A241A"),
        "bom": ("#2257C9", "#E2EBFC", "#1B2A4B"), "agent": ("#6A3FD0", "#ECE5FC", "#2C2150"),
        "automations": ("#0C7489", "#DCF1F5", "#11313A"), "materials": ("#9B3BB5", "#F5E3F9", "#361D40"),
        "visibility": ("#B4780A", "#FBEFD6", "#362B14"), "export": ("#B63A57", "#FAE3E8", "#3C1C26")}


def mod_tile(style: str, mod_id: str, size: int, dark: bool):
    """Значок мода в духе направления: raster.Image (прозрачные углы) со значком Lucide."""
    from . import raster, vector

    hue, light_bg, dark_bg = HUES.get(mod_id, ("#4B5568", "#E8EAEF", "#262B36"))
    img = raster.Image(size, size)
    radius = size * (0.30 if style == "tint" else 0.24 if style == "ink" else 0.2)
    sdf = raster._rrect_sdf(0, 0, size, size, radius)
    ink = "#FFFFFF"
    if style == "tint":
        img.fill_sdf(sdf, dark_bg if dark else light_bg)
        ink = _mix(hue, "#FFFFFF", 0.55) if dark else hue
    elif style == "plain":
        img.fill_sdf(sdf, "#2A2833" if dark else "#F0ECE4")
        ink = "#F2F0EA" if dark else "#2B2824"
    elif style == "ink":
        img.fill_sdf(sdf, "#2E2E35" if dark else "#222228")
    else:
        top, bottom = _mix(hue, "#FFFFFF", 0.18), _mix(hue, "#000000", 0.22)
        for pixel, cover in img.coverage(sdf):
            img._over(pixel, raster.parse_color(_mix(top, bottom, (pixel // size) / max(1, size - 1))), cover)
    glyph = size * 0.56
    vector.draw_icon(img, GLYPHS.get(mod_id, "box"), (size - glyph) / 2, (size - glyph) / 2, glyph, ink, stroke=1.9)
    return img


def _mix(a: str, b: str, k: float) -> str:
    from .raster import parse_color

    return "#" + "".join(f"{round(x + (y - x) * k):02X}" for x, y in zip(parse_color(a), parse_color(b)))
