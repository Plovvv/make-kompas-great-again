"""Формы C07: пазовые сухари с лапкой, с шариковым фиксатором и двойные (СОБЕРИЗАВОД), по чертежам и моделям STEP.

Общее поперечное сечение (плоскость XOY): шейка шириной b в пазу, полки шириной B, внизу боковые грани (прямые, R = 0,
или дугой радиуса R) до плоского низа шириной bb. y = 0 это верх шейки, тело ниже, полная высота H, h это высота от
низа до полок, hc от низа до верха боковых граней. Сечение выдавливается на длину L вдоль паза (ось Z).

`tab_nut`: сухарь с пружинной лапкой толщиной ts: средняя линия лапки идёт из боковой грани (x0, y0) через перегиб
(x1, y1) к концу (x2, y2); ниже тела в лапке вырез шириной s (остаются две ветви). Прямая лапка: (x1, y1) = (x2, y2).
`ball_nut`: сухарь с шариковым фиксатором: резьба на расстоянии zt, шарик на расстоянии zb от середины длины; шарик
показан выступающим из нижней грани сегментом сферы диаметром db на высоту hp.
`double_nut`: двойной сухарь: два резьбовых отверстия с шагом s и, если d2 > 0, отверстие под установочный винт.

Не моделируются скругления рёбер, фаски резьбовых отверстий, гнездо шарика внутри сухаря, канавки на гранях и
скруглённая форма выреза лапки.
"""

from __future__ import annotations

import math

from .shape_end_cap_corner import _area, _points, _sketch
from .shapes import Shape, ShapeError, _need, _positive, internal_minor_diameter

BODY = ("B", "b", "H", "h", "hc", "bb", "R", "L")
TAB_NAMES = ("d", "P") + BODY + ("ts", "s", "x0", "y0", "x1", "y1", "x2", "y2")
BALL_NAMES = ("d", "P") + BODY + ("zt", "zb", "db", "hp")
DOUBLE_NAMES = ("d", "P") + BODY + ("s", "d2", "P2")


