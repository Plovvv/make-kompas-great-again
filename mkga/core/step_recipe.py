"""Простая деталь из STEP в рецепт с деревом построения (A31). Без КОМПАСа.

    result = convert(path)          # Converted: result.recipe, result.method, result.notes

Распознаются:

- **призматические детали** вдоль X, Y или Z (плиты, уголки, профили, ступени, карманы): выдавливания и вырезы;
- **тела вращения** вокруг X, Y или Z (валы, втулки, фаски на них): один эскиз и вращение;
- **круглые отверстия** вдоль X, Y или Z на плоских гранях, в том числе поперёк направления выдавливания,
  с конусом сверла на дне (вырез по сечениям);
- **скругления и фаски** на рёбрах призмы и на круговых кромках (`mkga.core.step_blends`), на телах вращения
  скругления идут дугами прямо в профиль;
- **отверстия поперёк** вала или трубы: сквозные и глухие (с плоским дном или конусом сверла);
- **скосы** на рёбрах призмы (наклонная плоскость между двумя перпендикулярными гранями, в том числе фаска
  с неравными катетами): треугольный эскиз и вырез вдоль ребра.

Всё прочее (прочие наклонные грани, сплайны, пересекающиеся между собой отверстия, сборки) отклоняется с причиной (`StepError`): импортированное тело вместо построения не подставляется никогда (правило T17).

Проверка дважды: здесь объём построения по формулам сверяется с объёмом тела из файла, а при построении
`mkga.core.recipe_build` сверяет объём и габарит КОМПАСа с `expect` рецепта.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .recipe import MAX_ABS_VALUE, MAX_OPS, MAX_SHAPES, validate
from .step_blends import defeature as defeature_blends
from .stepfile import Face, Solid, StepError, Vec, add, cross, dot, mul, norm, read_solid, sub, unit

TOL = 1e-5                      # мм: совпадение точек, уровней, радиусов
ANGLE_TOL = 1e-6
VOLUME_TOL = 1e-3               # относительный допуск объёма (в рецепте он же)
BBOX_TOL_MM = 0.01
CROSS_VOLUME_TOL = 2e-3         # КОМПАС неточно считает массу там, где пересекаются цилиндры (docs/MODEL3D.md)
TIP_RADIUS = 0.01               # КОМПАС не сводит сечение в точку: вершина сверла это кружок такого радиуса
TAU = 2 * math.pi

AXES3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
#: ось нормали -> (плоскость, оси x и y эскиза, нормаль). Замер v25: docs/MODEL3D.md «Оси эскиза на плоскостях».
FRAMES = {
    2: ("XOY", (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    1: ("XOZ", (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    0: ("YOZ", (0.0, 0.0, -1.0), (0.0, -1.0, 0.0), (-1.0, 0.0, 0.0)),
}


@dataclass
class Converted:
    recipe: dict
    method: str                 # «выдавливание вдоль Z», «вращение вокруг OY»
    volume_mm3: float
    bbox_mm: tuple[float, ...]
    notes: list[str] = field(default_factory=list)


@dataclass
class _Hole:
    axis: int                   # ось отверстия 0..2
    center: Vec                 # точка на оси (координата вдоль оси не важна)
    radius: float
    low: float                  # начало и конец по координате вдоль оси (+X, +Y, +Z)
    high: float
    tip: tuple[float, float, float] | None = None   # конус сверла на дне: (уровень дна, куда идёт +-1, высота)


@dataclass
class _Cross:
    """Поперечное сквозное отверстие в круглой детали."""

    axis: int                   # ось отверстия
    host_axis: int              # ось детали
    center: Vec                 # точка оси отверстия (координата вдоль неё не важна)
    radius: float
    outer: float                # радиус детали в месте отверстия
    host: Vec                   # точка на оси детали
    side: int                   # 0: насквозь, +1 или -1: одна стенка трубы или глухое отверстие с этой стороны
    volume: float
    bottom: float | None = None     # глухое: координата дна вдоль оси отверстия
    tip: float = 0.0                # глухое: высота конуса сверла за дном


@dataclass
class _Plan:
    ops: list[dict]
    volume: float               # объём по построению
    method: str
    shift: Vec = (0.0, 0.0, 0.0)


def _r(value: float, digits: int = 6) -> float | int:
    value = round(value, digits)
    return int(value) if value == int(value) else value


def _principal(direction: Vec) -> int | None:
    for k in range(3):
        if abs(abs(direction[k]) - 1.0) < ANGLE_TOL:
            return k
    return None


def _off_axis(point: Vec, origin: Vec, k: int) -> float:
    """Расстояние от точки до прямой через origin вдоль оси k."""
    return math.hypot(*(point[i] - origin[i] for i in range(3) if i != k))


def _points(face: Face):
    for edge in face.edges():
        yield edge.start
        yield edge.end


# --- отверстия ----------------------------------------------------------------------------------------

def _find_holes(faces: list[Face], keep) -> list[tuple[_Hole, list[Face]]]:
    """Полные отверстия (вогнутые цилиндры на 360°) вдоль X, Y, Z, кроме тех, что оставляет `keep`."""
    groups: list[tuple[_Hole, list[Face]]] = []
    for face in faces:
        s = face.surface
        if s.kind != "cylinder" or face.outward:
            continue
        k = _principal(s.axis)
        if k is None or keep(k, s.origin):
            continue
        values = [p[k] for p in _points(face)]
        if not values:
            continue
        low, high = min(values), max(values)
        for hole, members in groups:
            if (hole.axis == k and _off_axis(s.origin, hole.center, k) < TOL and abs(hole.radius - s.radius) < TOL
                    and abs(hole.low - low) < TOL and abs(hole.high - high) < TOL):
                members.append(face)
                break
        else:
            groups.append((_Hole(k, s.origin, s.radius, low, high), [face]))

    def full(hole: _Hole, members: list[Face]) -> bool:
        swept = {hole.low: 0.0, hole.high: 0.0}
        for face in members:
            for edge in face.edges():
                if edge.kind == "line":
                    if _principal(unit(sub(edge.end, edge.start))) != hole.axis:
                        return False
                    continue
                if (edge.kind != "arc" or _principal(edge.normal) != hole.axis
                        or _off_axis(edge.center, hole.center, hole.axis) > TOL):
                    return False
                for level in swept:
                    if abs(edge.center[hole.axis] - level) < TOL:
                        swept[level] += edge.sweep
                        break
                else:
                    return False
        return all(abs(total - TAU) < 1e-4 for total in swept.values())

    return [(hole, members) for hole, members in groups if full(hole, members)]


def _drill_tips(faces: list[Face], holes: list[_Hole]) -> set[int]:
    """Конусы сверла на дне отверстий: записать в отверстие и вернуть грани, которые надо убрать."""
    used: set[int] = set()
    for face in faces:
        s = face.surface
        if s.kind != "cone" or face.outward:
            continue
        k = _principal(s.axis)
        arcs = [edge for edge in face.edges() if edge.kind == "arc" and _principal(edge.normal) == k]
        if k is None or not arcs:
            continue
        for hole in holes:
            if (hole.axis != k or _off_axis(s.origin, hole.center, k) > TOL
                    or any(abs(edge.radius - hole.radius) > TOL for edge in arcs)):
                continue
            level = arcs[0].center[k]
            direction = -1.0 if abs(level - hole.low) < TOL else 1.0 if abs(level - hole.high) < TOL else 0.0
            if not direction:
                continue
            height = hole.radius / abs(s.slope)
            apex = level + direction * height
            if abs(s.radius + s.slope * s.axis[k] * (apex - s.origin[k])) > 1e-4:
                continue                                    # конус расширяется: это не вершина сверла
            hole.tip = (level, direction, height)
            used.add(id(face))
            break
    return used


def _defeature(faces: list[Face], keep) -> tuple[list[Face], list[_Hole]]:
    """Убрать отверстия: их стенки, дно и внутренние контуры на плоских гранях."""
    found = _find_holes(faces, keep)
    holes = [hole for hole, _ in found]
    removed = {id(face) for _, members in found for face in members}
    removed |= _drill_tips(faces, holes)

    def of_hole(loop) -> bool:
        return all(
            edge.kind == "arc" and any(
                _principal(edge.normal) == h.axis and _off_axis(edge.center, h.center, h.axis) < TOL
                and abs(edge.radius - h.radius) < TOL
                and min(abs(edge.center[h.axis] - h.low), abs(edge.center[h.axis] - h.high)) < TOL
                for h in holes)
            for edge in loop)

    rest: list[Face] = []
    for face in faces:
        if id(face) in removed:
            continue
        if face.surface.kind == "plane" and holes:
            loops = [loop for loop in face.loops if not of_hole(loop)]
            if not loops:
                continue
            face = Face(face.surface, face.outward, loops)
        rest.append(face)
    return rest, holes


def _hole_ops(holes: list[_Hole], shift: Vec, start: int) -> tuple[list[dict], float]:
    """Вырезы отверстий: по эскизу на каждую плоскость начала и глубину."""
    groups: dict[tuple, list[_Hole]] = {}
    for hole in holes:
        groups.setdefault((hole.axis, round(hole.low, 4), round(hole.high, 4)), []).append(hole)
    ops: list[dict] = []
    volume = 0.0
    for (k, _, _), members in sorted(groups.items()):
        plane, eu, ev, en = FRAMES[k]
        low, high = members[0].low + shift[k], members[0].high + shift[k]
        offset = min(low * en[k], high * en[k])
        circles = []
        for hole in members:
            center = add(hole.center, shift)
            circles.append({"circle": {"x": _r(dot(center, eu)), "y": _r(dot(center, ev)), "r": _r(hole.radius)}})
            volume += math.pi * hole.radius ** 2 * (high - low)
        for at in range(0, len(circles), MAX_SHAPES):
            name = f"h{start + len(ops) // 2 + 1}"
            sketch = {"op": "sketch", "id": name, "plane": plane, "shapes": circles[at:at + MAX_SHAPES]}
            if abs(offset) > TOL:
                sketch["offset"] = _r(offset)
            ops.append(sketch)
            ops.append({"op": "cut_extrude", "sketch": name, "depth": _r(high - low)})
    for number, hole in enumerate((h for h in holes if h.tip), 1):
        level, direction, height = hole.tip
        plane, eu, ev, en = FRAMES[hole.axis]
        center = add(hole.center, shift)
        names = []
        for suffix, at, radius in (("a", level, hole.radius), ("b", level + direction * height, TIP_RADIUS)):
            sketch = {"op": "sketch", "id": f"tip{start + number}{suffix}", "plane": plane,
                      "shapes": [{"circle": {"x": _r(dot(center, eu)), "y": _r(dot(center, ev)), "r": _r(radius)}}]}
            offset = (at + shift[hole.axis]) * en[hole.axis]
            if abs(offset) > TOL:
                sketch["offset"] = _r(offset)
            names.append(sketch["id"])
            ops.append(sketch)
        ops.append({"op": "loft", "sketches": names, "cut": True})
        volume += math.pi * hole.radius ** 2 * height / 3
    return ops, volume


# --- поперечные отверстия ------------------------------------------------------------------------------

def _cross_volume(radius: float, offset: float, outer: float, inner: float, side: int,
                  floor: float | None = None) -> float:
    """Объём, снятый отверстием радиуса radius в цилиндре outer (с расточкой inner), со смещением offset от оси.

    floor: глухое отверстие, расстояние от оси детали до плоского дна в сторону входа (меньше нуля: дно за осью).
    """
    steps = 200
    total = 0.0
    for index in range(steps):                  # u = offset + radius*sin(phi), средние прямоугольники
        phi = -math.pi / 2 + math.pi * (index + 0.5) / steps
        u = offset + radius * math.sin(phi)
        if floor is None:
            length = math.sqrt(outer * outer - u * u) - (math.sqrt(inner * inner - u * u) if inner else 0.0)
            length *= 1 if side else 2
        else:
            length = math.sqrt(outer * outer - u * u) - floor
        total += 2 * radius * radius * math.cos(phi) ** 2 * length
    return total * math.pi / steps


def _blind_bottom(faces: list[Face], j: int, origin: Vec, radius: float, members: list[Face]):
    """Дно глухого поперечного отверстия: (координата дна, высота конуса, грани дна) или None, если дна нет."""
    def rim(edge) -> bool:
        return (edge.kind == "arc" and _principal(edge.normal) == j and _off_axis(edge.center, origin, j) < TOL
                and abs(edge.radius - radius) < TOL)

    levels = [edge.center[j] for face in members for edge in face.edges() if rim(edge)]
    if not levels:
        return None
    level = levels[0]
    if any(abs(value - level) > TOL for value in levels):
        raise StepError("поперечное отверстие с уступами: такое не распознаётся")
    wall = {id(face) for face in members}
    bottom, height = [], 0.0
    for face in faces:
        s = face.surface
        edges = list(face.edges())
        if id(face) in wall or s.kind not in ("plane", "cone") or _principal(s.axis) != j:
            continue
        arcs = [edge for edge in edges if edge.kind == "arc"]
        if not arcs or not all(rim(edge) and abs(edge.center[j] - level) < TOL for edge in arcs):
            continue
        if s.kind == "plane" and len(arcs) != len(edges):
            continue
        if s.kind == "cone":
            height = radius / abs(s.slope)
        bottom.append(face)
    if not bottom or abs(sum(e.sweep for f in bottom for e in f.edges() if rim(e)) - TAU) > 1e-4:
        raise StepError("дно поперечного отверстия не распознано (поддерживаются плоское и конус сверла)")
    return level, height, bottom


def _cross_holes(faces: list[Face]) -> tuple[list[Face], list[_Cross]]:
    """Убрать сквозные отверстия поперёк круглой детали: их стенки и кривые рёбра на круглых гранях."""
    curved = lambda face: [e for e in face.edges() if e.kind == "other"]       # noqa: E731
    walls: list[tuple[int, Vec, float, list[Face]]] = []
    hosts: list[tuple[int, Face]] = []
    for face in faces:
        s = face.surface
        if not curved(face):
            continue
        k = _principal(s.axis)
        if s.kind != "cylinder" or k is None:
            raise StepError("кривые рёбра не на цилиндре: отверстие в такой поверхности не распознаётся")
        hosts.append((k, face))
    # стенка отверстия это та грань, у которой все кривые рёбра общие с более крупным цилиндром другой оси
    ends = lambda e: frozenset((tuple(round(c, 3) for c in e.start), tuple(round(c, 3) for c in e.end)))  # noqa: E731
    radius_of: dict[frozenset, list[float]] = {}
    for _, face in hosts:
        for edge in curved(face):
            radius_of.setdefault(ends(edge), []).append(face.surface.radius)
    rest_hosts: list[tuple[int, Face]] = []
    for k, face in hosts:
        s = face.surface
        if not face.outward and all(max(radius_of[ends(edge)]) > s.radius + TOL for edge in curved(face)):
            for axis, origin, radius, members in walls:
                if axis == k and _off_axis(s.origin, origin, k) < TOL and abs(radius - s.radius) < TOL:
                    members.append(face)
                    break
            else:
                walls.append((k, s.origin, s.radius, [face]))
        else:
            rest_hosts.append((k, face))
    if not walls or not rest_hosts:
        raise StepError("кривые рёбра: поддерживаются только сквозные отверстия поперёк круглой детали "
                        "(меньше её диаметра)")
    k = rest_hosts[0][0]
    host = rest_hosts[0][1].surface.origin
    if any(axis != k or _off_axis(face.surface.origin, host, k) > TOL for axis, face in rest_hosts):
        raise StepError("поперечные отверстия поддерживаются только в деталях с одной осью")

    crosses: list[_Cross] = []
    walls_bottom: list[Face] = []
    for j, origin, radius, members in walls:
        if j == k:
            raise StepError("отверстие вдоль оси с кривыми рёбрами: такое не распознаётся")
        t = 3 - j - k
        offset, along = origin[t] - host[t], origin[k]
        hit: set[tuple[float, int]] = set()
        for face in members:
            for edge in curved(face):
                for point in (edge.start, edge.end):
                    hit.add((round(_off_axis(point, host, k), 3), 1 if point[j] > host[j] else -1))
        radii = sorted({r for r, _ in hit}, reverse=True)
        sides = {side for _, side in hit}
        blind = _blind_bottom(faces, j, origin, radius, members)
        if blind and (len(radii) != 1 or len(sides) != 1):
            raise StepError("глухое поперечное отверстие выходит на разные поверхности: такое не распознаётся")
        outer, inner = radii[0], radii[1] if len(radii) == 2 else 0.0
        if len(radii) > 2 or hit != {(r, side) for r in radii for side in sides} \
                or (not inner and len(sides) != 2 and not blind):
            raise StepError("поперечное отверстие не насквозь или выходит на разные диаметры: такое не распознаётся")
        if abs(offset) + radius >= (inner or outer) - TOL:
            raise StepError("поперечное отверстие выходит за край детали или расточки")
        covered = any(min(values) <= along - radius and max(values) >= along + radius
                      for values in ([p[k] for p in _points(face)] for _, face in rest_hosts
                                     if face.outward and abs(face.surface.radius - outer) < 1e-2) if values)
        if not covered:
            raise StepError("поперечное отверстие выходит за круглую поверхность детали")
        outer = next(face.surface.radius for _, face in rest_hosts if abs(face.surface.radius - outer) < 1e-2)
        if inner:
            inner = next((face.surface.radius for _, face in rest_hosts if abs(face.surface.radius - inner) < 1e-2), 0.0)
            if not inner:
                raise StepError("поперечное отверстие: расточка не найдена")
        side = 0 if len(sides) == 2 else sides.pop()
        if not blind:
            crosses.append(_Cross(j, k, origin, radius, outer, host, side,
                                  _cross_volume(radius, offset, outer, inner, side)))
            continue
        bottom, height, bottom_faces = blind
        floor = side * (bottom - host[j])                       # от оси детали до дна в сторону входа
        half = math.sqrt(outer * outer - (abs(offset) + radius) ** 2)
        if not -half + TOL < floor - height or floor >= half - TOL:
            raise StepError("глухое поперечное отверстие: дно выходит на поверхность детали")
        volume = _cross_volume(radius, offset, outer, 0.0, side, floor) + math.pi * radius ** 2 * height / 3
        walls_bottom += bottom_faces
        crosses.append(_Cross(j, k, origin, radius, outer, host, side, volume, bottom, height))

    wall_ids = {id(face) for *_, members in walls for face in members} | {id(face) for face in walls_bottom}
    cleaned = []
    for face in faces:
        if id(face) in wall_ids:
            continue
        if curved(face):
            loops = [[e for e in loop if e.kind != "other"] for loop in face.loops]
            face = Face(face.surface, face.outward, [loop for loop in loops if loop])
        cleaned.append(face)
    return cleaned, crosses


def _cross_ops(crosses: list[_Cross], shift: Vec) -> list[dict]:
    ops: list[dict] = []
    for number, cross_hole in enumerate(crosses, 1):
        j = cross_hole.axis
        plane, eu, ev, en = FRAMES[j]
        center = add(cross_hole.center, shift)
        center = tuple(0.0 if i == j else center[i] for i in range(3))   # плоскость эскиза проходит через ось
        name = f"x{number}"
        ops.append({"op": "sketch", "id": name, "plane": plane, "shapes": [
            {"circle": {"x": _r(dot(center, eu)), "y": _r(dot(center, ev)), "r": _r(cross_hole.radius)}}]})
        depth = _r(cross_hole.outer + 1.0)
        if cross_hole.bottom is not None:           # глухое: эскиз на дне, вырез наружу
            level = cross_hole.bottom + shift[j]
            if abs(level) > TOL:
                ops[-1]["offset"] = _r(level * en[j])
            depth = _r(cross_hole.outer - cross_hole.side * (cross_hole.bottom - cross_hole.host[j]) + 1.0)
        if cross_hole.side:
            direction = "normal" if cross_hole.side * en[j] > 0 else "reverse"
            ops.append({"op": "cut_extrude", "sketch": name, "depth": depth, "direction": direction})
        else:
            ops.append({"op": "cut_extrude", "sketch": name, "depth": depth, "direction": "both", "depth2": depth})
        if cross_hole.tip:
            apex = cross_hole.bottom - cross_hole.side * cross_hole.tip + shift[j]
            names = []
            for suffix, level, radius in (("a", cross_hole.bottom + shift[j], cross_hole.radius),
                                          ("b", apex, TIP_RADIUS)):
                sketch = {"op": "sketch", "id": f"{name}{suffix}", "plane": plane, "shapes": [
                    {"circle": {"x": _r(dot(center, eu)), "y": _r(dot(center, ev)), "r": _r(radius)}}]}
                if abs(level) > TOL:
                    sketch["offset"] = _r(level * en[j])
                names.append(sketch["id"])
                ops.append(sketch)
            ops.append({"op": "loft", "sketches": names, "cut": True})
    return ops


# --- контуры на плоскости эскиза -----------------------------------------------------------------------
# Кусок контура: ("line", p, q) или ("arc", c, r, a0, sweep), дуга против часовой стрелки от a0.

def _ends(piece) -> tuple[tuple[float, float], tuple[float, float]]:
    if piece[0] == "line":
        return piece[1], piece[2]
    _, (cx, cy), r, a0, sweep = piece
    return ((cx + r * math.cos(a0), cy + r * math.sin(a0)),
            (cx + r * math.cos(a0 + sweep), cy + r * math.sin(a0 + sweep)))


def _near2(a, b, tol: float = 1e-4) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def _chain(pieces: list) -> list[list[tuple]]:
    """Куски -> замкнутые контуры; каждый элемент (кусок, идёт_ли_в_прямом_направлении)."""
    loops = [[(p, True)] for p in pieces if p[0] == "arc" and p[4] > TAU - ANGLE_TOL]
    free = [p for p in pieces if not (p[0] == "arc" and p[4] > TAU - ANGLE_TOL)]
    while free:
        first = free.pop()
        loop = [(first, True)]
        start, end = _ends(first)
        while not _near2(end, start):
            found = []
            for index, piece in enumerate(free):
                a, b = _ends(piece)
                if _near2(a, end):
                    found.append((index, True, b))
                elif _near2(b, end):
                    found.append((index, False, a))
            if len(found) != 1:
                raise StepError("сечение не складывается в замкнутые контуры (грани касаются или тело не простое)")
            index, forward, end = found[0]
            loop.append((free.pop(index), forward))
        loops.append(loop)
    return loops


def _merge(loop: list[tuple]) -> list[tuple]:
    """Склеить соседние отрезки на одной прямой и дуги одной окружности (грани в файле бывают разрезаны)."""
    def join(a, b):
        (pa, fa), (pb, fb) = a, b
        if pa[0] != pb[0]:
            return None
        if pa[0] == "line":
            s, m = _ends(pa) if fa else _ends(pa)[::-1]
            _, e = _ends(pb) if fb else _ends(pb)[::-1]
            u, v = (m[0] - s[0], m[1] - s[1]), (e[0] - m[0], e[1] - m[1])
            if abs(u[0] * v[1] - u[1] * v[0]) <= 1e-7 * math.hypot(*u) * math.hypot(*v) and u[0] * v[0] + u[1] * v[1] > 0:
                return ("line", s, e), True
            return None
        if not (_near2(pa[1], pb[1]) and abs(pa[2] - pb[2]) < TOL and fa == fb):
            return None
        first, second = (pa, pb) if fa else (pb, pa)
        sweep = min(first[4] + second[4], TAU)
        return ("arc", first[1], first[2], first[3], sweep), fa

    items = list(loop)
    changed = True
    while changed and len(items) > 1:
        changed = False
        for i in range(len(items)):
            j = (i + 1) % len(items)
            joined = join(items[i], items[j])
            if joined:
                items[i] = joined
                del items[j]
                changed = True
                break
    return items


def _sample(loop: list[tuple]) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for piece, forward in loop:
        if piece[0] == "line":
            run = list(_ends(piece))
        else:
            _, (cx, cy), r, a0, sweep = piece
            n = max(2, math.ceil(sweep / (math.pi / 36)))
            run = [(cx + r * math.cos(a0 + sweep * i / n), cy + r * math.sin(a0 + sweep * i / n)) for i in range(n + 1)]
        points.extend((run if forward else run[::-1])[:-1])
    return points


def _area(loop: list[tuple]) -> float:
    """Точная площадь контура (формула Грина; дуги без приближения)."""
    total = 0.0
    for piece, forward in loop:
        sign = 1.0 if forward else -1.0
        if piece[0] == "line":
            (x1, y1), (x2, y2) = _ends(piece)
            total += sign * (x1 * y2 - x2 * y1) / 2
        else:
            _, (cx, cy), r, a0, sweep = piece
            a1 = a0 + sweep
            total += sign * (r * r * sweep + cx * r * (math.sin(a1) - math.sin(a0))
                             - cy * r * (math.cos(a1) - math.cos(a0))) / 2
    return abs(total)


def _inside(point, polygon) -> bool:
    x, y = point
    result = False
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            result = not result
    return result


@dataclass
class _Loop:
    items: list[tuple]
    key: tuple
    area: float
    inner: bool = False


def _loops(pieces: list) -> list[_Loop]:
    result: list[_Loop] = []
    for chain in _chain(pieces):
        items = _merge(chain)
        key = []
        for piece, _ in items:
            if piece[0] == "line":
                key.append(("line", *sorted(tuple(round(c, 3) for c in p) for p in _ends(piece))))
            else:
                a0 = 0.0 if piece[4] > TAU - ANGLE_TOL else piece[3] % TAU
                key.append(("arc", *(round(c, 3) for c in piece[1]), round(piece[2], 3),
                            round(a0 % TAU, 4) % round(TAU, 4), round(piece[4], 4)))
        result.append(_Loop(items, tuple(sorted(key, key=repr)), _area(items)))
    samples = [_sample(loop.items) for loop in result]
    for i, loop in enumerate(result):
        depth = sum(1 for j, other in enumerate(result)
                    if j != i and other.area > loop.area and _inside(samples[i][0], samples[j]))
        if depth > 1:
            raise StepError("внутри отверстия есть ещё выступ: такое сечение не поддерживается")
        loop.inner = depth == 1
    return result


def _shapes(loop: _Loop) -> list[dict]:
    items = loop.items
    if len(items) == 1 and items[0][0][0] == "arc":
        _, (cx, cy), r, _, _ = items[0][0]
        return [{"circle": {"x": _r(cx), "y": _r(cy), "r": _r(r)}}]
    if all(piece[0] == "line" for piece, _ in items):
        points = [[_r(c) for c in (_ends(p)[0] if forward else _ends(p)[1])] for p, forward in items]
        xs, ys = sorted({p[0] for p in points}), sorted({p[1] for p in points})
        if len(points) == 4 and len(xs) == 2 and len(ys) == 2:
            return [{"rect": {"x": xs[0], "y": ys[0], "w": _r(xs[1] - xs[0]), "h": _r(ys[1] - ys[0])}}]
        return [{"polyline": {"points": points, "closed": True}}]
    shapes = []
    for piece, _ in items:
        if piece[0] == "line":
            (x1, y1), (x2, y2) = _ends(piece)
            shapes.append({"line": {"x1": _r(x1), "y1": _r(y1), "x2": _r(x2), "y2": _r(y2)}})
        else:
            _, (cx, cy), r, a0, sweep = piece
            shapes.append({"arc": {"cx": _r(cx), "cy": _r(cy), "r": _r(r),
                                   "start_deg": _r(math.degrees(a0) % 360, 8),
                                   "end_deg": _r(math.degrees(a0 + sweep) % 360, 8)}})
    return shapes


# --- призматическая деталь -----------------------------------------------------------------------------

def _xor(intervals: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Симметрическая разность отрезков: что накрыто нечётное число раз."""
    marks = sorted(value for interval in intervals for value in interval)
    merged: list[float] = []
    for value in marks:
        if merged and abs(value - merged[-1]) <= tol:
            merged.pop()                    # два совпавших конца взаимно уничтожаются
        else:
            merged.append(value)
    return [(merged[i], merged[i + 1]) for i in range(0, len(merged) - 1, 2)]


