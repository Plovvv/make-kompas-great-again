"""Длинная зажимная муфта MISUMI (Slit Long, зажимного типа).

К поперечным прорезям средней части (гибкий участок) добавлены на каждом торце:
  - зажимная прорезь (осевая): тонкая радиальная щель от наружной поверхности до посадки на длине ступицы;
  - зажимной винт, пересекающий прорезь перпендикулярно: со стороны головки отверстие по диаметру головки
    (цековка), со стороны резьбы — по внутреннему диаметру резьбы, ступень в плоскости прорези.

Размеры винта условные (в таблице их нет): номинал наибольший стандартный M, не больший D/6, крупный шаг по
ISO 261; головка с цилиндрической головкой ~1,5·d. Ширина зажимной прорези условно max(1, D/20). Объём сверяется
точно: пересечение касательного отверстия винта с корпусом считается численной квадратурой (< 1e-7 относительной);
КОМПАС на этих отверстиях считает объём с ошибкой до 1e-3, поэтому допуск сверки 2e-3.
"""
import math

from .shape_motion import beam_outline
from .shapes import Shape, ShapeError, _need, _positive, _revolve_profile, internal_minor_diameter

KEYS = ("D", "L", "d1", "d2", "hub")

# Номиналы и крупные шаги (ISO 261), по убыванию.
_COARSE = ((8, 1.25), (6, 1.0), (5, 0.8), (4, 0.7), (3, 0.5), (2.5, 0.45), (2, 0.4))


def center_bore(d):
    """Диаметр канала между посадками по примечанию *1 на чертеже MISUMI."""
    return d["d1"] + 0.5 if d["d1"] == d["d2"] else d["d2"]


def clamp_screw(d):
    """Зажимной винт (условно): наибольший стандартный номинал M не больше D/6."""
    for ds, pitch in _COARSE:
        if ds <= d["D"] / 6.0:
            return ds, pitch
    return 2.0, 0.4


def screw_radii(d):
    """Радиус головки (цековки) и резьбового отверстия зажимного винта."""
    ds, pitch = clamp_screw(d)
    return 1.5 * ds / 2.0, internal_minor_diameter(ds, pitch) / 2.0, ds, pitch


def slit_width(d):
    """Ширина зажимной прорези (условно)."""
    return max(1.0, d["D"] / 20.0)


def check(d, length):
    _need(d, KEYS, "щелевая муфта")
    _positive(d, KEYS)
    if not d["d1"] <= d["d2"] < d["D"]:
        raise ShapeError("Посадочные диаметры должны удовлетворять d1 ≤ d2 < D")
    if center_bore(d) >= d["D"]:
        raise ShapeError("Средний канал должен помещаться внутри корпуса")
    if 2 * d["hub"] >= d["L"]:
        raise ShapeError("Между ступицами требуется место для прорезей")
    r_head, r_thread, ds, _pitch = screw_radii(d)
    for bore in (d["d1"], d["d2"]):
        wall = (d["D"] - bore) / 2.0
        if r_head >= wall:
            raise ShapeError(f"Головка зажимного винта M{ds:g} не помещается в стенку (нужно не меньше {r_head:g} мм, есть {wall:g})")
    if r_head >= d["hub"] / 2.0:
        raise ShapeError(f"Головка зажимного винта M{ds:g} не помещается по длине посадки ℓ={d['hub']:g}")


def slots(d):
    """Три чередующиеся полупрорези на свободной длине между посадками."""
    step = (d["L"] - 2 * d["hub"]) / 7
    for i, sign in ((1, 1), (3, -1), (5, 1)):
        yield -d["hub"] - (i + 1) * step, step, sign


# --- точный объём --------------------------------------------------------------------------------------
def _seg_area(r, u):
    """Площадь круга радиуса r, отсечённая условием x ≤ u (u в [-r, r])."""
    if u >= r:
        return math.pi * r * r
    if u <= -r:
        return 0.0
    return u * math.sqrt(r * r - u * u) + r * r * math.asin(u / r) + r * r * math.pi / 2.0


def _simpson(f, a, b, n=2048):
    """Составной Симпсон на [a, b] (n чётное)."""
    if b <= a:
        return 0.0
    h = (b - a) / n
    s = f(a) + f(b)
    for i in range(1, n, 2):
        s += 4.0 * f(a + i * h)
    for i in range(2, n, 2):
        s += 2.0 * f(a + i * h)
    return s * h / 3.0


def _hole_segment(R, x_off, r, z_lim):
    """∫_0^{z_lim} площади круга (радиус r, центр x_off), отсечённой цилиндром радиуса R.

    Это объём части касательного цилиндра (ось Z, у x_off) в стенке корпуса на глубину z_lim.
    """
    if z_lim <= 0.0 or r <= 0.0:
        return 0.0
    zc = math.sqrt(max(0.0, R * R - (x_off + r) ** 2))
    full = math.pi * r * r
    if z_lim <= zc:
        return full * z_lim
    return full * zc + _simpson(lambda z: _seg_area(r, math.sqrt(R * R - z * z) - x_off), zc, z_lim)


def _slit_area(R, r0, w):
    """Площадь тонкой радиальной щели (x от r0 до R, z в [-w/2, w/2]), отсечённой цилиндром R."""
    half = w / 2.0
    return half * math.sqrt(R * R - half * half) + R * R * math.asin(half / R) - r0 * w


