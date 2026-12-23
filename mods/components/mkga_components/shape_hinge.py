"""Форма C07: петля для профиля (раскрыта на 180°) по чертежам и моделям СОБЕРИЗАВОД.

Две створки одной плитой W×H толщиной t (тыльная сторона, которой петля прилегает к профилю, это y = -t; лицевая
y = 0), по оси шарнира (ось Z, на высоте za от тыльной стороны) цилиндр Dk, разделённый двумя прорезями ширины g
на три звена, и ось dp длиной Lp. Четыре отверстия d под винты с потайным гнездом D (глубиной cs, ступенями).

Упрощения: створки не поворачиваются, скругления углов и рёбра не моделируются, гнездо под винт ступенчатое
(две ступени вместо конуса), звенья шарнира и створки одно тело.
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("W", "H", "t", "za", "Dk", "g", "dp", "Lp", "hx", "hy", "d", "D", "cs")


def _axis(dims) -> tuple[float, float, float]:
    """(высота оси над лицевой стороной, радиус шарнира, половина хорды на лицевой стороне)."""
    ya, r = dims["za"] - dims["t"], dims["Dk"] / 2.0
    return ya, r, math.sqrt(max(r * r - ya * ya, 0.0))


def _cap_area(r: float, ya: float) -> float:
    """Площадь круга радиуса r с центром на высоте ya >= 0 выше прямой y = 0."""
    return r * r * (math.pi - math.acos(ya / r)) + ya * math.sqrt(max(r * r - ya * ya, 0.0))


def _check(dims, length):
    _need(dims, NAMES, "петля")
    _positive(dims, ("W", "H", "t", "Dk", "dp", "Lp", "hx", "hy", "d", "D", "cs", "g"))
    ya, r, half = _axis(dims)
    if not 0 <= ya < r:
        raise ShapeError("ось шарнира должна быть не ниже лицевой стороны и внутри его радиуса")
    if ya - r < -dims["t"] - 1e-9 or dims["dp"] / 2.0 > min(r, ya + dims["t"]) - 1e-9:
        raise ShapeError("шарнир и ось не должны выступать за тыльную сторону петли")
    if not dims["d"] < dims["D"] or dims["cs"] >= dims["t"]:
        raise ShapeError("гнездо под головку должно быть шире отверстия и мельче створки")
    if dims["hx"] / 2.0 - dims["D"] / 2.0 < r or dims["hx"] / 2.0 + dims["D"] / 2.0 > dims["W"] / 2.0:
        raise ShapeError("отверстия не помещаются между шарниром и краем створки")
    if dims["hy"] / 2.0 + dims["D"] / 2.0 > dims["H"] / 2.0 or dims["hy"] < dims["D"]:
        raise ShapeError("отверстия не помещаются по высоте створки")
    if dims["Lp"] <= dims["H"] or dims["g"] >= dims["H"] / 6.0:
        raise ShapeError("ось должна быть длиннее створки, а прорезь уже звена")


def _volume(dims, length):
    W, H, t, g = dims["W"], dims["H"], dims["t"], dims["g"]
    ya, r, _ = _axis(dims)
    cap, pr = _cap_area(r, ya), dims["dp"] / 2.0
    pin_above = _cap_area(pr, ya) if ya < pr else math.pi * pr * pr
    body = (W * t + cap) * H - 2.0 * g * cap + pin_above * 2.0 * g + math.pi * pr * pr * (dims["Lp"] - H)
    d, D, cs = dims["d"], dims["D"], dims["cs"]
    mid = (D + d) / 2.0
    hole = math.pi / 4.0 * (d * d * t + (D * D - d * d) * cs / 2.0 + (mid * mid - d * d) * cs / 2.0)
    return body - 4.0 * hole


def _build(part, dims, length):
    W, H, t, g = dims["W"], dims["H"], dims["t"], dims["g"]
    ya, r, half = _axis(dims)
    angle = math.degrees(math.asin(ya / r))
    with part.sketch("XOY") as sk:
        sk.line(-W / 2, -t, W / 2, -t)
        sk.line(W / 2, -t, W / 2, 0)
        sk.line(W / 2, 0, half, 0)
        sk.arc(0.0, ya, r, -angle % 360.0, 180.0 + angle)
        sk.line(-half, 0, -W / 2, 0)
        sk.line(-W / 2, 0, -W / 2, -t)
    part.extrude(sk, H, direction="middle")
    with part.sketch("XOZ") as slots:                          # y эскиза это -Z
        for z in (-H / 6.0, H / 6.0):
            slots.rect(-r, -z - g / 2.0, 2 * r, g)
    part.cut_extrude(slots, ya + r + 1.0)
    with part.sketch("XOY") as pin:
        pin.circle(0.0, ya, dims["dp"] / 2.0)
    part.extrude(pin, dims["Lp"], direction="middle")
    d, D, cs = dims["d"], dims["D"], dims["cs"]
    spots = [(x * dims["hx"] / 2.0, y * dims["hy"] / 2.0) for x in (-1, 1) for y in (-1, 1)]
    for diameter, depth in ((D, cs / 2.0), ((D + d) / 2.0, cs)):
        with part.sketch("XOZ") as seats:
            for x, z in spots:
                seats.circle(x, -z, diameter / 2.0)
        part.cut_extrude(seats, depth, direction="reverse")
    with part.sketch("XOZ") as holes:
        for x, z in spots:
            holes.circle(x, -z, d / 2.0)
    part.cut_extrude(holes, direction="both")


def draw_hinge(dims, length=None) -> Drawing:
    """Вид спереди (на лицевую сторону) и вид с торца."""
    W, H, t, Lp = dims["W"], dims["H"], dims["t"], dims["Lp"]
    ya, r, half = _axis(dims)
    size = max(W, H)
    gap, text = 0.16 * size, 0.05 * size
    prims: list = []
    prims += _rect(-W / 2, -H / 2, W / 2, H / 2)
    for x in (-r, r):
        prims.append(Line(x, -H / 2, x, H / 2, OUTLINE))
    for z in (-H / 6.0, H / 6.0):
        prims += [Line(-r, z - dims["g"] / 2, r, z - dims["g"] / 2, OUTLINE),
                  Line(-r, z + dims["g"] / 2, r, z + dims["g"] / 2, OUTLINE)]
    for end in (-1, 1):
        prims += _rect(-dims["dp"] / 2, min(end * H / 2, end * Lp / 2), dims["dp"] / 2, max(end * H / 2, end * Lp / 2))
    for x in (-dims["hx"] / 2, dims["hx"] / 2):
        for y in (-dims["hy"] / 2, dims["hy"] / 2):
            prims += [Circle(x, y, dims["D"] / 2.0, OUTLINE), Circle(x, y, dims["d"] / 2.0, OUTLINE)]
    dim_h(prims, -W / 2, W / 2, Lp / 2, Lp / 2 + gap, f"W {num(W)}", text)
    dim_h(prims, -dims["hx"] / 2, dims["hx"] / 2, -Lp / 2, -Lp / 2 - gap, f"hx {num(dims['hx'])}", text)
    dim_v(prims, -H / 2, H / 2, -W / 2, -W / 2 - gap, f"H {num(H)}", text)
    dim_v(prims, -dims["hy"] / 2, dims["hy"] / 2, W / 2, W / 2 + gap, f"hy {num(dims['hy'])}", text)
    base = -Lp / 2 - gap * 2.4 - (ya + r)
    prims += _rect(-W / 2, base - t, W / 2, base)
    prims += [Circle(0.0, base + ya, r, OUTLINE), Circle(0.0, base + ya, dims["dp"] / 2.0, THIN)]
    dim_v(prims, base - t, base, W / 2, W / 2 + gap, f"t {num(t)}", text)
    dim_h(prims, -r, r, base + ya + r, base + ya + r + gap, f"Dk {num(dims['Dk'])}", text)
    region = (-W / 2 - gap * 2.0, base - t - gap * 0.6, W / 2 + gap * 2.0, Lp / 2 + gap * 1.8)
    return _finish(prims, [region], (("Вид спереди и с торца", "отверстия d " + num(dims["d"]) + ", гнёзда D " + num(dims["D"])),))


SHAPES: dict = {
    "hinge": Shape("hinge", "Петля", NAMES, False, "", _check, _volume, _build),
}
DRAWERS: dict = {"hinge": draw_hinge}
LEGENDS: dict = {"hinge": [("W", "ширина раскрытой петли", "W"), ("H", "высота створки", "H"),
                           ("t", "толщина створки", "t"), ("Dk", "диаметр шарнира", "Dk"),
                           ("hx", "между отверстиями поперёк оси", "hx"), ("hy", "между отверстиями вдоль оси", "hy")]}

from .drawing import Circle, Drawing, Line, OUTLINE, THIN, _finish, _rect, dim_h, dim_v, num  # noqa: E402
