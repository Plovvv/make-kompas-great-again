"""Формы C07 (ролики и передачи СОБЕРИЗАВОД): дистанционная и резьбовая втулки, муфта на установочных винтах,
двойной V-ролик, пластина роликовой каретки.

Ось деталей вращения OY, верх в плоскости XOZ (y = 0), тело ниже. Пластина лежит в плоскости XOZ и выдавливается
симметрично. Все объёмы считаются точно по тем же ломаным, которые идут в КОМПАС (теорема Паппа); вырезы, пересекающие
цилиндры (паз под отвёртку, радиальные отверстия), считаются квадратурой.
"""

from __future__ import annotations

import math
from typing import Mapping

from . import profile_section as ps
from .shape_pulley_gt2 import _set_screw_hole_volume
from .shapes import Point, Shape, ShapeError, _need, _positive, _revolve_profile, internal_minor_diameter, revolved_volume

ARC_STEPS = 6          # отрезков на скругление кромки


# --- профиль кольца с фасками и скруглениями ----------------------------------------------------------------------------
def _ring_profile(ri: float, ro: float, length: float, co1: float = 0.0, co2: float = 0.0, ci1: float = 0.0,
                  ci2: float = 0.0, rf: float = 0.0) -> list[Point]:
    """Замкнутый профиль вращения (r, y) кольца: co/ci фаски наружных и внутренних кромок (1 верх, 2 низ),
    rf радиус скругления всех четырёх кромок (вместо фасок)."""
    if rf > 0:
        pts: list[Point] = []
        corners = ((ri, 0.0, 1, -1, 180, 90), (ro, 0.0, -1, -1, 90, 0), (ro, -length, -1, 1, 0, -90),
                   (ri, -length, 1, 1, 270, 180))
        for x, y, sx, sy, a0, a1 in corners:
            cx, cy = x + sx * rf, y + sy * rf
            for i in range(ARC_STEPS + 1):
                a = math.radians(a0 + (a1 - a0) * i / ARC_STEPS)
                pts.append((cx + rf * math.cos(a), cy + rf * math.sin(a)))
        return pts
    pts = [(ri, -ci1), (ri + ci1, 0.0), (ro - co1, 0.0), (ro, -co1), (ro, -length + co2), (ro - co2, -length),
           (ri + ci2, -length), (ri, -length + ci2)]
    out: list[Point] = []
    for p in pts:
        if not out or abs(out[-1][0] - p[0]) > 1e-9 or abs(out[-1][1] - p[1]) > 1e-9:
            out.append(p)
    return out


def _ring_points(d: Mapping[str, float]) -> list[Point]:
    return _ring_profile(d["d"] / 2.0, d["D"] / 2.0, d["L"], d.get("co1", 0.0), d.get("co2", 0.0),
                         d.get("ci1", 0.0), d.get("ci2", 0.0), d.get("rf", 0.0))


def _check_ring(d: Mapping[str, float], what: str) -> None:
    _need(d, ("d", "D", "L"), what)
    _positive(d, ("d", "D", "L"))
    wall = (d["D"] - d["d"]) / 2.0
    if wall <= 0:
        raise ShapeError("наружный диаметр D должен быть больше отверстия d")
    rf = d.get("rf", 0.0)
    for k in ("co1", "co2", "ci1", "ci2", "rf"):
        if d.get(k, 0.0) < 0:
            raise ShapeError(f"размер {k} не может быть отрицательным")
    if max(d.get("co1", 0.0), d.get("co2", 0.0), rf) + max(d.get("ci1", 0.0), d.get("ci2", 0.0), rf) >= wall:
        raise ShapeError("фаски или скругления не помещаются в стенку")
    if 2 * max(d.get("co1", 0.0), d.get("co2", 0.0), d.get("ci1", 0.0), d.get("ci2", 0.0), rf) >= d["L"]:
        raise ShapeError("фаски или скругления не помещаются по длине")


def _sleeve_check(d, length):
    _check_ring(d, "втулка")


def _sleeve_volume(d, length):
    return revolved_volume(_ring_points(d))


def _sleeve_build(part, d, length):
    _revolve_profile(part, _ring_points(d))


