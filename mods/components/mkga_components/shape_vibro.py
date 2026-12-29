"""Формы C07: виброопоры для станков СОБЕРИЗАВОД C378-C385 по моделям STEP производителя.

Ось опоры OY, низ в плоскости XOZ (y = 0). Тело вращения (резиновое основание с канавками, чугунный корпус, шайба и
стержень) одним контуром; сверху гайка под ключ s с конусными фасками и квадрат под ключ на конце стержня, у C382
вместо них цилиндрическая головка с шестигранным гнездом. Контуры и размеры каждого артикула взяты из его модели STEP,
поэтому менять отдельные размеры нельзя: таблица `v` выбирает артикул, остальные буквы для наименования и чертежа.

Упрощения: пустоты между склеенными деталями внутри опоры заполнены, фаска на торце квадрата и резьба внутри гайки
не моделируются.
"""

from __future__ import annotations

import math

from .shape_swivel_hex import _angles
from .shapes import Shape, ShapeError, _need, _positive, _revolve_profile, hex_chamfer_volume, hexagon_area, \
    revolved_volume

NAMES = ("v", "D", "H", "L", "d", "P", "s")
SQRT3 = math.sqrt(3.0)

# Контур (r, y) против часовой стрелки: первая точка на оси внизу, дальше точки (r, y) отрезками и дуги
# (r, y конца, r, y центра, 1 если против часовой). Замыкается по оси.
# nut: (под ключ, диаметр начала фаски, угол фаски, низ, высота); head: (сторона квадрата, радиус срезанных углов).
MODELS = {
    378: dict(D=80, H=43, L=115, d=12, s=18.4, nut=(18.4, 17.0, 45, 44.7, 8.7), head=(7, 4.24), outline=[
        (0, 0), (15.75, 0), (19.25, 0, 17.5, 0, 0), (28, 0), (32, 0, 30, 0, 0), (40, 0), (40, 36.4), (27, 36.4),
        (27, 43), (12.4, 43), (12.4, 44.7), (6, 44.7), (6, 104), (5, 105), (0, 105)]),
    379: dict(D=96.5, H=44, L=135, d=14, s=21.3, nut=(21.3, 21.0, 45, 45.5, 9.7), head=(8, 4.95), outline=[
        (0, 0), (19, 0), (23, 0, 21, 0, 0), (34, 0), (38, 0, 36, 0, 0), (48.25, 0), (48.25, 35), (15, 35), (15, 43),
        (29, 43), (29, 36), (30, 36), (30, 44), (13.85, 44), (13.85, 45.5), (7, 45.5), (7, 125), (6, 126), (0, 126)]),
    380: dict(D=152, H=55.8, L=134.4, d=18, s=26, nut=(26, 26.02, 45, 57, 12), head=(10, 6.36), outline=[
        (0, 11), (33.5, 11), (33.5, 0), (76, 0), (76, 14.4), (75.5, 14.4), (75.5, 44.8), (47.75, 44.8),
        (47.75, 55.8), (17, 55.8), (17, 57), (9, 57), (9, 122.9), (8, 123.9), (0, 123.9)]),
    381: dict(D=117.6, H=45.3, L=143.3, d=16, s=23.4, nut=(23.4, 22.0, 45, 46.3, 11.6), head=(9.8, 6.22), outline=[
        (0, 5), (29, 5), (29, 0), (58.8, 0), (58.8, 36.3), (40.85, 36.3), (40.85, 45.3), (15.05, 45.3),
        (15.05, 46.3), (8, 46.3), (8, 131.7), (7, 132.7), (0, 132.7)]),
    382: dict(D=48, H=24, L=68, d=10, s=8, nut=None, head=None, socket=(8, 63.0), outline=[
        (0, 1.2), (5.2, 1.2), (5.2, 0), (7.25, 0), (9.75, 0, 8.5, 0, 0), (12.85, 0), (15.35, 0, 14.1, 0, 0),
        (18.35, 0), (18.35, 20), (23, 20), (23, 8.5), (24, 8.5), (24, 20), (20, 24, 20, 20, 1), (5, 24), (5, 57.6),
        (5.4, 58, 5.4, 57.6, 0), (8, 58), (8, 66.5), (6.5, 68, 6.5, 66.5, 1), (0, 68)]),
    383: dict(D=80, H=30, L=95, d=10, s=16, nut=(16, 16.0, 30, 30, 9.5), head=(6.8, 4.1), outline=[
        (0, 6), (15, 6), (15, 0), (26.5, 0), (27.975, 8.367), (34.149, 8.785, 31.114, 7.813, 0), (36, 3), (40, 3),
        (40, 24), (34, 30, 34, 24, 1), (5, 30), (5, 83.5), (4.5, 84), (0, 84)]),
    384: dict(D=100, H=30, L=146, d=16, s=24, nut=(24, 24.0, 30, 33, 8), head=(10, 6.36), outline=[
        (0, 4), (20, 4), (20, 0), (24, 0), (24, 1), (27, 1), (27, 0), (30.5, 0), (30.5, 1), (32.5, 1), (32.5, 0),
        (36, 0), (38.389, 13.55), (41.845, 13.55, 40.117, 13.245, 0), (43, 7), (49, 7), (49, 13), (50, 13),
        (50, 17.825), (49.97, 18.172, 48, 17.825, 1), (49.05, 23.389), (41.171, 30, 41.171, 22, 1), (15, 30),
        (15, 33), (8, 33), (8, 134), (7, 135), (0, 135)]),
    385: dict(D=117, H=57.5, L=136, d=16, s=23.4, nut=(23.4, 22.0, 45, 58.8, 12), head=(10, 6.36), outline=[
        (0, 0), (29, 0), (36, 0, 32.5, 0, 0), (42.5, 0), (49.5, 0, 46, 0, 0), (58.5, 0), (58.5, 35),
        (53.5, 40, 53.5, 35, 1), (19.25, 40), (19.25, 56.5), (33.5, 56.5), (37.5, 52.5, 33.5, 52.5, 0), (37.5, 42),
        (38.5, 42), (38.5, 52.5), (33.5, 57.5, 33.5, 52.5, 1), (15.05, 57.5), (15.05, 58.8), (8, 58.8), (8, 122.5),
        (7, 123.5), (0, 123.5)]),
}


