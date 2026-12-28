"""Формы C07: угловая (Г-образная) и четвертная (радиусная) торцевые заглушки СОБЕРИЗАВОД, по чертежам и STEP.

Обе заглушки это пластина толщиной t с бортиком: изнутри выемка на глубину t − top, стенка wall. Из дна выемки
выходят штырьки-трубочки, которые входят в отверстия профиля.

`end_cap_l`: квадрат A×A без одной четверти (профиль 60×60.22 и подобные), три штырька d/di в центрах клеток.
`end_cap_quarter`: четверть круга (радиусный профиль): две прямые стороны A и дуга радиуса Ra (у части деталей
центр дуги чуть за углом). Большой штырёк b/bi в центре квадрата (bp ниже бортика), у части деталей с буртиком cd
высотой ch от дна; малый штырёк d/di в e от прямых сторон; рёбра шириной rib от большого штырька к концам дуги и
к малому штырьку.

Начало координат: плоскость торца профиля y = 0, крышка выше, штырьки ниже. Не моделируются скругление верхней
кромки, конусность штырьков (берётся средний диаметр), защёлки и логотип. R это скругление углов на виде сверху.
"""

from __future__ import annotations

import math

from .shape_end_cap import _chord_area
from .shapes import Shape, ShapeError, _need, _positive

L_NAMES = ("A", "t", "top", "wall", "R", "d", "di", "p")
Q_NAMES = ("A", "Ra", "t", "top", "wall", "R", "b", "bi", "bp", "cd", "ch", "e", "d", "di", "p", "rib")


# --- контуры: отрезки ("L", начало, конец) и дуги против часовой стрелки ("A", центр, радиус, угол0, угол1) -------
def _rounded(points, R):
    """Многоугольник из горизонталей и вертикалей (обход против часовой): выступающие углы скруглены радиусом R."""
    n = len(points)

    def unit(a, b):
        length = math.dist(a, b)
        return (b[0] - a[0]) / length, (b[1] - a[1]) / length

    corners = []
    for i, v in enumerate(points):
        di, do = unit(points[i - 1], v), unit(v, points[(i + 1) % n])
        convex = di[0] * do[1] - di[1] * do[0] > 0
        if not convex or R <= 0:
            corners.append((v, v, None))
            continue
        start = (v[0] - di[0] * R, v[1] - di[1] * R)
        end = (v[0] + do[0] * R, v[1] + do[1] * R)
        centre = (start[0] + do[0] * R, start[1] + do[1] * R)
        a0 = math.degrees(math.atan2(-do[1], -do[0])) % 360.0
        corners.append((start, end, ("A", centre, R, a0, a0 + 90.0)))
    out = []
    for i, (start, end, arc) in enumerate(corners):
        if arc:
            out.append(arc)
        out.append(("L", end, corners[(i + 1) % n][0]))
    return out


def _area(segments) -> float:
    total = 0.0
    for seg in segments:
        if seg[0] == "L":
            (x1, y1), (x2, y2) = seg[1], seg[2]
            total += (x1 * y2 - x2 * y1) / 2.0
        else:
            _, (cx, cy), r, a0, a1 = seg
            a0, a1 = math.radians(a0), math.radians(a1)
            total += (r * r * (a1 - a0) + cx * r * (math.sin(a1) - math.sin(a0))
                      - cy * r * (math.cos(a1) - math.cos(a0))) / 2.0
    return total


def _points(segments, steps: int = 12):
    """Точки контура для эскиза на картинке."""
    out = []
    for seg in segments:
        if seg[0] == "L":
            out.append(seg[1])
        else:
            _, (cx, cy), r, a0, a1 = seg
            out += [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                     cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps)]
    return out


