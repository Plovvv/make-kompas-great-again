"""Форма C07: дверная ручка из алюминиевой трубы с двумя кронштейнами по чертежам СОБЕРИЗАВОД (A344, A308, A309).

Кронштейн: боковой профиль со скосом, шириной W, в его втулку входит труба Dt (стенка до dt). Расстояние между
отверстиями C. В лапе отверстие d до уровня seat и колодец D над ним. Начало координат: уровень опоры головки
винта; крепёжная плоскость y = -seat. Упрощения: конусность боков и внутренние полости кронштейна не моделируются.
Остальные размеры кронштейна сняты с чертежа по масштабу.
"""

from __future__ import annotations

import math

from .shapes import Point, Shape, ShapeError, _need, _positive

NAMES = ("C", "W", "Dt", "dt", "H", "ha", "d", "D", "seat", "foot", "toe", "knee", "sock", "under", "inner")


def _a(dims) -> float:
    """Половина открытой длины трубы: внутренний торец втулки кронштейна."""
    return dims["C"] / 2.0 - dims["sock"]


def _bracket(dims) -> list[Point]:
    """Правый кронштейн в плоскости XOY против часовой стрелки (высоты от крепёжной плоскости минус seat)."""
    h, x0 = dims["C"] / 2.0, _a(dims)
    out, foot = h + dims["foot"], h - dims["inner"]
    up = lambda v: v - dims["seat"]
    return [(foot, up(0)), (out, up(0)), (out, up(dims["toe"])), (h - dims["knee"], up(dims["H"])),
            (x0, up(dims["H"])), (x0, up(dims["under"])), (h - dims["inner"] - 7.6, up(dims["under"])),
            (foot, up(dims["toe"]))]


def _area(points) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2.0


def _slope_height(dims) -> float:
    """Высота скоса над осью отверстия (от крепёжной плоскости)."""
    run = dims["foot"] + dims["knee"]
    return dims["toe"] + dims["foot"] * (dims["H"] - dims["toe"]) / run


def _check(dims, length):
    _need(dims, NAMES, "ручка из трубы")
    _positive(dims, NAMES)
    r = dims["D"] / 2.0
    if not dims["d"] < dims["D"] < dims["W"] or not dims["dt"] < dims["Dt"] < dims["W"]:
        raise ShapeError("отверстия и труба должны быть уже кронштейна")
    if not dims["seat"] < dims["toe"] < dims["H"] or not dims["under"] < dims["ha"] - dims["Dt"] / 2.0:
        raise ShapeError("высоты кронштейна идут не по порядку")
    if dims["ha"] + dims["Dt"] / 2.0 >= dims["H"] or _a(dims) <= 0:
        raise ShapeError("труба не помещается во втулке")
    if r >= dims["knee"] or r >= dims["foot"] or r >= dims["inner"]:
        raise ShapeError("колодец под винт выходит за скос или лапу кронштейна")


def _volume(dims, length):
    tube = math.pi / 4.0 * (dims["Dt"] ** 2 - dims["dt"] ** 2) * 2.0 * _a(dims)
    holes = math.pi / 4.0 * (dims["d"] ** 2 * dims["seat"] + dims["D"] ** 2 * (_slope_height(dims) - dims["seat"]))
    return 2.0 * (_area(_bracket(dims)) * dims["W"] - holes) + tube


def _build(part, dims, length):
    x0, h = _a(dims), dims["C"] / 2.0
    with part.sketch("XOY") as sides:
        sides.polyline(_bracket(dims))
        sides.polyline([(-x, y) for x, y in _bracket(dims)])
    part.extrude(sides, dims["W"], direction="middle")
    with part.sketch("YOZ") as tube:                          # x эскиза это -Z, y это -Y
        tube.circle(0.0, -(dims["ha"] - dims["seat"]), dims["Dt"] / 2.0)
        tube.circle(0.0, -(dims["ha"] - dims["seat"]), dims["dt"] / 2.0)
    part.extrude(tube, 2.0 * x0, direction="middle")
    with part.sketch("XOZ") as holes:
        holes.circle(-h, 0, dims["d"] / 2.0)
        holes.circle(h, 0, dims["d"] / 2.0)
    part.cut_extrude(holes, direction="reverse")
    with part.sketch("XOZ") as wells:
        wells.circle(-h, 0, dims["D"] / 2.0)
        wells.circle(h, 0, dims["D"] / 2.0)
    part.cut_extrude(wells, direction="normal")


def draw_handle_tube(dims, length=None) -> Drawing:
    """Вид спереди и вид сверху."""
    h, x0, H, ha, W = dims["C"] / 2.0, _a(dims), dims["H"], dims["ha"], dims["W"]
    L = dims["C"] + 2 * dims["foot"]
    gap, text = 0.25 * H, 0.03 * L
    prims: list = []
    right = [(x, y + dims["seat"]) for x, y in _bracket(dims)]
    for sign in (1, -1):
        prims += _poly([(sign * x, y) for x, y in right])
        _center_v(prims, sign * h, -gap * 0.3, H + gap * 0.3)
    for y in (ha - dims["Dt"] / 2, ha + dims["Dt"] / 2):
        prims.append(Line(-x0, y, x0, y, OUTLINE))
    dim_h(prims, -h, h, 0, -gap, f"C {num(dims['C'])}", text)
    dim_h(prims, -L / 2, L / 2, H, H + gap, f"L {num(L)}", text)
    dim_v(prims, 0, H, -L / 2, -L / 2 - gap, f"H {num(H)}", text)
    cy = -gap * 2.4 - W / 2
    for sign in (1, -1):
        prims += _rect(min(sign * x0, sign * L / 2), cy - W / 2, max(sign * x0, sign * L / 2), cy + W / 2)
        prims += [Circle(sign * h, cy, dims["D"] / 2.0, OUTLINE), Circle(sign * h, cy, dims["d"] / 2.0, OUTLINE)]
    prims += _rect(-x0, cy - dims["Dt"] / 2, x0, cy + dims["Dt"] / 2)
    dim_v(prims, cy - W / 2, cy + W / 2, L / 2, L / 2 + gap, f"W {num(W)}", text)
    region = (-L / 2 - gap * 2.0, cy - W / 2 - gap * 0.6, L / 2 + gap * 2.0, H + gap * 1.8)
    return _finish(prims, [region], (("Вид спереди и сверху", "труба Ø" + num(dims["Dt"])),))


SHAPES: dict = {
    # Допуск 2e-3: массу на эллиптических кромках колодцев (скос) КОМПАС считает неточно; труба и кронштейны по
    # отдельности на живом v25 сходятся точно, расхождение до 1,4e-3 появляется только на этих кромках.
    "handle_tube": Shape("handle_tube", "Ручка из трубы на кронштейнах", NAMES, False, "", _check, _volume, _build,
                         volume_tol=2e-3),
}
DRAWERS: dict = {"handle_tube": draw_handle_tube}
LEGENDS: dict = {"handle_tube": [("C", "между отверстиями", "C"), ("H", "высота", "H"), ("W", "ширина кронштейна", "W"),
                                 ("Dt", "диаметр трубы", "Dt"), ("d", "отверстие под винт", "d")]}

from .drawing import Circle, Drawing, Line, OUTLINE, _center_v, _finish, _poly, _rect, dim_h, dim_v, num  # noqa: E402
