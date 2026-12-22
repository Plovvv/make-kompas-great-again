"""Гребёнки PISCO с тремя отводами: с наружной резьбой (PKD) и со штекером (PKJ) вместо второго торца (C07).

Контракт: fittings_contract.md (раздел «Гребёнки PKD и PKJ») и shape_contract.md. Та же схема, что у PKG
(shape_fit_female.py): прогон вдоль X на оси y = -h, блок посередине, три отвода вверх с торцами в плоскости XOZ.
Начало x = 0 это правый торец корпуса (грань шестигранника или основание штекера): левее прогон с гнездом t
насквозь, правее хвост (шестигранник с резьбой или штекер) с каналом c. Объём считается точно по построению.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shape_fit_common import draw_ring, pair_area, paint, ring
from .shape_fit_female import _three
from .shapes import Shape, ShapeError, _need, _positive, hexagon_area

COMMON = ("t", "t2", "D", "D2", "h", "p", "w", "ins2", "c")
MALE_KEYS = COMMON + ("D3", "B", "L2", "th", "tl", "s", "hk")
PLUG_KEYS = COMMON + ("E1", "E2", "E3", "D3")


def _male_layout(dims):
    """Длина прогона от левого торца до x = 0, середина блока, хвост вправо."""
    run = dims["B"] - dims["tl"] - dims["hk"]
    return run, -run + dims["L2"]


def _plug_layout(dims):
    return dims["E2"], -dims["E1"]


def _right_d(dims) -> float:
    """Диаметр корпуса правее блока: у PKD это D3 (øP2), у PKJ тот же D (D3 там диаметр штекера)."""
    return dims["D3"] if "th" in dims else dims["D"]


def _radius(dims) -> float:
    return max(dims["D"], _right_d(dims)) / 2.0


def _check_run(dims, what, run, xm, body_right):
    g, g2 = ring(dims["D"], dims["t"]), ring(dims["D2"], dims["t2"])
    r, half = _radius(dims), dims["w"] / 2.0
    if dims["t"] >= dims["D"] or dims["t2"] >= dims["D2"]:
        raise ShapeError(f"{what}: трубки t и t2 должны быть меньше диаметров D и D2")
    if dims["D2"] > 2.0 * r:
        raise ShapeError(f"{what}: отводы D2 не толще блока")
    if dims["p"] < dims["D2"] / 2.0 or 2.0 * dims["p"] + dims["D2"] > dims["w"]:
        raise ShapeError(f"{what}: отводы должны помещаться на блоке: p ≥ D2/2 и 2p + D2 ≤ w")
    if dims["p"] <= dims["t2"]:
        raise ShapeError(f"{what}: гнёзда отводов не должны касаться: p > t2")
    if xm - half + run <= g.hr or xm + half >= body_right:
        raise ShapeError(f"{what}: блок не помещается между торцом и хвостом")
    if dims["h"] - r <= g2.hr:
        raise ShapeError(f"{what}: отводы слишком короткие над блоком для кольца цанги")
    if dims["ins2"] <= g2.hr or dims["ins2"] >= dims["h"] - g.a:
        raise ShapeError(f"{what}: глубина гнёзд отводов ins2 больше выступа кольца и меньше h - t/2 (до канала)")
    if dims["c"] >= dims["t"]:
        raise ShapeError(f"{what}: канал хвоста c должен быть меньше трубки t")


def _male_check(dims, length):
    what = "гребёнка с резьбой"
    _need(dims, MALE_KEYS, what)
    _positive(dims, MALE_KEYS)
    run, xm = _male_layout(dims)
    _check_run(dims, what, run, xm, 0.0)
    if dims["th"] >= dims["s"] or dims["c"] >= dims["th"]:
        raise ShapeError(f"{what}: резьба должна быть меньше шестигранника и больше канала")


def _plug_check(dims, length):
    what = "гребёнка со штекером"
    _need(dims, PLUG_KEYS, what)
    _positive(dims, PLUG_KEYS)
    run, xm = _plug_layout(dims)
    _check_run(dims, what, run, xm, 0.0)
    if dims["c"] >= dims["D3"]:
        raise ShapeError(f"{what}: канал c должен быть меньше штекера D3")


def _run_volume(dims, run, xm):
    """Прогон с блоком и отводами левее x = 0 (без хвоста), за вычетом канала t и гнёзд."""
    g, g2 = ring(dims["D"], dims["t"]), ring(dims["D2"], dims["t2"])
    h, p, w, r = dims["h"], dims["p"], dims["w"], _radius(dims)
    box = w * 2.0 * r * 2.0 * r
    left = math.pi * g.r ** 2 * (xm - w / 2.0 + run - g.hr) + math.pi * g.rl ** 2 * g.hr
    right = math.pi * (_right_d(dims) / 2.0) ** 2 * (-xm - w / 2.0)
    outlets = (_three(pair_area, g2.r, p) * (h - r - g2.hr) + _three(pair_area, g2.rn, p) * (g2.hr - g2.hl)
               + _three(pair_area, g2.rl, p) * g2.hl)
    return box + left + right + outlets - math.pi * g.a ** 2 * run - 3.0 * math.pi * g2.a ** 2 * dims["ins2"]


def _male_volume(dims, length):
    run, xm = _male_layout(dims)
    tail = (hexagon_area(dims["s"]) * dims["hk"] + math.pi * (dims["th"] / 2.0) ** 2 * dims["tl"]
            - math.pi * (dims["c"] / 2.0) ** 2 * (dims["hk"] + dims["tl"]))
    return _run_volume(dims, run, xm) + tail


def _plug_volume(dims, length):
    run, xm = _plug_layout(dims)
    tail = math.pi * ((dims["D3"] / 2.0) ** 2 - (dims["c"] / 2.0) ** 2) * dims["E3"]
    return _run_volume(dims, run, xm) + tail


def _circle(part, y: float, radius: float, depth: float, direction: str, *, cut: bool = False) -> None:
    """Круг на YOZ с центром (0, y) в осях детали; "normal" идёт к -X, "reverse" к +X."""
    with part.sketch("YOZ") as sk:                                 # на YOZ: y эскиза это -Y
        sk.circle(0.0, -y, radius)
    (part.cut_extrude if cut else part.extrude)(sk, depth, direction=direction)


def _run_build(part, dims, run, xm):
    g, g2 = ring(dims["D"], dims["t"]), ring(dims["D2"], dims["t2"])
    h, p, w, r = dims["h"], dims["p"], dims["w"], _radius(dims)
    centers = (xm - p, xm, xm + p)
    paint(part, "body")
    with part.sketch("XOY") as sk:                                 # блок
        sk.rect(xm - w / 2.0, -h - r, w, 2.0 * r)
    part.extrude(sk, 2.0 * r, direction="middle")
    _circle(part, -h, g.r, run - g.hr, "normal")                   # левый прогон
    _circle(part, -h, _right_d(dims) / 2.0, -xm, "normal")         # правая часть от середины блока до x = 0
    for cx in centers:                                             # отводы от XOZ вниз до оси прогона
        with part.sketch("XOZ") as sk:
            sk.circle(cx, 0.0, g2.r)
        part.extrude(sk, h, direction="reverse")
    for cx in centers:                                             # верхний слой под кольца
        with part.sketch("XOZ") as sk:
            sk.circle(cx, 0.0, g2.r + 0.5)
        part.cut_extrude(sk, g2.hr, direction="reverse")
    paint(part, "ring")
    _circle(part, -h, g.rl, run, "normal")                         # кольцо левого торца ступенькой
    for radius, depth in ((g2.rn, g2.hr), (g2.rl, g2.hl)):
        for cx in centers:
            with part.sketch("XOZ") as sk:
                sk.circle(cx, 0.0, radius)
            part.extrude(sk, depth, direction="reverse")
    paint(part, "body")
    for cx in centers:                                             # гнёзда отводов
        with part.sketch("XOZ") as sk:
            sk.circle(cx, 0.0, g2.a)
        part.cut_extrude(sk, dims["ins2"], direction="reverse")


def _male_build(part, dims, length):
    run, xm = _male_layout(dims)
    h, hk, tl, th = dims["h"], dims["hk"], dims["tl"], dims["th"]
    _run_build(part, dims, run, xm)
    paint(part, "brass")
    with part.sketch("YOZ") as sk:                                 # шестигранник вправо от x = 0
        sk.regular_polygon(6, cy=h, across_flats=dims["s"])
    part.extrude(sk, hk, direction="reverse")
    _circle(part, -h, th / 2.0, hk + tl, "reverse")                # резьба
    paint(part, "body")
    _circle(part, -h, dims["t"] / 2.0, run, "normal", cut=True)    # канал прогона и гнездо слева
    _circle(part, -h, dims["c"] / 2.0, hk + tl, "reverse", cut=True)
    part.thread(th / 2.0, tl, start_near=(hk + tl, -h + th / 2.0, 0.0))


def _plug_build(part, dims, length):
    run, xm = _plug_layout(dims)
    h = dims["h"]
    _run_build(part, dims, run, xm)
    paint(part, "body")
    _circle(part, -h, dims["D3"] / 2.0, dims["E3"], "reverse")     # штекер
    _circle(part, -h, dims["t"] / 2.0, run, "normal", cut=True)
    _circle(part, -h, dims["c"] / 2.0, dims["E3"], "reverse", cut=True)


def _draw(dims, run, xm, tail, tail_dim):
    """Вид спереди: прогон с блоком и отводами; tail(prims) рисует хвост и возвращает (правый край, полувысота)."""
    from .drawing import HIDDEN, Line, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num
    h, p, w, ins2 = dims["h"], dims["p"], dims["w"], dims["ins2"]
    g, g2 = ring(dims["D"], dims["t"]), ring(dims["D2"], dims["t2"])
    r, r3 = _radius(dims), _right_d(dims) / 2.0
    prims: list = _poly([(xm - w / 2.0, -h - r), (xm + w / 2.0, -h - r), (xm + w / 2.0, -h + r),
                         (xm - w / 2.0, -h + r)])
    end = -run + g.hr
    prims += _poly([(end, -h - g.r), (xm - w / 2.0, -h - g.r), (xm - w / 2.0, -h + g.r), (end, -h + g.r)])
    prims += _poly([(-run, -h - g.rl), (end, -h - g.rl), (end, -h + g.rl), (-run, -h + g.rl)])
    prims += _poly([(xm + w / 2.0, -h - r3), (0.0, -h - r3), (0.0, -h + r3), (xm + w / 2.0, -h + r3)])
    right, side = tail(prims)
    prims += [Line(-run, -h - g.a, 0.0, -h - g.a, HIDDEN), Line(-run, -h + g.a, 0.0, -h + g.a, HIDDEN)]
    for cx in (xm - p, xm, xm + p):
        prims += _poly([(cx - g2.r, -h + r), (cx + g2.r, -h + r), (cx + g2.r, -g2.hr), (cx - g2.r, -g2.hr)])
        draw_ring(prims, g2, 0.0, 1.0, offset=cx)
        prims += [Line(cx - g2.a, 0.0, cx - g2.a, -ins2, HIDDEN), Line(cx + g2.a, 0.0, cx + g2.a, -ins2, HIDDEN),
                  Line(cx - g2.a, -ins2, cx + g2.a, -ins2, HIDDEN)]
        _center_v(prims, cx, 2.0, -h - 2.0)
    big = run + right
    gap, text = 0.06 * big, 0.012 * big + 0.4
    _center_h(prims, -run - gap * 0.6, right + gap * 0.6, -h)
    low = -h - side
    dim_h(prims, -run, right, low, low - gap * 2.2, f"{tail_dim} {num(big)}", text)
    dim_h(prims, xm - w / 2.0, xm + w / 2.0, low, low - gap, f"w {num(w)}", text)
    dim_h(prims, xm, xm + p, 0.0, gap, f"p {num(p)}", text)
    dim_v(prims, -h, 0.0, -run, -run - gap, f"h {num(h)}", text)
    region = (-run - gap * 3.0, low - gap * 3.4, right + gap * 3.0, gap * 2.4)
    return _finish(prims, [region], (("Вид спереди", "слева"), ("Кольца цанги условно", "справа")))


def draw_male(dims: Mapping[str, float], length: float | None = None):
    from .drawing import _poly
    run, xm = _male_layout(dims)
    h, hk, tl, th, s = dims["h"], dims["hk"], dims["tl"], dims["th"], dims["s"]

    def tail(prims):
        prims += _poly([(0.0, -h - s / 2.0), (hk, -h - s / 2.0), (hk, -h + s / 2.0), (0.0, -h + s / 2.0)])
        prims += _poly([(hk, -h - th / 2.0), (hk + tl, -h - th / 2.0), (hk + tl, -h + th / 2.0),
                        (hk, -h + th / 2.0)])
        return hk + tl, max(s / 2.0, _radius(dims))

    return _draw(dims, run, xm, tail, "B")


def draw_plug(dims: Mapping[str, float], length: float | None = None):
    from .drawing import _poly
    run, xm = _plug_layout(dims)
    h, r3, e3 = dims["h"], dims["D3"] / 2.0, dims["E3"]

    def tail(prims):
        prims += _poly([(0.0, -h - r3), (e3, -h - r3), (e3, -h + r3), (0.0, -h + r3)])
        return e3, _radius(dims)

    return _draw(dims, run, xm, tail, "B")


SHAPES = {
    "fit_manifold_male": Shape(
        "fit_manifold_male", "Гребёнка цанговая с резьбой: три отвода", MALE_KEYS, False, "external",
        _male_check, _male_volume, _male_build, volume_tol=2e-3),
    "fit_manifold_plug": Shape(
        "fit_manifold_plug", "Гребёнка цанговая со штекером: три отвода", PLUG_KEYS, False, "",
        _plug_check, _plug_volume, _plug_build, volume_tol=2e-3),
}

DRAWERS = {"fit_manifold_male": draw_male, "fit_manifold_plug": draw_plug}

_OUT = [("t", "трубка прогона", "t"), ("t2", "трубка отводов", "t2"), ("D", "диаметр прогона", "D"),
        ("D2", "диаметр отводов", "D2"), ("h", "от оси прогона до отводов", "h"), ("p", "шаг отводов", "p"),
        ("w", "длина блока", "w"), ("ins2", "глубина гнёзд отводов", "ins2"), ("c", "канал хвоста", "c")]

LEGENDS = {
    "fit_manifold_male": _OUT + [
        ("D3", "диаметр корпуса у резьбы", "D3"), ("B", "общая длина", "B"),
        ("L2", "от левого торца до середины", "L2"), ("th", "наружный диаметр резьбы", "th"),
        ("tl", "длина резьбы", "tl"), ("s", "размер под ключ", "s"), ("hk", "высота шестигранника", "hk")],
    "fit_manifold_plug": _OUT + [
        ("E1", "от середины до основания штекера", "E1"), ("E2", "длина корпуса", "E2"),
        ("E3", "длина штекера", "E3"), ("D3", "диаметр штекера", "D3")],
}
