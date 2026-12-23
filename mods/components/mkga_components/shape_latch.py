"""Форма C07: защёлка-засов для профиля (СОБЕРИЗАВОД A493, A494, A495), по чертежам и моделям STEP производителя.

Две накладки-обоймы (скруглённые пластины с двумя отверстиями) на лицевой стороне, под ними засов-планка, на ней
головка левого штифта, штифт с шайбой на конце засова и фиксирующий винт с большой головкой над второй накладкой.
Положение «закрыто». Лицевая сторона накладок y = 0, остальное ниже (y < 0): накладки толщиной t, засов толщиной ts,
далее штифты. Начало координат по X это центр первой накладки и левого конца засова.

Упрощения: потайные гнёзда отверстий накладок, скобка-направляющая засова и скругления не моделируются; все
вертикальные детали одно тело с пластинами (штифт и винт начинаются внутри них).
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("E", "p", "W", "H", "hs", "dh", "t", "ws", "ts", "Dl", "zl", "dp", "Dn", "zp", "hn", "ds", "Dk", "zk", "hk")


def _obround_area(width: float, length: float) -> float:
    r = width / 2.0
    return math.pi * r * r + width * (length - width)


def check(dims, length):
    _need(dims, NAMES, "защёлка")
    _positive(dims, NAMES)
    if dims["H"] <= dims["W"]:
        raise ShapeError("высота накладки H должна быть больше её ширины W")
    if dims["hs"] + dims["dh"] >= dims["H"]:
        raise ShapeError("отверстия накладки не помещаются: hs + dh должно быть меньше H")
    if dims["p"] <= dims["W"]:
        raise ShapeError("накладки перекрываются: расстояние p должно быть больше ширины W")
    if dims["E"] <= dims["p"]:
        raise ShapeError("штифт засова должен быть правее винта: E больше p")
    tb = dims["t"] + dims["ts"]
    for z, h, name in ((dims["zl"], 0.0, "левый штифт"), (dims["zp"], dims["hn"], "штифт засова"),
                       (dims["zk"], dims["hk"], "винт")):
        if z - h <= tb:
            raise ShapeError(f"{name} не выступает из-под засова: высота должна быть больше t + ts и головки")
    if dims["ds"] >= dims["Dk"] or dims["dp"] >= dims["Dn"]:
        raise ShapeError("головка должна быть шире стержня")
    if max(dims["Dl"], dims["Dn"], dims["Dk"]) / 2.0 >= dims["ws"] / 2.0:
        raise ShapeError("головки шире засова: уменьшите их или увеличьте ws")


def volume(dims, length):
    d = dims
    tb = d["t"] + d["ts"]
    plates = 2.0 * d["t"] * (_obround_area(d["W"], d["H"]) - 2.0 * math.pi * (d["dh"] / 2.0) ** 2)
    strap = d["ts"] * _obround_area(d["ws"], d["E"] + d["ws"])
    left = math.pi * (d["Dl"] / 2.0) ** 2 * (d["zl"] - tb)
    pin = (math.pi * (d["dp"] / 2.0) ** 2 * (d["zp"] - d["hn"] - tb) + math.pi * (d["Dn"] / 2.0) ** 2 * d["hn"])
    knob = (math.pi * (d["ds"] / 2.0) ** 2 * (d["zk"] - d["hk"] - tb) + math.pi * (d["Dk"] / 2.0) ** 2 * d["hk"])
    return plates + strap + left + pin + knob


def _obround_h(sk, x0, x1, r):
    """Горизонтальная скруглённая пластина: центры закруглений в (x0, 0) и (x1, 0), радиус r."""
    sk.line(x0, -r, x1, -r)
    sk.arc(x1, 0.0, r, 270.0, 90.0)
    sk.line(x1, r, x0, r)
    sk.arc(x0, 0.0, r, 90.0, 270.0)


def _obround_v(sk, xc, c, r):
    """Вертикальная скруглённая пластина: центры закруглений в (xc, ±c), радиус r."""
    sk.line(xc + r, -c, xc + r, c)
    sk.arc(xc, c, r, 0.0, 180.0)
    sk.line(xc - r, c, xc - r, -c)
    sk.arc(xc, -c, r, 180.0, 360.0)


def build(part, dims, length):
    d = dims
    t, ts = d["t"], d["ts"]
    c, r = d["H"] / 2.0 - d["W"] / 2.0, d["W"] / 2.0
    for xc in (0.0, d["p"]):
        with part.sketch("XOZ") as sk:
            _obround_v(sk, xc, c, r)
        part.extrude(sk, t, direction="reverse")
    with part.sketch("XOZ") as holes:
        for xc in (0.0, d["p"]):
            for z in (-d["hs"] / 2.0, d["hs"] / 2.0):
                holes.circle(xc, z, d["dh"] / 2.0)
    part.cut_extrude(holes, t + 1.0, direction="reverse")
    with part.sketch("XOZ", offset=-t) as strap:
        _obround_h(strap, 0.0, d["E"], d["ws"] / 2.0)
    part.extrude(strap, ts, direction="reverse")
    # левый штифт: от лицевой стороны насквозь через накладку и засов
    with part.sketch("XOZ") as left:
        left.circle(0.0, 0.0, d["Dl"] / 2.0)
    part.extrude(left, d["zl"], direction="reverse")
    # штифт на конце засова: стержень от верха засова, шайба на конце
    with part.sketch("XOZ", offset=-t) as shank:
        shank.circle(d["E"], 0.0, d["dp"] / 2.0)
    part.extrude(shank, d["zp"] - d["hn"] - t + 1.0, direction="reverse")
    with part.sketch("XOZ", offset=-(d["zp"] - d["hn"])) as head:
        head.circle(d["E"], 0.0, d["Dn"] / 2.0)
    part.extrude(head, d["hn"], direction="reverse")
    # фиксирующий винт над второй накладкой
    with part.sketch("XOZ") as screw:
        screw.circle(d["p"], 0.0, d["ds"] / 2.0)
    part.extrude(screw, d["zk"] - d["hk"] + 1.0, direction="reverse")
    with part.sketch("XOZ", offset=-(d["zk"] - d["hk"])) as knob:
        knob.circle(d["p"], 0.0, d["Dk"] / 2.0)
    part.extrude(knob, d["hk"], direction="reverse")


def draw(dims, length=None):
    """Вид на лицевую сторону: накладки, засов, головки."""
    from .drawing import Circle, Line, OUTLINE, _finish, _poly, dim_h, dim_v, num
    d = dims
    r, c = d["W"] / 2.0, d["H"] / 2.0 - d["W"] / 2.0
    steps = 24

    def arc(cx, cy, rad, a0, a1):
        return [(cx + rad * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                 cy + rad * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]

    prims: list = []
    for xc in (0.0, d["p"]):
        pts = arc(xc, c, r, 0, 180) + arc(xc, -c, r, 180, 360)
        prims += _poly(pts)
        for z in (-d["hs"] / 2.0, d["hs"] / 2.0):
            prims.append(Circle(xc, z, d["dh"] / 2.0, OUTLINE))
    sr = d["ws"] / 2.0
    prims += _poly(arc(d["E"], 0.0, sr, -90, 90) + arc(0.0, 0.0, sr, 90, 270))
    for x, dia in ((0.0, d["Dl"]), (d["E"], d["Dn"]), (d["p"], d["Dk"])):
        prims.append(Circle(x, 0.0, dia / 2.0, OUTLINE))
    gap = 0.18 * d["H"]
    size = gap / 3.5
    dim_h(prims, -r, d["E"] + sr, -d["H"] / 2.0, -d["H"] / 2.0 - gap, f"{num(d['E'] + sr + r)}", size)
    dim_v(prims, -d["H"] / 2.0, d["H"] / 2.0, d["E"] + sr, d["E"] + sr + gap, f"H {num(d['H'])}", size)
    dim_h(prims, 0.0, d["p"], d["H"] / 2.0, d["H"] / 2.0 + gap, f"p {num(d['p'])}", size)
    return _finish(prims, [(-r - gap, -d["H"] / 2.0 - 2 * gap, d["E"] + sr + 2 * gap, d["H"] + 3.5 * gap)])


SHAPES = {"latch_bolt": Shape("latch_bolt", "Защёлка-засов с двумя накладками", NAMES, False, "", check, volume, build)}
DRAWERS = {"latch_bolt": draw}
LEGENDS = {"latch_bolt": [
    ("E", "засов: между центрами концов", "E"), ("p", "между центрами накладок", "p"), ("W", "ширина накладки", "W"),
    ("H", "высота накладки", "H"), ("hs", "между отверстиями", "hs"), ("dh", "диаметр отверстий", "dh"),
    ("t", "толщина накладки", "t"), ("ws", "ширина засова", "ws"), ("ts", "толщина засова", "ts"),
    ("Dl", "головка левого штифта", "Dl"), ("zl", "высота левого штифта", "zl"), ("dp", "стержень штифта", "dp"),
    ("Dn", "головка штифта", "Dn"), ("zp", "высота штифта", "zp"), ("hn", "толщина головки штифта", "hn"),
    ("ds", "стержень винта", "ds"), ("Dk", "головка винта", "Dk"), ("zk", "высота винта", "zk"),
    ("hk", "толщина головки винта", "hk")]}
