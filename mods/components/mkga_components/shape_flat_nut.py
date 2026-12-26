"""Форма C07: сухарь пазовый плоский (пластина с бобышкой в паз) по чертежам и моделям СОБЕРИЗАВОД.

Пластина L×W толщиной t: прямоугольная со скруглёнными углами rc (R = 0) или с дугами радиуса R на торцах.
Под пластиной бобышка диаметром d и высотой h, смещённая вдоль пластины на e. Через обе идёт отверстие di под
резьбу M с шагом P. Пластина лежит над плоскостью XOZ (y от 0 до t), бобышка ниже.

Не моделируются скругления рёбер (R0,2...R0,5) и фаска бобышки.
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("M", "P", "L", "W", "t", "R", "rc", "d", "h", "e", "di")


def _ends(dims):
    """Торцевые дуги: центр правой дуги по X, половина угла дуги и половина прямой стороны."""
    L, W, R = dims["L"], dims["W"], dims["R"]
    a = math.asin(W / 2.0 / R)
    cx = L / 2.0 - R
    return cx, a, cx + R * math.cos(a)


def _check(dims, length):
    _need(dims, NAMES, "плоский сухарь")
    _positive(dims, ("M", "P", "L", "W", "t", "d", "h", "di"))
    if dims["R"] and dims["R"] < dims["W"] / 2.0:
        raise ShapeError("радиус торцевой дуги меньше половины ширины")
    if dims["R"] and _ends(dims)[2] <= 0:
        raise ShapeError("дуги на торцах пересекаются")
    if not 0 <= dims["rc"] < min(dims["L"], dims["W"]) / 2.0:
        raise ShapeError("скругление углов не помещается")
    if not dims["di"] < dims["d"] <= dims["W"] or abs(dims["e"]) + dims["d"] / 2.0 > dims["L"] / 2.0:
        raise ShapeError("бобышка должна помещаться под пластиной и быть шире отверстия")


def _plate_area(dims) -> float:
    L, W, R = dims["L"], dims["W"], dims["R"]
    if not R:
        return L * W - (4.0 - math.pi) * dims["rc"] ** 2
    _cx, a, x = _ends(dims)
    return 2.0 * x * W + 2.0 * R * R * (a - math.sin(a) * math.cos(a))


def _volume(dims, length):
    hole = math.pi * dims["di"] ** 2 / 4.0
    boss = math.pi * dims["d"] ** 2 / 4.0
    return _plate_area(dims) * dims["t"] + boss * dims["h"] - hole * (dims["t"] + dims["h"])


def _outline_sketch(sk, dims):
    L, W, R = dims["L"], dims["W"], dims["R"]
    if not R:
        from .shape_end_cap import _outline
        _outline(sk, L, W, dims["rc"])
        return
    cx, a, x = _ends(dims)
    deg = math.degrees(a)
    sk.line(-x, -W / 2.0, x, -W / 2.0)
    sk.arc(cx, 0.0, R, 360.0 - deg, deg)
    sk.line(x, W / 2.0, -x, W / 2.0)
    sk.arc(-cx, 0.0, R, 180.0 - deg, 180.0 + deg)


def _build(part, dims, length):
    with part.sketch("XOZ") as plate:
        _outline_sketch(plate, dims)
    part.extrude(plate, dims["t"])
    with part.sketch("XOZ") as boss:
        boss.circle(dims["e"], 0.0, dims["d"] / 2.0)
    part.extrude(boss, dims["h"], direction="reverse")
    with part.sketch("XOZ") as hole:
        hole.circle(dims["e"], 0.0, dims["di"] / 2.0)
    part.cut_extrude(hole, direction="both")
    part.thread(dims["di"] / 2.0, start_near=(dims["e"], dims["t"], 0.0))


def draw(dims, length=None):
    """Вид сверху и вид сбоку."""
    from .drawing import Circle, OUTLINE, THIN, _finish, _rect, dim_h, dim_v, num
    L, W, t, h, e, d = dims["L"], dims["W"], dims["t"], dims["h"], dims["e"], dims["d"]
    size = max(L, W)
    gap, text = 0.16 * size, 0.06 * size
    prims: list = []
    prims += _rect(-L / 2, -W / 2, L / 2, W / 2)
    prims += [Circle(e, 0.0, dims["di"] / 2.0, OUTLINE), Circle(e, 0.0, dims["M"] / 2.0, THIN)]
    dim_h(prims, -L / 2, L / 2, W / 2, W / 2 + gap, f"L {num(L)}", text)
    dim_v(prims, -W / 2, W / 2, -L / 2, -L / 2 - gap, f"W {num(W)}", text)
    base = -W / 2 - gap * 1.6 - t
    prims += _rect(-L / 2, base, L / 2, base + t)
    prims += _rect(e - d / 2, base - h, e + d / 2, base)
    dim_h(prims, e - d / 2, e + d / 2, base - h, base - h - gap * 0.6, f"d {num(d)}", text)
    dim_v(prims, base, base + t, L / 2, L / 2 + gap, f"t {num(t)}", text)
    dim_v(prims, base - h, base, L / 2, L / 2 + gap, f"h {num(h)}", text)
    region = (-L / 2 - gap * 2.0, base - h - gap * 1.4, L / 2 + gap * 2.0, W / 2 + gap * 1.8)
    return _finish(prims, [region], (("Вид сверху и сбоку", f"резьба M{num(dims['M'])} насквозь"),))


SHAPES = {"flat_nut": Shape("flat_nut", "Сухарь пазовый плоский", NAMES, False, "internal", _check, _volume, _build)}
DRAWERS = {"flat_nut": draw}
LEGENDS = {"flat_nut": [("L", "длина", "L"), ("W", "ширина", "W"), ("t", "толщина пластины", "t"),
                        ("d", "бобышка", "d"), ("h", "высота бобышки", "h"), ("M", "резьба", "M")]}