def _section(sides: list[Face], k: int, middle: float) -> list:
    """Куски контуров сечения плоскостью w = middle."""
    _, eu, ev, en = FRAMES[k]

    def uv(p: Vec) -> tuple[float, float]:
        return dot(p, eu), dot(p, ev)

    planes: dict[tuple, list] = {}
    circles: dict[tuple, list] = {}
    for face in sides:
        s = face.surface
        for edge in face.edges():
            if edge.kind == "arc":
                if s.kind != "cylinder" or _principal(edge.normal) != k:
                    raise StepError("на боковой грани есть дуга поперёк направления выдавливания")
                if dot(edge.center, en) <= middle:
                    continue
                first = edge.start if dot(edge.normal, en) > 0 else edge.end
                u, v = uv(first)
                cu, cv = uv(s.origin)
                a0 = math.atan2(v - cv, u - cu) % TAU
                key = (round(cu, 4), round(cv, 4), round(s.radius, 4))
                entry = circles.setdefault(key, [(cu, cv), s.radius, []])
                if edge.sweep > TAU - ANGLE_TOL:
                    entry[2].append((0.0, TAU))
                elif a0 + edge.sweep > TAU + ANGLE_TOL:
                    entry[2] += [(a0, TAU), (0.0, a0 + edge.sweep - TAU)]
                else:
                    entry[2].append((a0, a0 + edge.sweep))
                continue
            direction = unit(sub(edge.end, edge.start))
            along = dot(direction, en)
            if abs(along) > 1 - ANGLE_TOL:
                continue
            if abs(along) > ANGLE_TOL or s.kind != "plane":
                raise StepError("на боковой грани есть наклонное ребро")
            if dot(edge.start, en) <= middle:
                continue
            normal = uv(s.axis)
            t = (-normal[1], normal[0])
            if t[0] < -ANGLE_TOL or (abs(t[0]) <= ANGLE_TOL and t[1] < 0):
                t = (-t[0], -t[1])
            (u1, v1), (u2, v2) = uv(edge.start), uv(edge.end)
            distance = -t[1] * u1 + t[0] * v1
            entry = planes.setdefault((round(t[0], 6), round(t[1], 6), round(distance, 4)), [t, distance, []])
            entry[2].append(tuple(sorted((t[0] * u1 + t[1] * v1, t[0] * u2 + t[1] * v2))))

    pieces: list = []
    for t, distance, intervals in planes.values():
        for low, high in _xor(intervals, TOL):
            pieces.append(("line", tuple(t[i] * low + (-t[1], t[0])[i] * distance for i in range(2)),
                           tuple(t[i] * high + (-t[1], t[0])[i] * distance for i in range(2))))
    for center, radius, intervals in circles.values():
        found = _xor(intervals, ANGLE_TOL)
        if len(found) > 1 and found[0][0] < ANGLE_TOL and found[-1][1] > TAU - ANGLE_TOL:
            first = found.pop(0)
            last = found.pop()
            found.append((last[0], TAU + first[1]))
        pieces += [("arc", center, radius, low, high - low) for low, high in found]
    return pieces


