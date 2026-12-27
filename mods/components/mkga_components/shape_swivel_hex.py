"""Форма C07: резьбовая шарнирная опора с шестигранником (СОБЕРИЗАВОД A952 и A955), по моделям STEP.

Ось опоры OY, низ основания в плоскости XOZ (y = 0). Основание тело вращения: у купольных (dome = 1, A955)
дуга через точки (F/2, rc), (mr, my) и (Dt/2, Hd), затем шаровая часть радиусом Rs с центром на высоте ys до низа
шестигранника ysh; у конусной (dome = 0, A952) контур основания с вогнутой дугой задан в форме. Шестигранник под ключ s
высотой hh, выше стержень с резьбой d до полной высоты L с фаской 1 мм.

Упрощения: сопряжения шарнира и фаски шестигранника не моделируются.
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive, hexagon_area, revolved_volume

NAMES = ("dome", "F", "rc", "mr", "my", "Dt", "Hd", "Rs", "ys", "ysh", "hh", "s", "d", "P", "L")
_FREE = ("dome", "rc", "mr", "my", "Dt", "Hd", "Rs", "ys")


def _three_points(a, b, c):
    """Центр и радиус окружности через три точки."""
    (ax, ay), (bx, by), (cx, cy) = a, b, c
    den = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(den) < 1e-9:
        raise ShapeError("точки дуги основания лежат на одной прямой")
    sa, sb, sc = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    x = (sa * (by - cy) + sb * (cy - ay) + sc * (ay - by)) / den
    y = (sa * (cx - bx) + sb * (ax - cx) + sc * (bx - ax)) / den
    return (x, y), math.hypot(ax - x, ay - y)


def _arc(start, end, centre, ccw=True):
    """Отрезок контура: дуга от start до end вокруг centre (ccw: против часовой)."""
    return ("arc", start, end, centre, ccw)


def _outline(d):
    """Замкнутый контур (r, y) против часовой стрелки: список ("line", a, b) и дуг."""
    r, L, ysh = d["d"] / 2.0, d["L"], d["ysh"]
    segs: list = []
    if d["dome"]:
        F, rc, Rs, ys, Hd = d["F"] / 2.0, d["rc"], d["Rs"], d["ys"], d["Hd"]
        low = (F - rc, 0.0)
        side = (F, rc)
        top = (d["Dt"] / 2.0, Hd)
        ball = (math.sqrt(Rs * Rs - (Hd - ys) ** 2), Hd)
        foot = (math.sqrt(Rs * Rs - (ysh - ys) ** 2), ysh)
        centre, _ = _three_points(side, (d["mr"], d["my"]), top)
        segs += [("line", (0.0, 0.0), low), _arc(low, side, (F - rc, rc)), _arc(side, top, centre),
                 ("line", top, ball), _arc(ball, foot, (0.0, ys)), ("line", foot, (r, ysh))]
    else:
        low, corner = (9.42, 0.0), (9.42 + math.cos(math.radians(-30.0)), 1.0 + math.sin(math.radians(-30.0)))
        rim, step, neck = (12.3, 4.0), (10.78, 5.5), (6.2, 12.0)
        turn = math.atan2(9.74 - 19.74, 7.51 - 24.83)          # конец вогнутой дуги R = |step - центр|
        rad = math.hypot(step[0] - 24.83, step[1] - 19.74)
        waist = (24.83 + rad * math.cos(turn), 19.74 + rad * math.sin(turn))
        segs += [("line", (0.0, 0.0), low), _arc(low, corner, (9.42, 1.0)), ("line", corner, rim), ("line", rim, step),
                 _arc(step, waist, (24.83, 19.74), False), ("line", waist, neck), ("line", neck, (3.45, 12.0)),
                 ("line", (3.45, 12.0), (3.45, ysh)), ("line", (3.45, ysh), (r, ysh))]
    segs += [("line", (r, ysh), (r, L - 1.0)), ("line", (r, L - 1.0), (r - 1.0, L)), ("line", (r - 1.0, L), (0.0, L)),
             ("line", (0.0, L), (0.0, 0.0))]
    return segs


def _angles(seg):
    """Начальный и конечный угол дуги для эскиза (там дуга всегда против часовой)."""
    _, a, b, c, ccw = seg
    s, e = (math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360.0 for p in (a, b))
    return (s, e) if ccw else (e, s)


def _points(d, steps: int = 400):
    """Тот же контур ломаной: для объёма и чертежа."""
    out = []
    for seg in _outline(d):
        out.append(seg[1])
        if seg[0] != "arc":
            continue
        _, a, b, c, ccw = seg
        rad = math.hypot(a[0] - c[0], a[1] - c[1])
        s = math.atan2(a[1] - c[1], a[0] - c[0])
        sweep = math.atan2(b[1] - c[1], b[0] - c[0]) - s
        sweep = sweep % (2 * math.pi) if ccw else -((-sweep) % (2 * math.pi))
        out += [(c[0] + rad * math.cos(s + sweep * i / steps), c[1] + rad * math.sin(s + sweep * i / steps))
                for i in range(1, steps)]
    return out


def check(dims, length):
    _need(dims, NAMES, "шарнирная опора")
    _positive(dims, tuple(n for n in NAMES if n not in _FREE))
    if dims["ysh"] + dims["hh"] >= dims["L"] - 1.0 or dims["d"] <= 2.0 or dims["s"] < dims["d"]:
        raise ShapeError("шестигранник должен быть шире резьбы и ниже верха стержня")
    if dims["dome"]:
        _positive(dims, ("F", "rc", "mr", "my", "Dt", "Hd", "Rs", "ys"))
        for y in (dims["Hd"], dims["ysh"]):
            if abs(y - dims["ys"]) >= dims["Rs"]:
                raise ShapeError("шаровая часть не достаёт до заданной высоты")
        if dims["ysh"] <= dims["Hd"]:
            raise ShapeError("шестигранник должен быть выше основания")
    elif dims["ysh"] <= 12.0:
        raise ShapeError("шестигранник должен быть выше основания")


def volume(dims, length):
    nut = (hexagon_area(dims["s"]) - math.pi * (dims["d"] / 2.0) ** 2) * dims["hh"]
    return revolved_volume(_points(dims)) + nut


def build(part, d, length):
    with part.sketch("XOY") as sk:
        for seg in _outline(d):
            if seg[0] == "line":
                sk.line(*seg[1], *seg[2])
            else:
                centre = seg[3]
                rad = math.hypot(seg[1][0] - centre[0], seg[1][1] - centre[1])
                sk.arc(centre[0], centre[1], rad, *_angles(seg))
    part.revolve(sk, axis="OY")
    with part.sketch("XOZ", offset=d["ysh"]) as nut:
        nut.regular_polygon(6, across_flats=d["s"])
    part.extrude(nut, d["hh"])
    part.thread(d["d"] / 2.0)


def draw(dims, length=None):
    """Вид сбоку и вид сверху."""
    from .drawing import Circle, Poly, THIN, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num
    pts = _points(dims, 40)
    d, L, s, ysh, hh = dims["d"], dims["L"], dims["s"], dims["ysh"], dims["hh"]
    big = 2.0 * max(p[0] for p in pts)
    gap = 0.14 * max(big, L)
    text = gap * 0.28
    body = pts[1:-1]
    prims: list = [Poly(tuple(body + [(-x, y) for x, y in reversed(body)]), "#C4C7CB")]
    half = s / math.sqrt(3.0)
    prims += _poly([(-half, ysh), (half, ysh), (half, ysh + hh), (-half, ysh + hh)])
    _center_v(prims, 0.0, L + gap * 0.4, -gap * 0.4)
    dim_h(prims, -big / 2.0, big / 2.0, 0.0, -gap, f"F {num(dims['F'])}", text)
    dim_v(prims, 0.0, L, big / 2.0, big / 2.0 + gap, f"L {num(L)}", text)
    dim_h(prims, -d / 2.0, d / 2.0, L, L + gap, f"M{num(d)}", text)
    side = (-big / 2.0 - gap * 0.6, -gap * 1.8, big / 2.0 + gap * 3.0, L + gap * 1.8)
    cx, cy = side[2] + gap * 0.8 + big / 2.0, L / 2.0
    prims += [Circle(cx, cy, big / 2.0), Circle(cx, cy, d / 2.0, THIN)]
    prims += _poly([(cx + half * math.cos(math.radians(60 * i)), cy + half * math.sin(math.radians(60 * i)))
                    for i in range(6)])
    _center_h(prims, cx - big / 2.0 - gap * 0.4, cx + big / 2.0 + gap * 0.4, cy)
    _center_v(prims, cx, cy - big / 2.0 - gap * 0.4, cy + big / 2.0 + gap * 0.4)
    top = (cx - big / 2.0 - gap * 0.6, cy - big / 2.0 - gap * 0.6, cx + big / 2.0 + gap * 0.6, cy + big / 2.0 + gap * 0.6)
    return _finish(prims, [side, top], (("Вид сбоку", "слева"), ("Вид сверху", "справа")))


SHAPES = {"swivel_hex": Shape("swivel_hex", "Резьбовая шарнирная опора с шестигранником", NAMES, False, "external",
                              check, volume, build)}
DRAWERS = {"swivel_hex": draw}
LEGENDS = {"swivel_hex": [("d", "резьба стержня", "d"), ("F", "диаметр основания", "F"), ("L", "полная высота", "L"),
                          ("s", "размер под ключ", "s")]}
