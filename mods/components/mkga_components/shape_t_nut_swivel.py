"""Т-гайка поворотная СОБЕРИЗАВОД (B802-B809): боковой профиль со скосами, шейка в паз и скруглённые по диагонали углы.

Контракт: mkga_components/shape_contract.md. Длина по X, высота по Y (низ y = 0, шейка сверху), ширина по Z.
По чертежам: длина l, ширина и шейка w, полная высота h, высота шейки hb, скос tp x th, большие радиусы R и малые r
в плане. Шейка скруглена по двум тем же углам радиусом w/2. Скругления кромок не моделируются.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shapes import Shape, ShapeError, _need, _positive, internal_minor_diameter

KEYS = ("d", "P", "l", "w", "h", "hb", "tp", "th", "R", "r")


def _check(dims: Mapping[str, float], length: float | None) -> None:
    _need(dims, KEYS, "Т-гайка поворотная")
    _positive(dims, KEYS)
    l, w, h, hb, tp, th = (dims[k] for k in ("l", "w", "h", "hb", "tp", "th"))
    if hb >= h or th > h - hb:
        raise ShapeError("шейка или скос выше тела гайки")
    if tp > (l - w) / 2.0 + 1e-9:
        raise ShapeError("скос заходит под шейку: нужно tp <= (l - w) / 2")
    if max(dims["R"], dims["r"]) > min(w, l) / 2.0:
        raise ShapeError("радиус скругления больше половины ширины")
    if internal_minor_diameter(dims["d"], dims["P"]) >= w:
        raise ShapeError("отверстие не помещается в гайку")


def side_points(dims: Mapping[str, float]) -> list[tuple[float, float]]:
    """Боковой профиль тела без шейки (x, y)."""
    half, top = dims["l"] / 2.0, dims["h"] - dims["hb"]
    tp, th = dims["tp"], dims["th"]
    return [(-half + tp, 0.0), (half - tp, 0.0), (half, th), (half, top), (-half, top), (-half, th)]


def corners(dims: Mapping[str, float]) -> list[tuple[int, int, float]]:
    """(знак x, знак z, радиус) четырёх углов в плане: большие по диагонали."""
    return [(-1, -1, dims["R"]), (1, 1, dims["R"]), (1, -1, dims["r"]), (-1, 1, dims["r"])]


def _height_at(dims: Mapping[str, float], x: float) -> float:
    start = dims["l"] / 2.0 - dims["tp"]
    return dims["h"] - dims["hb"] - max(0.0, dims["th"] * (abs(x) - start) / dims["tp"])


def _corner_removed(dims: Mapping[str, float], radius: float) -> float:
    """Объём, срезаемый одним скруглением: интеграл по x (подстановка убирает корень на краю)."""
    n = 2000
    start = dims["l"] / 2.0 - radius
    step = math.pi / 2.0 / n
    total = 0.0
    for i in range(n):
        t = (i + 0.5) * step
        x = start + radius * math.sin(t)
        total += radius * (1.0 - math.cos(t)) * _height_at(dims, x) * radius * math.cos(t)
    return total * step


def _volume(dims: Mapping[str, float], length: float | None) -> float:
    l, w, h, hb, tp, th = (dims[k] for k in ("l", "w", "h", "hb", "tp", "th"))
    body = (l * (h - hb) - tp * th) * w - sum(_corner_removed(dims, radius) for _, _, radius in corners(dims))
    neck = (w * w - 2.0 * (w / 2.0) ** 2 * (1.0 - math.pi / 4.0)) * hb
    bore = math.pi * (internal_minor_diameter(dims["d"], dims["P"]) / 2.0) ** 2 * h
    return body + neck - bore


def _build(part, dims: Mapping[str, float], length: float | None) -> None:
    l, w, h = dims["l"], dims["w"], dims["h"]
    half, side = l / 2.0, w / 2.0
    with part.sketch("XOY") as profile:
        profile.polyline(side_points(dims))
    part.extrude(profile, w, direction="middle")
    with part.sketch("XOZ") as plan:                       # на XOZ x это +X, y это −Z
        for sx, sz, radius in corners(dims):
            sy = -sz
            cx, cy = sx * (half - radius), sy * (side - radius)
            plan.polyline([(sx * half, cy), (sx * half, sy * side), (cx, sy * side)], closed=False)
            start = {(1, 1): 0.0, (-1, 1): 90.0, (-1, -1): 180.0, (1, -1): 270.0}[(sx, sy)]
            plan.arc(cx, cy, radius, start, (start + 90.0) % 360.0)
    part.cut_extrude(plan, direction="both")
    # шейка от низа гайки до верха: два прямых угла и два скруглённых радиусом w/2 вокруг оси
    with part.sketch("XOZ") as neck:
        neck.line(-side, -side, 0.0, -side)
        neck.arc(0.0, 0.0, side, 270.0, 0.0)
        neck.polyline([(side, 0.0), (side, side), (0.0, side)], closed=False)
        neck.arc(0.0, 0.0, side, 90.0, 180.0)
        neck.line(-side, 0.0, -side, -side)
    part.extrude(neck, h, direction="normal")
    with part.sketch("XOZ") as hole:
        hole.circle(0.0, 0.0, internal_minor_diameter(dims["d"], dims["P"]) / 2.0)
    part.cut_extrude(hole, direction="both")


def draw_t_nut_swivel(dims: Mapping[str, float], length: float | None = None):
    """Вид сбоку (слева) и вид сверху (справа)."""
    from .drawing import Circle, HIDDEN, Line, THIN, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num

    d, P, l, w, h, hb, tp, th, R, r = (dims[k] for k in KEYS)
    bore = internal_minor_diameter(d, P)
    half, side, top = l / 2.0, w / 2.0, h - hb
    gap = 0.22 * max(l, w)
    text = 0.04 * max(l, w) + 0.3
    prims: list = []
    prims += _poly(side_points(dims))
    prims += _poly([(-side, top), (-side, h), (side, h), (side, top)])
    prims += [Line(x, 0.0, x, h, HIDDEN) for x in (-bore / 2.0, bore / 2.0)]
    _center_v(prims, 0.0, -gap * 0.4, h + gap * 0.4)
    dim_h(prims, -half, half, 0.0, -gap, f"l {num(l)}", text)
    dim_h(prims, -side, side, h, h + gap, f"w {num(w)}", text)
    dim_v(prims, 0.0, h, half, half + gap, f"h {num(h)}", text)
    dim_v(prims, top, h, -half, -half - gap, f"hb {num(hb)}", text)
    front = (-half - gap * 2.2, -gap * 1.9, half + gap * 2.2, h + gap * 1.8)

    cx = front[2] + gap + half
    outline: list[tuple[float, float]] = []
    for sx, sy, radius, start in ((1, 1, r, 0.0), (-1, 1, R, 90.0), (-1, -1, r, 180.0), (1, -1, R, 270.0)):
        ox, oy = cx + sx * (half - radius), sy * (side - radius)
        outline += [(ox + radius * math.cos(math.radians(start + 15 * i)), oy + radius * math.sin(math.radians(start + 15 * i)))
                    for i in range(7)]
    prims += _poly(outline) + [Circle(cx, 0.0, bore / 2.0), Circle(cx, 0.0, d / 2.0, THIN)]
    _center_h(prims, cx - half - gap * 0.4, cx + half + gap * 0.4, 0.0)
    _center_v(prims, cx, -side - gap * 0.4, side + gap * 0.4)
    dim_v(prims, -side, side, cx + half, cx + half + gap, f"w {num(w)}", text)
    plan = (cx - half - gap * 0.6, -side - gap * 0.8, cx + half + gap * 2.4, side + gap * 0.8)
    return _finish(prims, [front, plan], (("Вид сбоку", "слева"), ("Вид сверху", "справа")))


# Масса КОМПАС завышена на 0,1-0,7 мм3 на гайке: цилиндрические скругления, срезанные наклонной плоскостью скоса.
# Модель верна: плоские грани совпадают с расчётом до 1e-7, объём совпал при обоих порядках построения, а расчёт
# сверен сеткой. Наблюдалось до 1,3e-3, поэтому допуск по объёму 2e-3.
SHAPES: dict[str, Shape] = {
    "t_nut_swivel": Shape("t_nut_swivel", "Т-гайка поворотная для профиля", KEYS, False, "internal",
                          _check, _volume, _build, volume_tol=2e-3),
}

DRAWERS: dict = {"t_nut_swivel": draw_t_nut_swivel}

LEGENDS: dict[str, list[tuple[str, str, str]]] = {
    "t_nut_swivel": [("d", "резьба", "d"), ("P", "шаг резьбы", "P"), ("l", "длина", "l"), ("w", "ширина и шейка", "w"),
                     ("h", "высота", "h"), ("hb", "высота шейки", "hb"), ("tp", "скос по длине", "tp"),
                     ("th", "скос по высоте", "th"), ("R", "большой радиус", "R"), ("r", "малый радиус", "r")],
}
