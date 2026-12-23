"""Форма C07: пластиковая ручка-скоба по чертежам и моделям СОБЕРИЗАВОД.

Две ножки и перекладина толщиной tb. Ножки: круглые (round = 1, диаметр W, расстояние между осями C) или
прямоугольные (round = 0, длина lw, ручка общей длиной L). В каждой ножке отверстие d под винт; при D > 0 сверху
к нему идёт колодец D под головку винта, иначе отверстие глухое. Начало координат: уровень, на котором лежит
головка винта (или дно глухого отверстия); крепёжная плоскость ручки y = -hh, верх y = H - hh.
Дуги и скругления верха и перекладины не моделируются.
"""

from __future__ import annotations

import math

from .shapes import Point, Shape, ShapeError, _need, _positive

NAMES = ("round", "C", "L", "W", "H", "tb", "lw", "d", "D", "hh")


def _u_section(dims) -> list[Point]:
    """П-образный контур прямоугольной ручки в плоскости XOY."""
    half, inner = dims["L"] / 2.0, dims["L"] / 2.0 - dims["lw"]
    base, top = -dims["hh"], dims["H"] - dims["hh"]
    under = top - dims["tb"]
    return [(-half, base), (-inner, base), (-inner, under), (inner, under), (inner, base), (half, base),
            (half, top), (-half, top)]


def _check(dims, length):
    _need(dims, NAMES, "ручка")
    _positive(dims, ("C", "L", "W", "H", "tb", "d", "hh"))
    if not dims["hh"] < dims["H"] - 1e-9 or not dims["tb"] < dims["H"]:
        raise ShapeError("отверстие и перекладина должны быть ниже полной высоты ручки")
    if dims["round"]:
        if dims["D"] or dims["C"] < dims["W"] or dims["d"] >= dims["W"]:
            raise ShapeError("у ручки с круглыми ножками колодца нет, расстояние между осями не меньше диаметра")
        if dims["hh"] > dims["H"] - dims["tb"] + 1e-9:
            raise ShapeError("отверстие не должно доходить до перекладины")
    else:
        inner, half = dims["L"] / 2.0 - dims["lw"], dims["L"] / 2.0
        r = max(dims["d"], dims["D"]) / 2.0
        if not inner > 0 or dims["C"] / 2.0 - r < inner or dims["C"] / 2.0 + r > half:
            raise ShapeError("отверстия не помещаются в ножках")
        if max(dims["d"], dims["D"]) >= dims["W"]:
            raise ShapeError("отверстие шире ручки")


def _volume(dims, length):
    W, H, tb, d, D, hh = dims["W"], dims["H"], dims["tb"], dims["d"], dims["D"], dims["hh"]
    if dims["round"]:
        disc = math.pi * W * W / 4.0
        body = dims["C"] * tb * W + 2.0 * disc * H - disc * tb
    else:
        body = (2.0 * dims["lw"] * H + (dims["L"] - 2.0 * dims["lw"]) * tb) * W
    holes = 2.0 * math.pi * d * d / 4.0 * hh
    wells = 2.0 * math.pi * D * D / 4.0 * (H - hh) if D else 0.0
    return body - holes - wells


def _build(part, dims, length):
    W, H, hh, x = dims["W"], dims["H"], dims["hh"], dims["C"] / 2.0
    if dims["round"]:
        with part.sketch("XOZ") as legs:
            legs.circle(-x, 0, W / 2.0)
            legs.circle(x, 0, W / 2.0)
        part.extrude(legs, H - hh, direction="both", depth2=hh)
        with part.sketch("XOY") as bar:
            bar.rect(-x, H - hh - dims["tb"], dims["C"], dims["tb"])
        part.extrude(bar, W, direction="middle")
    else:
        with part.sketch("XOY") as sk:
            sk.polyline(_u_section(dims))
        part.extrude(sk, W, direction="middle")
    with part.sketch("XOZ") as holes:
        holes.circle(-x, 0, dims["d"] / 2.0)
        holes.circle(x, 0, dims["d"] / 2.0)
    part.cut_extrude(holes, direction="reverse")
    if dims["D"]:
        with part.sketch("XOZ") as wells:
            wells.circle(-x, 0, dims["D"] / 2.0)
            wells.circle(x, 0, dims["D"] / 2.0)
        part.cut_extrude(wells, direction="normal")


def draw_handle(dims, length=None) -> Drawing:
    """Вид спереди и вид сверху."""
    W, H, C, L = dims["W"], dims["H"], dims["C"], dims["L"]
    gap, text = 0.2 * H + 4, 0.035 * L
    prims: list = []
    if dims["round"]:
        inner = C / 2.0 - W / 2.0
        outline = [(-C / 2 - W / 2, 0), (-inner, 0), (-inner, H - dims["tb"]), (inner, H - dims["tb"]), (inner, 0),
                   (C / 2 + W / 2, 0), (C / 2 + W / 2, H), (-C / 2 - W / 2, H)]
    else:
        outline = [(x, y + dims["hh"]) for x, y in _u_section(dims)]
    prims += _poly(outline)
    for x in (-C / 2.0, C / 2.0):
        for off in (-dims["d"] / 2.0, dims["d"] / 2.0):
            prims.append(Line(x + off, 0, x + off, dims["hh"], HIDDEN))
        _center_v(prims, x, -gap * 0.3, H + gap * 0.3)
    dim_h(prims, -C / 2, C / 2, 0, -gap, f"C {num(C)}", text)
    dim_h(prims, -L / 2, L / 2, H, H + gap, f"L {num(L)}", text)
    dim_v(prims, 0, H, -L / 2, -L / 2 - gap, f"H {num(H)}", text)
    cy = -gap * 2.4 - W / 2
    prims += _rect(-L / 2, cy - W / 2, L / 2, cy + W / 2)
    for x in (-C / 2.0, C / 2.0):
        prims.append(Circle(x, cy, dims["d"] / 2.0, OUTLINE))
        if dims["D"]:
            prims.append(Circle(x, cy, dims["D"] / 2.0, OUTLINE))
    dim_v(prims, cy - W / 2, cy + W / 2, L / 2, L / 2 + gap, f"W {num(W)}", text)
    region = (-L / 2 - gap * 2.0, cy - W / 2 - gap * 0.6, L / 2 + gap * 2.0, H + gap * 1.8)
    return _finish(prims, [region], (("Вид спереди и сверху", "отверстия d " + num(dims["d"])),))


SHAPES: dict = {
    "handle_u": Shape("handle_u", "Ручка-скоба", NAMES, False, "", _check, _volume, _build),
}
DRAWERS: dict = {"handle_u": draw_handle}
LEGENDS: dict = {"handle_u": [("L", "длина", "L"), ("C", "между отверстиями", "C"), ("H", "высота", "H"),
                              ("W", "ширина", "W"), ("d", "отверстие под винт", "d")]}

from .drawing import Circle, Drawing, HIDDEN, Line, OUTLINE, _center_v, _finish, _poly, _rect, dim_h, dim_v, num  # noqa: E402
