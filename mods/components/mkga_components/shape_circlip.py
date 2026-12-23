"""Форма (C04): стопорные кольца DIN 471 (наружное) и DIN 472 (внутреннее), контракт shape_contract.md.

Плоское кольцо толщиной s с разрывом и двумя проушинами с отверстиями. В таблицах d1 это внутренний диаметр
кольца в свободном состоянии, b — радиальная ширина (наружный диаметр d1 + 2b), gap — ширина разрыва.
Разрыв задан угловым сектором: sin φ = gap / d1, то есть хорда между торцами на внутреннем диаметре равна gap.
Проушины — сектора угловой шириной 2φ у торцов разрыва: у наружного кольца (DIN 471) они выступают наружу,
у внутреннего (DIN 472) — внутрь. Вылет проушины 0,9b, отверстие диаметром 0,55b по центру вылета. Это условные
(производные от табличных) размеры; ширина кольца постоянная b, скругления и фаски не моделируются.
"""

from __future__ import annotations

import math

from .shapes import Shape, ShapeError, _need, _positive

# Условные доли радиальной ширины b: вылет проушины и диаметр её отверстия (см. примечание в таблицах).
_LUG_EXT = 0.9
_HOLE_DIA = 0.55


def _geometry(dims, outward: bool) -> dict:
    """Все размеры контура: радиусы кольца и проушины, угол разрыва φ и угловая ширина проушины 2φ, отверстие."""
    d1, b, s = dims["d1"], dims["b"], dims["s"]
    gap = float(dims.get("gap", s))
    r_i = d1 / 2.0
    r_o = r_i + b
    phi_deg = math.degrees(math.asin(gap / (2.0 * r_i)))
    beta_deg = 2.0 * phi_deg
    ext = _LUG_EXT * b
    r_lug = r_o + ext if outward else r_i - ext
    r_c = (r_o + r_lug) / 2.0 if outward else (r_i + r_lug) / 2.0
    rh = _HOLE_DIA * b / 2.0
    return {"r_i": r_i, "r_o": r_o, "r_lug": r_lug, "r_c": r_c, "rh": rh, "gap": gap, "s": s,
            "phi_deg": phi_deg, "beta_deg": beta_deg}


def _circlip_check(dims, length, outward: bool, what: str) -> None:
    _need(dims, ("d1", "b", "s"), what)
    _positive(dims, ("d1", "b", "s"))
    gap = dims.get("gap", dims["s"])
    if not gap > 0:
        raise ShapeError("ширина разрыва gap должна быть больше нуля")
    r_i, b = dims["d1"] / 2.0, dims["b"]
    if gap >= r_i:
        raise ShapeError("ширина разрыва gap должна быть меньше внутреннего радиуса d1/2")
    if not outward and r_i <= _LUG_EXT * b:
        raise ShapeError("ширина кольца b слишком велика: внутренняя проушина не помещается в d1")
    g = _geometry(dims, outward)
    phi = math.radians(g["phi_deg"])
    if g["r_c"] * math.sin(phi) <= g["rh"]:
        raise ShapeError("отверстие не помещается в проушине: нужен больший gap или меньшая b")
    if g["r_c"] * math.sin(2.0 * phi) <= g["rh"]:
        raise ShapeError("отверстия проушин перекрываются: нужен больший d1 или gap")


def _circlip_volume(dims, length, outward: bool) -> float:
    g = _geometry(dims, outward)
    phi = math.radians(g["phi_deg"])
    beta = math.radians(g["beta_deg"])
    r_i, r_o, r_lug = g["r_i"], g["r_o"], g["r_lug"]
    area = 0.5 * (r_o * r_o - r_i * r_i) * (2.0 * math.pi - 2.0 * phi)   # кольцо без сектора разрыва
    if outward:
        area += (r_lug * r_lug - r_o * r_o) * beta                      # две проушины наружу
    else:
        area += (r_i * r_i - r_lug * r_lug) * beta                      # две проушины внутрь
    area -= 2.0 * math.pi * g["rh"] ** 2                                # два отверстия проушин
    return area * g["s"]