# --- резьбовая втулка с пазом под отвёртку ------------------------------------------------------------------------------
def _thread_profile(d: Mapping[str, float]) -> list[Point]:
    ri = internal_minor_diameter(d["d"], d["p"]) / 2.0
    return _ring_profile(ri, d["D"] / 2.0, d["L"], d.get("co", 0.0), d.get("co", 0.0), d.get("ci", 0.0), d.get("ci", 0.0))


def _strip_area(r: float, w: float) -> float:
    """Площадь круга радиуса r внутри полосы |x| <= w/2."""
    h = w / 2.0
    if h >= r:
        return math.pi * r * r
    return 2.0 * (h * math.sqrt(r * r - h * h) + r * r * math.asin(h / r))


def _radius_at(d: Mapping[str, float], depth: float) -> tuple[float, float]:
    """(внутренний, наружный) радиус тела на глубине depth от верхнего торца."""
    ri = internal_minor_diameter(d["d"], d["p"]) / 2.0
    ro = d["D"] / 2.0
    co, ci = d.get("co", 0.0), d.get("ci", 0.0)
    from_end = min(depth, d["L"] - depth)
    return ri + max(0.0, ci - from_end), ro - max(0.0, co - from_end)


def _slot_volume(d: Mapping[str, float]) -> float:
    """Объём, убранный пазом шириной sw и глубиной sd у верхнего торца (по Симпсону на участках без изломов)."""
    sw, sd = d["sw"], d["sd"]
    cuts = sorted({0.0, sd, *[x for x in (d.get("co", 0.0), d.get("ci", 0.0)) if 0.0 < x < sd]})

    def area(z):
        ri, ro = _radius_at(d, z)
        return _strip_area(ro, sw) - _strip_area(ri, sw)

    total = 0.0
    for a, b in zip(cuts, cuts[1:]):
        n = 64
        h = (b - a) / n
        total += h / 3.0 * sum((1 if i in (0, n) else 4 if i % 2 else 2) * area(a + i * h) for i in range(n + 1))
    return total


def _bushing_check(d, length):
    _need(d, ("d", "p", "D", "P", "L", "sw", "sd"), "резьбовая втулка")
    _positive(d, ("d", "p", "D", "P", "L", "sw", "sd"))
    if d["d"] >= d["D"] - 0.5:
        raise ShapeError("внутренняя резьба должна быть меньше наружной")
    if d["sd"] >= d["L"] - d.get("co", 0.0):
        raise ShapeError("паз под отвёртку длиннее втулки")
    if d["sw"] >= d["d"]:
        raise ShapeError("паз под отвёртку шире отверстия")
    _check_ring({"d": internal_minor_diameter(d["d"], d["p"]), "D": d["D"], "L": d["L"], "co1": d.get("co", 0.0),
                 "co2": d.get("co", 0.0), "ci1": d.get("ci", 0.0), "ci2": d.get("ci", 0.0)}, "резьбовая втулка")


def _bushing_volume(d, length):
    return revolved_volume(_thread_profile(d)) - _slot_volume(d)


def _bushing_build(part, d, length):
    _revolve_profile(part, _thread_profile(d))
    big = d["D"]
    with part.sketch("XOZ") as slot:
        slot.rect(-d["sw"] / 2.0, -big, d["sw"], 2.0 * big)
    part.cut_extrude(slot, d["sd"], direction="reverse")
    part.thread(d["D"] / 2.0)
    part.thread(internal_minor_diameter(d["d"], d["p"]) / 2.0)


# --- муфта на установочных винтах (жёсткая и спиральная) ----------------------------------------------------------------
def _screw_radius(m: float) -> float:
    pitch = {2.5: 0.45, 3.0: 0.5, 4.0: 0.7, 5.0: 0.8}.get(m, m * 0.17)
    return internal_minor_diameter(m, pitch) / 2.0


def _coupling_profile(d) -> list[Point]:
    R, a, b, L = d["D"] / 2.0, d["d1"] / 2.0, d["d2"] / 2.0, d["L"]
    pts: list[Point] = [(a, 0.0), (R, 0.0), (R, -L), (b, -L)]
    if a != b:
        pts += [(b, -L / 2.0), (a, -L / 2.0)]
    return pts


