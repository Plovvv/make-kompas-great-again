"""Опоры ШВП BK (фиксированная, сторона гайки) и BF (плавающая) по чертежам TBI.

Контракт: mkga_components/shape_contract.md. Ось винта OY, корпус от y = 0 до y = -L, низ основания z = 0.
Из таблицы и чертежа производителя: контур спереди (основание B, боковые полки высотой H1, средняя часть B1 высотой
H), ось на высоте h, отверстие d, четыре сквозных отверстия d2 вдоль оси (P по ширине, h и h - E по высоте),
вертикальные отверстия X с цековкой Y x Z в полках (у BK по два на полку на расстояниях C2 и C2 + C1 от торца,
у BF по одному посередине длины).

Условные размеры (в таблицах их нет): фаски верхних углов, у BK буртик диаметром 0,56·B1 длиной L1, восьмигранная
гайка 0,5·B1 толщиной T (выведена из таблицы как L2 + L3 - L - L1) и четыре гнезда под винты крышки; у BF подшипник на торце (диаметр 0,62·B1,
изображён кольцевыми канавками).
"""

from __future__ import annotations

import math
from typing import Mapping

from .shapes import Shape, ShapeError, _need, _positive

BF_KEYS = ("B", "H", "H1", "B1", "L", "h", "d", "P", "E", "d2", "X", "Y", "Z")
BK_KEYS = BF_KEYS + ("C1", "C2", "L1", "T")
COVER_DEPTH_MAX = 3.0      # глубина гнёзд винтов крышки BK
GROOVE_W = 0.6             # наружная канавка подшипника BF


def chamfer(dims: Mapping[str, float]) -> float:
    return min(0.12 * dims["B1"], 0.6 * (dims["H"] - dims["H1"]))


def hole_positions(dims: Mapping[str, float]) -> list[float]:
    """Положения вертикальных отверстий по оси (y): BK два на полку, BF одно посередине."""
    if "C1" in dims:
        return [-dims["L"] + dims["C2"], -dims["L"] + dims["C2"] + dims["C1"]]
    return [-dims["L"] / 2.0]


def collar(dims: Mapping[str, float]) -> tuple[float, float, float, float]:
    """Буртик и гайка BK: диаметр буртика, его длина, размер гайки под ключ, её толщина."""
    return 0.56 * dims["B1"], dims["L1"], 0.5 * dims["B1"], dims["T"]


def cover_screws(dims: Mapping[str, float]) -> tuple[float, float, float]:
    """Гнёзда винтов крышки BK: смещение от оси по x и z, диаметр, глубина."""
    return 0.32 * dims["B1"], 0.14 * dims["B1"], min(COVER_DEPTH_MAX, dims["L"] / 8.0)


def bearing(dims: Mapping[str, float]) -> tuple[float, float, float, float]:
    """Подшипник BF: наружный диаметр, радиусы канавки, глубина."""
    outer = 0.62 * dims["B1"]
    return outer, 0.36 * outer, 0.44 * outer, min(1.5, dims["L"] / 10.0)


def _check(dims: Mapping[str, float], keys) -> None:
    _need(dims, keys, "опора ШВП")
    _positive(dims, keys)
    B, H, H1, B1, L, h, d, P, E, d2, X, Y, Z = (dims[k] for k in BF_KEYS)
    if not B1 < B or not H1 < H:
        raise ShapeError("средняя часть должна быть уже и выше боковых полок: B1 < B, H1 < H")
    if not (d2 <= X < Y and Z < H1):
        raise ShapeError("отверстия: нужно d2 <= X < Y и Z < H1")
    if P - Y < B1 - 1e-9 or P + Y >= B:
        raise ShapeError("цековки Y не помещаются на боковой полке")
    if h - E - d2 / 2.0 <= 0 or h + d2 / 2.0 >= H1 - Z:
        raise ShapeError("отверстия d2 выходят за полку или задевают цековку")
    if d >= B1 or h + d / 2.0 >= H - chamfer(dims) or h - d / 2.0 <= 0 or d >= P - d2:
        raise ShapeError("отверстие под винт d не помещается в корпусе")
    ys = hole_positions(dims)
    if ys[0] - Y / 2.0 <= -L or ys[-1] + Y / 2.0 >= 0 or (len(ys) > 1 and ys[1] - ys[0] < Y):
        raise ShapeError("вертикальные отверстия не помещаются по длине L")


