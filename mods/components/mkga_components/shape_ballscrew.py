"""Формы C04: гайка шарико-винтовой передачи (ШВП). Опоры BK и BF в shape_screw_support.py.

Контракт: mkga_components/shape_contract.md. Ось деталей OY, верх в плоскости XOZ (y = 0), тело ниже.

Упрощения (подробно в notes таблиц):
- гайка ШВП это тело вращения: цилиндр D длиной L со сквозным отверстием d и фланцем D1 толщиной T на торце.
  Отверстие принято по номинальному диаметру винта (условно, в таблицах дан диаметр по дну резьбы dk). Винтовая
  канавка и отверстие смазки не моделируются. У исполнения DIN 69051 две лыски на фланце шириной B срезаются
  прямоугольниками на XOZ.
- Крепёжные отверстия (необязательные ключи): n отверстий диаметром D3 на окружности D2; a1 это угол первого от
  оси X эскиза (лыски стоят по X): отверстия под углами ±a1 и 180° ± a1, при n = 6 ещё под 90° и 270°. У FSI
  цековки D4 глубиной L4 на свободном торце фланца.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shapes import Point, Shape, ShapeError, _need, _positive, _revolve_profile

BALLSCREW_KEYS = ("d", "D", "D1", "T", "L")


# --- гайка ШВП: цилиндр D x L, фланец D1 x T, сквозное отверстие d ------------------------------------------
def _ballscrew_profile(dims: Mapping[str, float]) -> list[Point]:
    r_in, r_body, r_flange = dims["d"] / 2.0, dims["D"] / 2.0, dims["D1"] / 2.0
    return [(r_in, 0.0), (r_flange, 0.0), (r_flange, -dims["T"]), (r_body, -dims["T"]),
            (r_body, -dims["L"]), (r_in, -dims["L"])]


def _segment_area(radius: float, distance: float) -> float:
    """Площадь сегмента круга, отсечённого прямой x = distance (distance >= 0)."""
    if distance >= radius:
        return 0.0
    return radius * radius * math.acos(distance / radius) - distance * math.sqrt(radius * radius - distance * distance)


def _flats(dims: Mapping[str, float]) -> bool:
    """Есть ли лыски: ключ B дан и ширина меньше диаметра фланца."""
    return "B" in dims and dims["B"] < dims["D1"]


def _holes(dims: Mapping[str, float]) -> list[Point]:
    """Центры крепёжных отверстий в эскизе на XOZ; пусто, если в таблице их нет."""
    if "D2" not in dims:
        return []
    a1, r = dims["a1"], dims["D2"] / 2.0
    angles = [a1, 180.0 - a1, 180.0 + a1, 360.0 - a1] + ([90.0, 270.0] if dims["n"] == 6 else [])
    return [(r * math.cos(math.radians(a)), r * math.sin(math.radians(a))) for a in angles]


def _check_holes(dims: Mapping[str, float]) -> None:
    _need(dims, ("D2", "D3", "n", "a1"), "крепёжные отверстия гайки ШВП")
    _positive(dims, ("D2", "D3", "n", "a1"))
    if dims["n"] not in (4, 6):
        raise ShapeError("отверстий фланца должно быть 4 или 6")
    if ("D4" in dims) != ("L4" in dims):
        raise ShapeError("цековка задаётся двумя размерами: D4 и L4")
    big = dims["D3"]
    if "D4" in dims:
        _positive(dims, ("D4", "L4"))
        big = dims["D4"]
        if big <= dims["D3"] or dims["L4"] >= dims["T"]:
            raise ShapeError("цековка D4 должна быть шире отверстия D3 и мельче фланца")
    if (dims["D2"] - dims["D3"]) / 2.0 <= dims["D"] / 2.0:
        raise ShapeError("отверстия фланца задевают корпус гайки")
    if (dims["D2"] + big) / 2.0 >= dims["D1"] / 2.0:
        raise ShapeError("отверстия выходят за край фланца")
    points = _holes(dims)
    if _flats(dims) and max(abs(x) for x, _ in points) + big / 2.0 >= dims["B"] / 2.0:
        raise ShapeError("отверстия выходят за лыски фланца")
    if min(math.dist(p, q) for i, p in enumerate(points) for q in points[i + 1:]) <= big:
        raise ShapeError("отверстия фланца накладываются друг на друга")


def _ballscrew_check(dims: Mapping[str, float], length: float | None) -> None:
    _need(dims, BALLSCREW_KEYS, "гайка ШВП")
    _positive(dims, BALLSCREW_KEYS)
    if dims["D"] <= dims["d"]:
        raise ShapeError("наружный диаметр D должен быть больше отверстия d")
    if dims["D1"] <= dims["D"]:
        raise ShapeError("диаметр фланца D1 должен быть больше диаметра корпуса D")
    if dims["T"] >= dims["L"]:
        raise ShapeError("толщина фланца T должна быть меньше полной длины L")
    if "B" in dims:
        _positive(dims, ("B",))
        if dims["B"] < dims["D"]:
            raise ShapeError("ширина лысок B не может быть меньше диаметра корпуса D")
    if any(key in dims for key in ("D2", "D3", "D4", "L4", "n", "a1")):
        _check_holes(dims)


def _ballscrew_volume(dims: Mapping[str, float], length: float | None) -> float:
    r_in, r_body, r_flange = dims["d"] / 2.0, dims["D"] / 2.0, dims["D1"] / 2.0
    body = math.pi * (r_body * r_body - r_in * r_in) * (dims["L"] - dims["T"])
    flange = math.pi * r_flange * r_flange
    if _flats(dims):
        flange -= 2.0 * _segment_area(r_flange, dims["B"] / 2.0)
    volume = body + (flange - math.pi * r_in * r_in) * dims["T"]
    count = len(_holes(dims))
    if count:
        volume -= count * math.pi / 4.0 * dims["D3"] ** 2 * dims["T"]
        if "D4" in dims:
            volume -= count * math.pi / 4.0 * (dims["D4"] ** 2 - dims["D3"] ** 2) * dims["L4"]
    return volume


def _ballscrew_build(part, dims: Mapping[str, float], length: float | None) -> None:
    _revolve_profile(part, _ballscrew_profile(dims))
    if _flats(dims):
        r_flange, half = dims["D1"] / 2.0, dims["B"] / 2.0
        with part.sketch("XOZ") as flats:                 # на XOZ x это +X, y это −Z
            flats.polyline([(half, -r_flange), (r_flange, -r_flange), (r_flange, r_flange), (half, r_flange)])
            flats.polyline([(-r_flange, -r_flange), (-half, -r_flange), (-half, r_flange), (-r_flange, r_flange)])
        part.cut_extrude(flats, dims["T"], direction="reverse")     # вниз на толщину фланца
    points = _holes(dims)
    if points:
        with part.sketch("XOZ") as holes:
            for x, y in points:
                holes.circle(x, y, dims["D3"] / 2.0)
        part.cut_extrude(holes, dims["T"], direction="reverse")
        if "D4" in dims:
            with part.sketch("XOZ") as bores:
                for x, y in points:
                    bores.circle(x, y, dims["D4"] / 2.0)
            part.cut_extrude(bores, dims["L4"], direction="reverse")


# --- чертежи -------------------------------------------------------------------------------------------------
def draw_ballscrew_nut(dims: Mapping[str, float], length: float | None = None):
    """Гайка ШВП: разрез по оси (слева) и вид с торца со стороны фланца (справа)."""
    from .drawing import _wall, Circle, Line, THIN, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num

    d, big_d, big_d1, thick, big_l = dims["d"], dims["D"], dims["D1"], dims["T"], dims["L"]
    gap = 0.18 * max(big_d1, big_l)
    text = 0.03 * max(big_d1, big_l) + 0.3
    prims: list = []
    for sign in (-1, 1):
        prims += _wall([(sign * d / 2, 0), (sign * big_d1 / 2, 0), (sign * big_d1 / 2, -thick),
                        (sign * big_d / 2, -thick), (sign * big_d / 2, -big_l), (sign * d / 2, -big_l)])
    prims += [Line(-d / 2, 0, d / 2, 0, THIN), Line(-d / 2, -big_l, d / 2, -big_l, THIN)]
    _center_v(prims, 0, gap * 0.5, -big_l - gap * 0.5)
    dim_h(prims, -big_d1 / 2, big_d1 / 2, 0, gap, f"D1 {num(big_d1)}", text)
    dim_h(prims, -big_d / 2, big_d / 2, -thick, -thick - gap, f"D {num(big_d)}", text)
    dim_h(prims, -d / 2, d / 2, -big_l, -big_l - gap, f"d {num(d)}", text)
    dim_v(prims, -thick, 0, big_d1 / 2, big_d1 / 2 + gap, f"T {num(thick)}", text)
    dim_v(prims, -big_l, 0, -big_d1 / 2, -big_d1 / 2 - gap, f"L {num(big_l)}", text)

    side = (-big_d1 / 2 - gap * 1.8, -big_l - gap * 2.4, big_d1 / 2 + gap * 2.0, gap * 1.8)
    cx, cy = side[2] + gap + big_d1 / 2, -big_l / 2
    prims += [Circle(cx, cy, big_d1 / 2), Circle(cx, cy, big_d / 2, THIN), Circle(cx, cy, d / 2)]
    if "B" in dims and dims["B"] < big_d1:
        half = dims["B"] / 2
        dy = math.sqrt((big_d1 / 2) ** 2 - half ** 2)
        prims += [Line(cx - half, cy - dy, cx - half, cy + dy), Line(cx + half, cy - dy, cx + half, cy + dy)]
        dim_h(prims, cx - half, cx + half, cy + big_d1 / 2, cy + big_d1 / 2 + gap, f"B {num(dims['B'])}", text)
    points = _holes(dims)
    if points:
        prims.append(Circle(cx, cy, dims["D2"] / 2, THIN))
        for x, y in points:
            prims.append(Circle(cx + x, cy + y, dims["D3"] / 2))
            if "D4" in dims:
                prims.append(Circle(cx + x, cy + y, dims["D4"] / 2))
    _center_h(prims, cx - big_d1 / 2 - gap * 0.5, cx + big_d1 / 2 + gap * 0.5, cy)
    _center_v(prims, cx, cy - big_d1 / 2 - gap * 0.5, cy + big_d1 / 2 + gap * 0.5)
    end = (cx - big_d1 / 2 - gap * 0.6, cy - big_d1 / 2 - gap * 0.6,
           cx + big_d1 / 2 + gap * 0.6, cy + big_d1 / 2 + gap * 0.6)
    return _finish(prims, [side, end], (("Разрез по оси", "слева"), ("Вид со стороны фланца", "справа")))


SHAPES: dict[str, Shape] = {
    "ballscrew_nut": Shape("ballscrew_nut", "Гайка шарико-винтовой передачи фланцевая",
                           BALLSCREW_KEYS, False, "", _ballscrew_check, _ballscrew_volume, _ballscrew_build),
}

DRAWERS: dict = {"ballscrew_nut": draw_ballscrew_nut}

LEGENDS: dict[str, list[tuple[str, str, str]]] = {
    "ballscrew_nut": [("d", "диаметр винта (отверстие)", "d"), ("D", "наружный диаметр гайки", "D"),
                      ("D1", "диаметр фланца", "D1"), ("T", "толщина фланца", "T"),
                      ("L", "полная длина гайки", "L"), ("B", "размер по лыскам", "B"),
                      ("D2", "окружность отверстий", "D2"), ("D3", "диаметр отверстий", "D3"),
                      ("D4", "диаметр цековки", "D4"), ("L4", "глубина цековки", "L4"), ("n", "число отверстий", "n")],
}
