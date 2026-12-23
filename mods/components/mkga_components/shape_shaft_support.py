"""Формы C04: опоры вала SK (Т-образная) и SHF (фланцевая) с зажимом. Контракт: mkga_components/shape_contract.md.

Ось вала OY, деталь от y = 0 до y = -L. Ось z вверх, у SK z = 0 это низ основания, у SHF это ось вала.
Из таблиц и чертежей Motion-and-Drives: габариты, отверстие вала D, крепёжные отверстия S, размер зажимного винта
M (столбец fastening screw), прорезь от верха до отверстия вала, винт поперёк прорези посередине длины L, у SHF
ромбовидный контур фланца, касательный к ступице G, приливы зажима до полной высоты F (от низа ступицы) и площадка
под головку винта справа.

Условные размеры (в таблицах их нет):
- ширина прорези 1 + D/20;
- ось зажимного винта посередине между верхом отверстия вала и верхом зажима;
- отверстие под винт: проходное по ISO 273 (средний ряд) со стороны головки, под резьбу D1 = M - 1,0825 P
  с другой стороны; резьба не изображается;
- гнездо или площадка под головку: диаметр головки DIN 912 плюс 0,5, глубина гнезда SK равна M;
- у SHF ширина прилива зажима 0,6 G, высота торцов фланца 1,5 S.
Скругления и фаски не моделируются.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shapes import Shape, ShapeError, _need, _positive, internal_minor_diameter

SK_KEYS = ("D", "h", "W", "L", "F", "G", "P", "B", "S", "M")
SHF_KEYS = ("D", "W", "L", "T", "F", "G", "B", "S", "M")

# M: (крупный шаг, проходное отверстие ISO 273 средний ряд, диаметр головки DIN 912)
CLAMP_SCREWS = {4.0: (0.7, 4.5, 7.0), 5.0: (0.8, 5.5, 8.5), 6.0: (1.0, 6.6, 10.0), 8.0: (1.25, 9.0, 13.0),
                10.0: (1.5, 11.0, 16.0)}
HEAD_GAP = 0.5            # зазор по диаметру вокруг головки винта
ARC_POINTS = 24           # отрезков на дугу в чертеже


def slit_width(dims: Mapping[str, float]) -> float:
    return 1.0 + dims["D"] / 20.0


def clamp_screw(dims: Mapping[str, float]) -> tuple[float, float, float]:
    """Радиусы: проходного отверстия, отверстия под резьбу и гнезда под головку."""
    pitch, clearance, head = CLAMP_SCREWS[float(dims["M"])]
    return clearance / 2.0, internal_minor_diameter(dims["M"], pitch) / 2.0, (head + HEAD_GAP) / 2.0


def _check_screw(dims: Mapping[str, float]) -> None:
    if float(dims["M"]) not in CLAMP_SCREWS:
        raise ShapeError("зажимной винт M: допустимы " + ", ".join(f"M{m:g}" for m in CLAMP_SCREWS))


def _disc_part(radius: float, a: float) -> float:
    """Интеграл sqrt(R² - x²) от 0 до a."""
    a = min(a, radius)
    return (a * math.sqrt(radius * radius - a * a) + radius * radius * math.asin(a / radius)) / 2.0


def _slit_area(dims: Mapping[str, float], top: float, axis: float) -> float:
    """Площадь прорези над осью вала за вычетом самого отверстия вала (axis и top это высоты z)."""
    s = slit_width(dims)
    return s * (top - axis) - 2.0 * _disc_part(dims["D"] / 2.0, s / 2.0)


# --- опора вала SK: основание с двумя отверстиями и корпус с отверстием вала --------------------------------
def _sk_check(dims: Mapping[str, float], length: float | None) -> None:
    _need(dims, SK_KEYS, "опора вала SK")
    _positive(dims, SK_KEYS)
    if dims["D"] >= dims["P"]:
        raise ShapeError("диаметр отверстия вала D должен быть меньше ширины корпуса P")
    if dims["F"] <= dims["G"]:
        raise ShapeError("полная высота F должна быть больше высоты подошвы G")
    if dims["h"] + dims["D"] / 2.0 >= dims["F"]:
        raise ShapeError("отверстие вала выходит за верх корпуса: нужно h + D/2 < F")
    if dims["h"] - dims["D"] / 2.0 < dims["G"]:
        raise ShapeError("отверстие вала заходит в основание: нужно h - D/2 >= G")
    if dims["B"] + dims["S"] >= dims["W"]:
        raise ShapeError("крепёжные отверстия выходят за ширину основания: нужно B + S < W")
    if dims["B"] - dims["S"] < dims["P"]:
        raise ShapeError("крепёжные отверстия заходят под корпус: нужно B/2 - S/2 >= P/2")
    _check_screw(dims)
    _, _, head = clamp_screw(dims)
    if 2.0 * head > dims["F"] - (dims["h"] + dims["D"] / 2.0) or 2.0 * head >= dims["L"]:
        raise ShapeError("гнездо под головку зажимного винта не помещается над отверстием вала")
    if dims["M"] + slit_width(dims) / 2.0 >= dims["P"] / 2.0:
        raise ShapeError("гнездо под головку зажимного винта доходит до прорези: мал размер P")


def sk_screw_height(dims: Mapping[str, float]) -> float:
    return (dims["h"] + dims["D"] / 2.0 + dims["F"]) / 2.0


def _sk_volume(dims: Mapping[str, float], length: float | None) -> float:
    base = dims["W"] * dims["G"] * dims["L"]
    body = dims["P"] * (dims["F"] - dims["G"]) * dims["L"]
    shaft = math.pi * (dims["D"] / 2.0) ** 2 * dims["L"]
    mounts = 2.0 * math.pi * (dims["S"] / 2.0) ** 2 * dims["G"]
    slit = _slit_area(dims, dims["F"], dims["h"]) * dims["L"]
    clear, tap, head = clamp_screw(dims)
    half = dims["P"] / 2.0 - slit_width(dims) / 2.0             # от стенки прорези до боковой грани
    screw = math.pi * (clear ** 2 * (half - dims["M"]) + head ** 2 * dims["M"] + tap ** 2 * half)
    return base + body - shaft - mounts - slit - screw


def _sk_build(part, dims: Mapping[str, float], length: float | None) -> None:
    w, g, p, big_f, big_l, d, h, s, b, m = (dims[k] for k in ("W", "G", "P", "F", "L", "D", "h", "S", "B", "M"))
    clear, tap, head = clamp_screw(dims)
    z, slit = sk_screw_height(dims), slit_width(dims)
    # Эскиз XOZ: y эскиза это -Z, поэтому основание Z 0..G и корпус G..F идут вниз по y.
    with part.sketch("XOZ") as sk:
        sk.polyline([(-w / 2.0, 0.0), (w / 2.0, 0.0), (w / 2.0, -g), (p / 2.0, -g),
                     (p / 2.0, -big_f), (-p / 2.0, -big_f), (-p / 2.0, -g), (-w / 2.0, -g)])
    part.extrude(sk, big_l, direction="reverse")                       # от y = 0 вниз на L
    # Гнездо под головку: вырез от плоскости YOZ в сторону +X на всю половину, потом кольцо возвращает
    # материал до дна гнезда (эскиз YOZ: x это -Z, y это -Y). Кольцо чуть шире гнезда, чтобы грани не совпадали.
    with part.sketch("YOZ") as pocket:
        pocket.circle(-z, big_l / 2.0, head)
    part.cut_extrude(pocket, direction="reverse")
    with part.sketch("YOZ") as back:
        back.circle(-z, big_l / 2.0, head + min(0.5, (big_f - z - head) / 2.0))
        back.circle(-z, big_l / 2.0, clear)
    part.extrude(back, p / 2.0 - m, direction="reverse")
    with part.sketch("XOZ") as hole:
        hole.circle(0.0, -h, d / 2.0)
    part.cut_extrude(hole, direction="both")                            # отверстие вала сквозное вдоль OY
    with part.sketch("XOY") as mounts:
        for x in (-b / 2.0, b / 2.0):
            mounts.circle(x, -big_l / 2.0, s / 2.0)
    part.cut_extrude(mounts, direction="both")                          # два крепёжных отверстия через основание
    with part.sketch("YOZ") as thread:
        thread.circle(-z, big_l / 2.0, tap)
    part.cut_extrude(thread, direction="normal")                        # отверстие под резьбу в сторону -X
    with part.sketch("XOZ") as gap:
        gap.rect(-slit / 2.0, -big_f - 1.0, slit, big_f + 1.0 - h)
    part.cut_extrude(gap, direction="both")                             # прорезь зажима от верха до отверстия


# --- опора вала SHF: ромбовидный фланец, ступица с приливом зажима ------------------------------------------
def shf_outline(dims: Mapping[str, float]) -> dict:
    """Характерные точки контура (x, z), z = 0 на оси вала."""
    r, x, e = dims["G"] / 2.0, dims["W"] / 2.0, 1.5 * dims["S"] / 2.0
    boss = 0.3 * dims["G"]
    top = dims["F"] - r
    angle = math.atan2(e, x) + math.acos(min(1.0, r / math.hypot(x, e)))      # угол точки касания
    tx, tz = r * math.cos(angle), r * math.sin(angle)
    joint = e + (tz - e) * (x - boss) / (x - tx)                                # контур у боковой стенки прилива
    screw = (dims["D"] / 2.0 + top) / 2.0
    head = clamp_screw(dims)[2]
    return {"r": r, "x": x, "e": e, "boss": boss, "top": top, "angle": angle, "tx": tx, "tz": tz,
            "joint": joint, "screw": screw, "seat": screw - head}


def _shf_check(dims: Mapping[str, float], length: float | None) -> None:
    _need(dims, SHF_KEYS, "опора вала SHF")
    _positive(dims, SHF_KEYS)
    if dims["D"] >= dims["G"]:
        raise ShapeError("диаметр отверстия вала D должен быть меньше диаметра ступицы G")
    if dims["G"] > dims["W"] or dims["G"] >= dims["F"]:
        raise ShapeError("нужно G <= W и G < F: над ступицей должен быть прилив зажима")
    if dims["T"] >= dims["L"]:
        raise ShapeError("толщина фланца T должна быть меньше длины ступицы L")
    if dims["B"] + dims["S"] >= dims["W"]:
        raise ShapeError("крепёжные отверстия выходят за ширину фланца: нужно B + S < W")
    if dims["B"] - dims["S"] < dims["G"]:
        raise ShapeError("крепёжные отверстия заходят в ступицу: нужно B/2 - S/2 >= G/2")
    _check_screw(dims)
    o = shf_outline(dims)
    head = clamp_screw(dims)[2]
    if o["e"] >= o["r"] or not 0.0 <= o["tx"] <= o["boss"]:
        raise ShapeError("контур фланца не строится: проверьте G, W и S")
    if (o["r"] - dims["B"] / 2.0 * math.cos(o["angle"])) <= dims["S"] / 2.0:
        raise ShapeError("крепёжные отверстия выходят за контур фланца")
    if o["seat"] <= max(o["e"], dims["S"] / 2.0, dims["D"] / 2.0 - 1e-9) or o["screw"] + head > o["top"] \
            or 2.0 * head >= dims["L"]:
        raise ShapeError("зажимной винт не помещается между отверстием вала и верхом зажима")
    if slit_width(dims) / 2.0 >= o["boss"]:
        raise ShapeError("прорезь шире прилива зажима")


def _area(points) -> float:
    pairs = zip(points, points[1:] + points[:1])
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in pairs)) / 2.0


def shf_flange_points(dims: Mapping[str, float]) -> list[tuple[float, float]]:
    """Вершины контура фланца от левой точки касания снизу: дуга идёт от первой точки ко второй."""
    o = shf_outline(dims)
    x, e, a, top, tx, tz, j = (o[k] for k in ("x", "e", "boss", "top", "tx", "tz", "joint"))
    return [(-tx, -tz), (tx, -tz), (x, -e), (x, e), (a, j), (a, top), (-a, top), (-a, j), (-x, e), (-x, -e)]


def shf_areas(dims: Mapping[str, float]) -> tuple[float, float, float, float]:
    """Площади: контур фланца, контур ступицы с приливом, срезы под головку винта у фланца и у ступицы."""
    o = shf_outline(dims)
    r, a, top, x, e, j, seat = (o[k] for k in ("r", "boss", "top", "x", "e", "joint", "seat"))
    half = math.asin(o["tx"] / r)                                    # половина дуги снизу
    flange = _area(shf_flange_points(dims)) + r * r * (half - math.sin(half) * math.cos(half))
    za = math.sqrt(r * r - a * a)
    hub = math.pi * r * r + 2.0 * a * top - 2.0 * _disc_part(r, a)   # прилив над кругом: полоса |x| <= a
    cut_flange = cut_hub = 0.0
    if j > seat:
        cut_flange = (j - seat) * (j - seat) * (x - a) / (j - e) / 2.0
    if za > seat:
        end = math.sqrt(r * r - seat * seat)
        cut_hub = _disc_part(r, end) - _disc_part(r, a) - seat * (end - a)
    return flange, hub, cut_flange, cut_hub


def _shf_volume(dims: Mapping[str, float], length: float | None) -> float:
    flange, hub, cut_flange, cut_hub = shf_areas(dims)
    t, big_l = dims["T"], dims["L"]
    o = shf_outline(dims)
    clear, tap, _ = clamp_screw(dims)
    body = (flange - cut_flange) * t + (hub - cut_hub) * (big_l - t)
    shaft = math.pi * (dims["D"] / 2.0) ** 2 * big_l
    mounts = 2.0 * math.pi * (dims["S"] / 2.0) ** 2 * t
    slit = _slit_area(dims, o["top"], 0.0) * big_l
    screw = math.pi * (clear ** 2 + tap ** 2) * (o["boss"] - slit_width(dims) / 2.0)
    return body - shaft - mounts - slit - screw


def _shf_build(part, dims: Mapping[str, float], length: float | None) -> None:
    w, t, big_l, d, b, s = (dims[k] for k in ("W", "T", "L", "D", "B", "S"))
    o = shf_outline(dims)
    r, a, top, screw, seat = (o[k] for k in ("r", "boss", "top", "screw", "seat"))
    clear, tap, _ = clamp_screw(dims)
    slit = slit_width(dims)
    # Эскиз XOZ: y эскиза это -Z, поэтому все z берутся с минусом, а дуга идёт в эскизе в обратную сторону.
    bottom = math.degrees(math.asin(o["tx"] / r))
    points = [(x, -z) for x, z in shf_flange_points(dims)]
    with part.sketch("XOZ") as flange:
        flange.arc(0.0, 0.0, r, 90.0 - bottom, 90.0 + bottom)
        flange.polyline(points[1:] + points[:1], closed=False)          # от правой точки касания к левой
    part.extrude(flange, t, direction="reverse")                        # толщина T от y = 0 вниз
    side = math.degrees(math.acos(a / r))
    za = r * math.sin(math.radians(side))
    with part.sketch("XOZ") as hub:
        hub.arc(0.0, 0.0, r, 360.0 - side, 180.0 + side)
        hub.polyline([(-a, -za), (-a, -top), (a, -top), (a, -za)], closed=False)
    part.extrude(hub, big_l, direction="reverse")                       # ступица с приливом длиной L
    with part.sketch("XOZ") as notch:
        notch.rect(a, -top - 1.0, w / 2.0 + 1.0 - a, top + 1.0 - seat)
    part.cut_extrude(notch, direction="both")                           # площадка под головку винта справа
    with part.sketch("XOZ") as hole:
        hole.circle(0.0, 0.0, d / 2.0)
    part.cut_extrude(hole, direction="both")                            # отверстие вала сквозное вдоль OY
    with part.sketch("XOZ") as mounts:
        for x in (-b / 2.0, b / 2.0):
            mounts.circle(x, 0.0, s / 2.0)
    part.cut_extrude(mounts, direction="both")                          # два отверстия через фланец вдоль OY
    for radius, direction in ((clear, "reverse"), (tap, "normal")):     # проходное в +X, под резьбу в -X
        with part.sketch("YOZ") as cross:
            cross.circle(-screw, big_l / 2.0, radius)
        part.cut_extrude(cross, a, direction=direction)
    with part.sketch("XOZ") as gap:
        gap.rect(-slit / 2.0, -top - 1.0, slit, top + 1.0)
    part.cut_extrude(gap, direction="both")                             # прорезь зажима от верха до отверстия


# --- чертежи -------------------------------------------------------------------------------------------------
def draw_shaft_support_sk(dims: Mapping[str, float], length: float | None = None) -> Drawing:
    """Вид со стороны вала (основание, корпус, отверстия) и вид сбоку (длина L)."""
    d, h, w, big_l, big_f, g, p, b, s, m = (dims[k] for k in SK_KEYS)
    clear, tap, head = clamp_screw(dims)
    z, slit = sk_screw_height(dims), slit_width(dims)
    edge = math.sqrt((d / 2.0) ** 2 - (slit / 2.0) ** 2)
    gap = 0.07 * max(w, big_f)
    text = 0.015 * max(w, big_f) + 0.5
    prims: list = []
    prims += _poly([(-w / 2.0, 0.0), (w / 2.0, 0.0), (w / 2.0, g), (p / 2.0, g),
                    (p / 2.0, big_f), (slit / 2.0, big_f), (slit / 2.0, h + edge), (-slit / 2.0, h + edge),
                    (-slit / 2.0, big_f), (-p / 2.0, big_f), (-p / 2.0, g), (-w / 2.0, g)])
    prims.append(Circle(0.0, h, d / 2.0))
    for x0, x1, r in ((-p / 2.0, -slit / 2.0, tap), (slit / 2.0, p / 2.0 - m, clear), (p / 2.0 - m, p / 2.0, head)):
        prims += [Line(x0, z - r, x1, z - r, HIDDEN), Line(x0, z + r, x1, z + r, HIDDEN)]
    prims.append(Line(p / 2.0 - m, z - head, p / 2.0 - m, z + head, HIDDEN))
    _center_h(prims, -p / 2.0 - gap * 0.3, p / 2.0 + gap * 0.3, z)
    dim_h(prims, -slit / 2.0, slit / 2.0, big_f, big_f + gap * 0.5, num(slit), text)
    for x in (-b / 2.0, b / 2.0):                                      # крепёжные отверстия видны сбоку
        prims += [Line(x - s / 2.0, 0.0, x - s / 2.0, g, HIDDEN),
                  Line(x + s / 2.0, 0.0, x + s / 2.0, g, HIDDEN)]
    _center_v(prims, 0.0, -gap * 0.5, big_f + gap * 0.5)
    _center_h(prims, -w / 2.0 - gap * 0.5, w / 2.0 + gap * 0.5, h)
    for x in (-b / 2.0, b / 2.0):
        _center_v(prims, x, -gap * 0.3, g + gap * 0.3)
    dim_h(prims, -w / 2.0, w / 2.0, 0.0, -gap, f"W {num(w)}", text)
    dim_h(prims, -p / 2.0, p / 2.0, big_f, big_f + gap * 1.3, f"P {num(p)}", text)
    dim_v(prims, 0.0, big_f, w / 2.0, w / 2.0 + gap * 1.2, f"F {num(big_f)}", text)
    dim_v(prims, 0.0, g, w / 2.0, w / 2.0 + gap * 2.6, f"G {num(g)}", text)
    dim_v(prims, 0.0, h, -w / 2.0, -w / 2.0 - gap * 1.2, f"h {num(h)}", text)
    dim_h(prims, -d / 2.0, d / 2.0, h, h + gap * 0.8, f"D {num(d)}", text)
    dim_h(prims, -b / 2.0, b / 2.0, 0.0, -gap * 2.2, f"B {num(b)}", text)
    dim_h(prims, b / 2.0 - s / 2.0, b / 2.0 + s / 2.0, 0.0, -gap * 3.4, f"S {num(s)}", text)
    x0 = w / 2.0 + gap * 4.2                                          # вид сбоку: длина по оси вала
    prims += _poly([(x0, 0.0), (x0 + big_l, 0.0), (x0 + big_l, big_f), (x0, big_f)])
    prims += [Line(x0, h - d / 2.0, x0 + big_l, h - d / 2.0, HIDDEN),
              Line(x0, h + d / 2.0, x0 + big_l, h + d / 2.0, HIDDEN)]
    _center_h(prims, x0 - gap * 0.5, x0 + big_l + gap * 0.5, h)
    prims += [Circle(x0 + big_l / 2.0, z, head), Circle(x0 + big_l / 2.0, z, m / 2.0)]     # гнездо под головку
    _center_v(prims, x0 + big_l / 2.0, z - head - gap * 0.3, z + head + gap * 0.3)
    dim_h(prims, x0 + big_l / 2.0 - m / 2.0, x0 + big_l / 2.0 + m / 2.0, z, big_f + gap * 0.6, f"M {num(m)}", text)
    dim_h(prims, x0, x0 + big_l, 0.0, -gap, f"L {num(big_l)}", text)
    front = (-w / 2.0 - gap * 1.8, -gap * 4.5, w / 2.0 + gap * 3.4, big_f + gap * 1.6)
    side = (x0 - gap * 0.5, -gap * 4.5, x0 + big_l + gap * 1.4, big_f + gap * 1.6)
    return _finish(prims, [front, side], (("Вид со стороны вала", "слева"), ("Вид сбоку (длина L)", "справа")))


def draw_shaft_support_shf(dims: Mapping[str, float], length: float | None = None) -> Drawing:
    """Вид со стороны вала (контур фланца, прорезь, винт) и вид сбоку (длина L, толщина фланца T)."""
    d, w, big_l, t, big_f, g, b, s, m = (dims[k] for k in SHF_KEYS)
    o = shf_outline(dims)
    r, a, top, x, e, j, seat, screw, tx, tz = (o[k] for k in ("r", "boss", "top", "x", "e", "joint", "seat",
                                                             "screw", "tx", "tz"))
    clear, tap, _ = clamp_screw(dims)
    slit = slit_width(dims)
    edge = math.sqrt((d / 2.0) ** 2 - (slit / 2.0) ** 2)
    gap = 0.07 * max(w, big_f)
    text = 0.015 * max(w, big_f) + 0.5
    prims: list = []
    start = -math.pi + math.atan2(tz, tx)                        # угол левой нижней точки касания
    stop = -math.atan2(tz, tx)
    arc = [(r * math.cos(start + (stop - start) * i / ARC_POINTS), r * math.sin(start + (stop - start) * i / ARC_POINTS))
           for i in range(ARC_POINTS + 1)]
    right = [(x, -e), (x, e)]
    if j > seat:
        right.append((a + (j - seat) * (x - a) / (j - e), seat))
    right += [(a, seat), (a, top), (slit / 2.0, top), (slit / 2.0, edge), (-slit / 2.0, edge), (-slit / 2.0, top),
              (-a, top), (-a, j), (-x, e), (-x, -e)]
    prims += _poly(arc + right)
    prims.append(Circle(0.0, 0.0, d / 2.0))
    for x0, x1, radius in ((-a, -slit / 2.0, tap), (slit / 2.0, a, clear)):
        prims += [Line(x0, screw - radius, x1, screw - radius, HIDDEN),
                  Line(x0, screw + radius, x1, screw + radius, HIDDEN)]
    _center_h(prims, -a - gap * 0.3, a + gap * 0.3, screw)
    for bx in (-b / 2.0, b / 2.0):
        prims.append(Circle(bx, 0.0, s / 2.0))
        _center_v(prims, bx, -s / 2.0 - gap * 0.3, s / 2.0 + gap * 0.3)
        _center_h(prims, bx - s / 2.0 - gap * 0.3, bx + s / 2.0 + gap * 0.3, 0.0)
    _center_v(prims, 0.0, -r - gap * 0.5, top + gap * 0.5)
    _center_h(prims, -x - gap * 0.5, x + gap * 0.5, 0.0)
    dim_h(prims, -x, x, -e, -r - gap, f"W {num(w)}", text)
    dim_v(prims, -r, top, x, x + gap * 1.2, f"F {num(big_f)}", text)
    dim_v(prims, -r, r, x, x + gap * 2.6, f"G {num(g)}", text)
    dim_h(prims, -d / 2.0, d / 2.0, 0.0, -d / 4.0, f"D {num(d)}", text)
    dim_h(prims, -b / 2.0, b / 2.0, 0.0, -r - gap * 2.2, f"B {num(b)}", text)
    dim_h(prims, b / 2.0 - s / 2.0, b / 2.0 + s / 2.0, s / 2.0, s / 2.0 + gap * 0.8, f"S {num(s)}", text)
    x0 = x + gap * 4.2                                                # вид сбоку: длина и толщина фланца
    prims += _poly([(x0, -r), (x0 + big_l, -r), (x0 + big_l, top), (x0, top)])
    prims.append(Line(x0 + t, -r, x0 + t, top))
    prims += [Line(x0, -d / 2.0, x0 + big_l, -d / 2.0, HIDDEN),
              Line(x0, d / 2.0, x0 + big_l, d / 2.0, HIDDEN)]
    _center_h(prims, x0 - gap * 0.5, x0 + big_l + gap * 0.5, 0.0)
    prims.append(Circle(x0 + big_l / 2.0, screw, m / 2.0))
    _center_v(prims, x0 + big_l / 2.0, screw - m / 2.0 - gap * 0.3, screw + m / 2.0 + gap * 0.3)
    dim_h(prims, x0 + big_l / 2.0 - m / 2.0, x0 + big_l / 2.0 + m / 2.0, screw, top + gap * 0.6, f"M {num(m)}", text)
    dim_h(prims, x0, x0 + big_l, -r, -r - gap, f"L {num(big_l)}", text)
    dim_h(prims, x0, x0 + t, top, top + gap * 1.8, f"T {num(t)}", text)
    front = (-x - gap * 1.8, -r - gap * 2.8, x + gap * 3.4, top + gap * 2.4)
    side = (x0 - gap * 0.5, -r - gap * 2.8, x0 + big_l + gap * 1.4, top + gap * 2.4)
    return _finish(prims, [front, side], (("Вид со стороны вала (фланец)", "слева"), ("Вид сбоку (L, T)", "справа")))


SHAPES: dict = {
    "shaft_support_sk": Shape("shaft_support_sk", "Опора вала SK (Т-образная, с зажимом)", SK_KEYS, False, "",
                              _sk_check, _sk_volume, _sk_build),
    "shaft_support_shf": Shape("shaft_support_shf", "Опора вала SHF (фланцевая, с зажимом)", SHF_KEYS, False, "",
                               _shf_check, _shf_volume, _shf_build),
}
DRAWERS: dict = {"shaft_support_sk": draw_shaft_support_sk, "shaft_support_shf": draw_shaft_support_shf}
LEGENDS: dict = {
    "shaft_support_sk": [("D", "диаметр вала (отверстия)", "D"), ("h", "высота оси над основанием", "h"),
                         ("W", "ширина основания", "W"), ("L", "толщина вдоль оси вала", "L"),
                         ("F", "полная высота", "F"), ("G", "высота подошвы основания", "G"),
                         ("P", "ширина корпуса", "P"), ("B", "расстояние между осями", "B"),
                         ("S", "диаметр крепёжных отверстий", "S"),
                         ("M", "резьба зажимного винта", "M")],
    "shaft_support_shf": [("D", "диаметр вала", "D"), ("W", "ширина фланца", "W"),
                          ("L", "длина вдоль вала", "L"), ("T", "толщина фланца", "T"),
                          ("F", "высота с приливом зажима", "F"), ("G", "диаметр ступицы", "G"),
                          ("B", "расстояние между осями", "B"), ("S", "диаметр отверстий", "S"),
                          ("M", "резьба зажимного винта", "M")],
}

# drawing импортируется после словарей: shapes и drawing подгружают модули форм друг из друга, и такой порядок
# не оставляет этот модуль без DRAWERS/LEGENDS в момент, когда drawing обходит EXTRA_MODULES.
from .drawing import (Circle, Drawing, HIDDEN, Line, _center_h, _center_v, _finish, _poly, dim_h, dim_v,  # noqa: E402
                      num)
