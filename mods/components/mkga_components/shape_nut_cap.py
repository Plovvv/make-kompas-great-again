"""Колпачковая гайка: DIN 1587 (высокая) и DIN 986 (самоконтрящаяся, нейлоновое кольцо скрыто под колпачком).

Контракт: mkga_components/shape_contract.md. Ось OY, шестигранник симметричен плоскости XOZ (y от -m/2 до m/2),
колпачок выше, верх купола на y = h - m/2, так что полная высота ровно h.

Из таблицы: d, P, s, m, h, dw (диаметр колпачка: dk у DIN 1587, dw у DIN 986). Условные размеры (в таблицах их
нет) выводятся из них так:

* купол: сферический сегмент с основанием dw и высотой H = min(dw/2, h - m), то есть полусфера, если она помещается;
  остаток h - m - H это цилиндрический поясок над шестигранником;
* отверстие глухое снизу, плоское дно, диаметр D1 резьбы, глубина T = h - (dw - D1)/2: стенка сверху равна стенке
  колпачка сбоку.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shapes import (Shape, ShapeError, TAN30, _need, _positive, _revolve_profile, hex_chamfer_volume, hex_flat_notch_area,
                     hexagon_area, internal_minor_diameter)

KEYS = ("d", "P", "s", "m", "h", "dw")
ARC_POINTS = 24          # ломаная купола на чертеже


def dome(dims: Mapping[str, float]) -> tuple[float, float, float, float]:
    """Купол: высота H, радиус сферы R, высота центра сферы y, высота основания купола y."""
    a, h, m = dims["dw"] / 2.0, dims["h"], dims["m"]
    height = min(a, h - m)
    radius = (a * a + height * height) / (2.0 * height)
    top = h - m / 2.0
    return height, radius, top - radius, top - height


def bore_depth(dims: Mapping[str, float]) -> float:
    return dims["h"] - (dims["dw"] - internal_minor_diameter(dims["d"], dims["P"])) / 2.0


def _check(dims: Mapping[str, float], length: float | None) -> None:
    _need(dims, KEYS, "колпачковая гайка")
    _positive(dims, KEYS)
    bore = internal_minor_diameter(dims["d"], dims["P"])
    if dims["h"] <= dims["m"]:
        raise ShapeError("полная высота h должна быть больше высоты шестигранника m")
    if bore >= dims["dw"] or dims["dw"] > dims["s"]:
        raise ShapeError("размеры колпачка и фаски гайки не согласованы")
    if (dims["s"] / math.cos(math.radians(30)) / 2 - dims["dw"] / 2) * TAN30 >= dims["m"]:
        raise ShapeError("фаска срезает шестигранник по всей высоте")
    _, radius, center, _ = dome(dims)
    end = bore_depth(dims) - dims["m"] / 2.0          # дно отверстия
    if bore_depth(dims) <= dims["d"] / 2.0 or math.hypot(bore / 2.0, max(end - center, 0.0)) >= radius:
        raise ShapeError("глухое отверстие не помещается под куполом")


def _volume(dims: Mapping[str, float], length: float | None) -> float:
    a = dims["dw"] / 2.0
    height = dome(dims)[0]
    band = dims["h"] - dims["m"] - height
    cap = math.pi * a * a * band + math.pi * height * (3.0 * a * a + height * height) / 6.0
    hole = math.pi * (internal_minor_diameter(dims["d"], dims["P"]) / 2.0) ** 2 * bore_depth(dims)
    return hexagon_area(dims["s"]) * dims["m"] + cap - hole - hex_chamfer_volume(dims["s"], dims["dw"], 30.0)


def _planar_area(dims: Mapping[str, float]) -> float:
    """Плоские грани: нижний торец, шесть граней с выемкой снизу, верх шестигранника вокруг колпачка, дно отверстия."""
    s, m, a = dims["s"], dims["m"], dims["dw"] / 2.0
    rb = internal_minor_diameter(dims["d"], dims["P"]) / 2.0
    flat = s / math.sqrt(3.0) * m - hex_flat_notch_area(s, dims["dw"])
    return (math.pi * (a * a - rb * rb) + 6.0 * flat + (hexagon_area(s) - math.pi * a * a) + math.pi * rb * rb)


def _verify(part, dims, length) -> None:
    part.verify_planar_area(_planar_area(dims), 1e-4)


def _build(part, dims: Mapping[str, float], length: float | None) -> None:
    m, s = dims["m"], dims["s"]
    a = dims["dw"] / 2.0
    rb = internal_minor_diameter(dims["d"], dims["P"]) / 2.0
    with part.sketch("XOZ") as hexagon:
        hexagon.regular_polygon(6, across_flats=s)
    part.extrude(hexagon, m, direction="middle")

    _, radius, center, base = dome(dims)
    start = math.degrees(math.atan2(base - center, a))
    low = m / 2.0 - 0.5                                   # заход в шестигранник
    bx = radius * math.cos(math.radians(start))
    by = center + radius * math.sin(math.radians(start))
    with part.sketch("XOY") as cap:
        cap.line(0.0, low, bx, low)
        cap.line(bx, low, bx, by)
        cap.arc(0.0, center, radius, start, 90.0)
        cap.line(0.0, center + radius, 0.0, low)
    part.revolve(cap, axis="OY")

    bottom = -m / 2.0
    end = bottom + bore_depth(dims)
    _revolve_profile(part, [(0.0, bottom - 1.0), (rb, bottom - 1.0), (rb, end), (0.0, end)], cut=True)   # глухое отверстие
    big = s / math.cos(math.radians(30)) / 2.0 + 1.0
    depth = (big - a) * TAN30
    _revolve_profile(part, [(a, bottom), (big, bottom), (big, bottom + depth)], cut=True)   # фаска 30° только снизу
    part.thread(rb)


def draw_nut_cap(dims: Mapping[str, float], length: float | None = None):
    """Колпачковая гайка: вид сбоку (купол, глухое отверстие невидимой линией) и вид сверху."""
    from .drawing import Circle, HIDDEN, Line, THIN, _center_h, _center_v, _finish, _hexagon, _poly, dim_h, dim_v, num

    d, p, s, m, h, dw = (dims[k] for k in KEYS)
    bore = internal_minor_diameter(d, p)
    a = dw / 2.0
    corner = s / math.sqrt(3.0)
    gap = 0.2 * s
    text = 0.035 * s + 0.3
    _, radius, center, base = dome(dims)
    base, center = base + m / 2.0, center + m / 2.0          # на чертеже низ гайки в y = 0
    start = math.atan2(base - center, a)
    arc = [(radius * math.cos(start + (math.pi - 2 * start) * i / ARC_POINTS),
            center + radius * math.sin(start + (math.pi - 2 * start) * i / ARC_POINTS)) for i in range(ARC_POINTS + 1)]
    drop = (s / 2 - a) * TAN30
    end = bore_depth(dims)
    prims: list = []
    outline = [(-a, 0.0), (a, 0.0), (s / 2, drop), (s / 2, m), (a, m)]
    if base - m > 1e-9:
        outline.append((a, base))
    outline += arc[1:-1]
    if base - m > 1e-9:
        outline.append((-a, base))
    outline += [(-a, m), (-s / 2, m), (-s / 2, drop)]
    prims += _poly(outline)
    prims += [Line(-bore / 2, 0.0, -bore / 2, end, HIDDEN), Line(bore / 2, 0.0, bore / 2, end, HIDDEN),
              Line(-bore / 2, end, bore / 2, end, HIDDEN),
              Line(-d / 2, 0.0, -d / 2, end, HIDDEN), Line(d / 2, 0.0, d / 2, end, HIDDEN)]
    _center_v(prims, 0, h + gap * 0.6, -gap * 0.6)
    dim_h(prims, -s / 2, s / 2, h, h + gap, f"s {num(s)}", text)
    dim_v(prims, 0.0, m, s / 2, s / 2 + gap, f"m {num(m)}", text)
    dim_v(prims, 0.0, h, -s / 2, -s / 2 - gap, f"h {num(h)}", text)
    dim_h(prims, -d / 2, d / 2, 0.0, -gap, f"d {num(d)}", text)
    side = (-s / 2 - gap * 2.6, -gap * 1.8, s / 2 + gap * 2.8, h + gap * 1.8)
    cx = side[2] + gap + corner
    cy = h / 2
    prims += _hexagon(cx, cy, s)
    prims += [Circle(cx, cy, a), Circle(cx, cy, bore / 2, HIDDEN), Circle(cx, cy, d / 2, THIN)]
    _center_h(prims, cx - corner - gap * 0.6, cx + corner + gap * 0.6, cy)
    _center_v(prims, cx, cy - corner - gap * 0.6, cy + corner + gap * 0.6)
    dim_h(prims, cx - a, cx + a, cy - corner, cy - corner - gap, f"dw {num(dw)}", text)
    top_view = (cx - corner - gap * 0.6, cy - corner - gap * 1.8, cx + corner + gap * 0.6, cy + corner + gap * 0.6)
    return _finish(prims, [side, top_view], (("Вид сбоку", "слева"), ("Вид сверху", "справа")))


SHAPES: dict[str, Shape] = {
    "nut_cap": Shape("nut_cap", "Колпачковая гайка с глухой резьбой", KEYS, False, "internal", _check, _volume, _build,
                     volume_tol=3e-2, verify=_verify),
}

DRAWERS: dict = {"nut_cap": draw_nut_cap}

LEGENDS: dict = {"nut_cap": [("d", "диаметр резьбы", "d"), ("P", "шаг резьбы", "P"), ("s", "размер под ключ", "s"),
                             ("m", "высота шестигранника", "m"), ("h", "полная высота", "h"),
                             ("dw", "диаметр колпачка и фаски", "dw")]}
