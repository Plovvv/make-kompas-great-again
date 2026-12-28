"""Формы C07: торцевые заглушки с непрямоугольным контуром (СОБЕРИЗАВОД A797-A800), по чертежам и моделям STEP.

Пластина толщиной t с бортиком: изнутри выемка на глубину t − top, стенка wall. Из дна выходят штырьки-трубочки
(наружный диаметр d, отверстие di глубиной hb от конца штырька, вылет p ниже бортика), которые входят в отверстия
профиля. Эскиз в плоскости XOZ, пластина выше неё, штырьки ниже.

`end_cap_sector` (30×30R45, 40×40R45): кольцевой сектор: широкая выпуклая дуга радиуса Rw с концами (±a1, v1), узкая
вогнутая дуга радиуса Rn с концами (±a2, v2), боковые стороны прямые; главный штырёк в начале координат и два малых
(±xs, vs). `end_cap_triangle` (40×40T): квадрат A×A со срезанным по диагонали углом (остаются стороны e); главный
штырёк в c от обеих сторон, малый в cs. `end_cap_bend` (80×80.22.R90): Г-образный контур с дугой радиуса A/2 снаружи;
два главных штырька в центрах крайних клеток и четыре малых в es от краёв.

Не моделируются скругления углов и кромок, прорези и фаски штырьков, рёбра и логотип.
"""

from __future__ import annotations

import math

from .shape_end_cap_corner import _area, _points, _sketch
from .shapes import Shape, ShapeError, _need, _positive

COMMON = ("t", "top", "wall", "d", "di", "p", "hb", "ds", "dsi")
SECTOR = ("a1", "v1", "Rw", "a2", "v2", "Rn", "xs", "vs") + COMMON
TRIANGLE = ("A", "e", "c", "cs") + COMMON
BEND = ("A", "es") + COMMON


def _lines(points):
    return [("L", p, q) for p, q in zip(points, points[1:] + points[:1])]


def _angle(centre, p):
    return math.degrees(math.atan2(p[1] - centre[1], p[0] - centre[0]))


def _sector(dims, off: float):
    """Контур сектора против часовой стрелки, отступив внутрь на off."""
    a1, v1, a2, v2 = dims["a1"], dims["v1"], dims["a2"], dims["v2"]
    wide_c = (0.0, v1 - math.sqrt(dims["Rw"] ** 2 - a1 ** 2))
    narrow_c = (0.0, v2 - math.sqrt(dims["Rn"] ** 2 - a2 ** 2))
    Rw, Rn = dims["Rw"] - off, dims["Rn"] + off
    length = math.hypot(a1 - a2, v1 - v2)
    ux, uy = (a1 - a2) / length, (v1 - v2) / length          # вдоль правой стороны, от узкой дуги к широкой
    start = (a2 - uy * off, v2 + ux * off)

    def meet(centre, radius):
        dx, dy = start[0] - centre[0], start[1] - centre[1]
        b = dx * ux + dy * uy
        k = -b + math.sqrt(b * b - (dx * dx + dy * dy - radius * radius))
        return start[0] + ux * k, start[1] + uy * k

    n, w = meet(narrow_c, Rn), meet(wide_c, Rw)
    nl, wl = (-n[0], n[1]), (-w[0], w[1])
    top = ("A", wide_c, Rw, _angle(wide_c, w), _angle(wide_c, wl))
    a0, a1_ = _angle(narrow_c, n), _angle(narrow_c, nl)
    # Узкая дуга вогнутая: обход слева направо идёт по часовой стрелке, для площади углы убывают.
    return [("L", n, w), top, ("L", wl, nl), ("A", narrow_c, Rn, a1_, a0)]


def _triangle(dims, off: float):
    """Контур треугольной заглушки: начало координат в центре главного штырька, углы квадрата в (-c, -c)…"""
    A, e, c = dims["A"], dims["e"], dims["c"]
    cut = A + e - off * math.sqrt(2)                          # сумма координат на диагональном срезе
    pts = [(off, off), (A - off, off), (A - off, cut - (A - off)), (cut - (A - off), A - off), (off, A - off)]
    return _lines([(x - c, y - c) for x, y in pts])


