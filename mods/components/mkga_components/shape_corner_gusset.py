"""Литой угловой соединитель профиля с боковыми стенками (по чертежам и STEP СОБЕРИЗАВОД).

Две полки под 90°, между ними две треугольные стенки. В полке прямоугольный паз под винт, его ближний к углу край
скошен (внутренняя грань x1, наружная x1o). Снаружи полки углубления под литьё (pd), у торцов пазы (nl) и
фиксирующий язычок под паз профиля (tongue_*). Боковой профиль: u от наружного угла вдоль полки, v наружу от неё.
"""
import math

from .shapes import Shape, ShapeError, _need, _positive

KEYS = ("L", "B", "t", "s", "h", "c", "w", "x1", "x1o", "x2", "x2o")
TONGUE = 0.7071  # половина горизонтального размера торца язычка толщиной 1 мм под 45°


def _area(points):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2


def outline(d):
    """Боковой профиль полок и стенок (x вдоль нижней полки, z вдоль вертикальной)."""
    L, c, h = d["L"], d["c"], d["h"]
    return [(0, c), (c, 0), (L - c, 0), (L, c), (L, h), (h, L), (c, L), (0, L - c)]


def inner(d):
    """Треугольная полость между стенками выше полок."""
    far = d["L"] + d["h"] - d["t"]
    return [(d["t"], d["t"]), (far, d["t"]), (d["t"], far)]


def columns(d):
    pitch = d.get("pitch", 0)
    return (-pitch / 2, pitch / 2) if pitch else (0,)


def slots(d):
    """Пазы одной колонки: (x1, x1o, x2, x2o) по внутренней и наружной грани."""
    yield d["x1"], d["x1o"], d["x2"], d["x2o"]
    if "x3" in d:
        yield d["x3"], d["x3"], d["x4"], d["x4"]


def pockets(d):
    """Углубления на наружной стороне полки: (u0, u1, y0, y1) только для y > 0, зеркалятся."""
    for low, high in (("py0", "py1"), ("qy0", "qy1")):
        if low in d:
            yield d["pu0"], d["pu1"], d[low], d[high]


def tongue_section(d):
    """Язычок под 45° у торца: (u, v наружу)."""
    a, H = d["L"] - d["c"], d["th"]
    return [(a, 0), (a - H, H), (a - H - TONGUE, H - TONGUE), (a - 2 * TONGUE, 0)]


def check(dims, length):
    _need(dims, KEYS, "литой соединитель")
    _positive(dims, KEYS)
    L, B, t, s, h, c, w = (dims[k] for k in KEYS[:7])
    if not c <= h <= t < L / 2 or not 2 * s < B:
        raise ShapeError("Полки, стенки и торцы соединителя не складываются: нужно c ≤ h ≤ t и 2·s < B")
    half = B / 2 - s
    if not all(abs(col) + w / 2 < half for col in columns(dims)):
        raise ShapeError("Паз должен помещаться между боковыми стенками")
    end = 0
    for x1, x1o, x2, x2o in slots(dims):
        if not t <= x1 < x2 <= L + h - t or not c <= x1o <= x1 or not x2 <= x2o <= L - c or x1o <= end:
            raise ShapeError("Паз выходит за свободную часть полки")
        end = x2o
    heel = dims.get("heel", 0)
    if heel and not (c <= heel <= dims["x1o"] and heel <= 2 * t and not dims.get("pitch")):
        raise ShapeError("Скос пятки должен быть не больше начала паза")
    if dims.get("pitch") and (dims["x1o"] != dims["x1"] or dims["x2o"] != dims["x2"]):
        raise ShapeError("У соединителя с двумя рядами пазы прямые")
    notch = dims.get("nl", 0)
    if notch and not (c <= notch and t - h <= notch and 0 < dims["n0"] < dims["n1"] <= half):
        raise ShapeError("Пазы у торца должны помещаться между стенками")
    if "th" in dims:
        _need(dims, ("th", "tw"), "фиксирующий язычок")
        far = dims["L"] - c - 2 * TONGUE
        if not all(x2o < far for _, _, _, x2o in slots(dims)):
            raise ShapeError("Язычок должен стоять дальше паза")
        if notch and any(abs(col) + dims["tw"] / 2 > dims["n0"] and abs(col) - dims["tw"] / 2 < dims["n1"]
                         for col in columns(dims)):
            raise ShapeError("Язычок попадает в паз у торца")
    if "pd" in dims:
        previous = w / 2 + abs(columns(dims)[-1]) if not dims.get("pitch") else 0
        for u0, u1, y0, y1 in pockets(dims):
            if not (dims["pd"] < h and dims["pd"] <= u0 < u1 <= L - max(c, notch) and c <= u0
                    and previous <= y0 < y1 <= half):
                raise ShapeError("Углубления полки выходят за её пределы")
            if dims.get("pitch") and any(y0 < abs(col) + w / 2 and y1 > abs(col) - w / 2 for col in columns(dims)):
                raise ShapeError("Углубление пересекает паз")
            previous = y1


def volume(dims, length):
    L, B, t, s, h, c, w = (dims[k] for k in KEYS[:7])
    value = B * _area(outline(dims)) - (B - 2 * s) * _area(inner(dims))
    for x1, x1o, x2, x2o in slots(dims):
        value -= 2 * len(columns(dims)) * w * t * ((x2 - x1) + (x2o - x1o)) / 2
    heel = dims.get("heel", 0)
    if heel:
        value -= w * (heel ** 2 - c ** 2) / 2
    if "pd" in dims:
        value -= 4 * dims["pd"] * sum((u1 - u0) * (y1 - y0) for u0, u1, y0, y1 in pockets(dims))
    notch = dims.get("nl", 0)
    if notch:
        step = t - h
        area = t * notch - step ** 2 / 2 - c ** 2 / 2
        value -= 4 * (dims["n1"] - dims["n0"]) * area
    if "th" in dims:
        value += 2 * len(columns(dims)) * dims["tw"] * _area(tongue_section(dims))
    return value