def _bk_check(dims: Mapping[str, float], length: float | None) -> None:
    _check(dims, BK_KEYS)
    diameter, _, flats, thick = collar(dims)
    offset, screw, _ = cover_screws(dims)
    if not dims["d"] < flats:
        raise ShapeError("отверстие d не помещается в гайке")
    if offset * math.sqrt(2) - screw / 2.0 <= diameter / 2.0:
        raise ShapeError("гнёзда винтов задевают буртик")


def _bf_check(dims: Mapping[str, float], length: float | None) -> None:
    _check(dims, BF_KEYS)
    outer, inner, _, _ = bearing(dims)
    if inner <= dims["d"] / 2.0 or outer / 2.0 >= dims["h"]:
        raise ShapeError("подшипник не помещается вокруг отверстия d")


def _crossing(a: float, b: float) -> float:
    """Объём пересечения двух перпендикулярных цилиндров радиусов a <= b с пересекающимися осями."""
    n = 400
    step = math.pi / 2.0 / n
    total = 0.0
    for i in range(n + 1):
        t = i * step
        value = math.cos(t) ** 2 * math.sqrt(max(b * b - (a * math.sin(t)) ** 2, 0.0))
        total += value * (1 if i in (0, n) else 4 if i % 2 else 2)
    return 8.0 * a * a * total * step / 3.0


def _body_volume(dims: Mapping[str, float]) -> float:
    B, H, H1, B1, L, h, d, P, E, d2, X, Y, Z = (dims[k] for k in BF_KEYS)
    low = H1 - Z
    count = 2 * len(hole_positions(dims))
    volume = (B * low + B1 * (H - low) - chamfer(dims) ** 2) * L
    volume -= count * math.pi * (X / 2.0) ** 2 * low
    volume += Z * ((B - B1) * L - count * math.pi * (Y / 2.0) ** 2)
    volume -= math.pi * (d / 2.0) ** 2 * L + 4 * math.pi * (d2 / 2.0) ** 2 * L
    return volume + 2 * count * _crossing(d2 / 2.0, X / 2.0)


def _bk_volume(dims: Mapping[str, float], length: float | None) -> float:
    diameter, proud, flats, thick = collar(dims)
    _, screw, depth = cover_screws(dims)
    bore = math.pi * (dims["d"] / 2.0) ** 2
    return (_body_volume(dims) - 4 * math.pi * (screw / 2.0) ** 2 * depth
            + (math.pi * (diameter / 2.0) ** 2 - bore) * proud
            + (2.0 * (math.sqrt(2) - 1.0) * flats ** 2 - bore) * thick)


def _bf_volume(dims: Mapping[str, float], length: float | None) -> float:
    outer, inner, mid, depth = bearing(dims)
    ring = mid ** 2 - inner ** 2 + (outer / 2.0) ** 2 - (outer / 2.0 - GROOVE_W) ** 2
    return _body_volume(dims) - math.pi * ring * depth


def front_points(dims: Mapping[str, float], shoulder: float) -> list[tuple[float, float]]:
    """Контур спереди (x, z) с боковыми полками на высоте shoulder."""
    b, b1, top, c = dims["B"] / 2.0, dims["B1"] / 2.0, dims["H"], chamfer(dims)
    return [(-b, 0.0), (b, 0.0), (b, shoulder), (b1, shoulder), (b1, top - c), (b1 - c, top), (c - b1, top),
            (-b1, top - c), (-b1, shoulder), (-b, shoulder)]


def _build_body(part, dims: Mapping[str, float]) -> None:
    B, H, H1, B1, L, h, d, P, E, d2, X, Y, Z = (dims[k] for k in BF_KEYS)
    holes = [(x, y) for x in (-P / 2.0, P / 2.0) for y in hole_positions(dims)]
    with part.sketch("XOZ") as front:                                  # на XOZ x это +X, y это −Z
        front.polyline([(x, -z) for x, z in front_points(dims, H1 - Z)])
    part.extrude(front, L, direction="reverse")
    with part.sketch("XOY") as vertical:
        for x, y in holes:
            vertical.circle(x, y, X / 2.0)
    part.cut_extrude(vertical, H1, direction="normal")
    # верх полок отдельным слоем от низа: его отверстия Y оставляют цековку глубиной Z
    with part.sketch("XOY") as shoulders:
        for x0, x1 in ((-B / 2.0, -B1 / 2.0), (B1 / 2.0, B / 2.0)):
            shoulders.rect(x0, -L, x1 - x0, L)
        for x, y in holes:
            shoulders.circle(x, y, Y / 2.0)
    part.extrude(shoulders, H1, direction="normal")
    with part.sketch("XOZ") as along:
        along.circle(0.0, -h, d / 2.0)
        for x in (-P / 2.0, P / 2.0):
            for z in (h, h - E):
                along.circle(x, -z, d2 / 2.0)
    part.cut_extrude(along, direction="both")