def _no_ellipses(faces: list[Face]) -> None:
    if any(edge.kind == "ellipse" for face in faces for edge in face.edges()):
        raise StepError("есть эллиптические рёбра вне скруглений: такие детали пока не распознаются")


def _wedge_ops(wedges: list) -> list[dict]:
    """Скосы: треугольник на торце ребра и вырез (во внутреннем углу выдавливание) вдоль ребра."""
    ops: list[dict] = []
    for number, (axis, low, high, triangle, convex) in enumerate(wedges, 1):
        plane, eu, ev, en = FRAMES[axis]
        offset = min(low * en[axis], high * en[axis])
        name = f"w{number}"
        sketch = {"op": "sketch", "id": name, "plane": plane, "shapes": [{"polyline": {
            "points": [[_r(dot(point, eu)), _r(dot(point, ev))] for point in triangle], "closed": True}}]}
        if abs(offset) > TOL:
            sketch["offset"] = _r(offset)
        ops.append(sketch)
        ops.append({"op": "cut_extrude" if convex else "extrude", "sketch": name, "depth": _r(high - low)})
    return ops


def _prismatic(faces: list[Face], k: int, every: bool = False) -> _Plan:
    """every: убрать и те прямые скругления, что идут вдоль выдавливания (углы сходятся сферой)."""
    plane, eu, ev, en = FRAMES[k]
    axis = "XYZ"[k]
    sharp, blends = defeature_blends(faces, None if every else k)
    _no_ellipses(sharp)
    rest, holes = _defeature(sharp, lambda j, origin: j == k)
    sides: list[Face] = []
    levels: list[float] = []
    for face in rest:
        s = face.surface
        along = abs(dot(s.axis, en))
        if s.kind == "plane" and along > 1 - ANGLE_TOL:
            levels.append(dot(s.origin, en))
        elif (s.kind == "plane" and along < ANGLE_TOL) or (s.kind == "cylinder" and along > 1 - ANGLE_TOL):
            sides.append(face)
        else:
            what = {"plane": "наклонная грань", "cylinder": "цилиндр поперёк направления",
                    "cone": "конус", "torus": "тор или сфера"}[s.kind]
            raise StepError(f"выдавливание вдоль {axis} не подходит: {what}")
    merged: list[float] = []
    for level in sorted(levels):
        if not merged or level - merged[-1] > TOL:
            merged.append(level)
    if len(merged) < 2:
        raise StepError(f"выдавливание вдоль {axis} не подходит: нет двух торцов")
    if len(merged) > 40:
        raise StepError(f"слишком много уступов вдоль {axis}: это не простая деталь")

    slabs = []
    for low, high in zip(merged, merged[1:]):
        loops = _loops(_section(sides, k, (low + high) / 2))
        if not any(not loop.inner for loop in loops):
            raise StepError(f"выдавливание вдоль {axis} не подходит: между торцами пустой промежуток")
        slabs.append((low, high, loops))
    volume = sum((high - low) * sum(-loop.area if loop.inner else loop.area for loop in loops)
                 for low, high, loops in slabs)

    def runs(inner: bool) -> list[tuple[float, float, _Loop]]:
        done: list[tuple[float, float, _Loop]] = []
        open_runs: dict[tuple, list] = {}
        for low, high, loops in slabs:
            current = {loop.key: loop for loop in loops if loop.inner == inner}
            for key in list(open_runs):
                if key not in current:
                    done.append(tuple(open_runs.pop(key)))
            for key, loop in current.items():
                if key in open_runs:
                    open_runs[key][1] = high
                else:
                    open_runs[key] = [low, high, loop]
        return done + [tuple(run) for run in open_runs.values()]

    ops: list[dict] = []

    def emit(kind: str, low: float, high: float, loops: list[_Loop]) -> None:
        name = f"s{sum(op['op'] == 'sketch' for op in ops) + 1}"
        sketch = {"op": "sketch", "id": name, "plane": plane,
                  "shapes": [shape for loop in loops for shape in _shapes(loop)]}
        if len(sketch["shapes"]) > MAX_SHAPES:
            raise StepError("в контуре слишком много отрезков: это не простая деталь")
        if abs(low) > TOL:
            sketch["offset"] = _r(low)
        ops.append(sketch)
        ops.append({"op": kind, "sketch": name, "depth": _r(high - low)})

    # добавление материала: сначала самое крупное, потом соседние по высоте (каждое касается уже построенного)
    bosses = sorted(runs(False), key=lambda run: -(run[1] - run[0]) * run[2].area)
    reach: list[tuple[float, float]] = []
    while bosses:
        index = next((i for i, (low, high, _) in enumerate(bosses)
                      if not reach or any(low <= b + TOL and high >= a - TOL for a, b in reach)), 0)
        low, high, loop = bosses.pop(index)
        reach.append((low, high))
        emit("extrude", low, high, [loop])

    cuts: dict[tuple, list] = {}
    for low, high, loop in runs(True):
        cuts.setdefault((round(low, 4), round(high, 4)), [low, high, []])[2].append(loop)
    for low, high, loops in cuts.values():
        loops.sort(key=lambda loop: repr(loop.key))
        emit("cut_extrude", low, high, loops)

    hole_ops, hole_volume = _hole_ops(holes, (0.0, 0.0, 0.0), 0)
    return _Plan(ops + _wedge_ops(blends.wedges) + hole_ops + blends.ops(), volume - hole_volume - blends.delta, f"выдавливание вдоль {axis}")