def volume(d, length):
    D, L, a, b, h = (d[k] for k in KEYS)
    R = D / 2.0
    middle = math.pi * (D ** 2 - center_bore(d) ** 2) / 4.0
    hubs = math.pi * (2 * D ** 2 - a ** 2 - b ** 2) / 4.0 * h
    removed = sum(width * middle / 2 for _, width, _ in slots(d))
    r_head, r_thread, _ds, _pitch = screw_radii(d)
    w = slit_width(d)
    removed += (_slit_area(R, a / 2.0, w) + _slit_area(R, b / 2.0, w)) * h
    overlap = 0.0
    for bore in (a, b):
        x_off = (bore / 2.0 + R) / 2.0
        for r in (r_head, r_thread):
            z_max = math.sqrt(R * R - (x_off - r) ** 2)   # касательное отверстие: корпус доходит до внутреннего края
            removed += _hole_segment(R, x_off, r, z_max)
            overlap += _hole_segment(R, x_off, r, w / 2.0)   # винт и прорезь пересекаются, вычитаем один раз
    return hubs + middle * (L - 2 * h) - removed + overlap


# --- построение ----------------------------------------------------------------------------------------
def build(part, d, length):
    D, L, a, b, h = (d[k] for k in KEYS)
    R = D / 2.0
    c = center_bore(d)
    points = [(a / 2, 0), (D / 2, 0), (D / 2, -L), (b / 2, -L)]
    if b != c:
        points.extend([(b / 2, h - L), (c / 2, h - L)])
    points.extend([(c / 2, -h), (a / 2, -h)])
    _revolve_profile(part, points)
    with part.sketch("XOY") as cuts:
        for y, width, sign in slots(d):
            cuts.rect(0 if sign > 0 else -D, y, D, width)
    part.cut_extrude(cuts, direction="both")
    r_head, r_thread, _ds, _pitch = screw_radii(d)
    w = slit_width(d)
    for bore, slit_y, y_mid in ((a, -h, -h / 2.0), (b, -L, -L + h / 2.0)):
        bore_r = bore / 2.0
        x_off = (bore_r + R) / 2.0
        with part.sketch("XOY") as slit:                       # зажимная прорезь: тонкая радиальная щель
            slit.rect(bore_r, slit_y, R - bore_r, h)
        part.cut_extrude(slit, w, direction="middle")
        with part.sketch("XOY") as head:                       # головка/цековка со стороны +Z
            head.circle(x_off, y_mid, r_head)
        part.cut_extrude(head)
        with part.sketch("XOY") as thread:                     # резьбовое отверстие со стороны −Z
            thread.circle(x_off, y_mid, r_thread)
        part.cut_extrude(thread, direction="reverse")


# --- чертёж --------------------------------------------------------------------------------------------
def draw(d, length=None):
    """Вид снаружи (прорези, отверстия под зажимные винты, посадки штрихом) и вид с торца с зажимной прорезью."""
    from .drawing import Circle, HIDDEN, Line, Poly, _center_h, _center_v, _finish, dim_h, dim_v, num
    D, L, a, b, h = (d[k] for k in KEYS)
    R = D / 2.0
    c = center_bore(d)
    r_head, _r_thread, _ds, _pitch = screw_radii(d)
    w = slit_width(d)
    gap = max(D, L) * 0.12
    prims = [Poly(tuple(beam_outline(R, L, slots(d))), "#D6D8DB")]
    for side in (-1, 1):                                    # посадки и средний канал
        for bore, y0, y1 in ((a, 0, -h), (c, -h, h - L if b != c else -L), (b, h - L, -L)):
            if b != c or bore != b:
                prims.append(Line(side * bore / 2, y0, side * bore / 2, y1, HIDDEN))
    for bore, y_mid in ((a, -h / 2.0), (b, -L + h / 2.0)):
        prims.append(Circle((bore / 2.0 + R) / 2.0, y_mid, r_head))
    _center_v(prims, 0, gap, -L - gap)
    dim_h(prims, -R, R, 0, gap, f"D {num(D)}", gap / 3)
    dim_v(prims, -L, 0, -R, -R - gap, f"L {num(L)}", gap / 3)
    dim_v(prims, -L, h - L, R, R + gap, f"ℓ {num(h)}", gap / 3)
    side_view = (-R - 3 * gap, -L - gap, R + 2.5 * gap, 2 * gap)

    cx, cy = side_view[2] + R + gap, -L / 2.0
    half = w / 2.0
    x_in, x_out = math.sqrt((a / 2) ** 2 - half ** 2), math.sqrt(R ** 2 - half ** 2)
    open_at = math.asin(half / R)                           # контур торца разомкнут на прорези
    rim = [(cx + R * math.cos(t), cy + R * math.sin(t))
           for t in (open_at + (2 * math.pi - 2 * open_at) * i / 96 for i in range(97))]
    prims += [Line(*p, *q) for p, q in zip(rim, rim[1:])]
    prims.append(Circle(cx, cy, a / 2))
    prims += [Line(cx + x_in, cy + side * half, cx + x_out, cy + side * half) for side in (-1, 1)]
    _center_h(prims, cx - R - gap * 0.5, cx + R + gap * 0.5, cy)
    _center_v(prims, cx, cy - R - gap * 0.5, cy + R + gap * 0.5)
    end_view = (cx - R - gap, cy - R - gap, cx + R + gap, cy + R + gap)
    return _finish(prims, [side_view, end_view], (("Вид сбоку", "слева"), ("С торца: зажимная прорезь", "справа")))


SHAPES = {"coupling_slit": Shape("coupling_slit", "Муфта щелевая", KEYS, False, "", check, volume, build, volume_tol=2e-3)}
DRAWERS = {"coupling_slit": draw}
LEGENDS = {"coupling_slit": list(zip(("D", "L", "d1", "d2", "ℓ"), ("диаметр корпуса", "длина", "первая посадка",
    "вторая посадка", "длина посадки"), KEYS))}