def _polar(r: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return r * math.cos(a), r * math.sin(a)


def _circlip_build(part, dims, length, outward: bool) -> None:
    g = _geometry(dims, outward)
    r_i, r_o, r_lug = g["r_i"], g["r_o"], g["r_lug"]
    phi, beta = g["phi_deg"], g["beta_deg"]
    a, c, d, e = phi, phi + beta, 360.0 - phi - beta, 360.0 - phi
    with part.sketch("XOZ") as sk:
        if outward:
            sk.arc(0.0, 0.0, r_lug, a, c)
            sk.line(*_polar(r_lug, c), *_polar(r_o, c))
            sk.arc(0.0, 0.0, r_o, c, d)
            sk.line(*_polar(r_o, d), *_polar(r_lug, d))
            sk.arc(0.0, 0.0, r_lug, d, e)
            sk.line(*_polar(r_lug, e), *_polar(r_i, e))
            sk.arc(0.0, 0.0, r_i, a, e)
            sk.line(*_polar(r_i, a), *_polar(r_lug, a))
        else:
            sk.arc(0.0, 0.0, r_o, a, e)
            sk.line(*_polar(r_o, e), *_polar(r_lug, e))
            sk.arc(0.0, 0.0, r_lug, d, e)
            sk.line(*_polar(r_lug, d), *_polar(r_i, d))
            sk.arc(0.0, 0.0, r_i, c, d)
            sk.line(*_polar(r_i, c), *_polar(r_lug, c))
            sk.arc(0.0, 0.0, r_lug, a, c)
            sk.line(*_polar(r_lug, a), *_polar(r_o, a))
    part.extrude(sk, g["s"], direction="reverse")                       # тело ниже плоскости XOZ
    center = phi + beta / 2.0
    with part.sketch("XOZ") as holes:
        for ang in (center, 360.0 - center):
            x, y = _polar(g["r_c"], ang)
            holes.circle(x, y, g["rh"])
    part.cut_extrude(holes, direction="both")


def _ext_check(dims, length):
    _circlip_check(dims, length, True, "стопорное кольцо наружное")


def _ext_volume(dims, length):
    return _circlip_volume(dims, length, True)


def _ext_build(part, dims, length):
    _circlip_build(part, dims, length, True)


def _int_check(dims, length):
    _circlip_check(dims, length, False, "стопорное кольцо внутреннее")


def _int_volume(dims, length):
    return _circlip_volume(dims, length, False)


def _int_build(part, dims, length):
    _circlip_build(part, dims, length, False)


def _arc_points(r: float, a0: float, a1: float) -> list[tuple[float, float]]:
    n = max(2, int(math.ceil(48.0 * abs(a1 - a0) / 360.0)))
    return [_polar(r, a0 + (a1 - a0) * i / n) for i in range(n + 1)]


def _outline(g: dict, outward: bool) -> list[tuple[float, float]]:
    """Замкнутый контур вида сверху: дуги и прямые в порядке обхода."""
    r_i, r_o, r_lug = g["r_i"], g["r_o"], g["r_lug"]
    phi, beta = g["phi_deg"], g["beta_deg"]
    a, c, d, e = phi, phi + beta, 360.0 - phi - beta, 360.0 - phi
    parts: list[list[tuple[float, float]]] = []
    if outward:
        parts += [_arc_points(r_lug, a, c), [_polar(r_lug, c), _polar(r_o, c)],
                  _arc_points(r_o, c, d), [_polar(r_o, d), _polar(r_lug, d)],
                  _arc_points(r_lug, d, e), [_polar(r_lug, e), _polar(r_i, e)],
                  _arc_points(r_i, e, a), [_polar(r_i, a), _polar(r_lug, a)]]
    else:
        parts += [_arc_points(r_o, a, e), [_polar(r_o, e), _polar(r_lug, e)],
                  _arc_points(r_lug, e, d), [_polar(r_lug, d), _polar(r_i, d)],
                  _arc_points(r_i, d, c), [_polar(r_i, c), _polar(r_lug, c)],
                  _arc_points(r_lug, c, a), [_polar(r_lug, a), _polar(r_o, a)]]
    pts: list[tuple[float, float]] = []
    for seg in parts:
        if pts and math.hypot(pts[-1][0] - seg[0][0], pts[-1][1] - seg[0][1]) < 1e-9:
            seg = seg[1:]
        pts.extend(seg)
    if len(pts) > 1 and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 1e-9:
        pts.pop()
    return pts


def _draw_circlip(dims, length=None, outward: bool = True) -> Drawing:
    """Упрощённый чертёж: разрез кольца по оси слева и вид сверху с проушинами и отверстиями справа."""
    g = _geometry(dims, outward)
    d1, b, s, gap = dims["d1"], dims["b"], dims["s"], g["gap"]
    r_i, r_o, r_lug, r_c, rh = g["r_i"], g["r_o"], g["r_lug"], g["r_c"], g["rh"]
    big = max(r_o, r_lug)
    off = 0.18 * 2.0 * big
    text = 0.03 * 2.0 * big + 0.3
    prims: list = []
    for sign in (-1, 1):
        x_in, x_out = sign * r_i, sign * r_o
        prims += _wall([(x_in, 0.0), (x_out, 0.0), (x_out, -s), (x_in, -s)])
    prims += [Line(-r_i, 0.0, r_i, 0.0, THIN), Line(-r_i, -s, r_i, -s, THIN)]
    _center_v(prims, 0.0, off * 0.5, -s - off * 0.5)
    dim_h(prims, -r_o, -r_i, -s, -s - off, f"b {num(b)}", text)
    dim_v(prims, -s, 0.0, r_o, r_o + off, f"s {num(s)}", text)
    side = (-r_o - off * 0.6, -s - off * 1.8, r_o + off * 2.8, off * 1.8)
    cx = side[2] + off + big
    cy = -s / 2.0
    prims += _poly([(cx + x, cy + y) for x, y in _outline(g, outward)])
    center = g["phi_deg"] + g["beta_deg"] / 2.0
    for ang in (center, 360.0 - center):
        x, y = _polar(r_c, ang)
        prims.append(Circle(cx + x, cy + y, rh))
    _center_h(prims, cx - big - off * 0.5, cx + big + off * 0.5, cy)
    _center_v(prims, cx, cy - big - off * 0.5, cy + big + off * 0.5)
    dim_h(prims, cx - r_i, cx + r_i, cy - r_i, cy - r_i - off, f"d1 {num(d1)}", text)
    xg = cx + r_i * math.cos(math.radians(g["phi_deg"]))
    dim_v(prims, cy - gap / 2.0, cy + gap / 2.0, xg, xg + off, f"gap {num(gap)}", text)
    top = (cx - big - off * 0.6, cy - big - off * 1.8, cx + big + off * 3.4, cy + big + off * 0.6)
    caption = (("Разрез по оси", "слева"), ("Вид сверху (проушины с отверстиями)", "справа"))
    return _finish(prims, [side, top], caption)


def draw_circlip_ext(dims, length=None) -> Drawing:
    return _draw_circlip(dims, length, True)


def draw_circlip_int(dims, length=None) -> Drawing:
    return _draw_circlip(dims, length, False)


SHAPES: dict = {
    "circlip_ext": Shape("circlip_ext", "Кольцо стопорное наружное с проушинами", ("d1", "b", "s"), False,
                         "", _ext_check, _ext_volume, _ext_build),
    "circlip_int": Shape("circlip_int", "Кольцо стопорное внутреннее с проушинами", ("d1", "b", "s"), False,
                         "", _int_check, _int_volume, _int_build),
}

DRAWERS: dict = {"circlip_ext": draw_circlip_ext, "circlip_int": draw_circlip_int}

LEGENDS: dict = {
    "circlip_ext": [("d1", "внутренний диаметр", "d1"),
                    ("b", "радиальная ширина кольца", "b"), ("s", "толщина", "s"),
                    ("gap", "ширина разрыва", "gap")],
    "circlip_int": [("d1", "внутренний диаметр", "d1"),
                    ("b", "радиальная ширина кольца", "b"), ("s", "толщина", "s"),
                    ("gap", "ширина разрыва", "gap")],
}

# drawing импортируется после словарей: shapes и drawing подгружают модули форм друг из друга, и такой порядок
# не оставляет этот модуль без DRAWERS/LEGENDS в момент, когда drawing обходит EXTRA_MODULES.
from .drawing import (_wall, Drawing, Line, Circle, THIN, dim_h, dim_v, num, _poly, _center_h, _center_v, _finish)  # noqa: E402