# --- тело вращения -------------------------------------------------------------------------------------

def _meridian(faces: list[Face], k: int, center: Vec) -> list[tuple]:
    """Куски профиля (r, z) по граням вращения вокруг прямой вдоль оси k через center.

    Отрезок это (p, q), дуга (тор или сфера) это (p, q, середина, центр, радиус).
    """
    segments = []
    for face in faces:
        s = face.surface
        sphere = s.kind == "torus" and not s.radius
        if (not sphere and _principal(s.axis) != k) or (s.kind != "plane" and _off_axis(s.origin, center, k) > TOL):
            raise StepError("не тело вращения: есть грань не вокруг общей оси")
        radii = []
        if s.kind == "torus":
            segments.append(_meridian_arc(face, k, center))
            continue
        for edge in face.edges():
            if edge.kind == "arc":
                if _principal(edge.normal) != k or _off_axis(edge.center, center, k) > TOL:
                    raise StepError("не тело вращения: есть окружность не на общей оси")
                radii.append(edge.radius)
        if s.kind == "plane":
            if any(edge.kind != "arc" and abs(edge.end[k] - edge.start[k]) > TOL for edge in face.edges()) \
                    or not radii:
                raise StepError("не тело вращения: торец не круглый")
            inner = min(radii) if max(radii) - min(radii) > TOL else 0.0
            z = s.origin[k]
            segments.append(((inner, z), (max(radii), z)))
            continue
        values = [p[k] for p in _points(face)]
        if not values:
            raise StepError("не тело вращения: грань без рёбер")
        low, high = min(values), max(values)
        if s.kind == "cylinder":
            segments.append(((s.radius, low), (s.radius, high)))
            continue
        slope = s.slope * s.axis[k]                                 # прирост радиуса на +1 мм по оси

        def radius(z: float) -> float:
            return s.radius + slope * (z - s.origin[k])

        if high - low < TOL:                                        # остриё: вторая точка конуса на оси
            apex = s.origin[k] - s.radius / slope
            low, high = min(low, apex), max(high, apex)
        segments.append(((max(radius(low), 0.0), low), (max(radius(high), 0.0), high)))
    return segments