def _model(d):
    model = MODELS.get(int(round(d["v"])))
    if model is None:
        raise ShapeError("неизвестный артикул виброопоры")
    return model


def _outline(model):
    """Замкнутый контур отрезками ("line", a, b) и дугами ("arc", a, b, центр, против_часовой)."""
    pts = model["outline"]
    segs, prev = [], (float(pts[0][0]), float(pts[0][1]))
    first = prev
    for p in pts[1:]:
        end = (float(p[0]), float(p[1]))
        if len(p) == 2:
            segs.append(("line", prev, end))
        else:
            centre = (float(p[2]), float(p[3]))
            # координаты из модели округлены: конец дуги ставится точно на окружность, заданную началом и центром
            radius = math.hypot(prev[0] - centre[0], prev[1] - centre[1])
            turn = math.atan2(end[1] - centre[1], end[0] - centre[0])
            end = (centre[0] + radius * math.cos(turn), centre[1] + radius * math.sin(turn))
            segs.append(("arc", prev, end, centre, bool(p[4])))
        prev = end
    segs.append(("line", prev, first))
    return segs


def _points(model, steps: int = 400):
    """Тот же контур ломаной: для объёма и чертежа."""
    out = []
    for seg in _outline(model):
        out.append(seg[1])
        if seg[0] != "arc":
            continue
        _, a, _b, c, ccw = seg
        start, end = _angles(seg)
        sweep = (end - start) % 360.0
        a0 = math.atan2(a[1] - c[1], a[0] - c[0])
        rad = math.hypot(a[0] - c[0], a[1] - c[1])
        step = math.radians(sweep if ccw else -sweep) / steps
        out += [(c[0] + rad * math.cos(a0 + step * i), c[1] + rad * math.sin(a0 + step * i)) for i in range(1, steps)]
    return out


def _head_area(a: float, rc: float) -> float:
    """Площадь квадрата со стороной a, углы которого срезаны окружностью радиуса rc."""
    h = a / 2.0
    if rc >= h * math.sqrt(2.0):
        return a * a
    x1 = math.sqrt(rc * rc - h * h)

    def under(x):                    # первообразная sqrt(rc² - x²)
        return (x * math.sqrt(rc * rc - x * x) + rc * rc * math.asin(x / rc)) / 2.0

    return 4.0 * (h * x1 + under(h) - under(x1))


def _shoulder(model) -> float:
    """Высота уступа, с которого начинается квадрат под ключ."""
    return max(p[1] for p in model["outline"])


def _socket_cone(s: float) -> float:
    """Высота конуса сверла 120° на дне шестигранного гнезда."""
    return s / 2.0 * math.tan(math.radians(30.0))


def check(dims, length):
    _need(dims, NAMES, "виброопора")
    _positive(dims, NAMES)
    model = _model(dims)
    for key in ("D", "H", "L", "d", "s"):
        if abs(dims[key] - model[key]) > 1e-6:
            raise ShapeError(f"виброопора строится по модели производителя: размер {key} должен быть {model[key]:g}")


def volume(dims, length):
    model = _model(dims)
    total = revolved_volume(_points(model))
    if model["nut"]:
        s, chamfer, angle, _y0, m = model["nut"]
        total += (hexagon_area(s) - math.pi * (model["d"] / 2.0) ** 2) * m - 2.0 * hex_chamfer_volume(s, chamfer, angle)
    if model["head"]:
        total += _head_area(*model["head"]) * (model["L"] - _shoulder(model))
    if model.get("socket"):
        s, floor = model["socket"]
        total -= hexagon_area(s) * (model["L"] - floor) + math.pi * (s / 2.0) ** 2 * _socket_cone(s) / 3.0
    return total


