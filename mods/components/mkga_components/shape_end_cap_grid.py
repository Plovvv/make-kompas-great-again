"""Форма C07: заглушка торцевая для широкого профиля с несколькими штырьками (СОБЕРИЗАВОД), по моделям STEP.

Крышка как у `shape_end_cap`: W x D толщиной t, изнутри выемка на глубину t − top с бортиком wall. Штырьки стоят
прямоугольной сеткой nx x nz с шагами sx, sz (наружный диаметр d, отверстие di, у сплошных di = 0, вылет за торец p);
у части деталей ещё четыре малых штырька по углам (cn = 4, расстояния csx x csz, диаметры cd и cdi, вылет cp).

Не моделируются конусность и рёбра штырьков (берётся средний диаметр), фаски и логотип.
"""

from __future__ import annotations

import math

from .shape_end_cap import _chord_area, _outline
from .shapes import Shape, ShapeError, _need, _positive

NAMES = ("W", "D", "t", "top", "wall", "R", "nx", "nz", "sx", "sz", "d", "di", "p", "cn", "csx", "csz", "cd", "cdi", "cp")


def _grid(dims):
    nx, nz = int(dims["nx"]), int(dims["nz"])
    return [((i - (nx - 1) / 2.0) * dims["sx"], (j - (nz - 1) / 2.0) * dims["sz"]) for i in range(nx) for j in range(nz)]


def _corners(dims):
    if not dims["cn"]:
        return []
    return [(x * dims["csx"] / 2.0, z * dims["csz"] / 2.0) for x in (-1, 1) for z in (-1, 1)]


def _groups(dims):
    """Группы штырьков: (центры, наружный диаметр, отверстие, вылет)."""
    out = [(_grid(dims), dims["d"], dims["di"], dims["p"])]
    if dims["cn"]:
        out.append((_corners(dims), dims["cd"], dims["cdi"], dims["cp"]))
    return out


def _check(dims, length):
    _need(dims, NAMES, "заглушка торцевая")
    _positive(dims, ("W", "D", "t", "top", "wall", "d", "p"))
    if dims["nx"] not in (1, 2, 3, 4) or dims["nz"] not in (1, 2) or dims["cn"] not in (0, 4):
        raise ShapeError("штырьки стоят сеткой до 4 x 2, по углам их 4 или нет")
    if not dims["top"] < dims["t"] or dims["wall"] * 2 >= min(dims["W"], dims["D"]):
        raise ShapeError("дно и бортик должны быть тоньше самой заглушки")
    if not 0 <= dims["R"] < min(dims["W"], dims["D"]) / 2:
        raise ShapeError("скругление углов не помещается")
    for centres, d, di, p in _groups(dims):
        if not 0 <= di < d or p <= 0:
            raise ShapeError("отверстие штырька должно быть уже наружного диаметра, а вылет больше нуля")
        for x, z in centres:
            if abs(x) + di / 2 > dims["W"] / 2 - dims["wall"] or abs(z) + di / 2 > dims["D"] / 2 - dims["wall"]:
                raise ShapeError("отверстие штырька задевает бортик")
            if abs(x) + d / 2 > dims["W"] / 2 or abs(z) + d / 2 > dims["D"] / 2:
                raise ShapeError("штырёк выходит за край заглушки")


def _volume(dims, length):
    W, D, t, R = dims["W"], dims["D"], dims["t"], dims["R"]
    c = t - dims["top"]
    ix, iz = W / 2.0 - dims["wall"], D / 2.0 - dims["wall"]
    total = (W * D - (4.0 - math.pi) * R * R) * t - 4.0 * ix * iz * c
    for centres, d, di, p in _groups(dims):
        outer, inner = math.pi * d * d / 4.0, math.pi * di * di / 4.0
        for x, z in centres:
            total += (outer - inner) * p + _chord_area(x, z, d / 2.0, -ix, ix, -iz, iz) * c - inner * c
    return total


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
    for centres, d, di, p in _groups(dims):
        with part.sketch("XOZ") as pegs:                   # эскиз XOZ: y эскиза это -Z детали
            for x, z in centres:
                pegs.circle(x, -z, d / 2.0)
        part.extrude(pegs, c, direction="both", depth2=p)
        if not di:
            continue
        with part.sketch("XOZ") as holes:
            for x, z in centres:
                holes.circle(x, -z, di / 2.0)
        part.cut_extrude(holes, c, direction="normal")
        with part.sketch("XOZ") as tips:
            for x, z in centres:
                tips.circle(x, -z, di / 2.0)
        part.cut_extrude(tips, p, direction="reverse")


def draw(dims, length=None):
    """Вид изнутри (сторона, которая входит в профиль) и вид сбоку."""
    from .drawing import Circle, OUTLINE, THIN, _finish, _rect, dim_h, dim_v, num
    W, D, t = dims["W"], dims["D"], dims["t"]
    p = max(g[3] for g in _groups(dims))
    size = max(W, D)
    gap, text = 0.14 * size, 0.042 * size
    prims: list = []
    prims += _rect(-W / 2, -D / 2, W / 2, D / 2)
    prims += _rect(-W / 2 + dims["wall"], -D / 2 + dims["wall"], W / 2 - dims["wall"], D / 2 - dims["wall"], THIN)
    for centres, d, di, _p in _groups(dims):
        for x, z in centres:
            prims.append(Circle(x, z, d / 2.0, OUTLINE))
            if di:
                prims.append(Circle(x, z, di / 2.0, THIN))
    dim_h(prims, -W / 2, W / 2, D / 2, D / 2 + gap, f"W {num(W)}", text)
    dim_v(prims, -D / 2, D / 2, -W / 2, -W / 2 - gap, f"D {num(D)}", text)
    base = -D / 2 - gap * 1.4 - t
    prims += _rect(-W / 2, base, W / 2, base + t)
    for centres, d, _di, out in _groups(dims):
        for x in sorted({c[0] for c in centres}):
            prims += _rect(x - d / 2, base - out, x + d / 2, base)
    dim_v(prims, base, base + t, W / 2, W / 2 + gap, f"t {num(t)}", text)
    dim_v(prims, base - p, base, W / 2, W / 2 + gap, f"p {num(p)}", text)
    region = (-W / 2 - gap * 2.0, base - p - gap * 0.6, W / 2 + gap * 2.0, D / 2 + gap * 1.8)
    return _finish(prims, [region], (("Вид изнутри и сбоку", "штырьки входят в отверстия торца профиля"),))


SHAPES = {"end_cap_grid": Shape("end_cap_grid", "Заглушка торцевая с рядами штырьков", NAMES, False, "", _check, _volume, _build)}
DRAWERS = {"end_cap_grid": draw}
LEGENDS = {"end_cap_grid": [("W", "ширина", "W"), ("D", "высота", "D"), ("t", "толщина крышки", "t"),
                            ("p", "вылет штырьков", "p")]}
