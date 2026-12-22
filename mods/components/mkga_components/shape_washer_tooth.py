"""Формы (C04): шайбы зубчатые стопорные — с наружными зубьями (DIN 6797, DIN 6798 A) и с внутренними
зубьями (DIN 6798 J). Контракт: mkga_components/shape_contract.md.

Вместо плоского кольца (washer_flat) шайба строится выдавливанием одного эскиза: контур с видимыми зубьями,
разделёнными радиальными пазами. Зубья условные: их число, ширина и глубина паза не входят в таблицу, а выводятся
из d1/d2 по правилу ниже (см. `notes` в data/standards/*.json).

Геометрия: кольцо с внутренним диаметром d1, наружным d2 и толщиной h. Радиальная ширина кольца w = (d2 − d1)/2.

- Наружные зубья (DIN 6797, DIN 6798 A): зубья торчат наружу от корня радиуса rr до наружного диаметра d2,
  отверстие — чистая окружность d1. Тело = кольцо d1…rr плюс N зубьев (секторы rr…d2).
- Внутренние зубья (DIN 6798 J): зубья торчат внутрь от корня rr до внутреннего диаметра d1, наружный край —
  чистая окружность d2. Тело = кольцо rr…d2 плюс N зубьев (секторы d1…rr).

Объём = площадь контура × h. Площадь контура считается по теореме Грина: у дуг радиус r вклад (r²/2)·Δθ,
у радиальных отрезков вклад нулевой. Формула точная для того, что строит build().
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

# Правила вывода условных размеров (mode -> корень зубьев, число зубьев, доля зуба в шаге).
# rr = r1 + root_frac·w; N = max(min_n, round(π·d2 / (n_divisor·w))); ширина зуба = duty·шаг.
_PARAMS = {
    "ext": {"root_frac": 0.5, "n_divisor": 2.0, "min_n": 6, "duty": 0.5},    # DIN 6797: широкие плоские зубья
    "ser": {"root_frac": 0.7, "n_divisor": 0.8, "min_n": 8, "duty": 0.4},   # DIN 6798 A: узкие частые зубья
    "int": {"root_frac": 0.5, "n_divisor": 1.2, "min_n": 8, "duty": 0.5},   # DIN 6798 J: внутренние зубья
}


def _geometry(dims, mode: str):
    """Радиусы (r1, r2, корень rr), число зубьев N, ширина зуба tw и паза sw (рад) по правилам формы."""
    p = _PARAMS[mode]
    r1 = dims["d1"] / 2.0
    r2 = dims["d2"] / 2.0
    w = r2 - r1
    rr = r1 + p["root_frac"] * w
    n = max(p["min_n"], int(round(math.pi * 2.0 * r2 / (p["n_divisor"] * w))))
    pitch = 2.0 * math.pi / n
    tw = p["duty"] * pitch
    return r1, r2, rr, n, tw, pitch - tw


def _tooth_outline(sk, r_tip, r_root, n, tw, sw) -> None:
    """Замкнутый зубчатый контур: дуги на r_tip (вершины зубьев) и r_root (дно пазов), радиальные стенки."""
    pitch = tw + sw
    for k in range(n):
        c = k * pitch
        a0 = c - tw / 2.0                 # начало дуги вершины зуба
        a1 = c + tw / 2.0                 # конец вершины зуба = начало стенки паза
        a2 = a1 + sw                      # конец дна паза = начало следующего зуба
        sk.arc(0.0, 0.0, r_tip, math.degrees(a0), math.degrees(a1))
        sk.line(r_tip * math.cos(a1), r_tip * math.sin(a1), r_root * math.cos(a1), r_root * math.sin(a1))
        sk.arc(0.0, 0.0, r_root, math.degrees(a1), math.degrees(a2))
        sk.line(r_root * math.cos(a2), r_root * math.sin(a2), r_tip * math.cos(a2), r_tip * math.sin(a2))


def _outline_area(r_tip, r_root, n, tw, sw) -> float:
    """Площадь, ограниченная зубчатым контуром (теорема Грина по дугам)."""
    return n * (0.5 * r_tip * r_tip * tw + 0.5 * r_root * r_root * sw)


def _tooth_check(dims, length):
    _need(dims, ("d1", "d2", "h"), "шайба зубчатая")
    _positive(dims, ("d1", "d2", "h"))
    if dims["d2"] <= dims["d1"]:
        raise ShapeError("наружный диаметр шайбы d2 должен быть больше внутреннего d1")


def _tooth_volume(dims, mode: str):
    r1, r2, rr, n, tw, sw = _geometry(dims, mode)
    if mode == "int":
        area = math.pi * r2 * r2 - _outline_area(r1, rr, n, tw, sw)
    else:
        area = _outline_area(r2, rr, n, tw, sw) - math.pi * r1 * r1
    return area * dims["h"]


def _tooth_build(part, dims, mode: str):
    r1, r2, rr, n, tw, sw = _geometry(dims, mode)
    with part.sketch("XOZ") as sk:
        if mode == "int":
            sk.circle(0.0, 0.0, r2)                 # наружный край чистый
            _tooth_outline(sk, r1, rr, n, tw, sw)   # отверстие-звезда (зубья внутрь)
        else:
            _tooth_outline(sk, r2, rr, n, tw, sw)   # наружный зубчатый край
            sk.circle(0.0, 0.0, r1)                 # отверстие чистое
    part.extrude(sk, dims["h"], direction="reverse")   # тело ниже плоскости XOZ


# --- конкретные формы ----------------------------------------------------------------------------------
def _ext_check(dims, length):
    _tooth_check(dims, length)


def _ext_volume(dims, length):
    return _tooth_volume(dims, "ext")


def _ext_build(part, dims, length):
    _tooth_build(part, dims, "ext")


def _ser_check(dims, length):
    _tooth_check(dims, length)


def _ser_volume(dims, length):
    return _tooth_volume(dims, "ser")


def _ser_build(part, dims, length):
    _tooth_build(part, dims, "ser")


def _int_check(dims, length):
    _tooth_check(dims, length)


def _int_volume(dims, length):
    return _tooth_volume(dims, "int")


def _int_build(part, dims, length):
    _tooth_build(part, dims, "int")


# --- чертёж --------------------------------------------------------------------------------------------
def _tooth_outline_points(cx, cy, r_tip, r_root, n, tw, sw, steps: int = 16) -> list:
    """Точки зубчатого контура для вида сверху (дуги аппроксимируются ломаной)."""
    pts: list = []
    pitch = tw + sw
    for k in range(n):
        c = k * pitch
        a0 = c - tw / 2.0
        a1 = c + tw / 2.0
        a2 = a1 + sw
        for i in range(steps):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + r_tip * math.cos(a), cy + r_tip * math.sin(a)))
        pts.append((cx + r_root * math.cos(a1), cy + r_root * math.sin(a1)))
        for i in range(steps):
            a = a1 + (a2 - a1) * i / steps
            pts.append((cx + r_root * math.cos(a), cy + r_root * math.sin(a)))
        pts.append((cx + r_tip * math.cos(a2), cy + r_tip * math.sin(a2)))
    return pts


def _draw_tooth(dims, mode: str) -> Drawing:
    d1, d2, h = dims["d1"], dims["d2"], dims["h"]
    r1, r2, rr, n, tw, sw = _geometry(dims, mode)
    gap = 0.18 * d2
    text = 0.03 * d2 + 0.3
    prims: list = []
    # вид сбоку (разрез по оси): две стенки кольца
    for sign in (-1, 1):
        x_in, x_out = sign * d1 / 2, sign * d2 / 2
        prims += _poly([(x_in, 0), (x_out, 0), (x_out, -h), (x_in, -h)])
    prims += [Line(-d1 / 2, 0, d1 / 2, 0, THIN), Line(-d1 / 2, -h, d1 / 2, -h, THIN)]
    _center_v(prims, 0, gap * 0.5, -h - gap * 0.5)
    dim_h(prims, -d2 / 2, d2 / 2, 0, gap, f"d2 {num(d2)}", text)
    dim_h(prims, -d1 / 2, d1 / 2, -h, -h - gap, f"d1 {num(d1)}", text)
    dim_v(prims, -h, 0, d2 / 2, d2 / 2 + gap, f"h {num(h)}", text)
    side = (-d2 / 2 - gap * 0.6, -h - gap * 1.8, d2 / 2 + gap * 2.8, gap * 1.8)
    # вид сверху: зубчатый контур и окружность
    cx = side[2] + gap + r2
    cy = -h / 2
    if mode == "int":
        prims.append(Circle(cx, cy, r2))
        prims += _poly(_tooth_outline_points(cx, cy, r1, rr, n, tw, sw))
    else:
        prims += _poly(_tooth_outline_points(cx, cy, r2, rr, n, tw, sw))
        prims.append(Circle(cx, cy, r1))
    _center_h(prims, cx - r2 - gap * 0.5, cx + r2 + gap * 0.5, cy)
    _center_v(prims, cx, cy - r2 - gap * 0.5, cy + r2 + gap * 0.5)
    top = (cx - r2 - gap * 0.6, cy - r2 - gap * 0.6, cx + r2 + gap * 0.6, cy + r2 + gap * 0.6)
    caption = ("Разрез по оси", "слева"), ("Вид сверху (зубья условные)", "справа")
    return _finish(prims, [side, top], caption)


def draw_tooth_ext(dims, length=None) -> Drawing:
    return _draw_tooth(dims, "ext")


def draw_tooth_ser(dims, length=None) -> Drawing:
    return _draw_tooth(dims, "ser")


def draw_tooth_int(dims, length=None) -> Drawing:
    return _draw_tooth(dims, "int")


SHAPES: dict = {
    "washer_tooth_ext": Shape("washer_tooth_ext", "Шайба зубчатая с наружными зубьями (зубья широкие)",
                              ("d1", "d2", "h"), False, "", _ext_check, _ext_volume, _ext_build),
    "washer_tooth_ser": Shape("washer_tooth_ser", "Шайба зубчатая с наружными зубьями (зубья узкие, частые)",
                              ("d1", "d2", "h"), False, "", _ser_check, _ser_volume, _ser_build),
    "washer_tooth_int": Shape("washer_tooth_int", "Шайба зубчатая с внутренними зубьями",
                              ("d1", "d2", "h"), False, "", _int_check, _int_volume, _int_build),
}

DRAWERS: dict = {"washer_tooth_ext": draw_tooth_ext, "washer_tooth_ser": draw_tooth_ser,
                "washer_tooth_int": draw_tooth_int}

LEGENDS: dict = {
    "washer_tooth_ext": [("d1", "внутренний диаметр", "d1"), ("d2", "наружный диаметр", "d2"), ("h", "толщина", "h")],
    "washer_tooth_ser": [("d1", "внутренний диаметр", "d1"), ("d2", "наружный диаметр", "d2"), ("h", "толщина", "h")],
    "washer_tooth_int": [("d1", "внутренний диаметр", "d1"), ("d2", "наружный диаметр", "d2"), ("h", "толщина", "h")],
}

# drawing импортируется после словарей: shapes и drawing подгружают модули форм друг из друга.
from .drawing import (Circle, Line, THIN, dim_h, dim_v, num, _poly, _center_h, _center_v, _finish, Drawing)  # noqa: E402