def _sketch(sk, segments, shift: float):
    """Нарисовать контур, перенеся начало координат в центр квадрата A×A (shift = A/2)."""
    for seg in segments:
        if seg[0] == "L":
            (x1, y1), (x2, y2) = seg[1], seg[2]
            sk.line(x1 - shift, y1 - shift, x2 - shift, y2 - shift)
        else:
            _, (cx, cy), r, a0, a1 = seg
            sk.arc(cx - shift, cy - shift, r, a0 % 360.0, a1 % 360.0)


def _l_points(A, off):
    """Г-образный контур, отступив внутрь на off."""
    half = A / 2.0
    return [(off, off), (A - off, off), (A - off, half - off), (half - off, half - off), (half - off, A - off),
            (off, A - off)]


def _offset(dims) -> float:
    """Насколько центр дуги радиуса Ra лежит за прямыми сторонами (дуга проходит через концы сторон длиной A)."""
    A, Ra = dims["A"], dims["Ra"]
    return (math.sqrt(2.0 * Ra * Ra - A * A) - A) / 2.0


def _quarter_outline(dims):
    Ra, R = dims["Ra"], dims["R"]
    o = _offset(dims)
    x = math.sqrt((Ra - R) ** 2 - (R + o) ** 2) - o           # центр скругления у конца дуги: (x, R) и (R, x)
    theta = math.degrees(math.atan2(R + o, x + o))
    big = ("A", (-o, -o), Ra, theta, 90.0 - theta)
    if R <= 0:
        return [("L", (0.0, 0.0), (x, 0.0)), big, ("L", (0.0, x), (0.0, 0.0))]
    return [("L", (R, 0.0), (x, 0.0)), ("A", (x, R), R, 270.0, 360.0 + theta), big,
            ("A", (R, x), R, 90.0 - theta, 180.0), ("L", (0.0, x), (0.0, R)), ("A", (R, R), R, 180.0, 270.0)]


def _quarter_cavity(dims):
    Ri, w = dims["Ra"] - dims["wall"], dims["wall"]
    o = _offset(dims)
    x = math.sqrt(Ri * Ri - (w + o) ** 2) - o
    theta = math.degrees(math.atan2(w + o, x + o))
    return [("L", (w, w), (x, w)), ("A", (-o, -o), Ri, theta, 90.0 - theta), ("L", (w, x), (w, w))]


# --- штырьки и рёбра ----------------------------------------------------------------------------------------------
def _pins(dims):
    """Штырьки: (центр x, центр y, наружный диаметр, отверстие, вылет ниже бортика)."""
    A = dims["A"]
    if "Ra" not in dims:
        centres = [(A / 4, A / 4), (3 * A / 4, A / 4), (A / 4, 3 * A / 4)]
        return [(x, y, dims["d"], dims["di"], dims["p"]) for x, y in centres]
    out = [(A / 2, A / 2, dims["b"], dims["bi"], dims["bp"])]
    if dims["e"]:
        out.append((dims["e"], dims["e"], dims["d"], dims["di"], dims["p"]))
    return out


def _tip_end(dims, v):
    """Где кромка ребра (смещение v от его оси) кончается в середине стенки: расстояние вдоль ребра."""
    A, w = dims["A"], dims["wall"]
    Rm = dims["Ra"] - w / 2.0
    line = math.sqrt(2) * (A / 2 - w / 2) + v
    arc = math.sqrt(Rm * Rm - (v + math.sqrt(2) * (A / 2 + _offset(dims))) ** 2)
    return min(line, arc), line <= arc


def _tip_rib(dims):
    """Контур ребра от центра большого штырька к концу дуги (второе ребро зеркально относительно диагонали)."""
    A, h, w = dims["A"], dims["rib"] / 2.0, dims["wall"]
    o, Rm = _offset(dims), dims["Ra"] - w / 2.0
    k = 1.0 / math.sqrt(2)

    def at(u, v):
        return A / 2 + (u + v) * k, A / 2 + (-u + v) * k

    (u0, low_on_line), (u1, high_on_line) = _tip_end(dims, -h), _tip_end(dims, h)
    points = [at(0.0, -h), at(u0, -h)]
    if low_on_line != high_on_line:                             # угол середины стенки между двумя кромками
        points.append((math.sqrt(Rm * Rm - (w / 2 + o) ** 2) - o, w / 2))
    return points + [at(u1, h), at(0.0, h)]


