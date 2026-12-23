"""Дисковые муфты MISUMI (CPDT однодисковая, CPDW двухдисковая).

Ось детали OY, верх в плоскости XOZ (y = 0), тело ниже (y < 0). Модель узнаваема по главным чертам изделия:

- две зажимные ступицы (наружный диаметр D, посадки d1 сверху и d2 снизу, длиной ℓ от торцов), каждая с радиальной
  зажимной прорезью и зажимным винтом (цековка под головку + сквозное отверстие, ось вдоль Z, поперёк прорези);
- между ступицами тонкие диски полного диаметра D, отделённые зазорами (распорные втулки диаметра dn);
  у однодисковой (CPDT) диск один, у двухдисковой (CPDW) два диска и проставка между ними; три крепёжных отверстия.

Все размеры, которых нет в таблице, условные и выводятся из табличных (описаны в notes):

- диаметр распорных втулок dn = d3 + 0,45·(D − d3);
- средняя длина M = L − 2·ℓ: у однодисковой диск 0,22·M посередине; у двухдисковой зазоры по 0,14·M,
  диски по 0,09·M, остальное проставка;
- ширина зажимной прорези w = max(1 мм, D/20);
- зажимной винт: радиус тела 0,045·D (не более 2 мм), цековка диаметром 1,8 диаметра винта;
- крепёжные отверстия: радиус 0,15·(dn − d3), три штуки, показаны сквозными (упрощённо).

Объём считается точно: тело вращения профиля (теорема Паппа), прорезь — прямоугольный паз, зажимной винт —
численная квадратура пересечения цилиндра с корпусом (< 1e-7 относительной), крепёжные отверстия — цилиндры.
"""

from __future__ import annotations

import math
from typing import Mapping

from .shapes import Point, Shape, ShapeError, _need, _positive, _revolve_profile, revolved_volume

KEYS = ("D", "L", "d1", "d2", "d3", "hub")

# --- условные размеры (не из таблицы, выведены из D/L/d1/d2/d3/hub) -------------------------------------
SLIT_MIN = 1.0          # минимум ширины зажимной прорези, мм
SLIT_K = 1.0 / 20.0     # ширина прорези = max(SLIT_MIN, D·SLIT_K)
SCREW_R = 0.045         # радиус тела зажимного винта, доля D (не больше 2 мм)
CBORE_K = 1.8           # диаметр цековки под головку = CBORE_K · диаметр винта
BOLT_N = 3              # число крепёжных отверстий пакета дисков
BOLT_K = 0.15           # радиус крепёжного отверстия, доля разности (dn − d3)
DISC_T = 0.22           # толщина диска однодисковой муфты, доля средней длины (L − 2·hub)
SCREW_TOL = 2e-3        # КОМПАС ошибается на пересечении отверстий винтов с наружным цилиндром (docs/MODEL3D.md)


def _paint(part, tag: str) -> None:
    """Метка цвета для предпросмотра без КОМПАС (tools/csg_preview.py); у настоящей детали ничего не делает."""
    fn = getattr(part, "paint", None)
    if callable(fn):
        fn(tag)


def _neck_od(dims: Mapping[str, float]) -> float:
    """Диаметр распорных втулок между ступицами и дисками: внутри них идут крепёжные отверстия пакета."""
    return dims["d3"] + 0.45 * (dims["D"] - dims["d3"])


def _slit_w(dims: Mapping[str, float]) -> float:
    return max(SLIT_MIN, dims["D"] * SLIT_K)


# --- геометрия зажимного винта (цековка + сквозное отверстие, ось вдоль Z) -----------------------------
def _screw_dims(D: float, bore: float) -> tuple[float, float, float, float]:
    """Радиусы тела винта и цековки, радиальное положение оси и полувысота хода винта сквозь корпус."""
    big_r = D / 2.0
    r_s = min(SCREW_R * D, 2.0)
    r_cb = CBORE_K * r_s
    x_s = (D + bore) / 4.0                       # (bore/2 + D/2) / 2
    h = math.sqrt(max(0.0, big_r * big_r - x_s * x_s))
    return r_s, r_cb, x_s, h


