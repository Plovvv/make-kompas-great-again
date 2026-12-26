"""Форма C07: площадка опорная под профиль (СОБЕРИЗАВОД A424, A425, A939-A946), по чертежам и моделям STEP.

Основание W x D толщиной t со скруглёнными углами R и четырьмя наклонными (45°) овальными пазами под крепёж; на нём
две стенки той же толщины уголком: стенка A вдоль Y (длиной La) и стенка B вдоль X (длиной Lb), внешний угол уголка
в точке (-x0, -y0). Высота H от низа основания. В стенках овальные отверстия hw x hh: центры на расстояниях ua1, ua2
(стенка A) и ub1, ub2 (стенка B) от внешнего угла, по высоте za1, za2 и zb1, zb2 от низа; 0 в ua2/ub2 значит один ряд.
Дальние верхние углы стенок скруглены радиусом rw.

Упрощения: зубчатое соединение стенок в углу и пазы под шипы стенок в основании не моделируются.
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("W", "D", "t", "R", "ax", "ay", "sw", "sl", "x0", "y0", "La", "Lb", "H", "rw", "hw", "hh",
         "ua1", "ua2", "za1", "za2", "ub1", "ub2", "zb1", "zb2")
_MAY_BE_ZERO = ("ua2", "ub2")


def _obround_area(width: float, length: float) -> float:
    r = width / 2.0
    return math.pi * r * r + width * (length - width)


def _columns(dims, wall):
    return [u for u in (dims[f"u{wall}1"], dims[f"u{wall}2"]) if u]


def check(dims, length):
    _need(dims, NAMES, "площадка опорная")
    _positive(dims, tuple(n for n in NAMES if n not in _MAY_BE_ZERO))
    t, H, hw, hh = dims["t"], dims["H"], dims["hw"], dims["hh"]
    if H <= t + 2 * dims["rw"]:
        raise ShapeError("стенки слишком низкие: H должна быть заметно больше толщины основания")
    if hh <= hw or dims["sl"] < dims["sw"]:
        raise ShapeError("длина паза должна быть не меньше его ширины")
    if dims["x0"] >= dims["W"] / 2.0 or dims["y0"] >= dims["D"] / 2.0:
        raise ShapeError("угол стенок выходит за основание")
    if dims["y0"] + dims["D"] / 2.0 < dims["La"] or dims["x0"] + dims["W"] / 2.0 < dims["Lb"]:
        raise ShapeError("стенка длиннее основания")
    reach = dims["sl"] / 2.0
    if dims["ax"] + reach >= dims["W"] / 2.0 or dims["ay"] + reach >= dims["D"] / 2.0:
        raise ShapeError("пазы основания выходят за его край")
    for wall, long in (("a", dims["La"]), ("b", dims["Lb"])):
        for u in _columns(dims, wall):
            if u - hw / 2.0 <= t or u + hw / 2.0 >= long:
                raise ShapeError("отверстие стенки выходит за её край")
        for z in (dims[f"z{wall}1"], dims[f"z{wall}2"]):
            if z - hh / 2.0 <= t or z + hh / 2.0 >= H:
                raise ShapeError("отверстие стенки выходит за её высоту")


def volume(dims, length):
    d = dims
    t, h = d["t"], d["H"] - d["t"]
    base = (d["W"] * d["D"] - (4.0 - math.pi) * d["R"] ** 2 - 4.0 * _obround_area(d["sw"], d["sl"])) * t
    corner = (1.0 - math.pi / 4.0) * d["rw"] ** 2
    walls = (d["La"] * h - corner) * t + ((d["Lb"] - t) * h - corner) * t
    holes = _obround_area(d["hw"], d["hh"]) * t * 2 * (len(_columns(d, "a")) + len(_columns(d, "b")))
    return base + walls - holes


def _rounded_plate(sk, W, D, R):
    x, y = W / 2.0, D / 2.0
    sk.line(-x + R, -y, x - R, -y)
    sk.arc(x - R, -y + R, R, 270.0, 0.0)
    sk.line(x, -y + R, x, y - R)
    sk.arc(x - R, y - R, R, 0.0, 90.0)
    sk.line(x - R, y, -x + R, y)
    sk.arc(-x + R, y - R, R, 90.0, 180.0)
    sk.line(-x, y - R, -x, -y + R)
    sk.arc(-x + R, -y + R, R, 180.0, 270.0)


def _slot(sk, cx, cy, width, length, angle):
    """Овальный паз с центром (cx, cy), осью под углом angle градусов."""
    r, half = width / 2.0, (length - width) / 2.0
    ex, ey = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    a, b = (cx - half * ex, cy - half * ey), (cx + half * ex, cy + half * ey)
    if half <= 1e-9:
        sk.circle(cx, cy, r)
        return
    nx, ny = -ey * r, ex * r
    sk.line(a[0] - nx, a[1] - ny, b[0] - nx, b[1] - ny)
    sk.arc(b[0], b[1], r, (angle - 90.0) % 360.0, (angle + 90.0) % 360.0)
    sk.line(b[0] + nx, b[1] + ny, a[0] + nx, a[1] + ny)
    sk.arc(a[0], a[1], r, (angle + 90.0) % 360.0, (angle + 270.0) % 360.0)


def build(part, d, length):
    t, H, rw = d["t"], d["H"], d["rw"]
    x0, y0 = d["x0"], d["y0"]
    with part.sketch("XOY") as base:
        _rounded_plate(base, d["W"], d["D"], d["R"])
    part.extrude(base, t)
    with part.sketch("XOY") as slots:
        for sx in (-1, 1):
            for sy in (-1, 1):
                _slot(slots, sx * d["ax"], sy * d["ay"], d["sw"], d["sl"], math.degrees(math.atan2(sy, sx)) % 360.0)
    part.cut_extrude(slots, t)
    # стенка A в плоскости X = -x0: координаты эскиза u = -Z, v = -Y
    ya, yb = -y0, -y0 + d["La"]
    with part.sketch("YOZ", offset=x0) as wall:
        wall.line(-t, -ya, -t, -yb)
        wall.line(-t, -yb, -(H - rw), -yb)
        wall.arc(-(H - rw), -(yb - rw), rw, 180.0, 270.0)
        wall.line(-H, -(yb - rw), -H, -ya)
        wall.line(-H, -ya, -t, -ya)
    part.extrude(wall, t, direction="reverse")
    with part.sketch("YOZ", offset=x0) as holes:
        for u in _columns(d, "a"):
            for z in (d["za1"], d["za2"]):
                _slot(holes, -z, -(-y0 + u), d["hw"], d["hh"], 0.0)
    part.cut_extrude(holes, t, direction="reverse")
    # стенка B в плоскости Y = -y0: координаты эскиза u = X, v = -Z
    xa, xb = -x0 + t, -x0 + d["Lb"]
    with part.sketch("XOZ", offset=-y0) as wall2:
        wall2.line(xa, -t, xb, -t)
        wall2.line(xb, -t, xb, -(H - rw))
        wall2.arc(xb - rw, -(H - rw), rw, 270.0, 0.0)
        wall2.line(xb - rw, -H, xa, -H)
        wall2.line(xa, -H, xa, -t)
    part.extrude(wall2, t)
    with part.sketch("XOZ", offset=-y0) as holes2:
        for u in _columns(d, "b"):
            for z in (d["zb1"], d["zb2"]):
                _slot(holes2, -x0 + u, -z, d["hw"], d["hh"], 90.0)
    part.cut_extrude(holes2, t)


def draw(dims, length=None):
    """Вид сверху (основание и стенки) и вид на стенку A."""
    from .drawing import Circle, Line, _finish, _poly, dim_h, dim_v, num
    d = dims
    W, D, t, H = d["W"], d["D"], d["t"], d["H"]
    x, y = W / 2.0, D / 2.0
    gap = 0.14 * max(W, D, H)
    size = gap / 3.5
    prims: list = []

    def slot(cx, cy, width, long, angle):
        r, half = width / 2.0, (long - width) / 2.0
        base = math.radians(angle)
        pts = []
        for end, start in ((1, -90.0), (-1, 90.0)):
            ex, ey = cx + end * half * math.cos(base), cy + end * half * math.sin(base)
            for i in range(9):
                a = base + math.radians(start + 180.0 * i / 8)
                pts.append((ex + r * math.cos(a), ey + r * math.sin(a)))
        prims.extend(_poly(pts))

    prims += _poly([(-x, -y), (x, -y), (x, y), (-x, y)])
    for sx in (-1, 1):
        for sy in (-1, 1):
            slot(sx * d["ax"], sy * d["ay"], d["sw"], d["sl"], math.degrees(math.atan2(sy, sx)))
    x0, y0 = d["x0"], d["y0"]
    prims += _poly([(-x0, -y0), (-x0 + d["Lb"], -y0), (-x0 + d["Lb"], -y0 + t), (-x0 + t, -y0 + t),
                    (-x0 + t, -y0 + d["La"]), (-x0, -y0 + d["La"])])
    dim_h(prims, -x, x, -y, -y - gap, f"W {num(W)}", size)
    dim_v(prims, -y, y, x, x + gap, f"D {num(D)}", size)
    # вид на стенку A справа от вида сверху
    shift = x + 3.0 * gap + y
    prims += _poly([(shift - y, -y), (shift + y, -y), (shift + y, -y + t), (shift - y, -y + t)])
    left = shift - y0
    prims += _poly([(left, -y + t), (left + d["La"], -y + t), (left + d["La"], -y + H), (left, -y + H)])
    for u in (d["ua1"], d["ua2"]):
        if u:
            for z in (d["za1"], d["za2"]):
                slot(left + u, -y + z, d["hw"], d["hh"], 90.0)
    dim_v(prims, -y, -y + H, shift + y, shift + y + gap, f"H {num(H)}", size)
    dim_h(prims, left, left + d["La"], -y + H, -y + H + gap, f"La {num(d['La'])}", size)
    top = max(y, -y + H)
    return _finish(prims, [(-x - gap, -y - 2 * gap, shift + y + 2.5 * gap, top + 2 * gap)])


# --- площадка с двумя скрещенными рёбрами (B106, B253, B126) ---------------------------------------------------
CROSS_NAMES = ("S", "t", "H", "p", "rb", "rr", "dh", "h1", "h2", "n", "u1", "u2", "u3", "sw", "sl", "z")


def _slot_us(d):
    return [d["u1"], d["u2"], d["u3"]][:int(d["n"])]


def check_cross(dims, length):
    _need(dims, CROSS_NAMES, "площадка опорная с рёбрами")
    _positive(dims, tuple(n for n in CROSS_NAMES if n != "u3"))
    d = dims
    S, t, p = d["S"], d["t"], d["p"]
    if d["n"] not in (2, 3):
        raise ShapeError("число пазов в ребре n должно быть 2 или 3")
    if p + t >= S or 2 * d["rr"] >= S or d["rr"] >= d["H"] - t:
        raise ShapeError("рёбра не помещаются на основании")
    for u in _slot_us(d):
        if u - d["sw"] / 2.0 <= 0 or u + d["sw"] / 2.0 >= S or (u + d["sw"] / 2.0 > p and u - d["sw"] / 2.0 < p + t):
            raise ShapeError("паз ребра выходит за край или попадает на скрещивание рёбер")
    if d["z"] - d["sl"] / 2.0 <= t or d["z"] + d["sl"] / 2.0 >= d["H"]:
        raise ShapeError("паз ребра выходит за его высоту")
    for h in (d["h1"], d["h2"]):
        if h - d["dh"] / 2.0 <= 0 or h + d["dh"] / 2.0 >= S:
            raise ShapeError("отверстие основания выходит за его край")


def volume_cross(dims, length):
    d = dims
    S, t, h = d["S"], d["t"], d["H"] - d["t"]
    base = (S * S - (4.0 - math.pi) * d["rb"] ** 2 - math.pi * d["dh"] ** 2) * t
    rib = (S * h - 2.0 * (1.0 - math.pi / 4.0) * d["rr"] ** 2 - len(_slot_us(d)) * _obround_area(d["sw"], d["sl"])) * t
    return base + 2.0 * rib - t * t * h


def build_cross(part, d, length):
    S, t, H, p, rr, rb = d["S"], d["t"], d["H"], d["p"], d["rr"], d["rb"]
    with part.sketch("XOY") as base:
        base.line(rb, 0.0, S - rb, 0.0)
        base.arc(S - rb, rb, rb, 270.0, 0.0)
        base.line(S, rb, S, S - rb)
        base.arc(S - rb, S - rb, rb, 0.0, 90.0)
        base.line(S - rb, S, rb, S)
        base.arc(rb, S - rb, rb, 90.0, 180.0)
        base.line(0.0, S - rb, 0.0, rb)
        base.arc(rb, rb, rb, 180.0, 270.0)
    part.extrude(base, t)
    with part.sketch("XOY") as holes:
        for x in (d["h1"], d["h2"]):
            for y in (d["h1"], d["h2"]):
                holes.circle(x, y, d["dh"] / 2.0)
    part.cut_extrude(holes, t)
    # ребро поперёк Y (плоскость Y = p): координаты эскиза u = X, v = -Z
    with part.sketch("XOZ", offset=p) as rib:
        rib.line(0.0, -t, S, -t)
        rib.line(S, -t, S, -(H - rr))
        rib.arc(S - rr, -(H - rr), rr, 270.0, 0.0)
        rib.line(S - rr, -H, rr, -H)
        rib.arc(rr, -(H - rr), rr, 180.0, 270.0)
        rib.line(0.0, -(H - rr), 0.0, -t)
    part.extrude(rib, t)
    # ребро поперёк X (плоскость X = p): координаты эскиза u = -Z, v = -Y
    with part.sketch("YOZ", offset=-p) as rib2:
        rib2.line(-t, 0.0, -t, -S)
        rib2.line(-t, -S, -(H - rr), -S)
        rib2.arc(-(H - rr), -(S - rr), rr, 180.0, 270.0)
        rib2.line(-H, -(S - rr), -H, -rr)
        rib2.arc(-(H - rr), -rr, rr, 90.0, 180.0)
        rib2.line(-(H - rr), 0.0, -t, 0.0)
    part.extrude(rib2, t, direction="reverse")
    with part.sketch("XOZ", offset=p) as slots:
        for u in _slot_us(d):
            _slot(slots, u, -d["z"], d["sw"], d["sl"], 90.0)
    part.cut_extrude(slots, t)
    with part.sketch("YOZ", offset=-p) as slots2:
        for u in _slot_us(d):
            _slot(slots2, -d["z"], -u, d["sw"], d["sl"], 0.0)
    part.cut_extrude(slots2, t, direction="reverse")


def draw_cross(dims, length=None):
    """Вид сверху (основание, отверстия, рёбра) и вид на ребро с пазами."""
    from .drawing import Circle, _finish, _poly, dim_h, dim_v, num
    d = dims
    S, t, H, p, rr = d["S"], d["t"], d["H"], d["p"], d["rr"]
    gap = 0.14 * max(S, H)
    size = gap / 3.5
    prims: list = []
    prims += _poly([(0, 0), (S, 0), (S, S), (0, S)])
    prims += _poly([(0, p), (S, p), (S, p + t), (0, p + t)])
    prims += _poly([(p, 0), (p + t, 0), (p + t, S), (p, S)])
    for x in (d["h1"], d["h2"]):
        for y in (d["h1"], d["h2"]):
            prims.append(Circle(x, y, d["dh"] / 2.0))
    dim_h(prims, 0.0, S, 0.0, -gap, f"S {num(S)}", size)
    left = S + 3.0 * gap

    def arc(cx, cy, a0, a1):
        return [(cx + rr * math.cos(math.radians(a0 + (a1 - a0) * i / 12)),
                 cy + rr * math.sin(math.radians(a0 + (a1 - a0) * i / 12))) for i in range(13)]

    prims += _poly([(left, 0), (left + S, 0)] + arc(left + S - rr, H - rr, 0, 90) + arc(left + rr, H - rr, 90, 180))
    r = d["sw"] / 2.0
    half = d["sl"] / 2.0 - r
    for u in _slot_us(d):
        pts = []
        for cy, a0 in ((d["z"] + half, 0.0), (d["z"] - half, 180.0)):
            pts += [(left + u + r * math.cos(math.radians(a0 + 180.0 * i / 10)),
                     cy + r * math.sin(math.radians(a0 + 180.0 * i / 10))) for i in range(11)]
        prims += _poly(pts)
    dim_v(prims, 0.0, H, left + S, left + S + gap, f"H {num(H)}", size)
    return _finish(prims, [(-gap, -2 * gap, left + S + 2.5 * gap, max(S, H) + gap)])


SHAPES = {"base_bracket": Shape("base_bracket", "Площадка опорная с двумя стенками", NAMES, False, "", check, volume, build),
          "base_cross": Shape("base_cross", "Площадка опорная с двумя рёбрами", CROSS_NAMES, False, "",
                              check_cross, volume_cross, build_cross)}
DRAWERS = {"base_bracket": draw, "base_cross": draw_cross}
LEGENDS = {"base_bracket": [("W", "ширина основания", "W"), ("D", "глубина основания", "D"),
                            ("H", "высота от низа основания", "H"), ("La", "длина стенки A", "La")],
           "base_cross": [("S", "сторона основания", "S"), ("H", "высота от низа основания", "H")]}