def _meridian_arc(face: Face, k: int, center: Vec) -> tuple:
    """Дуга профиля по грани тора или сферы."""
    s = face.surface
    middle = (s.radius, s.origin[k])
    rz = lambda p: (_off_axis(p, center, k), p[k])                       # noqa: E731
    seams, circles = [], []
    for edge in face.edges():
        if edge.kind == "arc" and _principal(edge.normal) == k and _off_axis(edge.center, center, k) < TOL:
            circles.append((edge.radius, edge.center[k]))
        elif edge.kind == "arc":
            seams.append(edge)                                          # шов: дуга в плоскости профиля
        else:
            raise StepError("не тело вращения: необычные рёбра на торе или сфере")
    ends = sorted({(round(r, 6), round(z, 6)) for r, z in circles})
    if seams:
        points = [rz(edge.point(t)) for edge in seams for t in (0.0, 0.25, 0.5, 0.75, 1.0)]
    else:
        points = list(ends)
    if s.radius == 0.0 and len(ends) == 1:                              # купол: второй конец в полюсе
        pole = max((p for p in points if p[0] < 1e-4), key=lambda p: abs(p[1] - ends[0][1]), default=None)
        if pole is None:
            raise StepError("не тело вращения: у сферы не найден полюс")
        ends.append((0.0, pole[1]))
    if len(ends) != 2:
        raise StepError("не тело вращения: тор или сфера не ограничены двумя окружностями")

    def angle(p) -> float:
        return math.atan2(p[1] - middle[1], p[0] - middle[0])

    a, b = angle(ends[0]), angle(ends[1])
    sweep = (b - a) % TAU
    if seams:                                                           # та из двух дуг, по которой идёт шов
        inner = [p for p in points if min(math.dist(p, ends[0]), math.dist(p, ends[1])) > 1e-3]
        if not inner:
            raise StepError("не тело вращения: дугу профиля не определить")
        if not all((angle(p) - a) % TAU < sweep + 1e-6 for p in inner):
            ends, a, sweep = ends[::-1], b, TAU - sweep
    elif abs(sweep - math.pi) < 1e-3:
        raise StepError("не тело вращения: дугу профиля не определить")
    elif sweep > math.pi:
        ends, a, sweep = ends[::-1], b, TAU - sweep
    half = a + sweep / 2
    mid = (middle[0] + s.minor * math.cos(half), middle[1] + s.minor * math.sin(half))
    if mid[0] < -TOL:
        raise StepError("не тело вращения: дуга профиля пересекает ось")
    return (ends[0], ends[1], mid, middle, s.minor)