def _slits(d):
    """Поперечные полупрорези гибкого участка: (нижняя y, ширина, сторона), чередуются."""
    n = int(d.get("slits", 0))
    if not n:
        return
    free = d["L"] - 2.0 * d["hub"]
    step = free / (2 * n + 1)
    for k in range(n):
        yield -d["hub"] - (2 * k + 2) * step, step, 1 if k % 2 == 0 else -1


def _coupling_check(d, length):
    _need(d, ("D", "L", "d1", "d2"), "муфта")
    _positive(d, ("D", "L", "d1", "d2"))
    if not d["d1"] <= d["d2"] < d["D"] - 2.0:
        raise ShapeError("посадочные диаметры: d1 <= d2, стенка не меньше 1 мм")
    if d.get("slits", 0):
        if not 0 < 2 * d.get("hub", 0.0) < d["L"]:
            raise ShapeError("у гибкой муфты нужна длина ступицы hub меньше половины длины")
    if d.get("m", 0.0) > 0:
        r = _screw_radius(d["m"])
        if not r + 0.3 < d.get("e", 0.0) < d["L"] / 2.0 - r - 0.3:
            raise ShapeError("установочный винт не помещается по длине (размер e)")
        if d.get("slits", 0) and d["e"] + r >= d["hub"]:
            raise ShapeError("установочный винт заходит на прорези")
        if d["m"] >= d["D"] / 2.0:
            raise ShapeError("установочный винт слишком велик")


def _coupling_volume(d, length):
    R = d["D"] / 2.0
    volume = revolved_volume(_coupling_profile(d))
    for y, width, _sign in _slits(d):                  # прорезь лежит в середине длины, отверстие там d1 или d2
        mid = y + width / 2.0
        r = d["d1"] / 2.0 if (d["d1"] == d["d2"] or mid > -d["L"] / 2.0) else d["d2"] / 2.0
        if d["d1"] != d["d2"] and y < -d["L"] / 2.0 < y + width:      # прорезь через ступень отверстия
            upper = y + width + d["L"] / 2.0
            volume -= math.pi * (R * R - (d["d1"] / 2.0) ** 2) / 2.0 * upper
            volume -= math.pi * (R * R - (d["d2"] / 2.0) ** 2) / 2.0 * (width - upper)
            continue
        volume -= math.pi * (R * R - r * r) / 2.0 * width
    if d.get("m", 0.0) > 0:
        a = _screw_radius(d["m"])
        for bore in (d["d1"], d["d2"]):
            volume -= 2.0 * _set_screw_hole_volume(a, bore / 2.0, R)      # два винта под 90° на каждом конце
    return volume


def _coupling_build(part, d, length):
    D, L = d["D"], d["L"]
    _revolve_profile(part, _coupling_profile(d))
    if d.get("slits", 0):
        with part.sketch("XOY") as cuts:
            for y, width, sign in _slits(d):
                cuts.rect(0.0 if sign > 0 else -D, y, D, width)
        part.cut_extrude(cuts, direction="both")
    if d.get("m", 0.0) > 0:
        a = _screw_radius(d["m"])
        for y in (-d["e"], -L + d["e"]):
            with part.sketch("YOZ") as sk:             # ось вдоль X; эскиз: x это -Z, y это -Y
                sk.circle(0.0, -y, a)
            part.cut_extrude(sk, D / 2.0, direction="normal")
            with part.sketch("XOY") as sk:             # ось вдоль Z
                sk.circle(0.0, y, a)
            part.cut_extrude(sk, D / 2.0, direction="normal")


# --- двойной V-ролик ----------------------------------------------------------------------------------------------------
def _double_points(d) -> list[Point]:
    """Два гребня V с фасками c по краям, посадки подшипников db с двух сторон и перемычка dw толщиной t посередине."""
    R, W, c, rb, rw, t = d["D"] / 2.0, d["W"], d["c"], d["db"] / 2.0, d["dw"] / 2.0, d["t"]
    valley = R - (W / 2.0 - c)
    seat = (W - t) / 2.0
    return [(rb, 0.0), (R - c, 0.0), (R, -c), (valley, -W / 2.0), (R, -W + c), (R - c, -W), (rb, -W),
            (rb, -W + seat), (rw, -W + seat), (rw, -seat), (rb, -seat)]


