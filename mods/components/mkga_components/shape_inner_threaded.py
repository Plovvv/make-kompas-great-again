"""Внутренний угловой соединитель профиля с резьбовыми отверстиями (литой Г-образный вкладыш в паз).

Узкие перемычки шириной w входят в паз, крылышки шириной W держатся за кромки паза, в каждой полке отверстие под
винт. Оси координат: X вдоль горизонтальной полки, Y вдоль вертикальной, Z поперёк паза; угол в начале координат.
"""
import math

from .shapes import Shape, ShapeError, _need, _positive

KEYS = ("Lh", "Lv", "T", "Tv", "w", "W", "c", "cw", "xa", "yw", "xh", "yv", "d")
FILLET = 1.0


def profile_area(d):
    return d["Lh"] * d["T"] - d["c"] ** 2 + d["Tv"] * (d["Lv"] - d["T"]) + (1 - math.pi / 4) * FILLET ** 2


def check(dims, length):
    _need(dims, KEYS, "внутренний соединитель")
    _positive(dims, KEYS)
    Lh, Lv, T, Tv, w, W, c, cw, xa, yw, xh, yv, d = (dims[k] for k in KEYS)
    r = d / 2
    if not 2 * c < min(T, Tv) or not w < W or not d < w:
        raise ShapeError("фаски, крылышки или отверстие не помещаются в сечение")
    if not Tv + FILLET < xa < Lh - cw or not T + FILLET < yw < Lv or not 0 < cw <= (W - w) / 2 + 1e-9:
        raise ShapeError("крылышки выходят за полки соединителя")
    if not Tv + FILLET + r < xh < Lh - c - r or not T + FILLET + r < yv < Lv - r:
        raise ShapeError("отверстия выходят за полки соединителя")


def volume(dims, length):
    Lh, Lv, T, Tv, w, W, c, cw, xa, yw, xh, yv, d = (dims[k] for k in KEYS)
    flat = (W - w) * (Lh - xa) - cw ** 2
    upright = (W - w) * (Lv - yw)
    return (profile_area(dims) * w + flat * (T - 2 * c) + upright * (Tv - 2 * c)
            - math.pi * (d / 2) ** 2 * (T + Tv))


def build(part, dims, length):
    Lh, Lv, T, Tv, w, W, c, cw, xa, yw, xh, yv, d = (dims[k] for k in KEYS)
    with part.sketch("XOY") as sk:
        sk.line(0, 0, Lh - c, 0)
        sk.line(Lh - c, 0, Lh, c)
        sk.line(Lh, c, Lh, T - c)
        sk.line(Lh, T - c, Lh - c, T)
        sk.line(Lh - c, T, Tv + FILLET, T)
        sk.arc(Tv + FILLET, T + FILLET, FILLET, 180, 270)
        sk.line(Tv, T + FILLET, Tv, Lv)
        sk.line(Tv, Lv, 0, Lv)
        sk.line(0, Lv, 0, 0)
    part.extrude(sk, w, direction="middle")
    with part.sketch("XOY") as sk:                       # крылышки горизонтальной полки
        sk.rect(xa, c, Lh - xa, T - 2 * c)
    part.extrude(sk, W, direction="middle")
    half, wide = w / 2, W / 2
    with part.sketch("XOZ") as sk:                       # фаски крылышек в плане; эскиз XOZ это (x, −z)
        for side in (1, -1):
            sk.polyline([(Lh - cw, side * wide), (Lh, side * (wide - cw)), (Lh, side * wide)])
    part.cut_extrude(sk, direction="both")
    with part.sketch("XOY") as sk:                       # крылышки вертикальной полки
        sk.rect(c, yw, Tv - 2 * c, Lv - yw)
    part.extrude(sk, W, direction="middle")
    with part.sketch("XOZ") as sk:
        sk.circle(xh, 0, d / 2)
    part.cut_extrude(sk, direction="both")
    with part.sketch("YOZ") as sk:                       # эскиз YOZ это (−z, −y)
        sk.circle(0, -yv, d / 2)
    part.cut_extrude(sk, direction="both")
    part.thread_all(d / 2)


def draw(dims, length=None):
    from .drawing import Circle, _finish, _poly, _rect, dim_h, dim_v, num
    Lh, Lv, T, Tv, w, W, c, cw, xa, yw, xh, yv, d = (dims[k] for k in KEYS)
    gap = max(Lh, Lv) / 8
    offset = Lv + 2 * gap
    side = [(0, 0), (Lh - c, 0), (Lh, c), (Lh, T - c), (Lh - c, T), (Tv, T), (Tv, Lv), (0, Lv)]
    prims = _poly(side) + _rect(xa, c, Lh, T - c) + _rect(c, yw, Tv - c, Lv)
    plan = [(0, -w / 2), (xa, -w / 2), (xa, -W / 2), (Lh - cw, -W / 2), (Lh, -W / 2 + cw), (Lh, W / 2 - cw),
            (Lh - cw, W / 2), (xa, W / 2), (xa, w / 2), (0, w / 2)]
    base = -offset / 2 - W
    prims += _poly([(x, y + base) for x, y in plan])
    prims.append(Circle(xh, base, d / 2))
    dim_h(prims, 0, Lh, Lv, Lv + gap, f"Lh {num(Lh)}", gap / 3)
    dim_v(prims, 0, Lv, 0, -gap, f"Lv {num(Lv)}", gap / 3)
    dim_v(prims, base - W / 2, base + W / 2, Lh, Lh + gap, f"W {num(W)}", gap / 3)
    return _finish(prims, [(-2 * gap, base - W - gap, Lh + 2 * gap, Lv + 2 * gap)])


SHAPES = {"inner_threaded": Shape("inner_threaded", "Соединитель внутренний с резьбой", KEYS, False, "", check,
                                  volume, build, volume_tol=1e-4)}
DRAWERS = {"inner_threaded": draw}
LEGENDS = {"inner_threaded": [
    ("Lh", "длина горизонтальной полки", "Lh"), ("Lv", "длина вертикальной полки", "Lv"),
    ("T", "толщина полки", "T"), ("w", "ширина перемычки в пазу", "w"), ("W", "ширина крылышек", "W"),
    ("d", "отверстие под резьбу", "d")]}
