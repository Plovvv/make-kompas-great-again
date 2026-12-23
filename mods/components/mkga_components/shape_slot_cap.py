"""Форма C07: заглушка для паза (пластиковая лента-крышка) по моделям СОБЕРИЗАВОД.

Сечение: верхняя полоска шириной W лежит на профиле, две пружинящие ножки с зацепом уходят в паз. Сечение
выдавливается на заданную длину (ось Z, посередине), верх сечения в плоскости y = 0, ножки ниже.
"""

from __future__ import annotations

from .shapes import Point, Shape, ShapeError, _need, _positive

NAMES = ("A", "W", "t", "rt", "H", "N", "E", "yb", "T", "yt", "G", "V", "yv", "U", "yu", "I")


def _section(dims) -> list[Point]:
    """Замкнутый контур против часовой стрелки: правая половина сверху вниз и обратно по внутренней стороне."""
    H, t = dims["H"], dims["t"]
    y = lambda h: h - H     # высоты в таблице отсчитаны от низа ножек
    right = [(dims["A"] / 2, y(H)), (dims["W"] / 2, y(H - dims["rt"])), (dims["W"] / 2, y(H - t)),
             (dims["N"] / 2, y(H - t)), (dims["E"] / 2, y(dims["yb"])), (dims["T"] / 2, y(dims["yt"])),
             (dims["G"] / 2, y(0.0)), (dims["V"] / 2, y(dims["yv"])), (dims["U"] / 2, y(dims["yu"])),
             (dims["I"] / 2, y(H - t))]
    out: list[Point] = []
    for p in right:
        if not out or abs(out[-1][0] - p[0]) > 1e-9 or abs(out[-1][1] - p[1]) > 1e-9:
            out.append(p)
    return list(reversed(out)) + [(-x, yy) for x, yy in out]


def _area(points) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2.0


def _check(dims, length):
    _need(dims, NAMES, "заглушка паза")
    _positive(dims, tuple(n for n in NAMES if n != "rt"))
    if not 0 <= dims["rt"] < dims["t"] < dims["H"]:
        raise ShapeError("толщина полоски должна быть меньше высоты заглушки, а скругление меньше толщины")
    if not dims["I"] < dims["N"] <= dims["W"] or not dims["V"] < dims["G"]:
        raise ShapeError("внутренняя ширина ножек должна быть меньше наружной")
    if length is None or length <= 0:
        raise ShapeError("длина заглушки должна быть больше нуля")


def _volume(dims, length):
    return _area(_section(dims)) * float(length)


def _build(part, dims, length):
    with part.sketch("XOY") as sk:
        sk.polyline(_section(dims))
    part.extrude(sk, float(length), direction="middle")


def draw_slot_cap(dims, length=None) -> Drawing:
    W, H = dims["W"], dims["H"]
    size = max(W, H)
    gap, text = 0.25 * size, 0.08 * size
    prims: list = []
    prims += _poly(_section(dims))
    _center_v(prims, 0.0, -H - gap * 0.3, gap * 0.3)
    dim_h(prims, -W / 2, W / 2, 0.0, gap, f"W {num(W)}", text)
    dim_h(prims, -dims["E"] / 2, dims["E"] / 2, -H + dims["yb"], -H - gap, f"E {num(dims['E'])}", text)
    dim_v(prims, -H, 0.0, W / 2, W / 2 + gap, f"H {num(H)}", text)
    region = (-W / 2 - gap, -H - gap * 1.8, W / 2 + gap * 2.5, gap * 1.8)
    return _finish(prims, [region], (("Сечение", "длина l " + num(float(length or 1000.0))),))


SHAPES: dict = {
    "slot_cap": Shape("slot_cap", "Заглушка для паза", NAMES, True, "", _check, _volume, _build),
}
DRAWERS: dict = {"slot_cap": draw_slot_cap}
LEGENDS: dict = {"slot_cap": [("W", "ширина полоски", "W"), ("H", "полная высота", "H"),
                              ("E", "ширина по зацепам", "E"), ("t", "толщина полоски", "t"), ("l", "длина", "")]}

from .drawing import Drawing, _center_v, _finish, _poly, dim_h, dim_v, num  # noqa: E402