def _corner_rib(dims):
    """Ребро по диагонали угла, от малого штырька до большого (прямоугольник между центрами)."""
    A, e, h = dims["A"], dims["e"], dims["rib"] / 2.0
    k = h / math.sqrt(2)
    return [(e + k, e - k), (A / 2 + k, A / 2 - k), (A / 2 - k, A / 2 + k), (e - k, e + k)]


def _gauss(f, lo, hi, parts: int = 16) -> float:
    nodes = ((-0.8611363115940526, 0.3478548451374538), (-0.3399810435848563, 0.6521451548625461),
             (0.3399810435848563, 0.6521451548625461), (0.8611363115940526, 0.3478548451374538))
    step, total = (hi - lo) / parts, 0.0
    for i in range(parts):
        mid = lo + step * (i + 0.5)
        total += sum(weight * f(mid + step / 2 * node) for node, weight in nodes) * step / 2
    return total


def _ribs_area(dims) -> float:
    """Площадь рёбер на дне выемки без тех частей, что уже заняты штырьками."""
    h = dims["rib"] / 2.0
    if not h:
        return 0.0
    A, w, Ri = dims["A"], dims["wall"], dims["Ra"] - dims["wall"]
    lift = math.sqrt(2) * (A / 2 + _offset(dims))
    rb, rs = dims["b"] / 2.0, dims["d"] / 2.0

    def tip(v):
        reach = min(math.sqrt(2) * (A / 2 - w) + v, math.sqrt(Ri * Ri - (v + lift) ** 2))
        return reach - math.sqrt(rb * rb - v * v)

    lo, hi = -h, h                                             # где кромка переходит со стенки на дугу
    cut = None
    gap = lambda v: math.sqrt(2) * (A / 2 - w) + v - math.sqrt(Ri * Ri - (v + lift) ** 2)
    if gap(lo) * gap(hi) < 0:
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if gap(mid) * gap(lo) > 0 else (lo, mid)
        cut = lo
    pieces = [-h, h] if cut is None else [-h, cut, h]
    total = 2.0 * sum(_gauss(tip, a, b) for a, b in zip(pieces, pieces[1:]))
    if dims["e"]:
        span = (A / 2 - dims["e"]) * math.sqrt(2)
        total += _gauss(lambda v: span - math.sqrt(rb * rb - v * v) - math.sqrt(rs * rs - v * v), -h, h)
    return total


# --- проверка, объём, построение ------------------------------------------------------------------------------------
def _check_common(dims):
    if not dims["top"] < dims["t"] or not 0 <= dims["R"] <= dims["A"] / 8:
        raise ShapeError("дно должно быть тоньше заглушки, а скругление углов невелико")


def _check_pin(x, y, d, di, p, inside):
    if not 0 < di < d or p <= 0:
        raise ShapeError("у штырька отверстие должно быть уже наружного диаметра, а вылет больше нуля")
    if not inside(x, y, d / 2.0):
        raise ShapeError("штырёк задевает бортик")


def _check_l(dims, length):
    _need(dims, L_NAMES, "угловая торцевая заглушка")
    _positive(dims, ("A", "t", "top", "wall"))
    _check_common(dims)
    A, w = dims["A"], dims["wall"]
    if w * 4 >= A:
        raise ShapeError("бортик слишком толстый")

    def inside(x, y, r):
        return min(x, y) - r >= w and min(x, y) + r <= A / 2 - w and max(x, y) + r <= A - w

    for pin in _pins(dims):
        _check_pin(*pin, inside)