def _arc(p, q, radius):
    """Дуга против часовой стрелки от p к q: ("A", центр, радиус, угол0, угол1)."""
    mx, my = (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    chord = math.hypot(dx, dy)
    lift = math.sqrt(radius * radius - chord * chord / 4.0)
    centre = (mx - dy / chord * lift, my + dx / chord * lift)
    a0 = math.degrees(math.atan2(p[1] - centre[1], p[0] - centre[0]))
    a1 = math.degrees(math.atan2(q[1] - centre[1], q[0] - centre[0]))
    return ("A", centre, radius, a0, a0 + (a1 - a0) % 360.0)


def _section(dims):
    """Контур сечения против часовой стрелки: отрезки и дуги боковых граней."""
    b, big, low = dims["b"] / 2.0, dims["B"] / 2.0, dims["bb"] / 2.0
    bottom, shoulder, flank = -dims["H"], -(dims["H"] - dims["h"]), -(dims["H"] - dims["hc"])
    R = dims["R"]

    def side(p, q):
        return _arc(p, q, R) if R else ("L", p, q)

    path = [(big, flank), (big, shoulder), (b, shoulder), (b, 0.0), (-b, 0.0), (-b, shoulder), (-big, shoulder),
            (-big, flank)]
    out = [("L", (-low, bottom), (low, bottom)), side((low, bottom), path[0])]
    out += [("L", p, q) for p, q in zip(path, path[1:]) if math.dist(p, q) > 1e-9]
    out.append(side(path[-1], (-low, bottom)))
    return out


def _hole(d, pitch) -> float:
    return internal_minor_diameter(d, pitch)


def _check_body(dims, what):
    _positive(dims, ("d", "P", "B", "b", "H", "h", "hc", "bb", "L"))
    if not (dims["b"] <= dims["B"] and dims["bb"] < dims["B"]):
        raise ShapeError(f"{what}: шейка и низ не могут быть шире полок")
    if not 0 < dims["hc"] <= dims["h"] <= dims["H"]:
        raise ShapeError(f"{what}: высоты должны идти по порядку: грани hc, полки h, полная H")
    chord = math.hypot((dims["B"] - dims["bb"]) / 2.0, dims["hc"])
    if dims["R"] and dims["R"] < chord / 2.0:
        raise ShapeError(f"{what}: радиус боковой грани мал")
    if _hole(dims["d"], dims["P"]) >= min(dims["b"], dims["L"]):
        raise ShapeError(f"{what}: резьба не помещается в шейке")


def _body_volume(dims, holes) -> float:
    total = _area(_section(dims)) * dims["L"]
    return total - sum(_hole_volume(dims, _hole(d, p) / 2.0) for d, p in holes)


def _bottom(dims, x: float) -> float:
    """Высота нижней границы сечения (y < 0) на расстоянии x от середины."""
    low, big = dims["bb"] / 2.0, dims["B"] / 2.0
    y0, y1 = -dims["H"], -(dims["H"] - dims["hc"])
    if x <= low:
        return y0
    if not dims["R"]:
        return y0 + (y1 - y0) * (x - low) / (big - low)
    _a, (cx, cy), radius, _a0, _a1 = _arc((low, y0), (big, y1), dims["R"])
    return cy - math.sqrt(radius * radius - (x - cx) ** 2)


def _hole_volume(dims, r: float) -> float:
    """Объём, который сквозное отверстие радиуса r вынимает из тела: шире плоского низа оно проходит через боковые
    грани и вынимает меньше полного цилиндра."""
    total = math.pi * r * r * dims["H"]
    if r <= dims["bb"] / 2.0:
        return total
    nodes = ((-0.8611363115940526, 0.3478548451374538), (-0.3399810435848563, 0.6521451548625461),
             (0.3399810435848563, 0.6521451548625461), (0.8611363115940526, 0.3478548451374538))
    start = math.asin(dims["bb"] / 2.0 / r)
    step = (math.pi / 2.0 - start) / 32
    for i in range(32):                                     # x = r·sin θ, по обе стороны от середины
        for node, weight in nodes:
            th = start + step * (i + 0.5 + node / 2.0)
            lifted = _bottom(dims, r * math.sin(th)) + dims["H"]
            total -= 2.0 * weight * step / 2.0 * lifted * 2.0 * r * r * math.cos(th) ** 2
    return total


def _body_build(part, dims, z_start, holes):
    """Тело от z_start до z_start + L и сквозные резьбовые отверстия: holes = [(z, d, P)]."""
    with part.sketch("XOY", z_start) as sk:
        _sketch(sk, _section(dims), 0.0)
    part.extrude(sk, dims["L"])
    for z, d, pitch in holes:
        with part.sketch("XOZ") as hole:
            hole.circle(0.0, -z, _hole(d, pitch) / 2.0)
        part.cut_extrude(hole, direction="both")
    for radius in sorted({_hole(d, pitch) / 2.0 for _z, d, pitch in holes}):
        part.thread_all(radius)                           # резьба в каждом отверстии этого радиуса


# --- лапка ----------------------------------------------------------------------------------------------------------
def _tab(dims):
    """Многоугольник лапки в плоскости XOY: средняя линия, раздвинутая на ts в стороны."""
    line = [(dims["x0"], dims["y0"]), (dims["x1"], dims["y1"])]
    if math.dist(line[1], (dims["x2"], dims["y2"])) > 1e-9:
        line.append((dims["x2"], dims["y2"]))
    half = dims["ts"] / 2.0
    normals = []
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        length = math.hypot(bx - ax, by - ay)
        normals.append((-(by - ay) / length, (bx - ax) / length))

    def offset(sign):
        out = []
        for i, (x, y) in enumerate(line):
            before, after = normals[max(i - 1, 0)], normals[min(i, len(normals) - 1)]
            k = sign * half / (1.0 + before[0] * after[0] + before[1] * after[1])
            out.append((x + k * (before[0] + after[0]), y + k * (before[1] + after[1])))
        return out

    return offset(1.0) + offset(-1.0)[::-1]


def _clip(points, a, b):
    """Часть многоугольника слева от прямой a -> b."""
    def side(p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    out = []
    for p, q in zip(points, points[1:] + points[:1]):
        sp, sq = side(p), side(q)
        if sp >= 0:
            out.append(p)
        if sp * sq < 0:
            k = sp / (sp - sq)
            out.append((p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k))
    return out


def _polygon_area(points) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2.0


def _lower_body(dims):
    """Выпуклая часть сечения ниже полок (дуги заменены частой ломаной), обход против часовой стрелки."""
    shoulder = -(dims["H"] - dims["h"])
    pts = [p for p in _points(_section(dims), 2000) if p[1] <= shoulder + 1e-9]
    out = [p for i, p in enumerate(pts) if math.dist(p, pts[i - 1]) > 1e-9]
    return out


def _tab_volume(dims) -> float:
    tab, low = _tab(dims), -dims["H"]
    far = 10.0 * (dims["B"] + dims["H"] + abs(dims["y2"]))
    above = _clip(tab, (-far, low), (far, low))
    below = _clip(tab, (far, low), (-far, low))
    body = _lower_body(dims)
    inside = above
    for a, b in zip(body, body[1:] + body[:1]):
        inside = _clip(inside, a, b) if inside else inside
    free = _polygon_area(above) - (_polygon_area(inside) if inside else 0.0)
    return free * dims["L"] + _polygon_area(below) * (dims["L"] - dims["s"])


def _check_tab(dims, length):
    _need(dims, TAB_NAMES, "сухарь с лапкой")
    _check_body(dims, "сухарь с лапкой")
    _positive(dims, ("ts", "s"))
    if not dims["s"] < dims["L"]:
        raise ShapeError("вырез лапки шире самой лапки")
    if not dims["y0"] < -(dims["H"] - dims["h"]) or not dims["y1"] < -dims["H"] or dims["y2"] > dims["y1"] + 1e-9:
        raise ShapeError("лапка должна начинаться под полками и уходить вниз за тело сухаря")


def _volume_tab(dims, length):
    return _body_volume(dims, [(dims["d"], dims["P"])]) + _tab_volume(dims)


def _build_tab(part, dims, length):
    _body_build(part, dims, -dims["L"] / 2.0, [(0.0, dims["d"], dims["P"])])
    tab = _tab(dims)
    with part.sketch("XOY") as sk:
        sk.polyline(tab)
    part.extrude(sk, dims["L"], direction="middle")
    low = -dims["H"]
    depth = low - min(y for _x, y in tab) + 1.0
    with part.sketch("YOZ") as notch:                     # эскиз YOZ: x это -Z детали, y это -Y
        notch.rect(-dims["s"] / 2.0, -low, dims["s"], depth)
    part.cut_extrude(notch, direction="both")


# --- шариковый фиксатор и двойной сухарь ------------------------------------------------------------------------------
def _cap_volume(dims) -> float:
    return math.pi * dims["hp"] ** 2 * (1.5 * dims["db"] - dims["hp"]) / 3.0


def _check_ball(dims, length):
    _need(dims, BALL_NAMES, "сухарь с фиксатором")
    _check_body(dims, "сухарь с фиксатором")
    _positive(dims, ("db", "hp"))
    half, r = dims["L"] / 2.0, dims["db"] / 2.0
    if not dims["hp"] <= r:
        raise ShapeError("шарик не может выступать больше чем на радиус")
    if abs(dims["zb"]) + r > half or abs(dims["zt"]) + dims["d"] / 2.0 >= half:
        raise ShapeError("отверстие или шарик выходят за торец сухаря")
    if abs(dims["zt"] - dims["zb"]) <= (dims["d"] + dims["db"]) / 2.0:
        raise ShapeError("шарик пересекается с резьбовым отверстием")


def _volume_ball(dims, length):
    return _body_volume(dims, [(dims["d"], dims["P"])]) + _cap_volume(dims)


def _build_ball(part, dims, length):
    # Начало координат под шариком: вращение идёт вокруг оси OY.
    zb, r, hp, low = dims["zb"], dims["db"] / 2.0, dims["hp"], -dims["H"]
    _body_build(part, dims, -dims["L"] / 2.0 - zb, [(dims["zt"] - zb, dims["d"], dims["P"])])
    centre = low - hp + r
    a = math.sqrt(hp * (2.0 * r - hp))
    with part.sketch("XOY") as ball:
        ball.line(0.0, low - hp, 0.0, low)
        ball.line(0.0, low, a, low)
        ball.arc(0.0, centre, r, 270.0, math.degrees(math.atan2(low - centre, a)) % 360.0)
    part.revolve(ball, axis="OY")


def _double_holes(dims):
    holes = [(-dims["s"] / 2.0, dims["d"], dims["P"]), (dims["s"] / 2.0, dims["d"], dims["P"])]
    return holes + ([(0.0, dims["d2"], dims["P2"])] if dims["d2"] else [])


def _check_double(dims, length):
    _need(dims, DOUBLE_NAMES, "двойной сухарь")
    _check_body(dims, "двойной сухарь")
    _positive(dims, ("s",))
    if dims["s"] + dims["d"] >= dims["L"] or dims["s"] <= dims["d"] + dims["d2"]:
        raise ShapeError("отверстия не помещаются по длине сухаря")


def _volume_double(dims, length):
    return _body_volume(dims, [(d, p) for _z, d, p in _double_holes(dims)])


def _build_double(part, dims, length):
    _body_build(part, dims, -dims["L"] / 2.0, _double_holes(dims))


# --- чертёж ----------------------------------------------------------------------------------------------------------
def _draw(dims, holes, tab=None, ball=None) -> Drawing:
    """Вид с торца и вид сверху."""
    big, L, top = dims["B"], dims["L"], dims["H"]
    size = max(big, L)
    gap, text = 0.2 * size, 0.06 * size
    prims: list = []
    prims += _poly(_points(_section(dims)))
    lowest = -top
    if tab:
        prims += _poly(tab)
        lowest = min(y for _x, y in tab)
    if ball:
        a = math.sqrt(ball[1] * (ball[0] - ball[1]))
        prims += _rect(-a, -top - ball[1], a, -top)
        lowest = -top - ball[1]
    dim_h(prims, -dims["b"] / 2, dims["b"] / 2, 0.0, gap, f"b {num(dims['b'])}", text)
    dim_h(prims, -big / 2, big / 2, -(top - dims["hc"]), gap * 2.0, f"B {num(big)}", text)
    dim_v(prims, -top, 0.0, -big / 2, -big / 2 - gap, f"H {num(top)}", text)
    cy = lowest - gap * 1.6 - L / 2
    prims += _rect(-big / 2, cy - L / 2, big / 2, cy + L / 2)
    for x in (-dims["b"] / 2, dims["b"] / 2):
        prims.append(Line(x, cy - L / 2, x, cy + L / 2, THIN))
    for z, d, _p in holes:
        prims += [Circle(0.0, cy - z, _hole(d, _p) / 2.0, OUTLINE), Circle(0.0, cy - z, d / 2.0, THIN)]
    dim_v(prims, cy - L / 2, cy + L / 2, big / 2, big / 2 + gap, f"L {num(L)}", text)
    region = (-big / 2 - gap * 2.0, cy - L / 2 - gap * 0.6, big / 2 + gap * 2.0, gap * 2.8)
    return _finish(prims, [region], (("Вид с торца и сверху", f"резьба M{num(dims['d'])} насквозь"),))


def draw_tab(dims, length=None) -> Drawing:
    return _draw(dims, [(0.0, dims["d"], dims["P"])], tab=_tab(dims))


def draw_ball(dims, length=None) -> Drawing:
    return _draw(dims, [(dims["zt"], dims["d"], dims["P"])], ball=(dims["db"], dims["hp"]))


def draw_double(dims, length=None) -> Drawing:
    return _draw(dims, _double_holes(dims))


SHAPES: dict = {
    "tab_nut": Shape("tab_nut", "Сухарь пазовый с лапкой", TAB_NAMES, False, "internal", _check_tab, _volume_tab,
                     _build_tab),
    "ball_nut": Shape("ball_nut", "Сухарь пазовый с фиксатором", BALL_NAMES, False, "internal", _check_ball,
                      _volume_ball, _build_ball, volume_tol=1e-3),
    "double_nut": Shape("double_nut", "Сухарь пазовый двойной", DOUBLE_NAMES, False, "internal", _check_double,
                        _volume_double, _build_double),
}
DRAWERS: dict = {"tab_nut": draw_tab, "ball_nut": draw_ball, "double_nut": draw_double}
_LEGEND = [("B", "ширина по полкам", "B"), ("b", "ширина шейки в пазу", "b"), ("H", "высота", "H"),
           ("L", "длина вдоль паза", "L"), ("d", "резьба", "d")]
LEGENDS: dict = {"tab_nut": _LEGEND, "ball_nut": _LEGEND, "double_nut": _LEGEND}

from .drawing import Circle, Drawing, Line, OUTLINE, THIN, _finish, _poly, _rect, dim_h, dim_v, num  # noqa: E402
