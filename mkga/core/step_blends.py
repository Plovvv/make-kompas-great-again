"""Скругления, фаски и наклонные срезы рёбер призмы: убрать их из тела и вернуть операциями (A31).

    sharp, blends = defeature(faces, along=2)   # грани тела с острыми рёбрами
    blends.delta                                # насколько острое тело объёмнее настоящего, мм³ (по формулам)
    blends.ops()                                # операции рецепта с селекторами рёбер

Распознаются между взаимно перпендикулярными гранями:

- цилиндр в четверть оборота (скругление прямого ребра) и плоскость под 45° (фаска d×d);
- наклонная плоскость под другим углом (фаска с неравными катетами, скос): треугольная призма вдоль ребра,
  её строит `step_recipe` отдельным эскизом и вырезом (во внутреннем углу выдавливанием), направление катетов
  при этом не зависит от того, как КОМПАС обойдёт ребро;
- конус 45° и тор в четверть трубки (фаска и скругление круговой кромки или дуги контура);
- сферический уголок там, где сходятся три скругления.

Объём снятого и добавленного материала считается по формулам, отдельно от объёма тела по граням: если они не
сходятся, деталь не распознана. Всё, что сюда не подходит, отклоняется (`StepError`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .stepfile import Edge, Face, StepError, Vec, add, dot, mul, norm, sub, unit

TOL = 1e-4
TAU = 2 * math.pi
SQRT_HALF = math.sqrt(0.5)

#: Площадь сечения снятого уголка между перпендикулярными гранями, в долях size².
_AREA = {"fillet": 1.0 - math.pi / 4.0, "chamfer": 0.5}
#: Расстояние от угла до центра тяжести этого сечения по каждой грани, в долях size.
_CENTROID = {"fillet": 1.0 - 2.0 / (3.0 * (4.0 - math.pi)), "chamfer": 1.0 / 3.0}
#: Что вычесть из суммы «площадь × длина» в углу, где сходятся 2 или 3 ребра, в долях size³.
_CORNER = {("fillet", 2): 5.0 / 3.0 - math.pi / 2.0, ("fillet", 3): 2.0 - 7.0 * math.pi / 12.0,
           ("chamfer", 2): 1.0 / 3.0, ("chamfer", 3): 3.0 / 4.0}


def _principal(direction: Vec) -> int | None:
    for k in range(3):
        if abs(abs(direction[k]) - 1.0) < 1e-6:
            return k
    return None


def _key(point: Vec) -> tuple[float, ...]:
    return tuple(round(c, 3) + 0.0 for c in point)


def _near(a: Vec, b: Vec, tol: float = TOL) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _set(point: Vec, coords: dict[int, float]) -> Vec:
    return tuple(coords.get(i, point[i]) for i in range(3))


@dataclass
class _LineBlend:
    kind: str                   # "fillet" | "chamfer" | "wedge"
    size: float                 # радиус или катет
    convex: bool                # True: материал снят, False: добавлен во внутреннем углу
    axis: int                   # ось ребра
    coords: dict[int, float]    # положение острого ребра по двум другим осям
    pieces: list[tuple[Vec, Vec]]   # куски касательной линии на одной из граней
    legs: dict[int, float] = field(default_factory=dict)    # скос: катет по каждой из двух осей (со знаком)


@dataclass
class _ArcBlend:
    kind: str
    size: float
    convex: bool
    axis: int
    center: Vec                 # центр острой кромки
    radius: float               # её радиус
    sweep: float                # угол (2π: полная окружность)
    side: float                 # +1: сечение снаружи радиуса, -1: внутри
    moves: dict = field(default_factory=dict)   # (центр, радиус) старой окружности -> новая


@dataclass
class Blends:
    lines: list[_LineBlend] = field(default_factory=list)
    arcs: list[_ArcBlend] = field(default_factory=list)
    delta: float = 0.0
    selectors: list[tuple[str, float, dict]] = field(default_factory=list)
    #: треугольные призмы скосов: (ось ребра, начало, конец по оси, три вершины сечения, снят ли материал)
    wedges: list[tuple[int, float, float, list[Vec], bool]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.lines or self.arcs)

    def ops(self, shift: Vec = (0.0, 0.0, 0.0)) -> list[dict]:
        """Операции рецепта: по одной на вид и размер, чтобы углы сходились, как в исходном теле."""
        groups: dict[tuple[str, float], list[dict]] = {}
        for kind, size, selector in self.selectors:
            moved = dict(selector)
            moved["at"] = {name: _r(value + shift["xyz".index(name)]) for name, value in selector["at"].items()}
            found = groups.setdefault((kind, round(size, 6)), [])
            if moved not in found:
                found.append(moved)
        ops = []
        for (kind, size), selectors in sorted(groups.items()):
            edges = selectors[0] if len(selectors) == 1 else {"any": selectors}
            ops.append({"op": kind, "edges": edges, "radius" if kind == "fillet" else "distance": _r(size)})
        return ops


def _r(value: float) -> float | int:
    value = round(value, 6) + 0.0
    return int(value) if value == int(value) else value


# --- поиск ---------------------------------------------------------------------------------------------

def _neighbour_axis(faces: list[Face], skip: Face, start: Vec, end: Vec) -> int | None:
    """Ось нормали плоской грани, у которой есть то же ребро."""
    for face in faces:
        if face is skip or face.surface.kind != "plane":
            continue
        for edge in face.edges():
            if edge.kind == "line" and ((_near(edge.start, start) and _near(edge.end, end))
                                        or (_near(edge.start, end) and _near(edge.end, start))):
                return _principal(face.surface.axis)
    return None


def _along_lines(face: Face, a: int) -> list[Edge]:
    return [e for e in face.edges() if e.kind == "line" and _principal(unit(sub(e.end, e.start))) == a]


def _cylinder_blend(face: Face) -> _LineBlend | None:
    s = face.surface
    a = _principal(s.axis)
    if a is None:
        return None
    sides: dict[tuple[int, int], list[tuple[Vec, Vec]]] = {}
    for edge in _along_lines(face, a):
        radial = [edge.start[i] - s.origin[i] if i != a else 0.0 for i in range(3)]
        i = max(range(3), key=lambda n: abs(radial[n]))
        if abs(abs(radial[i]) - s.radius) > TOL or any(abs(radial[n]) > TOL for n in range(3) if n != i):
            return None
        sides.setdefault((i, 1 if radial[i] > 0 else -1), []).append((edge.start, edge.end))
    if len(sides) != 2:
        return None
    ((i, si), first), ((j, sj), _) = sorted(sides.items())
    if i == j:
        return None
    ends = [e for e in face.edges() if e.kind in ("arc", "ellipse")]
    for edge in ends:                                   # четверть оборота, а не три четверти
        middle = edge.point(0.5)
        if (middle[i] - s.origin[i]) * si < 0 or (middle[j] - s.origin[j]) * sj < 0 or edge.sweep > math.pi:
            return None
    if not ends:
        return None
    coords = {i: s.origin[i] + si * s.radius, j: s.origin[j] + sj * s.radius}
    return _LineBlend("fillet", s.radius, face.outward, a, coords, first)


def _plane_blend(faces: list[Face], face: Face) -> _LineBlend | None:
    normal = mul(face.surface.axis, 1.0 if face.outward else -1.0)
    zero = [i for i in range(3) if abs(normal[i]) < 1e-6]
    if len(zero) != 1:
        return None
    a = zero[0]
    i, j = (n for n in range(3) if n != a)
    sides: dict[tuple, list[tuple[Vec, Vec]]] = {}
    for edge in _along_lines(face, a):
        sides.setdefault((round(edge.start[i], 4), round(edge.start[j], 4)), []).append((edge.start, edge.end))
    if len(sides) != 2:
        return None
    found: dict[int, list[tuple[Vec, Vec]]] = {}
    for pieces in sides.values():
        axis = _neighbour_axis(faces, face, *pieces[0])
        if axis is None:
            return None
        found[axis] = pieces
    if set(found) != {i, j}:
        return None
    on_i, on_j = found[i][0][0], found[j][0][0]        # линия на грани с нормалью i и на грани с нормалью j
    coords = {i: on_i[i], j: on_j[j]}
    leg_i, leg_j = on_j[i] - coords[i], on_i[j] - coords[j]
    if min(abs(leg_i), abs(leg_j)) < TOL:
        return None
    convex = leg_i * normal[i] < 0
    if (leg_j * normal[j] < 0) != convex:
        return None
    if abs(abs(leg_i) - abs(leg_j)) <= TOL:
        return _LineBlend("chamfer", abs(leg_i), convex, a, coords, found[i])
    return _LineBlend("wedge", max(abs(leg_i), abs(leg_j)), convex, a, coords, found[i], {i: leg_i, j: leg_j})


def _arc_blend(faces: list[Face], face: Face) -> _ArcBlend | None:
    """Конус 45° или тор между плоскостью и соосным цилиндром."""
    s = face.surface
    a = _principal(s.axis)
    if a is None or (s.kind == "cone" and abs(abs(s.slope) - 1.0) > 1e-6) or (s.kind == "torus" and not s.radius):
        return None
    center = lambda level: _set(s.origin, {a: level})   # noqa: E731
    circles: dict[tuple[float, float], list[Edge]] = {}
    for edge in face.edges():
        if edge.kind == "arc" and _principal(edge.normal) == a and _near(center(edge.center[a]), edge.center):
            circles.setdefault((round(edge.center[a], 4), round(edge.radius, 4)), []).append(edge)
    if len(circles) != 2:
        return None

    def on(edge: Edge, kind: str) -> Face | None:
        for other in faces:
            o = other.surface
            if other is face or o.kind != kind or _principal(o.axis) != a:
                continue
            if kind == "cylinder" and (not _near(_set(o.origin, {a: 0.0}), center(0.0))
                                       or abs(o.radius - edge.radius) > TOL):
                continue
            for item in other.edges():
                if item.kind == "arc" and _near(item.center, edge.center) and abs(item.radius - edge.radius) < TOL:
                    return other
        return None

    for flat_key, wall_key in (tuple(circles), tuple(circles)[::-1]):
        flat, wall = circles[flat_key][0], circles[wall_key][0]
        cylinder = on(wall, "cylinder")
        if cylinder is None or on(flat, "plane") is None:
            continue
        level, radius = flat.center[a], wall.radius
        size = abs(flat.radius - radius)
        if size < TOL or abs(size - abs(wall.center[a] - level)) > TOL:
            return None
        if s.kind == "torus" and (abs(size - s.minor) > TOL or abs(s.radius - flat.radius) > TOL):
            return None
        sweep = sum(e.sweep for e in circles[flat_key])
        if abs(sweep - sum(e.sweep for e in circles[wall_key])) > 1e-4 or sweep > TAU + 1e-4:
            return None
        side = 1.0 if flat.radius > radius else -1.0
        convex = cylinder.outward == (side < 0)
        moves = {(_key(flat.center), round(flat.radius, 3)): (flat.center, radius),
                 (_key(wall.center), round(wall.radius, 3)): (flat.center, radius)}
        return _ArcBlend("chamfer" if s.kind == "cone" else "fillet", size, convex, a, flat.center, radius,
                         min(sweep, TAU), side, moves)
    return None


# --- убрать из тела ------------------------------------------------------------------------------------

def defeature(faces: list[Face], along: int | None, *, lines: bool = True,
              keep_axis=None) -> tuple[list[Face], Blends]:
    """Грани тела без скруглений и фасок и то, что убрано.

    along: ось выдавливания; прямые скругления вдоль неё остаются частью контура (None: убирать все).
    lines=False: только круговые кромки. keep_axis(a, точка): круговые кромки на этой оси не трогать.
    """
    blends = Blends()
    removed: set[int] = set()
    coords: dict[tuple, dict[int, float]] = {}
    new_points: dict[tuple, Vec] = {}

    def constrain(point: Vec, values: dict[int, float]) -> None:
        entry = coords.setdefault(_key(point), {})
        for axis, value in values.items():
            if axis in entry and abs(entry[axis] - value) > TOL:
                raise StepError("скругления или фаски сходятся так, что острое ребро не восстановить")
            entry[axis] = value

    for face in faces:
        s = face.surface
        if lines and s.kind in ("cylinder", "plane"):
            found = _cylinder_blend(face) if s.kind == "cylinder" else _plane_blend(faces, face)
            if found is None or found.axis == along:
                continue
            blends.lines.append(found)
            removed.add(id(face))
            for edge in face.edges():
                for point in (edge.start, edge.end):
                    constrain(point, found.coords)
        elif s.kind in ("cone", "torus"):
            arc = _arc_blend(faces, face)
            if arc is None or (keep_axis and keep_axis(arc.axis, arc.center)):
                continue
            blends.arcs.append(arc)
            removed.add(id(face))
    moves: dict = {}
    for arc in blends.arcs:
        moves.update(arc.moves)
    if not blends:
        return faces, blends

    def moved_circle(edge: Edge):
        return moves.get((_key(edge.center), round(edge.radius, 3))) if edge.kind == "arc" else None

    # новые положения вершин на передвинутых окружностях
    for face in faces:
        for edge in face.edges():
            target = moved_circle(edge)
            if target and id(face) not in removed:
                center, radius = target
                for point in (edge.start, edge.end):
                    offset = sub(point, edge.center)
                    new_points[_key(point)] = add(center, mul(offset, radius / edge.radius))

    def move(point: Vec) -> Vec:
        return _set(new_points.get(_key(point), point), coords.get(_key(point), {}))

    def rebuild(edge: Edge) -> Edge | None:
        start, end = move(edge.start), move(edge.end)
        target = moved_circle(edge)
        if target:
            return Edge("arc", start, end, target[0], edge.normal, target[1], edge.sweep)
        changed = not (_near(start, edge.start) and _near(end, edge.end))
        if edge.kind == "line":
            return None if _near(start, end) else Edge("line", start, end)
        if not changed:
            return edge
        if _near(start, end, 1e-3) and edge.sweep < TAU - 1e-6:
            return None                                 # торцевая дуга скругления стянулась в вершину
        raise StepError("скругление или фаска упирается в криволинейную грань: такое не распознаётся")

    sharp: list[Face] = []
    for face in faces:
        if id(face) in removed:
            continue
        s = face.surface
        if s.kind == "torus" and not s.radius and face.edges() and all(
                _key(e.start) in coords for e in face.edges()):
            continue                                    # сферический уголок трёх скруглений
        loops = [[new for new in (rebuild(edge) for edge in loop) if new] for loop in face.loops]
        loops = [loop for loop in loops if loop]
        if loops:
            sharp.append(Face(s, face.outward, loops))
    _measure(blends, move)
    _check_selectors(blends, sharp)
    return sharp, blends


def _measure(blends: Blends, move) -> None:
    """Объём по формулам и селекторы рёбер."""
    corners: dict[tuple, list[_LineBlend]] = {}
    for blend in blends.lines:
        sign = 1.0 if blend.convex else -1.0
        if blend.kind == "wedge":
            first, second = blend.legs.values()
            area = abs(first * second) / 2
        else:
            area = _AREA[blend.kind] * blend.size ** 2
        for start, end in blend.pieces:
            a, b = move(start), move(end)
            blends.delta += sign * area * norm(sub(a, b))
            for point in (a, b):
                corners.setdefault(_key(point), []).append(blend)
        if blend.kind == "wedge":
            _wedges(blends, blend, move)
        else:
            blends.selectors.append((blend.kind, blend.size, {
                "kind": "line", "at": {"xyz"[i]: value for i, value in sorted(blend.coords.items())}}))
    for found in corners.values():
        by_axis = {blend.axis: blend for blend in found}
        if len(by_axis) < 2:
            continue
        first = found[0]
        if any(b.kind == "wedge" for b in found):
            blends.delta -= (1.0 if first.convex else -1.0) * _wedge_overlap(list(by_axis.values()), found)
            continue
        if any(b.kind != first.kind or abs(b.size - first.size) > TOL or b.convex != first.convex
               for b in by_axis.values()):
            raise StepError("в одном углу сходятся разные скругления или фаски: такое не распознаётся")
        sign = 1.0 if first.convex else -1.0
        blends.delta -= sign * _CORNER[(first.kind, len(by_axis))] * first.size ** 3
    for blend in blends.arcs:
        sign = 1.0 if blend.convex else -1.0
        centroid = blend.radius + blend.side * _CENTROID[blend.kind] * blend.size
        blends.delta += sign * _AREA[blend.kind] * blend.size ** 2 * blend.sweep * centroid
        blends.selectors.append((blend.kind, blend.size, {
            "kind": "circle" if blend.sweep > TAU - 1e-4 else "arc", "radius": _r(blend.radius),
            "at": {"xyz"[blend.axis]: blend.center[blend.axis]}}))


def _wedges(blends: Blends, blend: _LineBlend, move) -> None:
    """Треугольные призмы одного скоса: по одной на каждый непрерывный участок ребра."""
    a = blend.axis
    spans: list[list[float]] = []
    for low, high in sorted(sorted((move(s)[a], move(e)[a])) for s, e in blend.pieces):
        if spans and low <= spans[-1][1] + TOL:
            spans[-1][1] = max(spans[-1][1], high)
        else:
            spans.append([low, high])
    corner = _set((0.0, 0.0, 0.0), blend.coords)
    triangle = [corner] + [_set(corner, {i: blend.coords[i] + leg}) for i, leg in sorted(blend.legs.items())]
    blends.wedges += [(a, low, high, triangle, blend.convex) for low, high in spans]


def _wedge_overlap(pair: list[_LineBlend], found: list[_LineBlend]) -> float:
    """Общий объём двух скосов, сходящихся в углу на одной грани (иначе отказ)."""
    refusal = StepError("скосы сходятся в одном углу так, что такое не распознаётся")
    if len(pair) != 2 or len(found) != 2 or any(b.kind != "wedge" for b in pair) or pair[0].convex != pair[1].convex:
        raise refusal
    one, two = pair
    common = 3 - one.axis - two.axis                        # ось, по которой у обоих скосов есть катет
    first, second = one.legs[common], two.legs[common]
    if first * second < 0:
        raise refusal
    low, high = abs(first), abs(second)
    depth = min(low, high)
    shape = depth - depth ** 2 / 2 * (1 / low + 1 / high) + depth ** 3 / (3 * low * high)
    return abs(one.legs[two.axis] * two.legs[one.axis]) * shape


def _check_selectors(blends: Blends, sharp: list[Face]) -> None:
    """Селектор не должен захватывать рёбра, которые в исходном теле остались острыми."""
    edges = [edge for face in sharp for edge in face.edges()]
    for blend in blends.lines:
        if blend.kind == "wedge":                       # строится своим эскизом, селектора нет
            continue
        a = blend.axis
        covered = [sorted((s[a], e[a])) for other in blends.lines
                   if other.kind != "wedge" and other.axis == a and all(abs(other.coords[i] - v) < TOL for i, v in blend.coords.items())
                   for s, e in other.pieces]
        low = min(c[0] for c in covered) - blend.size - TOL
        high = max(c[1] for c in covered) + blend.size + TOL
        for edge in edges:
            if edge.kind != "line" or any(abs(p[i] - v) > TOL for p in (edge.start, edge.end)
                                          for i, v in blend.coords.items()):
                continue
            first, last = sorted((edge.start[a], edge.end[a]))
            if first < low or last > high:
                raise StepError("на одной прямой есть и скруглённое, и острое ребро: выбрать их по отдельности нельзя")
    for blend in blends.arcs:
        a = blend.axis
        same = [o for o in blends.arcs if o.axis == a and abs(o.radius - blend.radius) < TOL
                and abs(o.center[a] - blend.center[a]) < TOL]
        for edge in edges:
            if (edge.kind == "arc" and _principal(edge.normal) == a and abs(edge.radius - blend.radius) < TOL
                    and abs(edge.center[a] - blend.center[a]) < TOL
                    and not any(_near(edge.center, o.center) for o in same)):
                raise StepError("есть кромка того же радиуса без скругления или фаски: выбрать их по отдельности нельзя")