def _check_quarter(dims, length):
    _need(dims, Q_NAMES, "четвертная торцевая заглушка")
    _positive(dims, ("A", "Ra", "t", "top", "wall"))
    _check_common(dims)
    A, Ra, w = dims["A"], dims["Ra"], dims["wall"]
    if not A <= Ra < A * 1.2 or w * 4 >= A:
        raise ShapeError("радиус дуги должен быть чуть больше стороны или равен ей, бортик тоньше четверти стороны")
    o = _offset(dims)

    def inside(x, y, r):
        return min(x, y) - r >= w - 1e-9 and math.hypot(x + o, y + o) + r <= Ra - w

    big, *small = _pins(dims)
    _check_pin(*big, inside)
    for x, y, d, di, p in small:                     # малый штырёк может заходить в бортик, отверстие нет
        _check_pin(x, y, d, di, p, lambda x, y, r: min(x, y) - di / 2 >= w - 1e-9 and min(x, y) - r >= 0
                   and math.hypot(x + o, y + o) + r <= Ra - w)
    if dims["cd"] and not (dims["bi"] < dims["cd"] and 0 < dims["ch"] < dims["t"] - dims["top"] + dims["bp"]
                           and inside(A / 2, A / 2, dims["cd"] / 2.0)):
        raise ShapeError("буртик большого штырька не помещается")
    if dims["rib"] and (dims["cd"] or not dims["rib"] < dims["bi"] or (dims["e"] and not dims["rib"] < dims["d"])):
        raise ShapeError("рёбра должны быть уже штырьков, и буртик с ними не предусмотрен")


def _pin_volume(dims) -> float:
    """Штырьки: за торцом целая трубка, в выемке только то, что не занято бортиком."""
    c = dims["t"] - dims["top"]
    w, far = dims["wall"], 2.0 * dims["A"]
    total = 0.0
    for x, y, d, di, p in _pins(dims):
        inside = math.pi / 4.0 * d * d
        if min(x, y) - d / 2.0 < w:
            inside = _chord_area(x, y, d / 2.0, w, far, w, far)
        total += math.pi / 4.0 * (d * d * p - di * di * (c + p)) + inside * c
    return total


def _volume_l(dims, length):
    c = dims["t"] - dims["top"]
    outline = _area(_rounded(_l_points(dims["A"], 0.0), dims["R"]))
    cavity = _area(_rounded(_l_points(dims["A"], dims["wall"]), 0.0))
    return outline * dims["t"] - cavity * c + _pin_volume(dims)


def _volume_quarter(dims, length):
    c = dims["t"] - dims["top"]
    total = _area(_quarter_outline(dims)) * dims["t"] - _area(_quarter_cavity(dims)) * c + _pin_volume(dims)
    if dims["cd"]:
        total += math.pi / 4.0 * (dims["cd"] ** 2 - dims["b"] ** 2) * dims["ch"]
    return total + _ribs_area(dims) * c


def _build(part, dims, outline, cavity):
    A, t = dims["A"], dims["t"]
    half, c = A / 2.0, t - dims["top"]
    with part.sketch("XOZ") as plate:
        _sketch(plate, outline, half)
    part.extrude(plate, t)
    with part.sketch("XOZ") as hollow:
        _sketch(hollow, cavity, half)
    part.cut_extrude(hollow, c)
    pins = _pins(dims)
    for x, y, d, _di, p in pins:
        with part.sketch("XOZ") as peg:
            peg.circle(x - half, y - half, d / 2.0)
        part.extrude(peg, c, direction="both", depth2=p)
    if dims.get("cd"):
        with part.sketch("XOZ", c) as collar:
            collar.circle(0.0, 0.0, dims["cd"] / 2.0)
        part.extrude(collar, dims["ch"], direction="reverse")
    if dims.get("rib"):
        first = _tip_rib(dims)
        ribs = [first, [(y, x) for x, y in first]] + ([_corner_rib(dims)] if dims["e"] else [])
        for points in ribs:
            with part.sketch("XOZ") as rib:
                rib.polyline([(x - half, y - half) for x, y in points])
            part.extrude(rib, c)
    for x, y, _d, di, p in pins:
        with part.sketch("XOZ") as hole:
            hole.circle(x - half, y - half, di / 2.0)
        part.cut_extrude(hole, c, direction="normal")
        with part.sketch("XOZ") as tip:
            tip.circle(x - half, y - half, di / 2.0)
        part.cut_extrude(tip, p, direction="reverse")


