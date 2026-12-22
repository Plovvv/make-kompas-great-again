"""Дроссель в линию (SMC AS-F) и ручной кран (SMC VHK-A) с цанговыми гнёздами (C07).

Контракт: fittings_contract.md (раздел «Дроссель и кран») и shape_contract.md. Ось трубок это OX (y = 0), ручка вверх
по +Y. Блок корпуса прямоугольный, с двумя крепёжными отверстиями вдоль Z; выходы и кольца цанги по общему правилу
shape_fit_common.py. Объём считается точно по построению: выходы внутри блока полностью лежат в его сечении.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shape_fit_common import (body_outline, build_port, cylinder, draw_ring, paint, port_check, profile_volume,
                               revolve, ring, ring_volume)
from .shapes import Shape, ShapeError, _need, _positive, _revolve_profile


def _block(part, x_half: float, y0: float, y1: float, width: float, holes, hole_d: float) -> None:
    """Блок x ∈ [-x_half, x_half], y ∈ [y0, y1], толщиной width по Z, с отверстиями вдоль Z в точках holes."""
    paint(part, "body")
    with part.sketch("XOY") as sk:
        sk.rect(-x_half, y0, 2.0 * x_half, y1 - y0)
    part.extrude(sk, width, direction="middle")
    for x, y in holes:
        with part.sketch("XOY") as sk:
            sk.circle(x, y, hole_d / 2.0)
        part.cut_extrude(sk, direction="both")


def _tube_end(part, g, face: float, sign: float, start: float) -> None:
    """Цилиндр выхода от стенки блока (start) до кольца у торца face."""
    end = face - sign * g.hr
    profile = cylinder(start, end, g.r, 0.0, g.c) if sign > 0 else cylinder(end, start, g.r, g.c, 0.0)
    paint(part, "body")
    revolve(part, profile, "OX")


def _tube_end_volume(g, face: float, sign: float, start: float, depth: float) -> float:
    """Объём выхода вне блока вместе с кольцом минус гнездо."""
    length = abs(face - sign * g.hr - start)
    return profile_volume(cylinder(0.0, length, g.r, 0.0, g.c)) + ring_volume(g) - math.pi * g.a ** 2 * depth


# --- дроссель в линию (SMC AS-F) ------------------------------------------------------------------------
# L1 полная длина по торцам колец, D диаметр корпуса у торцов, ins глубина гнёзд. L2 от низа блока до оси трубок,
# L3 от низа до крепёжных отверстий (шаг L5, диаметр D2, бобышка D3), L8 толщина блока. Ручка: ободок D5, шляпка D4,
# верх на высоте L4 от низа блока. Блок длиной L5 + D3 и высотой до L3 + D3/2 (упрощение корпуса).
SPEED_KEYS = ("t", "D", "ins", "L1", "L2", "L3", "L4", "L5", "L8", "D2", "D3", "D4", "D5")
COLLAR_PART = 0.4        # доля высоты ручки под ободком D5 (в каталоге высоты нет: условно)


def _speed_geom(dims):
    half = (dims["L5"] + dims["D3"]) / 2.0
    bottom = -dims["L2"]
    top = dims["L3"] - dims["L2"] + dims["D3"] / 2.0
    knob_top = dims["L4"] - dims["L2"]
    split = top + COLLAR_PART * (knob_top - top)
    return half, bottom, top, split, knob_top


def _speed_check(dims, length):
    what = "дроссель в линию"
    _need(dims, SPEED_KEYS, what)
    _positive(dims, SPEED_KEYS)
    half, bottom, top, _split, knob_top = _speed_geom(dims)
    r = dims["D"] / 2.0
    if dims["t"] >= dims["D"]:
        raise ShapeError(f"{what}: трубка t должна быть меньше диаметра корпуса D")
    if r > dims["L8"] / 2.0 or r > dims["L2"] or r > top:
        raise ShapeError(f"{what}: корпус D должен помещаться в сечении блока (L8, L2, L3)")
    if 2.0 * dims["ins"] >= dims["L1"]:
        raise ShapeError(f"{what}: гнёзда не должны встречаться: 2·ins < L1")
    if dims["D2"] >= dims["D3"]:
        raise ShapeError(f"{what}: крепёжное отверстие D2 должно быть меньше бобышки D3")
    if dims["L3"] - dims["L2"] - dims["D2"] / 2.0 <= dims["t"] / 2.0:
        raise ShapeError(f"{what}: крепёжные отверстия задевают гнездо трубки")
    if dims["D4"] > dims["D5"] or dims["D5"] > 2.0 * half:
        raise ShapeError(f"{what}: ручка не должна быть шире блока, шляпка D4 не шире ободка D5")
    if knob_top <= top:
        raise ShapeError(f"{what}: высота L4 должна быть больше блока")
    port_check(dims, dims["ins"], dims["L1"] / 2.0 - half, what)


def _speed_volume(dims, length):
    g = ring(dims["D"], dims["t"])
    half, bottom, top, split, knob_top = _speed_geom(dims)
    face = dims["L1"] / 2.0
    block = 2.0 * half * (top - bottom) * dims["L8"] - 2.0 * math.pi * (dims["D2"] / 2.0) ** 2 * dims["L8"]
    ends = 2.0 * _tube_end_volume(g, face, 1.0, half, dims["ins"])
    knob = math.pi * ((dims["D5"] / 2.0) ** 2 * (split - top) + (dims["D4"] / 2.0) ** 2 * (knob_top - split))
    return block + ends + knob


def _speed_build(part, dims, length):
    g = ring(dims["D"], dims["t"])
    half, bottom, top, split, knob_top = _speed_geom(dims)
    face, y_hole = dims["L1"] / 2.0, dims["L3"] - dims["L2"]
    _block(part, half, bottom, top, dims["L8"], [(-dims["L5"] / 2.0, y_hole), (dims["L5"] / 2.0, y_hole)],
           dims["D2"])
    for sign in (1.0, -1.0):
        _tube_end(part, g, sign * face, sign, sign * half)
        build_port(part, g, "OX", sign * face, sign, dims["ins"])
    paint(part, "brass")                                          # ручка регулировки
    step = [(dims["D4"] / 2.0, split)] if dims["D4"] < dims["D5"] else []      # D4 = D5: уступа нет
    _revolve_profile(part, [(0.0, top), (dims["D5"] / 2.0, top)]
                     + ([(dims["D5"] / 2.0, split)] + step if step else [])
                     + [(dims["D4"] / 2.0, knob_top), (0.0, knob_top)])


# --- ручной кран с цанговыми гнёздами (SMC VHK-A) --------------------------------------------------------
# L2 длина по торцам, L3 от левого торца до оси ручки, Q от низа блока до оси, H толщина блока, L5/L6 крепёжные
# отверстия Ø4,2, L1 высота с ручкой от низа. M1/M2 (ins, ins2) глубина гнёзд, t/t2 трубки, D/D2 диаметры выходов.
VALVE_KEYS = ("t", "t2", "D", "D2", "ins", "ins2", "L1", "L2", "L3", "Q", "H", "L5", "L6")
KNOB_D = 17.7            # диаметр ручки по чертежу SMC
HOLE_D = 4.2             # крепёжные отверстия по чертежу SMC
BLADE_W = 4.0            # толщина гребня ручки (условно по чертежу)


def _valve_geom(dims):
    half = (dims["L5"] + 7.5) / 2.0                                # ширина блока условно по чертежу
    bottom = -dims["Q"]
    top = 1.1 * dims["Q"]
    knob_top = dims["L1"] - dims["Q"]
    split = top + 0.48 * (knob_top - top)
    return half, bottom, top, split, knob_top


def _valve_check(dims, length):
    what = "ручной кран"
    _need(dims, VALVE_KEYS, what)
    _positive(dims, VALVE_KEYS)
    half, bottom, top, _split, knob_top = _valve_geom(dims)
    for t_key, d_key in (("t", "D"), ("t2", "D2")):
        if dims[t_key] >= dims[d_key]:
            raise ShapeError(f"{what}: трубка {t_key} должна быть меньше диаметра выхода {d_key}")
        if dims[d_key] > dims["H"] or dims[d_key] / 2.0 > dims["Q"]:
            raise ShapeError(f"{what}: выход {d_key} должен помещаться в сечении блока")
        if dims["L6"] + HOLE_D / 2.0 >= dims["Q"] - dims[t_key] / 2.0:
            raise ShapeError(f"{what}: крепёжные отверстия задевают гнездо трубки")
    if dims["L6"] <= HOLE_D / 2.0 or dims["L5"] + HOLE_D >= 2.0 * half:
        raise ShapeError(f"{what}: крепёжные отверстия выходят за блок")
    if dims["ins"] + dims["ins2"] >= dims["L2"]:
        raise ShapeError(f"{what}: гнёзда не должны встречаться: ins + ins2 < L2")
    if knob_top <= top or KNOB_D / 2.0 >= min(dims["L3"], dims["L2"] - dims["L3"]):
        raise ShapeError(f"{what}: ручка не помещается (L1, L3)")
    port_check(dims, dims["ins"], dims["L3"] - half, what)
    port_check({"D": dims["D2"], "t": dims["t2"]}, dims["ins2"], dims["L2"] - dims["L3"] - half, what)


def _valve_volume(dims, length):
    half, bottom, top, split, knob_top = _valve_geom(dims)
    left = _tube_end_volume(ring(dims["D"], dims["t"]), -dims["L3"], -1.0, -half, dims["ins"])
    right = _tube_end_volume(ring(dims["D2"], dims["t2"]), dims["L2"] - dims["L3"], 1.0, half, dims["ins2"])
    block = (2.0 * half * (top - bottom) - 2.0 * math.pi * (HOLE_D / 2.0) ** 2) * dims["H"]
    knob = math.pi * (KNOB_D / 2.0) ** 2 * (split - top) + BLADE_W * 0.85 * KNOB_D * (knob_top - split)
    return block + left + right + knob


def _valve_build(part, dims, length):
    half, bottom, top, split, knob_top = _valve_geom(dims)
    y_hole = bottom + dims["L6"]
    _block(part, half, bottom, top, dims["H"], [(-dims["L5"] / 2.0, y_hole), (dims["L5"] / 2.0, y_hole)], HOLE_D)
    for g, face, sign, depth in ((ring(dims["D"], dims["t"]), -dims["L3"], -1.0, dims["ins"]),
                                 (ring(dims["D2"], dims["t2"]), dims["L2"] - dims["L3"], 1.0, dims["ins2"])):
        _tube_end(part, g, face, sign, sign * half)
        build_port(part, g, "OX", face, sign, depth)
    paint(part, "ring")                                           # ручка: диск и гребень поперёк оси трубок
    _revolve_profile(part, [(0.0, top), (KNOB_D / 2.0, top), (KNOB_D / 2.0, split), (0.0, split)])
    with part.sketch("XOY") as sk:
        sk.rect(-BLADE_W / 2.0, split, BLADE_W, knob_top - split)
    part.extrude(sk, 0.85 * KNOB_D, direction="middle")


# --- чертежи ---------------------------------------------------------------------------------------------
def _ports(prims, faces, half):
    """Выходы с кольцами и гнёздами на виде сбоку; faces: (ring, face, sign, depth)."""
    from .drawing import HIDDEN, Line, _poly
    for g, face, sign, depth in faces:
        prims += _poly(body_outline(g, *sorted((sign * half, face - sign * g.hr)), sign < 0, sign > 0,
                                    horizontal=True))
        draw_ring(prims, g, face, sign, horizontal=True)
        inner = face - sign * depth
        prims += [Line(face, g.a, inner, g.a, HIDDEN), Line(face, -g.a, inner, -g.a, HIDDEN),
                  Line(inner, -g.a, inner, g.a, HIDDEN)]


def draw_speed_inline(dims: Mapping[str, float], length: float | None = None):
    """Вид сбоку дросселя в линию: блок с крепёжными отверстиями, два выхода, ручка."""
    from .drawing import Circle, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num
    half, bottom, top, split, knob_top = _speed_geom(dims)
    face = dims["L1"] / 2.0
    g = ring(dims["D"], dims["t"])
    gap, text = 0.07 * dims["L1"], 0.012 * dims["L1"] + 0.4
    prims: list = _poly([(-half, bottom), (half, bottom), (half, top), (-half, top)])
    _ports(prims, [(g, face, 1.0, dims["ins"]), (g, -face, -1.0, dims["ins"])], half)
    y_hole = dims["L3"] - dims["L2"]
    for sign in (-1.0, 1.0):
        prims.append(Circle(sign * dims["L5"] / 2.0, y_hole, dims["D2"] / 2.0))
    for d, y0, y1 in ((dims["D5"], top, split), (dims["D4"], split, knob_top)):
        prims += _poly([(-d / 2.0, y0), (d / 2.0, y0), (d / 2.0, y1), (-d / 2.0, y1)])
    _center_h(prims, -face - gap * 0.6, face + gap * 0.6, 0.0)
    _center_v(prims, 0.0, bottom - gap * 0.6, knob_top + gap * 0.6)
    dim_h(prims, -face, face, bottom, bottom - gap * 1.6, f"L1 {num(dims['L1'])}", text)
    dim_h(prims, -dims["L5"] / 2.0, dims["L5"] / 2.0, bottom, bottom - gap * 0.6, f"L5 {num(dims['L5'])}", text)
    dim_v(prims, bottom, 0.0, -face, -face - gap, f"L2 {num(dims['L2'])}", text)
    dim_v(prims, bottom, y_hole, -face, -face - gap * 2.2, f"L3 {num(dims['L3'])}", text)
    dim_v(prims, bottom, knob_top, face, face + gap * 2.2, f"L4 {num(dims['L4'])}", text)
    dim_v(prims, -g.r, g.r, face, face + gap, f"D {num(dims['D'])}", text)
    region = (-face - gap * 3.4, bottom - gap * 2.6, face + gap * 3.4, knob_top + gap)
    return _finish(prims, [region], (("Вид сбоку", "слева"), ("Ручка и кольца условно", "справа")))


def draw_hand_valve(dims: Mapping[str, float], length: float | None = None):
    """Вид спереди крана: блок с крепёжными отверстиями, выходы, ручка."""
    from .drawing import Circle, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num
    half, bottom, top, split, knob_top = _valve_geom(dims)
    left, right = -dims["L3"], dims["L2"] - dims["L3"]
    gap, text = 0.07 * dims["L2"], 0.012 * dims["L2"] + 0.4
    prims: list = _poly([(-half, bottom), (half, bottom), (half, top), (-half, top)])
    _ports(prims, [(ring(dims["D"], dims["t"]), left, -1.0, dims["ins"]),
                   (ring(dims["D2"], dims["t2"]), right, 1.0, dims["ins2"])], half)
    for sign in (-1.0, 1.0):
        prims.append(Circle(sign * dims["L5"] / 2.0, bottom + dims["L6"], HOLE_D / 2.0))
    for w, y0, y1 in ((KNOB_D, top, split), (BLADE_W, split, knob_top)):
        prims += _poly([(-w / 2.0, y0), (w / 2.0, y0), (w / 2.0, y1), (-w / 2.0, y1)])
    _center_h(prims, left - gap * 0.6, right + gap * 0.6, 0.0)
    _center_v(prims, 0.0, bottom - gap * 0.6, knob_top + gap * 0.6)
    dim_h(prims, left, right, bottom, bottom - gap * 1.6, f"L2 {num(dims['L2'])}", text)
    dim_h(prims, left, 0.0, bottom, bottom - gap * 0.6, f"L3 {num(dims['L3'])}", text)
    dim_v(prims, bottom, 0.0, left, left - gap, f"Q {num(dims['Q'])}", text)
    dim_v(prims, bottom, knob_top, right, right + gap, f"L1 {num(dims['L1'])}", text)
    region = (left - gap * 2.4, bottom - gap * 2.6, right + gap * 2.4, knob_top + gap)
    return _finish(prims, [region], (("Вид спереди", "слева"), ("Ручка и кольца условно", "справа")))


SHAPES = {
    "fit_speed_inline": Shape(
        "fit_speed_inline", "Дроссель цанговый в линию", SPEED_KEYS, False, "",
        _speed_check, _speed_volume, _speed_build, volume_tol=2e-3),
    "fit_hand_valve": Shape(
        "fit_hand_valve", "Кран ручной цанговый", VALVE_KEYS, False, "",
        _valve_check, _valve_volume, _valve_build, volume_tol=2e-3),
}

DRAWERS = {"fit_speed_inline": draw_speed_inline, "fit_hand_valve": draw_hand_valve}

LEGENDS = {
    "fit_speed_inline": [
        ("t", "наружный диаметр трубки", "t"), ("D", "диаметр корпуса", "D"), ("ins", "глубина гнезда", "ins"),
        ("L1", "общая длина", "L1"), ("L2", "от низа до оси трубок", "L2"), ("L3", "от низа до отверстий", "L3"),
        ("L4", "высота с ручкой", "L4"), ("L5", "шаг отверстий", "L5"), ("L8", "толщина блока", "L8"),
        ("D2", "крепёжное отверстие", "D2"), ("D3", "бобышка отверстия", "D3"), ("D4", "шляпка ручки", "D4"),
        ("D5", "ободок ручки", "D5"),
    ],
    "fit_hand_valve": [
        ("t", "трубка слева", "t"), ("t2", "трубка справа", "t2"), ("D", "выход слева", "D"),
        ("D2", "выход справа", "D2"), ("ins", "глубина гнезда слева", "ins"), ("ins2", "глубина гнезда справа", "ins2"),
        ("L1", "высота с ручкой", "L1"), ("L2", "общая длина", "L2"), ("L3", "от левого торца до ручки", "L3"),
        ("Q", "от низа до оси трубок", "Q"), ("H", "толщина блока", "H"), ("L5", "шаг отверстий", "L5"),
        ("L6", "от низа до отверстий", "L6"),
    ],
}