def _bk_build(part, dims: Mapping[str, float], length: float | None) -> None:
    _build_body(part, dims)
    h, d = dims["h"], dims["d"]
    offset, screw, depth = cover_screws(dims)
    with part.sketch("XOZ") as pockets:
        for x in (-offset, offset):
            for z in (h - offset, h + offset):
                pockets.circle(x, -z, screw / 2.0)
    part.cut_extrude(pockets, depth, direction="reverse")
    diameter, proud, flats, thick = collar(dims)
    with part.sketch("XOZ") as ring:
        ring.circle(0.0, -h, diameter / 2.0)
        ring.circle(0.0, -h, d / 2.0)
    part.extrude(ring, proud, direction="normal")
    with part.sketch("XOZ") as nut:
        nut.regular_polygon(8, cx=0.0, cy=-h, circumradius=flats / 2.0 / math.cos(math.pi / 8))
        nut.circle(0.0, -h, d / 2.0)
    part.extrude(nut, proud + thick, direction="normal")


def _bf_build(part, dims: Mapping[str, float], length: float | None) -> None:
    _build_body(part, dims)
    h = dims["h"]
    outer, inner, mid, depth = bearing(dims)
    for r_out, r_in in ((mid, inner), (outer / 2.0, outer / 2.0 - GROOVE_W)):
        with part.sketch("XOZ") as groove:
            groove.circle(0.0, -h, r_out)
            groove.circle(0.0, -h, r_in)
        part.cut_extrude(groove, depth, direction="reverse")