def _clip_area(r: float, x_s: float, big_r: float, z: float) -> float:
    """Площадь диска радиуса r (центр на расстоянии x_s от оси) внутри окружности радиуса big_r при сечении z."""
    X = math.sqrt(max(0.0, big_r * big_r - z * z))
    s = X - x_s
    if s >= r:
        return math.pi * r * r
    if s <= -r:
        return 0.0
    return math.pi * r * r - r * r * math.acos(s / r) + s * math.sqrt(r * r - s * s)


def _adaptive_simpson(f, a: float, b: float, tol: float = 1e-13, depth: int = 40) -> float:
    def simp(a, b, fa, fm, fb):
        return (b - a) * (fa + 4.0 * fm + fb) / 6.0

    def rec(a, b, fa, fm, fb, whole, depth):
        m = (a + b) / 2.0
        lm, rm = (a + m) / 2.0, (m + b) / 2.0
        flm, frm = f(lm), f(rm)
        left = simp(a, m, fa, flm, fm)
        right = simp(m, b, fm, frm, fb)
        delta = left + right - whole
        if depth <= 0 or abs(delta) <= 15.0 * tol:
            return left + right + delta / 15.0
        return rec(a, m, fa, flm, fm, left, depth - 1) + rec(m, b, fm, frm, fb, right, depth - 1)

    fa, fb = f(a), f(b)
    fm = f((a + b) / 2.0)
    return rec(a, b, fa, fm, fb, simp(a, b, fa, fm, fb), depth)


def _disk_int(r: float, x_s: float, big_r: float, z0: float, z1: float) -> float:
    """∫ _clip_area(r, x_s, big_r, z) dz по [z0, z1] (объём диска, срезанного телом, при сечении вдоль z)."""
    if z1 <= z0:
        return 0.0
    return _adaptive_simpson(lambda z: _clip_area(r, x_s, big_r, z), z0, z1)


def _screw_volume(D: float, bore: float, w_slit: float) -> float:
    """Объём, вырезаемый одним зажимным винтом (цековка с +Z, тело с −Z), без уже вырезанной прорези."""
    r_s, r_cb, x_s, h = _screw_dims(D, bore)
    half = w_slit / 2.0
    big_r = D / 2.0
    return _disk_int(r_s, x_s, big_r, -h, -half) + _disk_int(r_cb, x_s, big_r, half, h)


def _slit_area(R: float, r0: float, w: float) -> float:
    """Сечение радиальной прорези шириной w от радиуса r0 до наружной дуги радиуса R."""
    half = w / 2.0
    return half * math.sqrt(R * R - half * half) + R * R * math.asin(half / R) - r0 * w


# --- осевой профиль ------------------------------------------------------------------------------------
def _layout(dims: Mapping[str, float], double: bool) -> list[tuple[float, float]]:
    """Пластины между ступицами: (верх, низ) по OY. Тонкие диски полного диаметра отделены зазорами."""
    L, hub = dims["L"], dims["hub"]
    middle = L - 2.0 * hub
    if not double:
        t = DISC_T * middle
        top = -hub - (middle - t) / 2.0
        return [(top, top - t)]
    g, t = 0.14 * middle, 0.09 * middle
    spacer = middle - 4.0 * g - 2.0 * t
    y1 = -hub - g
    y2 = y1 - t - g
    y3 = y2 - spacer - g
    return [(y1, y1 - t), (y2, y2 - spacer), (y3, y3 - t)]


def _base_profile(dims: Mapping[str, float], double: bool) -> list[Point]:
    """Правая половина осевого сечения: ступицы D, зазоры диаметра dn, тонкие диски и (CPDW) проставка D."""
    D, L, d1, d2, d3, hub = (dims[k] for k in KEYS)
    R, rn = D / 2.0, _neck_od(dims) / 2.0
    plates = _layout(dims, double)
    pts: list[Point] = [(R, 0.0), (R, -hub), (rn, -hub)]
    for top, bottom in plates:
        pts += [(rn, top), (R, top), (R, bottom), (rn, bottom)]
    pts += [(rn, hub - L), (R, hub - L), (R, -L),
            (d2 / 2.0, -L), (d2 / 2.0, hub - L), (d3 / 2.0, hub - L), (d3 / 2.0, -hub),
            (d1 / 2.0, -hub), (d1 / 2.0, 0.0)]
    return pts