def _double_check(d, length):
    _need(d, ("D", "W", "c", "db", "dw", "t"), "двойной ролик")
    _positive(d, ("D", "W", "c", "db", "dw", "t"))
    if not d["dw"] < d["db"] < d["D"] - 2 * d["c"]:
        raise ShapeError("посадка подшипника db должна быть между перемычкой dw и наружным краем")
    if not (d["c"] < d["W"] / 2.0 and d["t"] < d["W"]):
        raise ShapeError("фаска или перемычка не помещаются по ширине")
    if d["D"] / 2.0 - (d["W"] / 2.0 - d["c"]) <= d["db"] / 2.0:
        raise ShapeError("впадина между гребнями доходит до посадки подшипника")


def _double_volume(d, length):
    return revolved_volume(_double_points(d))


def _double_build(part, d, length):
    _revolve_profile(part, _double_points(d))


# --- пластина роликовой каретки: скруглённый прямоугольник, отверстия разных диаметров и овальные пазы ------------------
def _indexed(d, prefix: str, keys: tuple[str, ...]):
    k = 1
    while f"{prefix}{k}x" in d:
        yield tuple(d[f"{prefix}{k}{key}"] for key in keys)
        k += 1


def _plate(d) -> ps.Section:
    outer = ps.rounded_rect(0.0, 0.0, d["a"], d["b"], d.get("rc", 0.0))
    voids: list = [ps.Circle(x, y, dia / 2.0) for x, y, dia in _indexed(d, "h", ("x", "y", "d"))]
    voids += [ps.rounded_rect(x, y, w, h, min(w, h) / 2.0) for x, y, w, h in _indexed(d, "s", ("x", "y", "w", "h"))]
    return ps.Section(outer, tuple(voids))


def _plate_check(d, length):
    _need(d, ("a", "b", "t"), "пластина роликов")
    _positive(d, ("a", "b", "t"))
    if "h1x" not in d:
        raise ShapeError("в пластине нет отверстий (h1x, h1y, h1d)")
    sec = _plate(d)
    bad = ps.void_conflicts(sec)
    if bad:
        raise ShapeError(f"отверстие {bad[0][0] + 1} выходит за край или пересекает соседнее")


def _plate_volume(d, length):
    return _plate(d).area() * d["t"]


def _plate_build(part, d, length):
    with part.sketch("XOZ") as sk:
        ps.draw(sk, _plate(d))
    part.extrude(sk, d["t"], direction="middle")


# --- чертежи ------------------------------------------------------------------------------------------------------------
def _axial(points: list[Point], D: float, L: float, labels: list[str]):
    """Разрез по оси (обе половины), диаметр D сверху и длина слева; labels: подписи (диаметр, длина)."""
    from .drawing import Poly, _center_v, _finish, dim_h, dim_v

    gap = 0.18 * max(D, L)
    text = gap * 0.3
    prims: list = [Poly(tuple(points), "#C4C7CB"), Poly(tuple((-x, y) for x, y in points), "#C4C7CB")]
    _center_v(prims, 0.0, gap * 0.4, -L - gap * 0.4)
    dim_h(prims, -D / 2.0, D / 2.0, 0.0, gap, labels[0], text)
    dim_v(prims, -L, 0.0, -D / 2.0, -D / 2.0 - gap, labels[1], text)
    return prims, (-D / 2.0 - gap * 3.0, -L - gap * 1.6, D / 2.0 + gap * 3.0, gap * 1.8), gap, text, _finish


def draw_sleeve(d, length=None):
    from .drawing import dim_h, num

    prims, region, gap, text, finish = _axial(_ring_points(d), d["D"], d["L"], [f"D {num(d['D'])}", f"L {num(d['L'])}"])
    dim_h(prims, -d["d"] / 2.0, d["d"] / 2.0, -d["L"], -d["L"] - gap, f"d {num(d['d'])}", text)
    return finish(prims, [region], (("Разрез", "по оси"),))


