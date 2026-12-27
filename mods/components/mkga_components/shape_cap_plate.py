"""Форма C07: алюминиевая торцевая заглушка профиля (пластина на винтах) по чертежам СОБЕРИЗАВОД.

Пластина W×D толщиной t со скруглением углов R и отверстиями d под винты: одним по центру (n = 1) или двумя с
расстоянием s вдоль W (n = 2). Снаружи может быть цековка под головку: диаметр db на глубину hb (0, если нет).
Пластина лежит над торцом профиля: y от 0 до t.
"""

from __future__ import annotations

import math

from .shape_end_cap import _outline
from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("W", "D", "t", "R", "n", "s", "d", "db", "hb")


def _centres(dims):
    return [0.0] if dims["n"] == 1 else [-dims["s"] / 2.0, dims["s"] / 2.0]


def _check(dims, length):
    _need(dims, NAMES, "пластина-заглушка")
    _positive(dims, ("W", "D", "t", "d"))
    if dims["n"] not in (1, 2) or not 0 <= dims["R"] < min(dims["W"], dims["D"]) / 2.0:
        raise ShapeError("отверстий должно быть одно или два, скругление меньше половины стороны")
    if bool(dims["db"]) != bool(dims["hb"]) or (dims["db"] and not (dims["d"] < dims["db"] and 0 < dims["hb"] < dims["t"])):
        raise ShapeError("цековка должна быть шире отверстия и мельче пластины")
    hole = max(dims["d"], dims["db"])
    reach = (dims["s"] / 2.0 if dims["n"] == 2 else 0.0) + hole / 2.0
    if reach >= dims["W"] / 2.0 or hole >= dims["D"] or (dims["n"] == 2 and dims["s"] <= hole):
        raise ShapeError("отверстия не помещаются в пластине")


def _volume(dims, length):
    W, D, t, R, d, db, hb = (dims[k] for k in ("W", "D", "t", "R", "d", "db", "hb"))
    hole = math.pi * d * d / 4.0 * t
    if db:
        hole += math.pi * (db * db - d * d) / 4.0 * hb
    return (W * D - (4.0 - math.pi) * R * R) * t - hole * int(dims["n"])


def _build(part, dims, length):
    with part.sketch("XOZ") as plate:
        _outline(plate, dims["W"], dims["D"], dims["R"])
    part.extrude(plate, dims["t"])
    with part.sketch("XOZ") as holes:
        for x in _centres(dims):
            holes.circle(x, 0.0, dims["d"] / 2.0)
    part.cut_extrude(holes, direction="both")
    if dims["db"]:
        with part.sketch("XOZ", dims["t"]) as seats:
            for x in _centres(dims):
                seats.circle(x, 0.0, dims["db"] / 2.0)
        part.cut_extrude(seats, dims["hb"], direction="reverse")


def draw(dims, length=None):
    """Вид спереди и разрез."""
    from .drawing import Circle, HIDDEN, Line, OUTLINE, _finish, _rect, dim_h, dim_v, num
    W, D, t, d = dims["W"], dims["D"], dims["t"], dims["d"]
    size = max(W, D)
    gap, text = 0.16 * size, 0.055 * size
    prims: list = []
    prims += _rect(-W / 2, -D / 2, W / 2, D / 2)
    for x in _centres(dims):
        prims.append(Circle(x, 0.0, d / 2.0, OUTLINE))
        if dims["db"]:
            prims.append(Circle(x, 0.0, dims["db"] / 2.0, OUTLINE))
    dim_h(prims, -W / 2, W / 2, D / 2, D / 2 + gap * 1.8, f"W {num(W)}", text)
    if dims["n"] == 2:
        dim_h(prims, -dims["s"] / 2, dims["s"] / 2, 0.0, D / 2 + gap * 0.8, f"s {num(dims['s'])}", text)
    dim_v(prims, -D / 2, D / 2, -W / 2, -W / 2 - gap, f"D {num(D)}", text)
    base = -D / 2 - gap * 1.6 - t
    prims += _rect(-W / 2, base, W / 2, base + t)
    for x in _centres(dims):
        for side in (-d / 2.0, d / 2.0):
            prims.append(Line(x + side, base, x + side, base + t, HIDDEN))
    dim_h(prims, _centres(dims)[0] - d / 2, _centres(dims)[0] + d / 2, base, base - gap * 0.7, f"d {num(d)}", text)
    dim_v(prims, base, base + t, W / 2, W / 2 + gap, f"t {num(t)}", text)
    region = (-W / 2 - gap * 2.0, base - gap * 1.5, W / 2 + gap * 2.0, D / 2 + gap * 2.6)
    return _finish(prims, [region], (("Вид спереди и сбоку", "крепится винтами к торцу профиля"),))


SHAPES = {"cap_plate": Shape("cap_plate", "Заглушка алюминиевая на винтах", NAMES, False, "", _check, _volume, _build)}
DRAWERS = {"cap_plate": draw}
LEGENDS = {"cap_plate": [("W", "ширина", "W"), ("D", "высота", "D"), ("t", "толщина", "t"), ("d", "отверстие", "d")]}