def draw_screw_support(dims: Mapping[str, float], length: float | None = None):
    """Опора ШВП: вид со стороны гайки или подшипника (слева) и вид сбоку по длине L (справа)."""
    from .drawing import Circle, HIDDEN, Line, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num

    B, H, H1, B1, L, h, d, P, E, d2, X, Y, Z = (dims[k] for k in BF_KEYS)
    gap = 0.14 * max(B, H, L)
    text = 0.025 * max(B, H, L) + 0.3
    prims: list = []
    prims += _poly(front_points(dims, H1))
    prims.append(Circle(0.0, h, d / 2.0))
    for x in (-P / 2.0, P / 2.0):
        prims += [Circle(x, h, d2 / 2.0), Circle(x, h - E, d2 / 2.0)]
        _center_v(prims, x, -gap * 0.3, H1 + gap * 0.3)
    if "C1" in dims:
        diameter, proud, flats, thick = collar(dims)
        offset, screw, _ = cover_screws(dims)
        prims += [Circle(0.0, h, diameter / 2.0), Circle(0.0, h, flats / 2.0)]
        prims += [Circle(x, z, screw / 2.0) for x in (-offset, offset) for z in (h - offset, h + offset)]
    else:
        outer, inner, mid, _ = bearing(dims)
        proud = thick = 0.0
        prims += [Circle(0.0, h, r) for r in (outer / 2.0, mid, inner)]
    _center_v(prims, 0.0, -gap * 0.5, H + gap * 0.5)
    _center_h(prims, -B / 2.0 - gap * 0.5, B / 2.0 + gap * 0.5, h)
    dim_h(prims, -P / 2.0, P / 2.0, 0.0, -gap, f"P {num(P)}", text)
    dim_h(prims, -B / 2.0, B / 2.0, 0.0, -gap * 2.2, f"B {num(B)}", text)
    dim_h(prims, -B1 / 2.0, B1 / 2.0, H, H + gap, f"B1 {num(B1)}", text)
    dim_v(prims, 0.0, H1, B / 2.0, B / 2.0 + gap * 1.2, f"H1 {num(H1)}", text)
    dim_v(prims, 0.0, H, B / 2.0, B / 2.0 + gap * 2.6, f"H {num(H)}", text)
    dim_v(prims, 0.0, h, -B / 2.0, -B / 2.0 - gap * 1.2, f"h {num(h)}", text)
    dim_v(prims, h - E, h, -B / 2.0, -B / 2.0 - gap * 2.6, f"E {num(E)}", text)

    x0 = B / 2.0 + gap * 3.8 + proud + thick                             # вид сбоку: гайка слева
    prims += _poly([(x0, 0.0), (x0 + L, 0.0), (x0 + L, H), (x0, H)])
    prims.append(Line(x0, H1, x0 + L, H1))
    prims += [Line(x0, h - d / 2.0, x0 + L, h - d / 2.0, HIDDEN), Line(x0, h + d / 2.0, x0 + L, h + d / 2.0, HIDDEN)]
    if proud:
        prims += _poly([(x0 - proud, h - diameter / 2.0), (x0, h - diameter / 2.0), (x0, h + diameter / 2.0),
                        (x0 - proud, h + diameter / 2.0)])
        prims += _poly([(x0 - proud - thick, h - flats / 2.0), (x0 - proud, h - flats / 2.0),
                        (x0 - proud, h + flats / 2.0), (x0 - proud - thick, h + flats / 2.0)])
    for y in hole_positions(dims):                                       # y = 0 это левый торец
        x = x0 - y
        for half, z0, z1 in ((X / 2.0, 0.0, H1 - Z), (Y / 2.0, H1 - Z, H1)):
            prims += [Line(x - half, z0, x - half, z1, HIDDEN), Line(x + half, z0, x + half, z1, HIDDEN)]
        _center_v(prims, x, -gap * 0.3, H1 + gap * 0.3)
    _center_h(prims, x0 - proud - thick - gap * 0.5, x0 + L + gap * 0.5, h)
    dim_h(prims, x0, x0 + L, 0.0, -gap, f"L {num(L)}", text)
    front = (-B / 2.0 - gap * 3.4, -gap * 3.4, B / 2.0 + gap * 3.4, H + gap * 1.8)
    side = (x0 - proud - thick - gap * 0.5, -gap * 3.4, x0 + L + gap * 0.8, H + gap * 1.8)
    return _finish(prims, [front, side], (("Вид спереди", "слева"), ("Вид сбоку (длина L)", "справа")))


# Масса КОМПАС занижена на ~1 % объёма каждого пересечения двух перпендикулярных отверстий (проверено на простом
# блоке с двумя отверстиями: КОМПАС -1,50 мм3 при точном 141,63 мм3 пересечения; формула сверена сеткой). Модель верна
# (плоские грани совпадают с расчётом), поэтому допуск по объёму выше обычного: наблюдалось до 2,6e-4.
VOLUME_TOL = 5e-4

SHAPES: dict[str, Shape] = {
    "screw_support_bk": Shape("screw_support_bk", "Опора шарико-винтовой передачи фиксированная (BK)",
                              BK_KEYS, False, "", _bk_check, _bk_volume, _bk_build, volume_tol=VOLUME_TOL),
    "screw_support_bf": Shape("screw_support_bf", "Опора шарико-винтовой передачи плавающая (BF)",
                              BF_KEYS, False, "", _bf_check, _bf_volume, _bf_build, volume_tol=VOLUME_TOL),
}

DRAWERS: dict = {"screw_support_bk": draw_screw_support, "screw_support_bf": draw_screw_support}

_LEGEND = [("B", "ширина основания", "B"), ("H", "полная высота", "H"), ("H1", "высота боковых полок", "H1"),
           ("B1", "ширина средней части", "B1"), ("L", "длина корпуса", "L"), ("h", "высота оси", "h"),
           ("d", "диаметр отверстия", "d"), ("P", "шаг отверстий по ширине", "P"),
           ("E", "шаг отверстий по высоте", "E"), ("d2", "отверстия вдоль оси", "d2"),
           ("X", "вертикальные отверстия", "X"), ("Y", "диаметр цековки", "Y"), ("Z", "глубина цековки", "Z")]
LEGENDS: dict[str, list[tuple[str, str, str]]] = {
    # C2, L1 и T в таблицу под чертежом не входят: иначе окно не помещается на экране 1366x768
    "screw_support_bk": _LEGEND + [("C1", "шаг вертикальных отверстий", "C1")],
    "screw_support_bf": _LEGEND,
}