def _bend(dims, off: float):
    """Контур Г-образной заглушки с дугой: квадраты справа сверху и слева снизу, четверть круга слева сверху."""
    half = dims["A"] / 2.0
    R = half - off
    return [("L", (-off, off), (half - off, off)), ("L", (half - off, off), (half - off, half - off)),
            ("L", (half - off, half - off), (0.0, half - off)), ("A", (0.0, 0.0), R, 90.0, 180.0),
            ("L", (-R, 0.0), (-R, -half + off)), ("L", (-R, -half + off), (-off, -half + off)),
            ("L", (-off, -half + off), (-off, off))]


def _bend_outline(dims):
    half = dims["A"] / 2.0
    return [("L", (0.0, 0.0), (half, 0.0)), ("L", (half, 0.0), (half, half)), ("L", (half, half), (0.0, half)),
            ("A", (0.0, 0.0), half, 90.0, 180.0), ("L", (-half, 0.0), (-half, -half)),
            ("L", (-half, -half), (0.0, -half)), ("L", (0.0, -half), (0.0, 0.0))]


def _pins(kind, dims):
    """Штырьки: (x, y, наружный диаметр, отверстие, глубина отверстия от конца)."""
    deep = dims["t"] - dims["top"] + dims["p"]
    big = (dims["d"], dims["di"], dims["hb"] or deep)
    small = (dims["ds"], dims["dsi"], deep)
    if kind == "sector":
        return [(0.0, 0.0) + big, (-dims["xs"], dims["vs"]) + small, (dims["xs"], dims["vs"]) + small]
    if kind == "triangle":
        k = dims["cs"] - dims["c"]
        return [(0.0, 0.0) + big, (k, k) + small]
    half, mid, es = dims["A"] / 2.0, dims["A"] / 4.0, dims["es"]
    far = half - es
    return [(mid, mid) + big, (-mid, -mid) + big, (far, far) + small, (far, es) + small, (-far, -far) + small,
            (-es, -far) + small]


def _contours(kind, dims):
    if kind == "sector":
        return _sector(dims, 0.0), _sector(dims, dims["wall"])
    if kind == "triangle":
        return _triangle(dims, 0.0), _triangle(dims, dims["wall"])
    return _bend_outline(dims), _bend(dims, dims["wall"])


def _check(kind, names, dims):
    _need(dims, names, "заглушка торцевая")
    _positive(dims, ("t", "top", "wall", "d", "di", "p", "ds", "dsi"))
    if not dims["top"] < dims["t"] or not dims["di"] < dims["d"] or not dims["dsi"] < dims["ds"]:
        raise ShapeError("дно должно быть тоньше заглушки, а отверстия штырьков уже самих штырьков")
    if not 0 <= dims["hb"] <= dims["t"] - dims["top"] + dims["p"]:
        raise ShapeError("отверстие штырька глубже самого штырька")
    if kind == "sector":
        _positive(dims, ("a1", "a2", "Rw", "Rn"))
        if not (dims["a2"] < dims["a1"] < dims["Rw"] and dims["a2"] < dims["Rn"] and dims["v2"] < 0 < dims["v1"]):
            raise ShapeError("сектор задан неверно: узкая сторона снизу, широкая сверху, штырёк между ними")
    elif kind == "triangle":
        if not (0 < dims["e"] < dims["A"] and 0 < dims["cs"] < dims["c"] < dims["A"] / 2):
            raise ShapeError("срез и штырьки должны помещаться в квадрате")
    elif not 0 < dims["es"] < dims["A"] / 4:
        raise ShapeError("малые штырьки должны стоять у краёв")


def _volume(kind, dims):
    outline, cavity = _contours(kind, dims)
    c = dims["t"] - dims["top"]
    total = _area(outline) * dims["t"] - _area(cavity) * c
    for _x, _y, d, di, deep in _pins(kind, dims):
        total += math.pi / 4.0 * (d * d * (c + dims["p"]) - di * di * deep)
    return total