def check(dims: Mapping[str, float], length: float | None) -> None:
    """Проверить стенки ступиц, место под пакет дисков и посадку зажимного винта."""
    _need(dims, KEYS, "дисковая муфта")
    _positive(dims, KEYS)
    if not dims["d1"] <= dims["d2"] < dims["d3"] < dims["D"]:
        raise ShapeError("Диаметры должны удовлетворять условию d1 ≤ d2 < d3 < D")
    if 2 * dims["hub"] >= dims["L"]:
        raise ShapeError("Между ступицами должно оставаться место для пакета дисков")
    for bore in (dims["d1"], dims["d2"]):
        r_s, r_cb, x_s, _h = _screw_dims(dims["D"], bore)
        if r_cb >= (dims["D"] - bore) / 4.0:
            raise ShapeError("Цековка зажимного винта задевает посадку или наружную поверхность")


def _volume(dims: Mapping[str, float], length: float | None, double: bool) -> float:
    D, L, d1, d2, d3, hub = (dims[k] for k in KEYS)
    R = D / 2.0
    w = _slit_w(dims)
    base = revolved_volume(_base_profile(dims, double))
    slit = (_slit_area(R, d1 / 2.0, w) + _slit_area(R, d2 / 2.0, w)) * hub
    screws = _screw_volume(D, d1, w) + _screw_volume(D, d2, w)
    dp = _neck_od(dims)
    r_hole = BOLT_K * (dp - d3)
    bolts = BOLT_N * math.pi * r_hole ** 2 * L
    return base - slit - screws - bolts


def _volume_single(dims: Mapping[str, float], length: float | None) -> float:
    return _volume(dims, length, False)


def _volume_double(dims: Mapping[str, float], length: float | None) -> float:
    return _volume(dims, length, True)


# --- построение ----------------------------------------------------------------------------------------
def _cut_slit(part, bore: float, D: float, y1: float, y2: float, w: float) -> None:
    """Зажимная прорезь: радиальный паз от посадки bore до наружного D, ширина w, по длине [y1, y2]."""
    R = D / 2.0
    with part.sketch("XOY") as sk:
        sk.rect(bore / 2.0, y1, R - bore / 2.0, y2 - y1)
    part.cut_extrude(sk, w, direction="middle")


def _cut_screw(part, D: float, bore: float, y_mid: float, w: float) -> None:
    """Зажимной винт: цековка (головка) с +Z стороны до прорези, сквозное отверстие под тело с −Z стороны."""
    r_s, r_cb, x_s, h = _screw_dims(D, bore)
    with part.sketch("XOY") as sk:
        sk.circle(x_s, y_mid, r_cb)
    part.cut_extrude(sk, h, direction="normal")
    with part.sketch("XOY") as sk:
        sk.circle(x_s, y_mid, r_s)
    part.cut_extrude(sk, h, direction="reverse")


def _cut_bolts(part, dims: Mapping[str, float]) -> None:
    """Крепёжные отверстия пакета дисков: три сквозных отверстия по окружности (упрощённо)."""
    d3, dp = dims["d3"], _neck_od(dims)
    r_bc = (d3 + dp) / 4.0
    r_hole = BOLT_K * (dp - d3)
    for i in range(BOLT_N):
        ang = math.radians(90.0 + 120.0 * i)          # в обход зажимной прорези (на оси +X)
        with part.sketch("XOZ") as sk:                # XOZ: первая ось +X, вторая −Z
            sk.circle(r_bc * math.cos(ang), -r_bc * math.sin(ang), r_hole)
        part.cut_extrude(sk, direction="both")


def _build(part, dims: Mapping[str, float], length: float | None, double: bool) -> None:
    D, L, d1, d2, _d3, hub = (dims[k] for k in KEYS)
    w = _slit_w(dims)
    _paint(part, "body")
    _revolve_profile(part, _base_profile(dims, double))
    _cut_slit(part, d1, D, -hub, 0.0, w)               # прорезь верхней ступицы
    _cut_slit(part, d2, D, -L, -L + hub, w)            # прорезь нижней ступицы
    _cut_screw(part, D, d1, -hub / 2.0, w)             # зажимной винт верхней ступицы
    _cut_screw(part, D, d2, -L + hub / 2.0, w)         # зажимной винт нижней ступицы
    _cut_bolts(part, dims)


def _build_single(part, dims: Mapping[str, float], length: float | None) -> None:
    _build(part, dims, length, False)


def _build_double(part, dims: Mapping[str, float], length: float | None) -> None:
    _build(part, dims, length, True)


