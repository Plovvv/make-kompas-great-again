"""Форма C07: заглушка торцевая для профиля по чертежам СОБЕРИЗАВОД.

Крышка W×D толщиной t со скруглёнными углами (R1) и бортиком: изнутри выемка на глубину t − top с бортиком wall.
Из выемки выходят штырьки-трубочки, которые входят в отверстия профиля: малые (по углам, числом n: 0 или 4 с
расстояниями sx×sz) и большие по центру (nb: 1 или 2 с расстоянием bx). Начало координат: плоскость торца профиля
y = 0, крышка выше (y от 0 до t), штырьки ниже (до -p малых и -pb больших).

Конусность штырьков не моделируется: берётся средний диаметр. Объём считается точно, в том числе там, где штырёк
задевает бортик (площадь круга вне прямоугольника выемки).
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("W", "D", "t", "top", "wall", "R", "n", "sx", "sz", "d", "di", "p", "nb", "bx", "db", "dbi", "pb")


def _chord_area(cx: float, cz: float, r: float, x0: float, x1: float, z0: float, z1: float) -> float:
    """Площадь пересечения круга с прямоугольником: интеграл по углу θ (x = cx + r·sin θ), Гаусс по кускам."""
    nodes = ((-0.9602898564975363, 0.1012285362903763), (-0.7966664774136267, 0.2223810344533745),
             (-0.5255324099163290, 0.3137066458778873), (-0.1834346424956498, 0.3626837833783620),
             (0.1834346424956498, 0.3626837833783620), (0.5255324099163290, 0.3137066458778873),
             (0.7966664774136267, 0.2223810344533745), (0.9602898564975363, 0.1012285362903763))
    cuts = {-math.pi / 2, math.pi / 2}
    for x in (x0, x1):
        if abs(x - cx) < r:
            cuts.add(math.asin((x - cx) / r))
    for z in (z0, z1):
        if abs(z - cz) < r:
            a = math.acos(abs(z - cz) / r)
            cuts |= {a, -a}
    cuts = sorted(cuts)
    total = 0.0
    for lo, hi in zip(cuts, cuts[1:]):
        mid, half = (lo + hi) / 2.0, (hi - lo) / 2.0
        for node, weight in nodes:
            th = mid + half * node
            x = cx + r * math.sin(th)
            if not x0 < x < x1:
                continue
            h = r * math.cos(th)
            length = min(z1, cz + h) - max(z0, cz - h)
            if length > 0:
                total += weight * half * length * r * math.cos(th)
    return total


def _small(dims) -> list[tuple[float, float]]:
    if not dims["n"]:
        return []
    return [(sx * dims["sx"] / 2.0, sz * dims["sz"] / 2.0) for sx in (-1, 1) for sz in (-1, 1)]


def _big(dims) -> list[tuple[float, float]]:
    n = int(dims["nb"])
    if n == 1:
        return [(0.0, 0.0)]
    return [(-dims["bx"] / 2.0, 0.0), (dims["bx"] / 2.0, 0.0)] if n == 2 else []


def _pegs(dims):
    """Все штырьки: (x, z, наружный, внутренний, вылет за торец)."""
    out = [(x, z, dims["d"], dims["di"], dims["p"]) for x, z in _small(dims)]
    return out + [(x, z, dims["db"], dims["dbi"], dims["pb"]) for x, z in _big(dims)]


def _check(dims, length):
    _need(dims, NAMES, "заглушка торцевая")
    _positive(dims, ("W", "D", "t", "top", "wall"))
    if dims["n"] not in (0, 4) or dims["nb"] not in (0, 1, 2) or not (dims["n"] or dims["nb"]):
        raise ShapeError("штырьков должно быть 4 по углам и/или 1-2 по центру")
    if not dims["top"] < dims["t"] or dims["wall"] * 2 >= min(dims["W"], dims["D"]):
        raise ShapeError("дно и бортик должны быть тоньше самой заглушки")
    if not 0 <= dims["R"] < min(dims["W"], dims["D"]) / 2:
        raise ShapeError("скругление углов не помещается")
    for x, z, d, di, p in _pegs(dims):
        if not 0 < di < d or p <= 0:
            raise ShapeError("у штырька отверстие должно быть уже наружного диаметра, а вылет больше нуля")
        if abs(x) + di / 2 > dims["W"] / 2 - dims["wall"] or abs(z) + di / 2 > dims["D"] / 2 - dims["wall"]:
            raise ShapeError("отверстие штырька задевает бортик")
        if abs(x) + d / 2 > dims["W"] / 2 or abs(z) + d / 2 > dims["D"] / 2:
            raise ShapeError("штырёк выходит за край заглушки")


def _volume(dims, length):
    W, D, t, R = dims["W"], dims["D"], dims["t"], dims["R"]
    c = t - dims["top"]
    ix, iz = W / 2.0 - dims["wall"], D / 2.0 - dims["wall"]
    total = (W * D - (4.0 - math.pi) * R * R) * t - 4.0 * ix * iz * c
    for x, z, d, di, p in _pegs(dims):
        outer, inner = math.pi * d * d / 4.0, math.pi * di * di / 4.0
        in_cavity = _chord_area(x, z, d / 2.0, -ix, ix, -iz, iz)
        total += outer * p - inner * p                     # часть за торцом: трубка
        total += in_cavity * c - inner * c                 # в выемке: новый материал штырька минус отверстие
    return total


def _outline(sk, W, D, R):
    """Прямоугольник W×D со скруглёнными углами на эскизе XOZ (симметричен, знак y эскиза не важен)."""
    x, z = W / 2.0, D / 2.0
    if R <= 0:
        sk.rect(-x, -z, W, D)
        return
    sk.line(-x + R, -z, x - R, -z)
    sk.arc(x - R, -z + R, R, 270.0, 360.0)
    sk.line(x, -z + R, x, z - R)
    sk.arc(x - R, z - R, R, 0.0, 90.0)
    sk.line(x - R, z, -x + R, z)
    sk.arc(-x + R, z - R, R, 90.0, 180.0)
    sk.line(-x, z - R, -x, -z + R)
    sk.arc(-x + R, -z + R, R, 180.0, 270.0)


def _build(part, dims, length):
    W, D, t = dims["W"], dims["D"], dims["t"]
    c = t - dims["top"]
    with part.sketch("XOZ") as plate:
        _outline(plate, W, D, dims["R"])
    part.extrude(plate, t)
    ix, iz = W / 2.0 - dims["wall"], D / 2.0 - dims["wall"]
    with part.sketch("XOZ") as cavity:
        cavity.rect(-ix, -iz, 2 * ix, 2 * iz)
    part.cut_extrude(cavity, c)
    for group, outer, inner, out in ((_small(dims), "d", "di", "p"), (_big(dims), "db", "dbi", "pb")):
        if not group:
            continue
        with part.sketch("XOZ") as pegs:                   # эскиз XOZ: y эскиза это -Z детали
            for x, z in group:
                pegs.circle(x, -z, dims[outer] / 2.0)
        part.extrude(pegs, c, direction="both", depth2=dims[out])
        with part.sketch("XOZ") as holes:
            for x, z in group:
                holes.circle(x, -z, dims[inner] / 2.0)
        part.cut_extrude(holes, c, direction="normal")
        with part.sketch("XOZ") as tips:
            for x, z in group:
                tips.circle(x, -z, dims[inner] / 2.0)
        part.cut_extrude(tips, dims[out], direction="reverse")


def draw_end_cap(dims, length=None) -> Drawing:
    """Вид изнутри (сторона, которая входит в профиль) и вид сбоку."""
    W, D, t = dims["W"], dims["D"], dims["t"]
    p = max([peg[4] for peg in _pegs(dims)])
    size = max(W, D)
    gap, text = 0.18 * size, 0.055 * size
    prims: list = []
    prims += _rect(-W / 2, -D / 2, W / 2, D / 2)
    prims += _rect(-W / 2 + dims["wall"], -D / 2 + dims["wall"], W / 2 - dims["wall"], D / 2 - dims["wall"], THIN)
    for x, z, d, di, _p in _pegs(dims):
        prims += [Circle(x, z, d / 2.0, OUTLINE), Circle(x, z, di / 2.0, THIN)]
    dim_h(prims, -W / 2, W / 2, D / 2, D / 2 + gap, f"W {num(W)}", text)
    dim_v(prims, -D / 2, D / 2, -W / 2, -W / 2 - gap, f"D {num(D)}", text)
    base = -D / 2 - gap * 1.4 - t
    prims += _rect(-W / 2, base, W / 2, base + t)
    for x, z, d, di, out in _pegs(dims):
        if z <= 0:
            prims += _rect(x - d / 2, base - out, x + d / 2, base)
    dim_v(prims, base, base + t, W / 2, W / 2 + gap, f"t {num(t)}", text)
    dim_v(prims, base - p, base, W / 2, W / 2 + gap, f"p {num(p)}", text)
    region = (-W / 2 - gap * 2.0, base - p - gap * 0.6, W / 2 + gap * 2.0, D / 2 + gap * 1.8)
    return _finish(prims, [region], (("Вид изнутри и сбоку", "штырьки входят в отверстия торца профиля"),))


SHAPES: dict = {
    "end_cap": Shape("end_cap", "Заглушка торцевая", NAMES, False, "", _check, _volume, _build),
}
DRAWERS: dict = {"end_cap": draw_end_cap}
LEGENDS: dict = {"end_cap": [("W", "ширина", "W"), ("D", "высота", "D"), ("t", "толщина крышки", "t"),
                             ("p", "вылет штырьков", "p")]}

from .drawing import Circle, Drawing, OUTLINE, THIN, _finish, _rect, dim_h, dim_v, num  # noqa: E402
