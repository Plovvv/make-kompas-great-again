"""Форма C07: шарнирная опора A954 СОБЕРИЗАВОД с полым куполом и шестью рёбрами снизу, по модели STEP.

Ось опоры OY, низ в плоскости XOZ (y = 0). Купол тело вращения с кольцевой полостью снизу и центральной бобышкой, в
полости шесть радиальных рёбер (одно выдавливание и круговой массив), выше шар шарнира, шестигранник под ключ 17,2 с
расточкой сверху и стержень M10. Все контуры и размеры сняты с модели, поэтому менять отдельные размеры нельзя.

Упрощения: шарнир не подвижен, зазор между шаром и гнездом заполнен, выступы шара над низом граней шестигранника и
его фаски не моделируются.
"""

from __future__ import annotations

import math

from .shape_swivel_hex import _angles
from .shapes import Shape, ShapeError, _need, _positive, _revolve_profile, hexagon_area, revolved_volume

NAMES = ("F", "H", "L", "d", "P", "s")
F, H, L, D_THREAD, HEX = 48.96, 20.0, 77.0, 10.0, 17.2
BOSS_R, BOSS_H = 5.3, 3.04                  # центральная бобышка в полости
BALL_Y, CORE_R, WALL_R, DOME_R, AXIS_R = 16.0, 14.0, 19.67, 22.67, 1.83     # шар, стенки полости и купола
CAVITY_TOP = 15.46
HEX_Y0, HEX_Y1 = 22.74, 33.2                # низ и верх шестигранника
BORE = (6.5, 23.2)                          # расточка сверху: радиус и дно
RIBS, RIB_T, RIB_IN, RIB_CORE, RIB_WALL = 6, 2.0, 5.0, 13.9, 19.87          # рёбра заходят в стенки для слияния

# Масса КОМПАС v25 на этой детали меньше расчётной на 1,22e-3 (29.12.2026). По стадиям построения: тело вращения,
# шестигранник и расточка совпадают до 1e-6, всё расхождение появляется на рёбрах (ребро добавляет 272,4 мм³ вместо
# 277,18). Расчёт ребра подтверждён отдельным численным интегрированием тех же эскизов (277,1814), CalculationMethod
# 0-3 даёт одно и то же. Вероятная, но не доказанная причина: КОМПАС приближённо считает линию пересечения грани ребра с
# тором купола. Допуск 1,5e-3 всё ещё ловит пропавшее ребро (1,1 %) и массив, свёрнутый в сектор (1,78e-3).
VOLUME_TOL = 1.5e-3


def _meet(core: float, wall: float) -> tuple[float, float]:
    """Точка (r, y), где дуга шара радиуса core встречает дугу стенки радиуса wall."""
    lo, hi = 8.0, wall
    for _ in range(80):
        y = (lo + hi) / 2.0
        r = AXIS_R + math.sqrt(wall * wall - y * y)
        if r * r + (y - BALL_Y) ** 2 > core * core:
            lo = y
        else:
            hi = y
    return AXIS_R + math.sqrt(wall * wall - lo * lo), lo


def _outline():
    """Контур тела вращения против часовой стрелки: отрезки и дуги (как в shape_swivel_hex)."""
    foot = (BOSS_R, BALL_Y - math.sqrt(CORE_R ** 2 - BOSS_R ** 2))
    apex = _meet(CORE_R, WALL_R)
    rim = (AXIS_R + WALL_R, 0.0)
    flat = 23.48
    low = (flat + math.sin(math.acos(1.0 - 0.05 / 1.0)), 1.05)
    top_r = AXIS_R + math.sqrt(DOME_R ** 2 - H ** 2)
    ball_low = (math.sqrt(12.0 ** 2 - (H - BALL_Y) ** 2), H)
    ball_high = (math.sqrt(12.0 ** 2 - (HEX_Y0 - BALL_Y) ** 2), HEX_Y0)
    dome_turn = math.atan2(low[1], low[0] - AXIS_R)
    low = (AXIS_R + DOME_R * math.cos(dome_turn), DOME_R * math.sin(dome_turn))
    fillet_r = math.hypot(low[0] - flat, low[1] - 1.0)
    base = (flat, 1.0 - fillet_r)
    r = D_THREAD / 2.0
    return [
        ("line", (0.0, 0.0), (BOSS_R, 0.0)), ("line", (BOSS_R, 0.0), foot),
        ("arc", foot, apex, (0.0, BALL_Y), True), ("arc", apex, rim, (AXIS_R, 0.0), False),
        ("line", rim, base), ("arc", base, low, (flat, 1.0), True), ("arc", low, (top_r, H), (AXIS_R, 0.0), True),
        ("line", (top_r, H), ball_low), ("arc", ball_low, ball_high, (0.0, BALL_Y), True),
        ("line", ball_high, (r, HEX_Y0)), ("line", (r, HEX_Y0), (r, L - 1.0)), ("line", (r, L - 1.0), (r - 1.0, L)),
        ("line", (r - 1.0, L), (0.0, L)), ("line", (0.0, L), (0.0, 0.0)),
    ]