def build(part, dims, length):
    L, B, t, s, h, c, w = (dims[k] for k in KEYS[:7])
    with part.sketch("XOZ") as blank:
        blank.polyline([(x, -z) for x, z in outline(dims)])
    part.extrude(blank, B, direction="middle")
    with part.sketch("XOZ") as cavity:
        cavity.polyline([(x, -z) for x, z in inner(dims)])
    part.cut_extrude(cavity, B - 2 * s, direction="middle")
    heel = dims.get("heel", 0)
    if not dims.get("pitch"):
        # по одному эскизу на полку: паз с наклонным краем на ширину w
        x1, x1o, x2, x2o = next(slots(dims))
        profile = [(x1o, 0), (x2o, 0), (x2, t), (x1, t)]
        for swap in (False, True):
            with part.sketch("XOZ") as slot:
                slot.polyline([((z, -x) if swap else (x, -z)) for x, z in profile])
            part.cut_extrude(slot, w, direction="middle")
        if heel:
            with part.sketch("XOZ") as corner:
                corner.polyline([(0, 0), (heel, 0), (0, -heel)])
            part.cut_extrude(corner, w, direction="middle")
    # XOY: эскиз (x, y), YOZ: эскиз (-z, y); знак переводит u в координату эскиза
    for plane, sign in (("XOY", 1), ("YOZ", -1)):
        inward = "normal" if sign > 0 else "reverse"
        outward = "reverse" if sign > 0 else "normal"

        def rect(sketch, u0, u1, y0, y1):
            sketch.rect(min(sign * u0, sign * u1), y0, u1 - u0, y1 - y0)

        straight = list(slots(dims)) if dims.get("pitch") else []
        if straight:
            with part.sketch(plane) as sk:
                for x1, _, x2, _ in straight:
                    for col in columns(dims):
                        rect(sk, x1, x2, col - w / 2, col + w / 2)
            part.cut_extrude(sk, t, direction=inward)
        if "pd" in dims:
            with part.sketch(plane) as sk:
                for u0, u1, y0, y1 in pockets(dims):
                    rect(sk, u0, u1, y0, y1)
                    rect(sk, u0, u1, -y1, -y0)
            part.cut_extrude(sk, dims["pd"], direction=inward)
        if dims.get("nl"):
            with part.sketch(plane) as sk:
                for y0, y1 in ((dims["n0"], dims["n1"]), (-dims["n1"], -dims["n0"])):
                    rect(sk, L - dims["nl"], L, y0, y1)
            part.cut_extrude(sk, t, direction=inward)
        if "th" in dims and dims.get("pitch"):
            with part.sketch(plane) as sk:
                for col in columns(dims):
                    # прямой язычок той же площади сечения, что и наклонный
                    height = dims["th"]
                    size = _area(tongue_section(dims)) / height
                    rect(sk, L - c - size, L - c, col - dims["tw"] / 2, col + dims["tw"] / 2)
            part.extrude(sk, dims["th"], direction=outward)
    if "th" in dims and not dims.get("pitch"):
        for swap in (False, True):
            with part.sketch("XOZ") as sk:
                sk.polyline([((-v, -u) if swap else (u, v)) for u, v in tongue_section(dims)])
            part.extrude(sk, dims["tw"], direction="middle")


def draw(dims, length=None):
    """Боковой вид и вид на полку."""
    from .drawing import HIDDEN, Line, _finish, _poly, _rect, dim_h, dim_v, num
    L, B, t = dims["L"], dims["B"], dims["t"]
    gap = max(L, B) / 8
    offset = L + 2 * gap
    prims = _poly(outline(dims))
    prims += [Line(t, t, t, L + dims["h"] - t, HIDDEN), Line(t, t, L + dims["h"] - t, t, HIDDEN)]
    prims += _rect(offset, 0, offset + B, L)
    for x in (dims["s"], B - dims["s"]):
        prims.append(Line(offset + x, dims["h"], offset + x, L, HIDDEN))
    for col in columns(dims):
        centre = offset + B / 2 + col
        for x1, _, x2, _ in slots(dims):
            prims += _rect(centre - dims["w"] / 2, x1, centre + dims["w"] / 2, x2)
    dim_h(prims, 0, L, 0, -gap, f"L {num(L)}", gap / 3)
    dim_h(prims, offset, offset + B, L, L + gap, f"B {num(B)}", gap / 3)
    dim_v(prims, 0, t, 0, -gap, f"t {num(t)}", gap / 3)
    return _finish(prims, [(-2 * gap, -2 * gap, offset + B + gap, L + 2 * gap)])


SHAPES = {"corner_gusset": Shape("corner_gusset", "Соединитель угловой литой", KEYS, False, "", check, volume, build,
                                 volume_tol=1e-4)}
DRAWERS = {"corner_gusset": draw}
LEGENDS = {"corner_gusset": [
    ("L", "длина полки", "L"), ("B", "ширина соединителя", "B"), ("t", "толщина полки", "t"),
    ("s", "толщина боковой стенки", "s"), ("h", "высота торца", "h"), ("w", "ширина паза под винт", "w"),
    ("x1", "начало паза от угла", "x1"), ("x2", "конец паза от угла", "x2")]}