def _profile(segments: list[tuple]) -> list[tuple]:
    """Замкнуть куски меридиана в один контур (по оси добавляются отрезки r = 0).

    Возвращает по порядку куски (начало, конец, дуга или None); дуга это (середина, центр, радиус).
    """
    nodes: list[tuple[float, float]] = []

    def node(p) -> int:
        for index, other in enumerate(nodes):
            if _near2(p, other, 1e-4):
                return index
        nodes.append((0.0 if abs(p[0]) < 1e-4 else p[0], p[1]))
        return len(nodes) - 1

    edges: dict[tuple, tuple | None] = {}
    for segment in segments:
        i, j = node(segment[0]), node(segment[1])
        if i == j:
            continue
        arc = segment[2:] or None
        key = (min(i, j), max(i, j), None if arc is None else tuple(round(c, 3) for c in arc[0]))
        edges[key] = arc
    degree = [sum(index in edge[:2] for edge in edges) for index in range(len(nodes))]
    open_axis = sorted((i for i in range(len(nodes)) if nodes[i][0] == 0.0 and degree[i] == 1),
                       key=lambda i: nodes[i][1])
    for i, j in zip(open_axis[::2], open_axis[1::2]):
        edges[(min(i, j), max(i, j), None)] = None
    near: dict[int, list[tuple]] = {}
    for key in edges:
        near.setdefault(key[0], []).append((key, key[1]))
        near.setdefault(key[1], []).append((key, key[0]))
    if not near or any(len(value) != 2 for value in near.values()):
        raise StepError("не тело вращения: профиль не замыкается")
    start = min(near)
    path, here, used = [], start, None
    while True:
        key, following = near[here][0] if near[here][0][0] != used else near[here][1]
        path.append((nodes[here], nodes[following], edges[key]))
        here, used = following, key
        if here == start:
            break
    if len(path) != len(near):
        raise StepError("не тело вращения с одним профилем (есть внутренняя полость)")

    def straight(a: tuple, b: tuple) -> bool:                           # два отрезка на одной прямой
        (p, q, first), (_, r, second) = a, b
        return first is None and second is None and abs((q[0] - p[0]) * (r[1] - q[1])
                                                        - (q[1] - p[1]) * (r[0] - q[0])) <= 1e-7
    index = 0
    while len(path) > 2 and index < len(path):
        following = (index + 1) % len(path)
        if straight(path[index], path[following]):
            path[index] = (path[index][0], path[following][1], None)
            del path[following]
            index = 0
        else:
            index += 1
    return path


