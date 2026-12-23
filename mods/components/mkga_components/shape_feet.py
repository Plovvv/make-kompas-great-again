"""Формы C07 (ножки и опоры СОБЕРИЗАВОД): резиновая ножка с гнездом под винт и резьбовая шарнирная опора.

Обе формы тела вращения по оси OY, верхний торец в плоскости XOZ (y = 0), тело ниже. Объёмы считаются точно по тем же
ломаным, которые идут в КОМПАС (теорема Паппа).
"""

from __future__ import annotations

from typing import Mapping

from .shapes import Point, Shape, ShapeError, _need, _positive, _revolve_profile, revolved_volume

# --- резиновая ножка -----------------------------------------------------------------------------------------------------
RUBBER_KEYS = ("D", "Dt", "H", "Dc", "hc", "dh")


def _rubber_points(d: Mapping[str, float]) -> list[Point]:
    """Профиль (r, y): верхний торец y = 0, гнездо Dc глубиной hc сверху, сквозное отверстие dh."""
    return [(d["dh"] / 2.0, -d["H"]), (d["D"] / 2.0, -d["H"]), (d["Dt"] / 2.0, 0.0), (d["Dc"] / 2.0, 0.0),
            (d["Dc"] / 2.0, -d["hc"]), (d["dh"] / 2.0, -d["hc"])]


def _rubber_check(d, length):
    _need(d, RUBBER_KEYS, "резиновая ножка")
    _positive(d, RUBBER_KEYS)
    if d["Dt"] >= d["D"]:
        raise ShapeError("верхний диаметр Dt должен быть меньше диаметра основания D")
    if not d["dh"] < d["Dc"] < d["Dt"]:
        raise ShapeError("диаметры должны идти по возрастанию: отверстие dh < гнездо Dc < верх Dt")
    if d["hc"] >= d["H"]:
        raise ShapeError("гнездо глубже ножки: hc должна быть меньше H")


def _rubber_volume(d, length):
    return revolved_volume(_rubber_points(d))


def _rubber_build(part, d, length):
    _revolve_profile(part, _rubber_points(d))


# --- резьбовая шарнирная опора ---------------------------------------------------------------------------------------------
SWIVEL_KEYS = ("d", "P", "F", "hf", "hb", "dt", "dn", "yn", "hn", "Dn", "L")


def _swivel_points(d: Mapping[str, float]) -> list[Point]:
    """Профиль (r, y): верхний торец стержня y = 0, основание внизу (y = -L). Высоты hf, hb, yn считаются от дна опоры."""
    big_l = d["L"]
    nut_top = -(big_l - d["yn"] - d["hn"])
    return [(0.0, 0.0), (d["d"] / 2.0, 0.0), (d["d"] / 2.0, nut_top), (d["Dn"] / 2.0, nut_top),
            (d["Dn"] / 2.0, -(big_l - d["yn"])), (d["dn"] / 2.0, -(big_l - d["yn"])),
            (d["dn"] / 2.0, -(big_l - d["hb"])), (d["dt"] / 2.0, -(big_l - d["hb"])),
            (d["F"] / 2.0, -(big_l - d["hf"])), (d["F"] / 2.0, -big_l), (0.0, -big_l)]


def _swivel_check(d, length):
    _need(d, SWIVEL_KEYS, "шарнирная опора")
    _positive(d, SWIVEL_KEYS)
    if not d["dn"] < d["d"] < d["Dn"]:
        raise ShapeError("диаметры должны идти по возрастанию: шейка dn < резьба d < буртик Dn")
    if not d["dn"] < d["dt"] < d["F"]:
        raise ShapeError("верх основания dt должен быть больше шейки и меньше диаметра основания F")
    if not d["hf"] < d["hb"] < d["yn"]:
        raise ShapeError("высоты должны идти по возрастанию: кромка hf < основание hb < буртик yn")
    if d["yn"] + d["hn"] >= d["L"]:
        raise ShapeError("буртик выше стержня: yn + hn должно быть меньше L")


def _swivel_volume(d, length):
    return revolved_volume(_swivel_points(d))


def _swivel_build(part, d, length):
    _revolve_profile(part, _swivel_points(d))
    part.thread(d["d"] / 2.0)