# --- чертёж --------------------------------------------------------------------------------------------
def _draw(dims: Mapping[str, float], double: bool):
    """Осевой разрез со ступицами и пакетом дисков, вид с торца с прорезью, винтом и крепёжными отверстиями."""
    from .drawing import Circle, Line, THIN, _center_h, _center_v, _finish, _poly, _wall, dim_h, dim_v, num

    D, L, d1, d2, d3, hub = (dims[k] for k in KEYS)
    dp = _neck_od(dims)
    gap = max(D, L) * 0.12
    text = 0.03 * D + 0.3
    r_s, r_cb, x_s, _h = _screw_dims(D, d1)
    r_bc = (d3 + dp) / 4.0
    r_hole = BOLT_K * (dp - d3)
    profile = _base_profile(dims, double)
    prims: list = []
    for sign in (-1, 1):
        prims += _wall([(sign * x, y) for x, y in profile])
    prims += [Line(-d1 / 2.0, 0.0, d1 / 2.0, 0.0, THIN), Line(-d2 / 2.0, -L, d2 / 2.0, -L, THIN)]
    _center_v(prims, 0.0, gap * 0.5, -L - gap * 0.5)
    dim_h(prims, -D / 2.0, D / 2.0, 0.0, 2 * gap, f"D {num(D)}", text)
    dim_h(prims, -d1 / 2.0, d1 / 2.0, 0.0, gap, f"d1 {num(d1)}", text)
    dim_h(prims, -d2 / 2.0, d2 / 2.0, -L, -L - gap, f"d2 {num(d2)}", text)
    dim_h(prims, -d3 / 2.0, d3 / 2.0, -hub, -L / 2.0, f"d3 {num(d3)}", text)
    dim_v(prims, -L, 0.0, D / 2.0, D / 2.0 + gap, f"L {num(L)}", text)
    dim_v(prims, -hub, 0.0, -D / 2.0, -D / 2.0 - gap, f"ℓ {num(hub)}", text)
    side = (-D / 2.0 - gap * 1.8, -L - gap * 1.8, D / 2.0 + gap * 2.8, 2 * gap * 1.8)
    cx = side[2] + gap + D / 2.0
    cy = -L / 2.0
    prims += [Circle(cx, cy, D / 2.0), Circle(cx, cy, d1 / 2.0), Circle(cx, cy, dp / 2.0, THIN)]
    prims += [Circle(cx + x_s, cy, r_s)]
    for i in range(BOLT_N):
        ang = math.radians(90.0 + 120.0 * i)
        prims.append(Circle(cx + r_bc * math.cos(ang), cy + r_bc * math.sin(ang), r_hole))
    _center_h(prims, cx - D / 2.0 - gap * 0.5, cx + D / 2.0 + gap * 0.5, cy)
    _center_v(prims, cx, cy - D / 2.0 - gap * 0.5, cy + D / 2.0 + gap * 0.5)
    end = (cx - D / 2.0 - gap * 0.6, cy - D / 2.0 - gap * 0.6, cx + D / 2.0 + gap * 0.6, cy + D / 2.0 + gap * 0.6)
    return _finish(prims, [side, end], (("Разрез по оси", "слева"), ("Вид с торца", "справа")))


def draw_single(dims: Mapping[str, float], length: float | None = None):
    return _draw(dims, False)


def draw_double(dims: Mapping[str, float], length: float | None = None):
    return _draw(dims, True)


SHAPES: dict[str, Shape] = {
    "coupling_disc": Shape("coupling_disc", "Муфта однодисковая (ступицы с зажимом, тонкие диски)", KEYS, False, "",
                           check, _volume_single, _build_single, volume_tol=SCREW_TOL),
    "coupling_disc2": Shape("coupling_disc2", "Муфта двухдисковая (ступицы с зажимом, два диска с проставкой)",
                            KEYS, False, "", check, _volume_double, _build_double, volume_tol=SCREW_TOL),
}

DRAWERS: dict = {"coupling_disc": draw_single, "coupling_disc2": draw_double}

_LEGEND = [("D", "диаметр корпуса", "D"), ("L", "общая длина", "L"), ("d1", "первая посадка", "d1"),
           ("d2", "вторая посадка", "d2"), ("d3", "диаметр проточки", "d3"), ("ℓ", "длина ступицы", "hub")]
LEGENDS: dict = {"coupling_disc": _LEGEND, "coupling_disc2": _LEGEND}