def _build_l(part, dims, length):
    _build(part, dims, _rounded(_l_points(dims["A"], 0.0), dims["R"]),
           _rounded(_l_points(dims["A"], dims["wall"]), 0.0))


def _build_quarter(part, dims, length):
    _build(part, dims, _quarter_outline(dims), _quarter_cavity(dims))


# --- чертёж ---------------------------------------------------------------------------------------------------------
def _draw(dims, outline, cavity) -> Drawing:
    """Вид изнутри (сторона, которая входит в профиль) и вид сбоку."""
    A, t = dims["A"], dims["t"]
    pins = _pins(dims)
    p = max(pin[4] for pin in pins)
    gap, text = 0.18 * A, 0.055 * A
    prims: list = []
    prims += _poly(_points(outline))
    prims += _poly(_points(cavity), THIN)
    for x, y, d, di, _p in pins:
        prims += [Circle(x, y, d / 2.0, OUTLINE), Circle(x, y, di / 2.0, THIN)]
    if dims.get("rib"):
        first = _tip_rib(dims)
        for points in [first, [(y, x) for x, y in first]] + ([_corner_rib(dims)] if dims["e"] else []):
            prims += _poly(points, THIN)
    dim_h(prims, 0.0, A, A, A + gap, f"A {num(A)}", text)
    base = -gap * 1.4 - t
    prims += _rect(0.0, base, A, base + t)
    for x, _y, d, _di, out in pins:
        prims += _rect(x - d / 2, base - out, x + d / 2, base)
    dim_v(prims, base, base + t, A, A + gap, f"t {num(t)}", text)
    dim_v(prims, base - p, base, A, A + gap, f"p {num(p)}", text)
    region = (-gap * 2.0, base - p - gap * 0.6, A + gap * 2.0, A + gap * 1.8)
    return _finish(prims, [region], (("Вид изнутри и сбоку", "штырьки входят в отверстия торца профиля"),))


def draw_l(dims, length=None) -> Drawing:
    return _draw(dims, _rounded(_l_points(dims["A"], 0.0), dims["R"]),
                 _rounded(_l_points(dims["A"], dims["wall"]), 0.0))


def draw_quarter(dims, length=None) -> Drawing:
    return _draw(dims, _quarter_outline(dims), _quarter_cavity(dims))


SHAPES: dict = {
    "end_cap_l": Shape("end_cap_l", "Заглушка торцевая угловая", L_NAMES, False, "", _check_l, _volume_l, _build_l),
    "end_cap_quarter": Shape("end_cap_quarter", "Заглушка торцевая радиусная", Q_NAMES, False, "", _check_quarter,
                             _volume_quarter, _build_quarter),
}
DRAWERS: dict = {"end_cap_l": draw_l, "end_cap_quarter": draw_quarter}
LEGENDS: dict = {
    "end_cap_l": [("A", "сторона профиля", "A"), ("t", "толщина крышки", "t"), ("p", "вылет штырьков", "p")],
    "end_cap_quarter": [("A", "сторона профиля", "A"), ("t", "толщина крышки", "t"), ("p", "вылет штырьков", "p")],
}

from .drawing import Circle, Drawing, OUTLINE, THIN, _finish, _poly, _rect, dim_h, dim_v, num  # noqa: E402