def _arc_sweep(start, end, arc) -> tuple[float, float]:
    """(угол начала, подписанный угол обхода) дуги от start к end через середину."""
    mid, (cx, cy), _ = arc
    a = math.atan2(start[1] - cy, start[0] - cx)
    to_end = (math.atan2(end[1] - cy, end[0] - cx) - a) % TAU
    to_mid = (math.atan2(mid[1] - cy, mid[0] - cx) - a) % TAU
    return a, to_end if to_mid < to_end else to_end - TAU


def _revolved_volume(path: list[tuple]) -> float:
    """π ∮ r² dz по замкнутому профилю."""
    total = 0.0
    for start, end, arc in path:
        (r1, z1), (r2, z2) = start, end
        if arc is None:
            total += math.pi / 3 * (z2 - z1) * (r1 * r1 + r1 * r2 + r2 * r2)
            continue
        _, (cr, _), radius = arc
        a, sweep = _arc_sweep(start, end, arc)

        def primitive(t: float) -> float:            # ∫ (cr + R cos t)² R cos t dt
            sin = math.sin(t)
            return radius * (cr * cr * sin + cr * radius * (t + sin * math.cos(t))
                             + radius * radius * (sin - sin ** 3 / 3))
        total += math.pi * (primitive(a + sweep) - primitive(a))
    return abs(total)