def draw_bushing(d, length=None):
    from .drawing import HIDDEN, Line, dim_h, dim_v, num

    prims, region, gap, text, finish = _axial(_thread_profile(d), d["D"], d["L"], [f"M{num(d['D'])}", f"L {num(d['L'])}"])
    half, sd = d["sw"] / 2.0, d["sd"]
    prims += [Line(-half, 0.0, -half, -sd, HIDDEN), Line(half, 0.0, half, -sd, HIDDEN), Line(-half, -sd, half, -sd, HIDDEN)]
    dim_h(prims, -d["d"] / 2.0, d["d"] / 2.0, -d["L"], -d["L"] - gap, f"M{num(d['d'])}", text)
    dim_v(prims, -sd, 0.0, d["D"] / 2.0, d["D"] / 2.0 + gap, f"t {num(sd)}", text)
    return finish(prims, [region], (("Разрез", "по оси"),))


def beam_outline(R: float, L: float, slits) -> list[Point]:
    """Контур муфты сбоку: цилиндр с поперечными прорезями до оси, поочерёдно справа и слева."""
    cuts = sorted(slits, key=lambda s: -s[0])
    right = [(R, 0.0)]
    for y, width, sign in cuts:
        if sign > 0:
            right += [(R, y + width), (0.0, y + width), (0.0, y), (R, y)]
    right.append((R, -L))
    left = [(-R, -L)]
    for y, width, sign in reversed(cuts):
        if sign < 0:
            left += [(-R, y), (0.0, y), (0.0, y + width), (-R, y + width)]
    left.append((-R, 0.0))
    return right + left


def draw_coupling(d, length=None):
    """Вид снаружи и с торца: в разрезе муфта распадалась на отдельные прямоугольники."""
    from .drawing import Circle, HIDDEN, Line, Poly, _center_h, _center_v, _finish, dim_h, dim_v, num

    bores = f"d1 {num(d['d1'])} / d2 {num(d['d2'])}"
    D, L = d["D"], d["L"]
    R = D / 2.0
    screws = (-d["e"], -L + d["e"]) if d.get("m", 0.0) > 0 else ()
    gap = 0.18 * max(D, L)
    text = gap * 0.3
    prims = [Poly(tuple(beam_outline(R, L, _slits(d))), "#D6D8DB")]
    step = -L / 2.0
    for side in (-1, 1):
        for bore, y0, y1 in ((d["d1"], 0.0, step), (d["d2"], step, -L)):
            prims.append(Line(side * bore / 2.0, y0, side * bore / 2.0, y1, HIDDEN))
    prims += [Circle(0.0, y, _screw_radius(d["m"])) for y in screws]
    _center_v(prims, 0.0, gap * 0.4, -L - gap * 0.4)
    dim_h(prims, -R, R, 0.0, gap, f"D {num(D)}", text)
    dim_v(prims, -L, 0.0, -R, -R - gap, f"L {num(L)}", text)
    dim_h(prims, -d["d1"] / 2.0, d["d1"] / 2.0, -L, -L - gap, bores, text)
    side_view = (-R - gap * 2.0, -L - gap * 1.6, R + gap, gap * 1.8)
    cx, cy = side_view[2] + R + gap, -L / 2.0
    prims += [Circle(cx, cy, R), Circle(cx, cy, d["d1"] / 2.0)]
    if screws:                                             # два установочных винта под 90°
        a = _screw_radius(d["m"])
        for off in (-a, a):
            prims.append(Line(cx + off, cy + d["d1"] / 2.0, cx + off, cy + R, HIDDEN))
            prims.append(Line(cx + d["d1"] / 2.0, cy + off, cx + R, cy + off, HIDDEN))
    _center_h(prims, cx - R - gap * 0.3, cx + R + gap * 0.3, cy)
    _center_v(prims, cx, cy - R - gap * 0.3, cy + R + gap * 0.3)
    end_view = (cx - R - gap * 0.6, cy - R - gap * 0.6, cx + R + gap * 0.6, cy + R + gap * 0.6)
    caption = "С торца: два винта под 90°" if screws else "С торца"
    return _finish(prims, [side_view, end_view], (("Вид сбоку", "слева"), (caption, "справа")))