def _draw_segments(sk, segments):
    """Как `_sketch`, но дуга с убывающим углом (вогнутая) рисуется против часовой стрелки от конца к началу."""
    fixed = [(s[0], s[1], s[2], s[4], s[3]) if s[0] == "A" and s[4] < s[3] else s for s in segments]
    _sketch(sk, fixed, 0.0)


def _build(part, kind, dims):
    outline, cavity = _contours(kind, dims)
    c = dims["t"] - dims["top"]
    with part.sketch("XOZ") as plate:
        _draw_segments(plate, outline)
    part.extrude(plate, dims["t"])
    with part.sketch("XOZ") as hollow:
        _draw_segments(hollow, cavity)
    part.cut_extrude(hollow, c)
    pins = _pins(kind, dims)
    for x, y, d, _di, _deep in pins:
        with part.sketch("XOZ") as peg:
            peg.circle(x, y, d / 2.0)
        part.extrude(peg, c, direction="both", depth2=dims["p"])
    for x, y, _d, di, deep in pins:
        with part.sketch("XOZ", -dims["p"]) as bore:
            bore.circle(x, y, di / 2.0)
        part.cut_extrude(bore, deep, direction="normal")


def _draw(kind, dims) -> Drawing:
    """Вид изнутри (сторона, которая входит в профиль) и вид сбоку."""
    outline, cavity = _contours(kind, dims)
    t, p = dims["t"], dims["p"]
    pts = _points(outline, 24)
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    size = max(x1 - x0, y1 - y0)
    gap, text = 0.18 * size, 0.055 * size
    prims: list = []
    prims += _poly(pts)
    prims += _poly(_points(cavity, 24), THIN)
    for x, y, d, di, _deep in _pins(kind, dims):
        prims += [Circle(x, y, d / 2.0, OUTLINE), Circle(x, y, di / 2.0, THIN)]
    dim_h(prims, x0, x1, y1, y1 + gap, num(round(x1 - x0, 1)), text)
    dim_v(prims, y0, y1, x0, x0 - gap, num(round(y1 - y0, 1)), text)
    base = y0 - gap * 1.4 - t
    prims += _rect(x0, base, x1, base + t)
    for x, _y, d, _di, _deep in _pins(kind, dims):
        prims += _rect(x - d / 2, base - p, x + d / 2, base)
    dim_v(prims, base, base + t, x1, x1 + gap, f"t {num(t)}", text)
    dim_v(prims, base - p, base, x1, x1 + gap, f"p {num(p)}", text)
    region = (x0 - gap * 2.0, base - p - gap * 0.6, x1 + gap * 2.0, y1 + gap * 1.8)
    return _finish(prims, [region], (("Вид изнутри и сбоку", "штырьки входят в отверстия торца профиля"),))


SHAPES: dict = {}
DRAWERS: dict = {}
LEGENDS: dict = {}
for _kind, _names, _title in (("sector", SECTOR, "Заглушка торцевая секторная"),
                              ("triangle", TRIANGLE, "Заглушка торцевая треугольная"),
                              ("bend", BEND, "Заглушка торцевая угловая с дугой")):
    _id = f"end_cap_{_kind}"
    SHAPES[_id] = Shape(_id, _title, _names, False, "",
                        lambda dims, length, k=_kind, n=_names: _check(k, n, dims),
                        lambda dims, length, k=_kind: _volume(k, dims),
                        lambda part, dims, length, k=_kind: _build(part, k, dims))
    DRAWERS[_id] = lambda dims, length=None, k=_kind: _draw(k, dims)
    LEGENDS[_id] = [("t", "толщина крышки", "t"), ("p", "вылет штырьков", "p")]

from .drawing import Circle, Drawing, OUTLINE, THIN, _finish, _poly, _rect, dim_h, dim_v, num  # noqa: E402