def _square_head(sk, a: float, rc: float) -> None:
    """Контур квадрата со срезанными окружностью углами."""
    h = a / 2.0
    x1 = math.sqrt(rc * rc - h * h)
    low = math.degrees(math.atan2(x1, h))
    for turn in range(4):
        c, s = round(math.cos(math.radians(90 * turn))), round(math.sin(math.radians(90 * turn)))
        sk.line(h * c + x1 * s, h * s - x1 * c, h * c - x1 * s, h * s + x1 * c)
        sk.arc(0.0, 0.0, rc, (90 * turn + low) % 360.0, (90 * turn + 90.0 - low) % 360.0)


def build(part, dims, length):
    model = _model(dims)
    with part.sketch("XOY") as sk:
        for seg in _outline(model):
            if seg[0] == "line":
                sk.line(*seg[1], *seg[2])
            else:
                centre = seg[3]
                sk.arc(centre[0], centre[1], math.hypot(seg[1][0] - centre[0], seg[1][1] - centre[1]), *_angles(seg))
    part.revolve(sk, axis="OY")
    if model["nut"]:
        s, chamfer, angle, y0, m = model["nut"]
        with part.sketch("XOZ", offset=y0) as nut:
            nut.regular_polygon(6, across_flats=s)
        part.extrude(nut, m)
        r0, big = chamfer / 2.0, s / SQRT3 + 1.0
        depth = (big - r0) * math.tan(math.radians(angle))
        for face, sign in ((y0, 1.0), (y0 + m, -1.0)):
            _revolve_profile(part, [(r0, face), (big, face), (big, face + sign * depth)], cut=True)
    if model["head"]:
        base = _shoulder(model)
        with part.sketch("XOZ", offset=base) as head:
            _square_head(head, *model["head"])
        part.extrude(head, model["L"] - base)
    if model.get("socket"):
        s, floor = model["socket"]
        with part.sketch("XOZ", offset=model["L"]) as socket:
            socket.regular_polygon(6, across_flats=s)
        part.cut_extrude(socket, model["L"] - floor, direction="reverse")
        _revolve_profile(part, [(0.0, floor), (s / 2.0, floor), (0.0, floor - _socket_cone(s))], cut=True)
    part.thread(model["d"] / 2.0)


def draw(dims, length=None):
    """Вид сбоку и вид сверху."""
    from .drawing import Circle, Poly, THIN, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num
    model = _model(dims)
    pts = _points(model, 24)
    D, H, L, d = model["D"], model["H"], model["L"], model["d"]
    gap = 0.14 * max(D, L)
    text = gap * 0.28
    body = pts[1:]
    prims: list = [Poly(tuple(body + [(-x, y) for x, y in reversed(body)]), "#C4C7CB")]
    if model["nut"]:
        s, _c, _a, y0, m = model["nut"]
        half = s / SQRT3
        prims += _poly([(-half, y0), (half, y0), (half, y0 + m), (-half, y0 + m)])
    if model["head"]:
        h, base = model["head"][0] / 2.0, _shoulder(model)
        prims += _poly([(-h, base), (h, base), (h, L), (-h, L)])
    _center_v(prims, 0.0, L + gap * 0.4, -gap * 0.4)
    dim_h(prims, -D / 2.0, D / 2.0, 0.0, -gap, f"D {num(D)}", text)
    dim_v(prims, 0.0, L, D / 2.0, D / 2.0 + gap, f"L {num(L)}", text)
    dim_v(prims, 0.0, H, -D / 2.0, -D / 2.0 - gap, f"H {num(H)}", text)
    dim_h(prims, -d / 2.0, d / 2.0, L, L + gap, f"M{num(d)}", text)
    side = (-D / 2.0 - gap * 1.8, -gap * 1.8, D / 2.0 + gap * 1.8, L + gap * 1.8)
    cx, cy = side[2] + gap * 0.8 + D / 2.0, L / 2.0
    hex_r = dims["s"] / SQRT3
    prims += [Circle(cx, cy, D / 2.0), Circle(cx, cy, d / 2.0, THIN)]
    prims += _poly([(cx + hex_r * math.cos(math.radians(60 * i)), cy + hex_r * math.sin(math.radians(60 * i)))
                    for i in range(6)])
    _center_h(prims, cx - D / 2.0 - gap * 0.4, cx + D / 2.0 + gap * 0.4, cy)
    _center_v(prims, cx, cy - D / 2.0 - gap * 0.4, cy + D / 2.0 + gap * 0.4)
    top = (cx - D / 2.0 - gap * 0.6, cy - D / 2.0 - gap * 0.6, cx + D / 2.0 + gap * 0.6, cy + D / 2.0 + gap * 0.6)
    return _finish(prims, [side, top], (("Вид сбоку", "слева"), ("Вид сверху", "справа")))


SHAPES = {"vibro_mount": Shape("vibro_mount", "Виброопора для станков", NAMES, False, "external", check, volume, build,
                               volume_tol=2e-3)}
DRAWERS = {"vibro_mount": draw}
LEGENDS = {"vibro_mount": [("D", "диаметр основания", "D"), ("H", "высота корпуса до гайки", "H"),
                           ("L", "полная высота", "L"), ("d", "резьба стержня", "d"), ("s", "размер под ключ", "s")]}