def _profile_shapes(path: list[tuple], to_sketch) -> list[dict]:
    if all(arc is None for _, _, arc in path):
        points = [[_r(c) for c in to_sketch(start)] for start, _, _ in path]
        return [{"polyline": {"points": points, "closed": True}}]
    shapes = []
    for start, end, arc in path:
        (x1, y1), (x2, y2) = to_sketch(start), to_sketch(end)
        if arc is None:
            shapes.append({"line": {"x1": _r(x1), "y1": _r(y1), "x2": _r(x2), "y2": _r(y2)}})
            continue
        mid, center, radius = arc
        cx, cy = to_sketch(center)
        a = math.atan2(y1 - cy, x1 - cx)
        b = math.atan2(y2 - cy, x2 - cx)
        mx, my = to_sketch(mid)
        if (math.atan2(my - cy, mx - cx) - a) % TAU > (b - a) % TAU:    # в эскизе дуга идёт против часовой
            a, b = b, a
        shapes.append({"arc": {"cx": _r(cx), "cy": _r(cy), "r": _r(radius),
                               "start_deg": _r(math.degrees(a) % 360, 8), "end_deg": _r(math.degrees(b) % 360, 8)}})
    if len(shapes) > MAX_SHAPES:
        raise StepError("в профиле слишком много отрезков: это не простая деталь")
    return shapes


def _turned(faces: list[Face], k: int, center: Vec, crosses: list[_Cross] = ()) -> _Plan:
    def on_axis(j: int, origin: Vec) -> bool:
        return j == k and _off_axis(origin, center, k) < TOL

    sharp, blends = defeature_blends(faces, None, lines=False, keep_axis=on_axis)
    _no_ellipses(sharp)
    rest, holes = _defeature(sharp, on_axis)
    path = _profile(_meridian(rest, k, center))
    volume = _revolved_volume(path)
    shift = tuple(0.0 if i == k else -center[i] for i in range(3))   # ось детали переносится в начало координат
    plane, axis, to_sketch = (("XOY", "OX", lambda p: (p[1], p[0])), ("XOY", "OY", lambda p: (p[0], p[1])),
                              ("XOZ", "OZ", lambda p: (p[0], -p[1])))[k]
    ops = [{"op": "sketch", "id": "profile", "plane": plane,
            "shapes": _profile_shapes(path, to_sketch)},
           {"op": "revolve", "sketch": "profile", "axis": axis}]
    hole_ops, hole_volume = _hole_ops(holes, shift, 0)
    if any(hole.host_axis != k or _off_axis(hole.host, center, k) > TOL for hole in crosses):
        raise StepError("поперечное отверстие не в этой детали вращения")
    hole_volume += sum(hole.volume for hole in crosses)
    return _Plan(ops + _cross_ops(crosses, shift) + hole_ops + blends.ops(shift), volume - hole_volume - blends.delta,
                 f"вращение вокруг {axis}", shift)


# --- всё вместе ----------------------------------------------------------------------------------------

def recognize(solid: Solid, name: str = "Деталь из STEP") -> Converted:
    """Рецепт по телу из STEP или `StepError` с причинами."""
    if len(solid.faces) > 600:
        raise StepError(f"граней {len(solid.faces)}: это не простая деталь")
    faces, crosses = solid.faces, []
    bbox = solid.bounds()
    if any(edge.kind == "other" for face in faces for edge in face.edges()):
        faces, crosses = _cross_holes(faces)
    volume = Solid(faces).volume() - sum(hole.volume for hole in crosses)
    if volume <= 0 or max(map(abs, bbox)) > MAX_ABS_VALUE:
        raise StepError("деталь пустая или больше допустимых 10 м")

    attempts = [] if crosses else [(f"prism{k}", lambda k=k, every=every: _prismatic(faces, k, every))
                                   for every in (False, True) for k in (2, 1, 0)]
    axes: list[tuple[int, Vec, float]] = []
    for face in faces:
        s = face.surface
        k = _principal(s.axis)
        if s.kind == "plane" or k is None:
            continue
        for item in axes:
            if item[0] == k and _off_axis(s.origin, item[1], k) < TOL:
                break
        else:
            axes.append((k, s.origin, s.radius))
    axes.sort(key=lambda item: -item[2])                    # сначала оси крупных поверхностей
    attempts += [("turn", lambda k=k, c=c: _turned(faces, k, c, crosses)) for k, c, _ in axes[:6]]

    plans: list[_Plan] = []
    reasons: list[str] = []
    for _, attempt in attempts:
        try:
            plan = attempt()
        except StepError as exc:
            reasons.append(str(exc))
            continue
        if abs(plan.volume - volume) > VOLUME_TOL * volume:
            reasons.append(f"{plan.method}: объём построения {plan.volume:.1f} мм³ не сходится с файлом "
                           f"{volume:.1f} мм³")
            continue
        plans.append(plan)
    if not plans:
        raise StepError("деталь не распознана. Подходят плиты, уголки, валы и втулки с отверстиями, "
                        "скруглениями и фасками. "
                        "Причины: " + "; ".join(dict.fromkeys(reasons)))
    best = min(plans, key=lambda plan: (len(plan.ops), any(abs(v) > TOL for v in plan.shift)))
    if len(best.ops) > MAX_OPS:
        raise StepError("слишком много операций: это не простая деталь")

    shifted = tuple(bbox[i] + best.shift[i % 3] for i in range(6))
    notes = ["Размеры взяты из STEP; материал, резьбы и обозначение в файле не читаются."]
    if any(abs(v) > TOL for v in best.shift):
        notes.append("Деталь перенесена так, чтобы ось вращения прошла через начало координат.")
    recipe = {"schema": 1, "name": name[:200] or "Деталь из STEP", "ops": best.ops,
              "expect": {"volume_mm3": _r(volume, 4), "volume_tol": CROSS_VOLUME_TOL if crosses else VOLUME_TOL,
                         "bbox_mm": [_r(v, 4) for v in shifted], "bbox_tol_mm": BBOX_TOL_MM}}
    validate(recipe)
    return Converted(recipe, best.method, volume, shifted, notes)


def convert(path: str | Path) -> Converted:
    """Прочитать `.stp`/`.step` и вернуть рецепт простой детали."""
    path = Path(path)
    return recognize(read_solid(path), path.stem)