# --- чертежи -----------------------------------------------------------------------------------------------------------------
def _draw_rubber(dims, length=None):
    from .drawing import Circle, Poly, THIN, _center_h, _center_v, _finish, dim_h, dim_v, num
    big_d, h = dims["D"], dims["H"]
    pts = _rubber_points(dims)
    gap = 0.18 * max(big_d, h)
    text = gap * 0.28
    right = pts[:4] + [pts[4], pts[5]]
    prims: list = [Poly(tuple(right), "#C4C7CB"), Poly(tuple((-x, y) for x, y in right), "#C4C7CB")]
    _center_v(prims, 0.0, gap * 0.4, -h - gap * 0.4)
    dim_h(prims, -big_d / 2.0, big_d / 2.0, -h, -h - gap, f"D {num(big_d)}", text)
    dim_h(prims, -dims["Dt"] / 2.0, dims["Dt"] / 2.0, 0.0, gap, f"Dt {num(dims['Dt'])}", text)
    dim_v(prims, -h, 0.0, big_d / 2.0, big_d / 2.0 + gap, f"H {num(h)}", text)
    side = (-big_d / 2.0 - gap * 0.6, -h - gap * 1.8, big_d / 2.0 + gap * 2.6, gap * 1.8)
    cx = side[2] + gap * 0.8 + big_d / 2.0
    cy = -h / 2.0
    prims += [Circle(cx, cy, big_d / 2.0), Circle(cx, cy, dims["Dt"] / 2.0, THIN), Circle(cx, cy, dims["Dc"] / 2.0),
              Circle(cx, cy, dims["dh"] / 2.0)]
    _center_h(prims, cx - big_d / 2.0 - gap * 0.4, cx + big_d / 2.0 + gap * 0.4, cy)
    _center_v(prims, cx, cy - big_d / 2.0 - gap * 0.4, cy + big_d / 2.0 + gap * 0.4)
    top = (cx - big_d / 2.0 - gap * 0.6, cy - big_d / 2.0 - gap * 0.6, cx + big_d / 2.0 + gap * 0.6, cy + big_d / 2.0 + gap * 0.6)
    return _finish(prims, [side, top], (("Разрез", "слева"), ("Вид сверху", "справа")))


def _draw_swivel(dims, length=None):
    from .drawing import Circle, Poly, THIN, _center_h, _center_v, _finish, dim_h, dim_v, num
    d, big_f, big_l = dims["d"], dims["F"], dims["L"]
    pts = _swivel_points(dims)
    gap = 0.14 * max(big_f, big_l)
    text = gap * 0.28
    body = pts[1:-1]
    prims: list = [Poly(tuple(body + [(-x, y) for x, y in reversed(body)]), "#C4C7CB")]
    _center_v(prims, 0.0, gap * 0.4, -big_l - gap * 0.4)
    dim_h(prims, -big_f / 2.0, big_f / 2.0, -big_l, -big_l - gap, f"F {num(big_f)}", text)
    dim_v(prims, -big_l, 0.0, big_f / 2.0, big_f / 2.0 + gap, f"L {num(big_l)}", text)
    dim_h(prims, -d / 2.0, d / 2.0, 0.0, gap, f"M{num(d)}", text)
    side = (-big_f / 2.0 - gap * 0.6, -big_l - gap * 1.8, big_f / 2.0 + gap * 3.0, gap * 1.8)
    cx = side[2] + gap * 0.8 + big_f / 2.0
    cy = -big_l / 2.0
    prims += [Circle(cx, cy, big_f / 2.0), Circle(cx, cy, dims["dt"] / 2.0, THIN), Circle(cx, cy, dims["Dn"] / 2.0, THIN),
              Circle(cx, cy, d / 2.0)]
    _center_h(prims, cx - big_f / 2.0 - gap * 0.4, cx + big_f / 2.0 + gap * 0.4, cy)
    _center_v(prims, cx, cy - big_f / 2.0 - gap * 0.4, cy + big_f / 2.0 + gap * 0.4)
    top = (cx - big_f / 2.0 - gap * 0.6, cy - big_f / 2.0 - gap * 0.6, cx + big_f / 2.0 + gap * 0.6, cy + big_f / 2.0 + gap * 0.6)
    return _finish(prims, [side, top], (("Вид сбоку", "слева"), ("Вид сверху", "справа")))


SHAPES = {
    "rubber_foot": Shape("rubber_foot", "Резиновая ножка: усечённый конус с гнездом и отверстием", RUBBER_KEYS, False, "",
                         _rubber_check, _rubber_volume, _rubber_build),
    "swivel_foot": Shape("swivel_foot", "Резьбовая шарнирная опора: основание, шейка, буртик и стержень", SWIVEL_KEYS, False,
                         "external", _swivel_check, _swivel_volume, _swivel_build),
}
DRAWERS = {"rubber_foot": _draw_rubber, "swivel_foot": _draw_swivel}
LEGENDS = {
    "rubber_foot": [("D", "диаметр основания", "D"), ("Dt", "диаметр верха", "Dt"), ("H", "высота", "H"),
                    ("Dc", "диаметр гнезда под винт", "Dc"), ("hc", "глубина гнезда", "hc"), ("dh", "диаметр отверстия", "dh")],
    "swivel_foot": [("d", "резьба стержня", "d"), ("P", "шаг резьбы", "P"), ("F", "диаметр основания", "F"), ("L", "полная высота", "L"),
                    ("hb", "высота основания", "hb"), ("dt", "диаметр верха основания", "dt"),
                    ("dn", "диаметр шейки", "dn"), ("yn", "высота низа буртика", "yn"), ("hn", "высота буртика", "hn"),
                    ("Dn", "диаметр буртика", "Dn"), ("hf", "высота кромки основания", "hf")],
}
