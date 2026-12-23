"""Форма C07: сухарь пазовый (и квадратная гайка для паза) по чертежам СОБЕРИЗАВОД.

Поперечное сечение (по пазу): шейка шириной b входит в паз, полки шириной B лежат под губками паза, снизу скосы до
ширины bb. Сечение выдавливается на длину L вдоль паза. Ось резьбы это OY, верх шейки в плоскости XOZ, тело ниже.
На обоих входах отверстия фаска c×45°. Квадратная гайка это та же форма с B = b = bb, h = H, hc = 0, c = 0.
"""

from __future__ import annotations

import math

from .shapes import Point, Shape, ShapeError, _need, _positive, internal_minor_diameter

NAMES = ("d", "P", "B", "b", "H", "h", "hc", "bb", "L", "c")


def _section(dims) -> list[Point]:
    """Сечение в плоскости XOY против часовой стрелки; y = 0 верх, y = -H низ."""
    b, big, bb = dims["b"] / 2.0, dims["B"] / 2.0, dims["bb"] / 2.0
    top, shoulder, bevel = dims["H"], dims["h"], dims["hc"]
    right = [(bb, -top), (big, -(top - bevel)), (big, -(top - shoulder)), (b, -(top - shoulder)), (b, 0.0)]
    points = right + [(-x, y) for x, y in reversed(right)]
    out: list[Point] = []
    for p in points:
        if not out or math.dist(out[-1], p) > 1e-9:
            out.append(p)
    # Точки на одной прямой (квадратная гайка) убираются: КОМПАСу они не мешают, но чертежу и тестам лишние.
    keep = []
    for i, p in enumerate(out):
        a, c = out[i - 1], out[(i + 1) % len(out)]
        if abs((p[0] - a[0]) * (c[1] - a[1]) - (p[1] - a[1]) * (c[0] - a[0])) > 1e-9:
            keep.append(p)
    return keep


def _area(points) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2.0


def _hole(dims) -> float:
    return internal_minor_diameter(dims["d"], dims["P"])


def _check(dims, length):
    _need(dims, NAMES, "сухарь")
    _positive(dims, ("d", "P", "B", "b", "H", "h", "bb", "L"))
    if not dims["b"] <= dims["B"] or not dims["bb"] <= dims["B"]:
        raise ShapeError("ширина шейки и низа не может быть больше ширины полок")
    if not 0 <= dims["hc"] <= dims["h"] <= dims["H"]:
        raise ShapeError("высоты должны идти по порядку: скос hc, полка h, полная H")
    radius = _hole(dims) / 2.0 + dims["c"]
    if dims["c"] < 0 or 2.0 * dims["c"] >= dims["H"] or radius >= min(dims["b"], dims["bb"], dims["L"]) / 2.0:
        raise ShapeError("фаска отверстия не помещается в сухаре")
    if dims["d"] >= dims["L"]:
        raise ShapeError("резьба шире самого сухаря")


def _volume(dims, length):
    r = _hole(dims) / 2.0
    c = dims["c"]
    chamfers = 2.0 * math.pi * c * c * (r + c / 3.0)
    return _area(_section(dims)) * dims["L"] - math.pi * r * r * dims["H"] - chamfers


def _build(part, dims, length):
    with part.sketch("XOY") as sk:
        sk.polyline(_section(dims))
    part.extrude(sk, dims["L"], direction="middle")
    r, c, top = _hole(dims) / 2.0, dims["c"], dims["H"]
    with part.sketch("XOZ") as hole:
        hole.circle(0, 0, r)
    part.cut_extrude(hole, direction="both")
    if c > 0:
        for face, into in ((0.0, -1.0), (-top, 1.0)):
            with part.sketch("XOY") as cone:
                cone.polyline([(0.0, face), (r + c, face), (r, face + into * c), (0.0, face + into * c)])
            part.revolve(cone, axis="OY", cut=True)
    part.thread(r, start_near=(0.0, 0.0, 0.0))


def draw_slot_block(dims, length=None) -> Drawing:
    """Сечение поперёк паза (вид с торца) и вид сверху."""
    big, b, bb, top = dims["B"], dims["b"], dims["bb"], dims["H"]
    shoulder, bevel, L, d = dims["h"], dims["hc"], dims["L"], dims["d"]
    size = max(big, L)
    gap, text = 0.22 * size, 0.07 * size
    prims: list = []
    prims += _poly(_section(dims))
    for x in (-_hole(dims) / 2.0, _hole(dims) / 2.0):
        prims.append(Line(x, -top, x, 0.0, HIDDEN))
    _center_v(prims, 0.0, -top - gap * 0.3, gap * 0.3)
    dim_h(prims, -b / 2, b / 2, 0.0, gap, f"b {num(b)}", text)
    dim_h(prims, -big / 2, big / 2, -(top - shoulder), gap * 2.0, f"B {num(big)}", text)
    dim_v(prims, -top, 0.0, -big / 2, -big / 2 - gap, f"H {num(top)}", text)
    if bevel:
        dim_h(prims, -bb / 2, bb / 2, -top, -top - gap, f"bb {num(bb)}", text)
        dim_v(prims, -top, -(top - shoulder), big / 2, big / 2 + gap, f"h {num(shoulder)}", text)
    cy = -top - gap * 2.6 - L / 2
    prims += _rect(-big / 2, cy - L / 2, big / 2, cy + L / 2)
    for x in {b / 2, bb / 2} - {big / 2}:
        prims += [Line(-x, cy - L / 2, -x, cy + L / 2, THIN), Line(x, cy - L / 2, x, cy + L / 2, THIN)]
    prims += [Circle(0.0, cy, _hole(dims) / 2.0, OUTLINE), Circle(0.0, cy, d / 2.0, THIN)]
    dim_v(prims, cy - L / 2, cy + L / 2, big / 2, big / 2 + gap, f"L {num(L)}", text)
    region = (-big / 2 - gap * 2.0, cy - L / 2 - gap * 0.6, big / 2 + gap * 2.0, gap * 2.8)
    return _finish(prims, [region], (("Вид с торца и сверху", f"резьба M{num(d)} насквозь"),))


SHAPES: dict = {
    "slot_block": Shape("slot_block", "Сухарь пазовый", NAMES, False, "internal", _check, _volume, _build),
}
DRAWERS: dict = {"slot_block": draw_slot_block}
LEGENDS: dict = {"slot_block": [("B", "ширина по полкам", "B"), ("b", "ширина шейки в пазу", "b"),
                                ("bb", "ширина низа", "bb"), ("H", "полная высота", "H"), ("h", "высота до полки", "h"),
                                ("L", "длина вдоль паза", "L"), ("d", "резьба", "d")]}

from .drawing import (Circle, Drawing, HIDDEN, Line, OUTLINE, THIN, _center_v, _finish, _poly, _rect, dim_h,  # noqa: E402
                      dim_v, num)