def _rib():
    """Сечение одного ребра в плоскости (r, y)."""
    apex = _meet(RIB_CORE, RIB_WALL)
    foot = (RIB_IN, BALL_Y - math.sqrt(RIB_CORE ** 2 - RIB_IN ** 2))
    rim = (AXIS_R + RIB_WALL, 0.0)
    return [("line", (RIB_IN, 0.0), rim), ("arc", rim, apex, (AXIS_R, 0.0), True),
            ("arc", apex, foot, (0.0, BALL_Y), False), ("line", foot, (RIB_IN, 0.0))]


def _points(steps: int = 400):
    """Контур тела вращения ломаной: для объёма и чертежа."""
    out = []
    for seg in _outline():
        out.append(seg[1])
        if seg[0] != "arc":
            continue
        _, a, _b, c, ccw = seg
        start, end = _angles(seg)
        sweep = math.radians((end - start) % 360.0) * (1.0 if ccw else -1.0)
        a0 = math.atan2(a[1] - c[1], a[0] - c[0])
        rad = math.hypot(a[0] - c[0], a[1] - c[1])
        out += [(c[0] + rad * math.cos(a0 + sweep * i / steps), c[1] + rad * math.sin(a0 + sweep * i / steps))
                for i in range(1, steps)]
    return out


def _slab(radius: float) -> float:
    """Площадь полосы |z| <= RIB_T/2, x > 0, внутри окружности радиуса radius."""
    h = RIB_T / 2.0
    return h * math.sqrt(radius * radius - h * h) + radius * radius * math.asin(h / radius)


def _ribs_volume(steps: int = 2000) -> float:
    """Объём, который рёбра добавляют в полость (Симпсон по высоте, порознь ниже и выше бобышки)."""
    foot = BALL_Y - math.sqrt(CORE_R ** 2 - BOSS_R ** 2)
    top = _meet(CORE_R, WALL_R)[1]

    def section(y: float) -> float:
        outer = AXIS_R + math.sqrt(WALL_R ** 2 - y * y)
        inner = BOSS_R if y < foot else math.sqrt(CORE_R ** 2 - (BALL_Y - y) ** 2)
        return _slab(outer) - _slab(inner)

    total = 0.0
    for a, b in ((0.0, foot - 1e-12), (foot + 1e-12, top)):
        step = (b - a) / steps
        total += (section(a) + section(b) + sum((4 if i % 2 else 2) * section(a + i * step)
                                                for i in range(1, steps))) * step / 3.0
    return RIBS * total


def check(dims, length):
    _need(dims, NAMES, "опора A954")
    _positive(dims, NAMES)
    for key, value in (("F", F), ("H", H), ("L", L), ("d", D_THREAD), ("s", HEX)):
        if abs(dims[key] - value) > 1e-6:
            raise ShapeError(f"опора A954 строится по модели производителя: размер {key} должен быть {value:g}")


def volume(dims, length):
    r = D_THREAD / 2.0
    nut = (hexagon_area(HEX) - math.pi * r * r) * (HEX_Y1 - HEX_Y0)
    bore = math.pi * (BORE[0] ** 2 - r * r) * (HEX_Y1 - BORE[1])
    return revolved_volume(_points()) + nut - bore + _ribs_volume()


def _draw_segments(sk, segs):
    for seg in segs:
        if seg[0] == "line":
            sk.line(*seg[1], *seg[2])
        else:
            c = seg[3]
            sk.arc(c[0], c[1], math.hypot(seg[1][0] - c[0], seg[1][1] - c[1]), *_angles(seg))


