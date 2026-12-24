"""Трёхсторонний кубический соединитель: три взаимно перпендикулярные четвертьдиска с отверстиями под винты.

Наружный угол куба в начале координат, стенки лежат в плоскостях XOY, XOZ и YOZ и идут в положительный октант.
"""
import math

from .shapes import Shape, ShapeError, _need, _positive

KEYS = ("R", "t", "u", "d", "dc", "h")


def check(dims, length):
    _need(dims, KEYS, "кубический соединитель")
    _positive(dims, KEYS)
    R, t, u, d, dc, h = (dims[k] for k in KEYS)
    if not 2 * t < R or not d < dc or not h < t:
        raise ShapeError("стенка, отверстие или углубление не помещаются: нужно 2·t < R, d < dc, h < t")
    if not (u - dc / 2 > t and math.hypot(u, u) + dc / 2 < R):
        raise ShapeError("отверстие выходит за стенку")


def volume(dims, length):
    R, t, u, d, dc, h = (dims[k] for k in KEYS)
    plate = math.pi * R ** 2 / 4 * t
    pairs = 2 / 3 * (R ** 3 - (R ** 2 - t ** 2) ** 1.5)       # общая часть двух стенок
    hole = math.pi / 4 * (dc ** 2 * h + d ** 2 * (t - h))
    return 3 * plate - 3 * pairs + t ** 3 - 3 * hole


def build(part, dims, length):
    R, t, u, d, dc, h = (dims[k] for k in KEYS)
    # (плоскость, начальный угол дуги, знаки осей эскиза, направление внутрь октанта)
    walls = (("XOY", 0, 1, 1, "normal"), ("XOZ", 270, 1, -1, "normal"), ("YOZ", 180, -1, -1, "reverse"))
    for plane, start, su, sv, inward in walls:
        with part.sketch(plane) as sk:
            a, b = math.radians(start), math.radians(start + 90)
            sk.line(0, 0, R * round(math.cos(a)), R * round(math.sin(a)))
            sk.arc(0, 0, R, start, start + 90)
            sk.line(R * round(math.cos(b)), R * round(math.sin(b)), 0, 0)
        part.extrude(sk, t, direction=inward)
    for plane, start, su, sv, inward in walls:
        with part.sketch(plane) as sk:
            sk.circle(su * u, sv * u, dc / 2)
        part.cut_extrude(sk, t, direction=inward)
        with part.sketch(plane) as sk:                        # дно углубления под головку винта
            sk.circle(su * u, sv * u, dc / 2)
            sk.circle(su * u, sv * u, d / 2)
        part.extrude(sk, t - h, direction=inward)


def draw(dims, length=None):
    from .drawing import Circle, HIDDEN, Line, _arc_points, _finish, _poly, dim_h, dim_v, num
    R, t, u, d, dc, h = (dims[k] for k in KEYS)
    arc = _arc_points(0, 0, R, 0, math.pi / 2, 32)
    prims = _poly([(0, 0), *arc])
    prims += [Line(t, t, t, math.sqrt(R * R - t * t), HIDDEN), Line(t, t, math.sqrt(R * R - t * t), t, HIDDEN),
              Circle(u, u, dc / 2), Circle(u, u, d / 2)]
    gap = R / 8
    dim_h(prims, 0, R, 0, -gap, f"R {num(R)}", gap / 3)
    dim_h(prims, 0, u, u, R + gap, f"u {num(u)}", gap / 3)
    dim_v(prims, 0, t, 0, -gap, f"t {num(t)}", gap / 3)
    return _finish(prims, [(-2 * gap, -2 * gap, R + 2 * gap, R + 2 * gap)])


SHAPES = {"corner_cube": Shape("corner_cube", "Соединитель кубический трёхсторонний", KEYS, False, "", check,
                               volume, build, volume_tol=1e-4)}
DRAWERS = {"corner_cube": draw}
LEGENDS = {"corner_cube": [
    ("R", "размер стенки", "R"), ("t", "толщина стенки", "t"), ("u", "центр отверстия от угла", "u"),
    ("d", "отверстие под винт", "d"), ("dc", "углубление под головку", "dc")]}
