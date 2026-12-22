"""Формы пневматических быстроразъёмов C07: штекер и розетка с наружной и внутренней резьбой (SMC KK130).

Ось OY, резьбовой торец снизу, сторона соединения сверху. Размеры каталога: s, L1, L2, A, диаметры ø13 (штекер) и ø26
(розетка). Канавка под шарики, фаска штекера, длина муфты розетки и высота её шестигранника в каталоге не даны и
условны (записаны в notes данных). Все тела это тела вращения и шестигранник, объём считается точно.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shape_fit_common import paint
from .shapes import Shape, ShapeError, _need, _positive, _revolve_profile, hexagon_area, revolved_volume

# канавка под шарики на носике штекера и канавка на муфте розетки (условные пропорции)
GROOVE_FROM, GROOVE_TO, GROOVE_D = 0.40, 0.62, 0.82
CHAMFER = 1.0


def _cyl(y0: float, y1: float, r: float) -> list:
    return [(0.0, y0), (r, y0), (r, y1), (0.0, y1)]


def _nose(base: float, ln: float, dn: float) -> list:
    """Носик штекера от base вверх на ln: канавка и фаска на конце."""
    r, rg = dn / 2.0, dn * GROOVE_D / 2.0
    g0, g1 = base + GROOVE_FROM * ln, base + GROOVE_TO * ln
    top = base + ln
    return [(0.0, base), (r, base), (r, g0), (rg, g0), (rg, g1), (r, g1), (r, top - CHAMFER),
            (r - CHAMFER, top), (0.0, top)]


def _hex(part, s: float, hk: float) -> None:
    paint(part, "brass")
    with part.sketch("XOZ") as sk:
        sk.regular_polygon(6, across_flats=s)
    part.extrude(sk, hk, direction="normal")


def _bore(part, r: float, y0: float, y1: float) -> None:
    _revolve_profile(part, _cyl(y0, y1, r), cut=True)


# --- штекер ----------------------------------------------------------------------------------------------
PLUG_MALE_KEYS = ("th", "tl", "s", "hk", "dn", "ln", "c")
PLUG_FEMALE_KEYS = ("dh", "fl", "s", "hk", "dn", "ln", "c")


def _nose_check(dims, what):
    if dims["dn"] >= dims["s"]:
        raise ShapeError(f"{what}: носик dn должен быть меньше размера под ключ s")
    if dims["c"] >= dims["dn"] * GROOVE_D:
        raise ShapeError(f"{what}: проход c должен быть меньше канавки носика")
    if dims["ln"] <= 2.0 * CHAMFER:
        raise ShapeError(f"{what}: носик слишком короткий")


def _plug_male_check(dims, length):
    what = "штекер быстроразъёма с наружной резьбой"
    _need(dims, PLUG_MALE_KEYS, what)
    _positive(dims, PLUG_MALE_KEYS)
    if dims["th"] >= dims["s"] or dims["c"] >= dims["th"]:
        raise ShapeError(f"{what}: нужно c < th < s")
    _nose_check(dims, what)


def _plug_male_volume(dims, length):
    th, tl, s, hk, dn, ln, c = (dims[k] for k in PLUG_MALE_KEYS)
    return (math.pi * (th / 2.0) ** 2 * tl + hexagon_area(s) * hk + revolved_volume(_nose(hk, ln, dn))
            - math.pi * (c / 2.0) ** 2 * (tl + hk + ln))


def _plug_male_build(part, dims, length):
    th, tl, s, hk, dn, ln, c = (dims[k] for k in PLUG_MALE_KEYS)
    _hex(part, s, hk)
    _revolve_profile(part, _cyl(-tl, 0.0, th / 2.0))
    paint(part, "metal")
    _revolve_profile(part, _nose(hk, ln, dn))
    _bore(part, c / 2.0, -tl - 1.0, hk + ln + 1.0)
    part.thread(th / 2.0, None, start_near=(th / 2.0, -tl, 0.0))


def _plug_female_check(dims, length):
    what = "штекер быстроразъёма с внутренней резьбой"
    _need(dims, PLUG_FEMALE_KEYS, what)
    _positive(dims, PLUG_FEMALE_KEYS)
    if dims["dh"] >= dims["s"] or dims["c"] >= dims["dh"]:
        raise ShapeError(f"{what}: нужно c < dh < s")
    if dims["fl"] >= dims["hk"]:
        raise ShapeError(f"{what}: резьбовое отверстие должно помещаться в шестигранник: fl < hk")
    _nose_check(dims, what)


def _plug_female_volume(dims, length):
    dh, fl, s, hk, dn, ln, c = (dims[k] for k in PLUG_FEMALE_KEYS)
    return (hexagon_area(s) * hk + revolved_volume(_nose(hk, ln, dn)) - math.pi * (dh / 2.0) ** 2 * fl
            - math.pi * (c / 2.0) ** 2 * (hk + ln - fl))


def _plug_female_build(part, dims, length):
    dh, fl, s, hk, dn, ln, c = (dims[k] for k in PLUG_FEMALE_KEYS)
    _hex(part, s, hk)
    paint(part, "metal")
    _revolve_profile(part, _nose(hk, ln, dn))
    _bore(part, dh / 2.0, -1.0, fl)
    _bore(part, c / 2.0, fl - 0.5, hk + ln + 1.0)
    part.thread(dh / 2.0)


# --- розетка ---------------------------------------------------------------------------------------------
SOCKET_MALE_KEYS = ("th", "tl", "s", "hk", "D", "dm", "ls", "L", "dn", "ln", "c")
SOCKET_FEMALE_KEYS = ("dh", "fl", "s", "hk", "D", "dm", "ls", "L", "dn", "ln", "c")


def _sleeve(dims: Mapping[str, float]) -> list:
    """Муфта D от L - ls до L с кольцевой канавкой глубиной 1 мм посередине."""
    top, ls, r = dims["L"], dims["ls"], dims["D"] / 2.0
    y0 = top - ls
    g0, g1 = y0 + 0.44 * ls, y0 + 0.56 * ls
    return [(0.0, y0), (r - 0.5, y0), (r, y0 + 0.5), (r, g0), (r - 1.0, g0), (r - 1.0, g1), (r, g1),
            (r, top - 0.5), (r - 0.5, top), (0.0, top)]


def _socket_check(dims, what):
    if dims["dm"] > dims["s"] or dims["D"] <= dims["dm"]:
        raise ShapeError(f"{what}: нужно dm ≤ s и dm < D")
    if dims["dn"] >= dims["dm"] or dims["c"] >= dims["dn"]:
        raise ShapeError(f"{what}: нужно c < dn < dm")
    if dims["L"] - dims["ls"] <= dims["hk"]:
        raise ShapeError(f"{what}: над шестигранником нет места для шейки: L - ls > hk")


def _socket_upper_volume(dims):
    """Всё выше шестигранника: шейка dm и муфта."""
    return (math.pi * (dims["dm"] / 2.0) ** 2 * (dims["L"] - dims["ls"] - dims["hk"])
            + revolved_volume(_sleeve(dims)))


def _socket_upper(part, dims):
    paint(part, "body")
    _revolve_profile(part, _cyl(dims["hk"], dims["L"] - dims["ls"], dims["dm"] / 2.0))
    paint(part, "metal")
    _revolve_profile(part, _sleeve(dims))


def _socket_male_check(dims, length):
    what = "розетка быстроразъёма с наружной резьбой"
    _need(dims, SOCKET_MALE_KEYS, what)
    _positive(dims, SOCKET_MALE_KEYS)
    if dims["th"] >= dims["s"] or dims["c"] >= dims["th"]:
        raise ShapeError(f"{what}: нужно c < th < s")
    if dims["ln"] >= dims["L"]:
        raise ShapeError(f"{what}: гнездо носика длиннее корпуса")
    _socket_check(dims, what)


def _socket_male_volume(dims, length):
    a = lambda d: math.pi * (d / 2.0) ** 2
    return (a(dims["th"]) * dims["tl"] + hexagon_area(dims["s"]) * dims["hk"] + _socket_upper_volume(dims)
            - a(dims["dn"]) * dims["ln"] - a(dims["c"]) * (dims["tl"] + dims["L"] - dims["ln"]))


def _socket_male_build(part, dims, length):
    th, tl, top = dims["th"], dims["tl"], dims["L"]
    _hex(part, dims["s"], dims["hk"])
    _revolve_profile(part, _cyl(-tl, 0.0, th / 2.0))
    _socket_upper(part, dims)
    _bore(part, dims["dn"] / 2.0, top - dims["ln"], top + 1.0)
    _bore(part, dims["c"] / 2.0, -tl - 1.0, top - dims["ln"] + 0.5)
    part.thread(th / 2.0, None, start_near=(th / 2.0, -tl, 0.0))


def _socket_female_check(dims, length):
    what = "розетка быстроразъёма с внутренней резьбой"
    _need(dims, SOCKET_FEMALE_KEYS, what)
    _positive(dims, SOCKET_FEMALE_KEYS)
    if dims["dh"] >= dims["s"] or dims["c"] >= dims["dh"]:
        raise ShapeError(f"{what}: нужно c < dh < s")
    if dims["fl"] > dims["hk"] and dims["dh"] >= dims["dm"]:
        raise ShapeError(f"{what}: отверстие глубже шестигранника должно помещаться в шейку (dh < dm)")
    if dims["fl"] + dims["ln"] >= dims["L"]:
        raise ShapeError(f"{what}: резьбовое отверстие и гнездо носика не должны встречаться: fl + ln < L")
    _socket_check(dims, what)


def _socket_female_volume(dims, length):
    a = lambda d: math.pi * (d / 2.0) ** 2
    return (hexagon_area(dims["s"]) * dims["hk"] + _socket_upper_volume(dims) - a(dims["dh"]) * dims["fl"]
            - a(dims["dn"]) * dims["ln"] - a(dims["c"]) * (dims["L"] - dims["ln"] - dims["fl"]))


def _socket_female_build(part, dims, length):
    top, fl = dims["L"], dims["fl"]
    _hex(part, dims["s"], dims["hk"])
    _socket_upper(part, dims)
    _bore(part, dims["dh"] / 2.0, -1.0, fl)
    _bore(part, dims["dn"] / 2.0, top - dims["ln"], top + 1.0)
    _bore(part, dims["c"] / 2.0, fl - 0.5, top - dims["ln"] + 0.5)
    part.thread(dims["dh"] / 2.0)


# --- чертежи ----------------------------------------------------------------------------------------------
def _mirror(profile: list) -> list:
    right = [(r, y) for r, y in profile if r > 0]
    return right + [(-r, y) for r, y in reversed(right)]


def _draw(dims: Mapping[str, float], *, socket: bool, female: bool):
    from .drawing import HIDDEN, Line, _center_v, _finish, _poly, dim_h, dim_v, num
    s, hk, dn, ln, c = (dims[k] for k in ("s", "hk", "dn", "ln", "c"))
    top = dims["L"] if socket else hk + ln
    bottom = 0.0 if female else -dims["tl"]
    wide = max(s, dims["D"] if socket else dn)
    big = max(top - bottom, wide)
    gap, text = 0.08 * big, 0.017 * big + 0.3
    prims: list = _poly([(-s / 2.0, 0.0), (s / 2.0, 0.0), (s / 2.0, hk), (-s / 2.0, hk)])
    if socket:
        y0 = top - dims["ls"]
        prims += _poly(_mirror(_cyl(hk, y0, dims["dm"] / 2.0)))
        prims += _poly(_mirror(_sleeve(dims)))
        for x in (-dn / 2.0, dn / 2.0):
            prims.append(Line(x, top, x, top - ln, HIDDEN))
        prims.append(Line(-dn / 2.0, top - ln, dn / 2.0, top - ln, HIDDEN))
    else:
        prims += _poly(_mirror(_nose(hk, ln, dn)))
    hole_top = dims["fl"] if female else bottom
    if female:
        r = dims["dh"] / 2.0
        prims += [Line(-r, 0.0, -r, hole_top, HIDDEN), Line(r, 0.0, r, hole_top, HIDDEN),
                  Line(-r, hole_top, r, hole_top, HIDDEN)]
    else:
        th = dims["th"] / 2.0
        prims += _poly([(-th, bottom), (th, bottom), (th, 0.0), (-th, 0.0)])
    end = top - ln if socket else top
    for x in (-c / 2.0, c / 2.0):
        prims.append(Line(x, hole_top, x, end, HIDDEN))
    _center_v(prims, 0.0, bottom - gap * 0.6, top + gap * 0.6)
    side = wide / 2.0
    dim_h(prims, -s / 2.0, s / 2.0, 0.0, bottom - gap, f"s {num(s)}", text)
    if socket:
        dim_h(prims, -dims["D"] / 2.0, dims["D"] / 2.0, top, top + gap, f"D {num(dims['D'])}", text)
        dim_v(prims, 0.0, top, -side, -side - gap, f"L {num(top)}", text)
        dim_v(prims, top - ln, top, side, side + gap, f"ln {num(ln)}", text)
    else:
        dim_h(prims, -dn / 2.0, dn / 2.0, top, top + gap, f"dn {num(dn)}", text)
        dim_v(prims, hk, top, -side, -side - gap, f"ln {num(ln)}", text)
    dim_v(prims, 0.0, hk, side, side + gap * 2.2, f"hk {num(hk)}", text)
    if female:
        dim_h(prims, -dims["dh"] / 2.0, dims["dh"] / 2.0, 0.0, bottom - gap * 2.2, f"dh {num(dims['dh'])}", text)
    else:
        dim_v(prims, bottom, 0.0, -side, -side - gap * 2.2, f"tl {num(dims['tl'])}", text)
    region = (-side - gap * 3.4, bottom - gap * 3.2, side + gap * 3.4, top + gap * 2.4)
    return _finish(prims, [region], (("Вид сбоку", "слева"), ("Канавки и резьба условно", "справа")))


def draw_plug_male(dims, length=None):
    return _draw(dims, socket=False, female=False)


def draw_plug_female(dims, length=None):
    return _draw(dims, socket=False, female=True)


def draw_socket_male(dims, length=None):
    return _draw(dims, socket=True, female=False)


def draw_socket_female(dims, length=None):
    return _draw(dims, socket=True, female=True)


SHAPES = {
    "coupler_plug_male": Shape("coupler_plug_male", "Штекер быстроразъёма с наружной резьбой", PLUG_MALE_KEYS,
                               False, "", _plug_male_check, _plug_male_volume, _plug_male_build),
    "coupler_plug_female": Shape("coupler_plug_female", "Штекер быстроразъёма с внутренней резьбой",
                                 PLUG_FEMALE_KEYS, False, "internal", _plug_female_check, _plug_female_volume,
                                 _plug_female_build),
    "coupler_socket_male": Shape("coupler_socket_male", "Розетка быстроразъёма с наружной резьбой",
                                 SOCKET_MALE_KEYS, False, "", _socket_male_check, _socket_male_volume,
                                 _socket_male_build),
    "coupler_socket_female": Shape("coupler_socket_female", "Розетка быстроразъёма с внутренней резьбой",
                                   SOCKET_FEMALE_KEYS, False, "internal", _socket_female_check,
                                   _socket_female_volume, _socket_female_build),
}

DRAWERS = {
    "coupler_plug_male": draw_plug_male,
    "coupler_plug_female": draw_plug_female,
    "coupler_socket_male": draw_socket_male,
    "coupler_socket_female": draw_socket_female,
}

_NOSE = [("dn", "диаметр носика", "dn"), ("ln", "носик в розетке", "ln"), ("c", "проход", "c")]
_HEX = [("s", "под ключ", "s"), ("hk", "длина шестигранника", "hk")]
_MALE = [("th", "диаметр резьбы", "th"), ("tl", "длина резьбы", "tl")]
_FEMALE = [("dh", "внутренний диаметр резьбы", "dh"), ("fl", "глубина резьбы", "fl")]
_SLEEVE = [("D", "диаметр муфты", "D"), ("dm", "диаметр шейки", "dm"), ("ls", "длина муфты", "ls"),
           ("L", "корпус от резьбы", "L")]

LEGENDS = {
    "coupler_plug_male": _MALE + _HEX + _NOSE,
    "coupler_plug_female": _FEMALE + _HEX + _NOSE,
    "coupler_socket_male": _MALE + _HEX + _SLEEVE + _NOSE,
    "coupler_socket_female": _FEMALE + _HEX + _SLEEVE + _NOSE,
}