def draw_double(d, length=None):
    from .drawing import dim_h, num

    prims, region, gap, text, finish = _axial(_double_points(d), d["D"], d["W"], [f"D {num(d['D'])}", f"W {num(d['W'])}"])
    dim_h(prims, -d["db"] / 2.0, d["db"] / 2.0, -d["W"], -d["W"] - gap, f"{num(d['db'])}", text)
    return finish(prims, [region], (("Разрез", "по оси"),))


def draw_roller_plate(d, length=None):
    from .drawing import Poly, THIN, _finish, dim_h, dim_v, num

    sec = _plate(d)
    a, b = d["a"], d["b"]
    gap = 0.14 * max(a, b)
    text = gap * 0.3
    prims: list = [Poly(tuple(ps.path_points(sec.outer, 12)), "#C4C7CB")]
    for v in sec.voids:
        if isinstance(v, ps.Circle):
            pts = [(v.cx + v.r * math.cos(k * math.pi / 18), v.cy + v.r * math.sin(k * math.pi / 18)) for k in range(36)]
        else:
            pts = ps.path_points(v, 12)
        prims.append(Poly(tuple(pts), "#FFFFFF", True, THIN))
    dim_h(prims, -a / 2.0, a / 2.0, b / 2.0, b / 2.0 + gap, num(a), text)
    dim_v(prims, -b / 2.0, b / 2.0, -a / 2.0, -a / 2.0 - gap, num(b), text)
    region = (-a / 2.0 - gap * 2.4, -b / 2.0 - gap * 0.6, a / 2.0 + gap, b / 2.0 + gap * 1.9)
    return _finish(prims, [region], (("Вид на пластину", f"толщина {num(d['t'])}"),))


SHAPES: dict[str, Shape] = {
    "sleeve": Shape("sleeve", "Втулка дистанционная", ("d", "D", "L"), False, "", _sleeve_check, _sleeve_volume, _sleeve_build),
    "thread_bushing": Shape("thread_bushing", "Втулка резьбовая с пазом под отвёртку", ("d", "p", "D", "P", "L", "sw", "sd"),
                            False, "internal", _bushing_check, _bushing_volume, _bushing_build, volume_tol=2e-3),
    "coupling_setscrew": Shape("coupling_setscrew", "Муфта на установочных винтах", ("D", "L", "d1", "d2"), False, "",
                               _coupling_check, _coupling_volume, _coupling_build, volume_tol=2e-3),
    "roller_double": Shape("roller_double", "Двойной V-ролик под два подшипника", ("D", "W", "c", "db", "dw", "t"), False, "",
                           _double_check, _double_volume, _double_build),
    "roller_plate": Shape("roller_plate", "Пластина роликовой каретки", ("a", "b", "t"), False, "", _plate_check,
                          _plate_volume, _plate_build),
}

DRAWERS: dict = {"sleeve": draw_sleeve, "thread_bushing": draw_bushing, "coupling_setscrew": draw_coupling,
                 "roller_double": draw_double, "roller_plate": draw_roller_plate}

LEGENDS: dict[str, list[tuple[str, str, str]]] = {
    "sleeve": [("d", "диаметр отверстия", "d"), ("D", "наружный диаметр", "D"), ("L", "длина", "L")],
    "thread_bushing": [("D", "наружная резьба", "D"), ("d", "внутренняя резьба", "d"), ("L", "длина", "L"),
                       ("s", "ширина паза под отвёртку", "sw"), ("t", "глубина паза", "sd")],
    "coupling_setscrew": [("D", "диаметр корпуса", "D"), ("L", "длина", "L"), ("d1", "первая посадка", "d1"),
                          ("d2", "вторая посадка", "d2"), ("M", "установочный винт", "m")],
    "roller_double": [("D", "наружный диаметр", "D"), ("W", "ширина", "W"), ("c", "фаска гребней", "c"),
                      ("db", "посадка подшипника", "db"), ("dw", "отверстие перемычки", "dw"), ("t", "толщина перемычки", "t")],
    "roller_plate": [("a", "ширина", "a"), ("b", "высота", "b"), ("t", "толщина", "t")],
}