def build(part, dims, length):
    with part.sketch("XOY") as sk:
        _draw_segments(sk, _outline())
    part.revolve(sk, axis="OY")
    with part.sketch("XOY") as rib:
        _draw_segments(rib, _rib())
    first = part.extrude(rib, RIB_T, direction="middle")
    part.pattern_circular([first], RIBS, axis="OY")
    with part.sketch("XOZ", offset=HEX_Y0) as nut:
        nut.regular_polygon(6, across_flats=HEX)
    part.extrude(nut, HEX_Y1 - HEX_Y0)
    r = D_THREAD / 2.0
    _revolve_profile(part, [(r, BORE[1]), (BORE[0], BORE[1]), (BORE[0], HEX_Y1), (r, HEX_Y1)], cut=True)
    part.thread(r)


def draw(dims, length=None):
    """Вид сбоку и вид снизу (видны рёбра)."""
    from .drawing import Circle, Poly, THIN, _center_h, _center_v, _finish, _poly, dim_h, dim_v, num
    pts = _points(24)
    gap = 0.14 * L
    text = gap * 0.28
    body = pts[1:-1]
    prims: list = [Poly(tuple(body + [(-x, y) for x, y in reversed(body)]), "#C4C7CB")]
    half = HEX / math.sqrt(3.0)
    prims += _poly([(-half, HEX_Y0), (half, HEX_Y0), (half, HEX_Y1), (-half, HEX_Y1)])
    _center_v(prims, 0.0, L + gap * 0.4, -gap * 0.4)
    dim_h(prims, -F / 2.0, F / 2.0, 0.0, -gap, f"F {num(F)}", text)
    dim_v(prims, 0.0, L, F / 2.0, F / 2.0 + gap, f"L {num(L)}", text)
    dim_v(prims, 0.0, H, -F / 2.0, -F / 2.0 - gap, f"H {num(H)}", text)
    dim_h(prims, -D_THREAD / 2.0, D_THREAD / 2.0, L, L + gap, f"M{num(D_THREAD)}", text)
    side = (-F / 2.0 - gap * 1.8, -gap * 1.8, F / 2.0 + gap * 1.8, L + gap * 1.8)
    cx, cy = side[2] + gap * 0.8 + F / 2.0, L / 2.0
    wall = AXIS_R + WALL_R
    prims += [Circle(cx, cy, F / 2.0), Circle(cx, cy, wall), Circle(cx, cy, BOSS_R)]
    for i in range(RIBS):
        a = math.radians(360.0 / RIBS * i)
        ex, ey, nx, ny = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)
        for side_sign in (1.0, -1.0):
            z = side_sign * RIB_T / 2.0
            x0, x1 = math.sqrt(BOSS_R ** 2 - z * z), math.sqrt(wall ** 2 - z * z)
            p = (cx + ex * x0 + nx * z, cy + ey * x0 + ny * z)
            q = (cx + ex * x1 + nx * z, cy + ey * x1 + ny * z)
            prims += _poly([p, q, p])
    _center_h(prims, cx - F / 2.0 - gap * 0.4, cx + F / 2.0 + gap * 0.4, cy)
    _center_v(prims, cx, cy - F / 2.0 - gap * 0.4, cy + F / 2.0 + gap * 0.4)
    below = (cx - F / 2.0 - gap * 0.6, cy - F / 2.0 - gap * 0.6, cx + F / 2.0 + gap * 0.6, cy + F / 2.0 + gap * 0.6)
    return _finish(prims, [side, below], (("Вид сбоку", "слева"), ("Вид снизу", "справа")))


SHAPES = {"swivel_ribbed": Shape("swivel_ribbed", "Шарнирная опора с рёбрами под куполом", NAMES, False, "external",
                                 check, volume, build, volume_tol=VOLUME_TOL)}
DRAWERS = {"swivel_ribbed": draw}
LEGENDS = {"swivel_ribbed": [("d", "резьба стержня", "d"), ("F", "диаметр основания", "F"),
                             ("H", "высота купола", "H"), ("L", "полная высота", "L"), ("s", "размер под ключ", "s")]}
