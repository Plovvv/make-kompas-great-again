"""Чтение STEP (ISO 10303-21) как источника размеров: тело, грани, рёбра, точный объём и габарит (A31).

STEP здесь только ЧИТАЕТСЯ. Импортированное тело в КОМПАС не переносится: по прочитанным граням
`mkga.core.step_recipe` строит рецепт с обычными эскизами и операциями (правило T17).

Читается ровно то, что нужно для простых деталей: одно тело `MANIFOLD_SOLID_BREP`, грани на плоскости,
цилиндре, конусе, торе и сфере, рёбра по отрезкам, окружностям, эллипсам и произвольным кривым (только их концы). Всё остальное
отклоняется с понятной причиной (`StepError`). Единицы приводятся к миллиметрам и радианам.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_BYTES = 20 * 1024 * 1024

Vec = tuple[float, float, float]


class StepError(ValueError):
    """STEP не прочитан или в нём есть то, что разбор не поддерживает (текст для человека)."""


# --- векторы -------------------------------------------------------------------------------------------

def add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a: Vec, k: float) -> Vec:
    return (a[0] * k, a[1] * k, a[2] * k)


def dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a: Vec) -> float:
    return math.sqrt(dot(a, a))


def unit(a: Vec) -> Vec:
    length = norm(a)
    if length < 1e-12:
        raise StepError("в файле есть нулевое направление")
    return (a[0] / length, a[1] / length, a[2] / length)


# --- текст Part 21 -------------------------------------------------------------------------------------

_TOKEN = re.compile(r"""
    \s+ | /\*.*?\*/
  | (?P<str>'(?:[^']|'')*')
  | (?P<ref>\#\d+)
  | (?P<num>[-+]?(?:\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?))
  | (?P<enum>\.[A-Za-z_0-9]+\.)
  | (?P<name>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<punct>[(),;=$*])
""", re.X | re.S)


class Ref(int):
    """Ссылка `#N`."""


@dataclass
class Entity:
    parts: dict[str, list]   # имя типа -> аргументы (у сложного объекта типов несколько)

    def args(self, *names: str) -> list:
        for name in names:
            if name in self.parts:
                return self.parts[name]
        raise StepError(f"ожидался объект {names[0]}, а найден {'+'.join(self.parts)}")

    def has(self, name: str) -> bool:
        return name in self.parts

    @property
    def kind(self) -> str:
        return "+".join(self.parts)


def _tokens(text: str):
    position, size = 0, len(text)
    while position < size:
        match = _TOKEN.match(text, position)
        if match is None:
            raise StepError(f"файл STEP повреждён около символа {position}")
        position = match.end()
        if match.lastgroup:
            yield match.lastgroup, match.group()


def _value(stream, kind: str, text: str) -> Any:
    if kind == "punct" and text == "(":
        return _list(stream)
    if kind == "punct" and text in "$*":
        return None
    if kind == "ref":
        return Ref(text[1:])
    if kind == "num":
        return float(text)
    if kind == "str":
        return text[1:-1].replace("''", "'")
    if kind == "enum":
        return text
    if kind == "name":          # типизированный параметр вида LENGTH_MEASURE(1.)
        next_kind, next_text = next(stream)
        if next_text != "(":
            raise StepError(f"ожидалась скобка после {text}")
        inner = _list(stream)
        return inner[0] if len(inner) == 1 else inner
    raise StepError(f"неожиданный символ {text!r} в файле STEP")


def _list(stream) -> list:
    items: list = []
    while True:
        kind, text = next(stream)
        if text == ")" and kind == "punct":
            return items
        if text == "," and kind == "punct":
            continue
        items.append(_value(stream, kind, text))


def parse_entities(text: str) -> dict[int, Entity]:
    start = text.find("DATA;")
    end = text.rfind("ENDSEC;")
    if "ISO-10303-21" not in text[:200] or start < 0 or end < start:
        raise StepError("это не файл STEP (нет заголовка ISO-10303-21 или раздела DATA)")
    entities: dict[int, Entity] = {}
    stream = _tokens(text[start + 5:end])
    try:
        for kind, token in stream:
            if kind != "ref":
                raise StepError(f"ожидался номер объекта, а найдено {token!r}")
            number = int(token[1:])
            if next(stream)[1] != "=":
                raise StepError(f"объект #{number}: нет знака =")
            kind, token = next(stream)
            parts: dict[str, list] = {}
            if token == "(":                                   # сложный объект (A(...)B(...))
                kind, token = next(stream)
                while token != ")":
                    next(stream)
                    parts[token.upper()] = _list(stream)
                    kind, token = next(stream)
            else:
                next(stream)
                parts[token.upper()] = _list(stream)
            if next(stream)[1] != ";":
                raise StepError(f"объект #{number}: нет ; в конце")
            entities[number] = Entity(parts)
    except StopIteration:
        raise StepError("файл STEP обрывается") from None
    return entities


# --- тело ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Surface:
    kind: str                       # "plane" | "cylinder" | "cone" | "torus" (сфера это тор с radius=0)
    origin: Vec
    axis: Vec                       # нормаль плоскости или ось цилиндра и конуса
    ref: Vec                        # направление нулевого угла
    radius: float = 0.0             # радиус в плоскости origin (цилиндр, конус), большой радиус тора
    slope: float = 0.0              # конус: прирост радиуса на 1 мм вдоль оси
    minor: float = 0.0              # радиус трубки тора и сферы


@dataclass(frozen=True)
class Edge:
    """Ребро с учётом направления обхода контура."""

    kind: str                       # "line" | "arc" | "ellipse" | "other"
    start: Vec
    end: Vec
    center: Vec = (0.0, 0.0, 0.0)
    normal: Vec = (0.0, 0.0, 1.0)   # ось окружности: обход против часовой стрелки вокруг неё
    radius: float = 0.0
    sweep: float = 0.0              # угол дуги в радианах (0; 2π]; у эллипса по его параметру
    major: Vec = (1.0, 0.0, 0.0)    # эллипс: направление первой полуоси (radius), вторая radius2
    radius2: float = 0.0
    t0: float = 0.0                 # эллипс: параметр начала

    def _angle(self, t: float) -> float:
        return self.t0 + self.sweep * t

    def point(self, t: float) -> Vec:
        """Точка ребра при t от 0 до 1."""
        if self.kind == "arc":
            u = unit(sub(self.start, self.center))
            v = cross(self.normal, u)
            angle = self.sweep * t
            return add(self.center, add(mul(u, self.radius * math.cos(angle)), mul(v, self.radius * math.sin(angle))))
        if self.kind == "ellipse":
            angle, v = self._angle(t), cross(self.normal, self.major)
            return add(self.center, add(mul(self.major, self.radius * math.cos(angle)),
                                        mul(v, self.radius2 * math.sin(angle))))
        return add(self.start, mul(sub(self.end, self.start), t))

    def tangent(self, t: float) -> Vec:
        """Производная point по t."""
        if self.kind == "arc":
            return mul(cross(self.normal, sub(self.point(t), self.center)), self.sweep)
        if self.kind == "ellipse":
            angle, v = self._angle(t), cross(self.normal, self.major)
            return mul(add(mul(self.major, -self.radius * math.sin(angle)), mul(v, self.radius2 * math.cos(angle))),
                       self.sweep)
        return sub(self.end, self.start)


@dataclass
class Face:
    surface: Surface
    outward: bool                   # True: нормаль поверхности смотрит наружу тела
    loops: list[list[Edge]] = field(default_factory=list)

    def edges(self):
        for loop in self.loops:
            yield from loop

    def normal_at(self, point: Vec) -> Vec:
        """Наружная нормаль тела в точке грани."""
        s = self.surface
        if s.kind == "plane":
            normal = s.axis
        elif s.kind == "torus":
            offset = sub(point, s.origin)
            radial = sub(offset, mul(s.axis, dot(offset, s.axis)))
            ring = add(s.origin, mul(unit(radial), s.radius)) if s.radius else s.origin
            normal = unit(sub(point, ring))
        else:
            offset = sub(point, s.origin)
            radial = unit(sub(offset, mul(s.axis, dot(offset, s.axis))))
            normal = unit(sub(radial, mul(s.axis, s.slope)))
        return normal if self.outward else mul(normal, -1.0)


@dataclass
class Solid:
    faces: list[Face]

    def volume(self) -> float:
        """Точный объём по граням (теорема Гаусса, интегралы по рёбрам). Для плоскости, цилиндра и конуса."""
        return abs(sum(_face_flux(face) for face in self.faces) / 3.0)

    def bounds(self) -> tuple[float, float, float, float, float, float]:
        low, high = [math.inf] * 3, [-math.inf] * 3

        def take(p: Vec) -> None:
            for k in range(3):
                low[k], high[k] = min(low[k], p[k]), max(high[k], p[k])

        for face in self.faces:
            for edge in face.edges():
                take(edge.start)
                take(edge.end)
                if edge.kind == "ellipse":
                    v = cross(edge.normal, edge.major)
                    for k in range(3):
                        angle = math.atan2(edge.radius2 * v[k], edge.radius * edge.major[k])
                        for candidate in (angle, angle + math.pi):
                            candidate = (candidate - edge.t0) % (2 * math.pi)
                            if candidate <= edge.sweep:
                                take(edge.point(candidate / edge.sweep))
                if edge.kind != "arc":
                    continue
                u = unit(sub(edge.start, edge.center))
                v = cross(edge.normal, u)
                for k in range(3):                      # экстремумы окружности по каждой оси
                    angle = math.atan2(v[k], u[k])
                    for candidate in (angle, angle + math.pi):
                        candidate %= 2 * math.pi
                        if candidate <= edge.sweep:
                            take(edge.point(candidate / edge.sweep))
        return (*low, *high)


# 8-точечная квадратура Гаусса на [0, 1]
_GAUSS = [(0.5 + s * x / 2, w / 2) for x, w in (
    (0.1834346424956498, 0.3626837833783620), (0.5255324099163290, 0.3137066458778873),
    (0.7966664774136267, 0.2223810344533745), (0.9602898564975363, 0.1012285362903763)) for s in (-1, 1)]


def _integrate(edge: Edge, function) -> float:
    """∫ function(точка, производная) dt по ребру; дуги делятся на куски по 45°."""
    pieces = max(1, math.ceil(edge.sweep / (math.pi / 4))) if edge.kind in ("arc", "ellipse") else 1
    total = 0.0
    for piece in range(pieces):
        for x, weight in _GAUSS:
            t = (piece + x) / pieces
            total += weight / pieces * function(edge.point(t), edge.tangent(t))
    return total


def _face_flux(face: Face) -> float:
    """∫ r·n dA по грани, n наружу тела. Контуры STEP обходят материал грани против часовой стрелки."""
    s = face.surface
    if any(edge.kind == "other" for edge in face.edges()):
        raise StepError("объём по кривым рёбрам не считается")
    if s.kind == "plane":
        normal = s.axis if face.outward else mul(s.axis, -1.0)
        area = 0.0
        for edge in face.edges():
            area += 0.5 * _integrate(edge, lambda p, d: dot(cross(sub(p, s.origin), d), normal))
        return dot(s.origin, normal) * area
    if s.kind == "torus":
        return _torus_flux(face)
    e1 = unit(sub(s.ref, mul(s.axis, dot(s.ref, s.axis))))
    e2 = cross(s.axis, e1)
    shift = dot(s.origin, s.axis)
    total = 0.0

    def integrand(p: Vec, d: Vec) -> float:
        offset = sub(p, s.origin)
        z = dot(offset, s.axis)
        x, y = dot(offset, e1), dot(offset, e2)
        rho2 = x * x + y * y
        if rho2 < 1e-18:                        # вершина конуса
            return 0.0
        theta = math.atan2(y, x)
        dtheta = (x * dot(d, e2) - y * dot(d, e1)) / rho2
        k = (dot(s.origin, e1) * math.cos(theta) + dot(s.origin, e2) * math.sin(theta)
             + s.radius - s.slope * shift)
        # первообразная радиуса по z; у конуса она равна нулю в вершине, поэтому вершина не даёт вклада
        if s.slope:
            swept = (s.radius + s.slope * z) ** 2 / (2 * s.slope)
        else:
            swept = s.radius * z
        return -k * swept * dtheta

    for edge in face.edges():
        total += _integrate(edge, integrand)
    return total


def _torus_flux(face: Face) -> float:
    """То же для тора и сферы (сфера это тор с большим радиусом 0): поток r·n через участок (u, v).

    u угол вокруг оси, v угол трубки. По теореме Грина интеграл по участку это -∮ G du, G первообразная по v.
    """
    s = face.surface
    big, small = s.radius, s.minor
    axis, ref = s.axis, s.ref
    if not big:
        # У сферы ось направляется в середину участка: тогда внутри него только «северный» полюс, и
        # первообразная берётся равной нулю в нём (особенность угла u убирается).
        middle = (0.0, 0.0, 0.0)
        for edge in face.edges():
            for t in (0.0, 0.5):
                middle = add(middle, unit(sub(edge.point(t), s.origin)))
        if norm(middle) < 1e-9:
            raise StepError("грань-сфера больше полусферы: не поддерживается")
        axis = unit(middle)
        ref = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = unit(sub(ref, mul(axis, dot(ref, axis))))
    e2 = cross(axis, e1)

    def angles(p: Vec) -> tuple[float, float, float, float]:
        offset = sub(p, s.origin)
        z = dot(offset, axis)
        x, y = dot(offset, e1), dot(offset, e2)
        return math.atan2(y, x), math.atan2(z, math.hypot(x, y) - big), x, y

    # ветвь угла трубки: вокруг середины участка, чтобы на нём не было разрыва
    sine = cosine = 0.0
    for edge in face.edges():
        for t in (0.0, 0.25, 0.5, 0.75):
            v = angles(edge.point(t))[1]
            sine, cosine = sine + math.sin(v), cosine + math.cos(v)
    middle_v = math.atan2(sine, cosine)

    def integrand(p: Vec, d: Vec) -> float:
        u, v, x, y = angles(p)
        rho2 = x * x + y * y
        if rho2 < 1e-18:
            return 0.0
        v = middle_v + math.remainder(v - middle_v, 2 * math.pi)
        dtheta = (x * dot(d, e2) - y * dot(d, e1)) / rho2
        oe = dot(s.origin, e1) * math.cos(u) + dot(s.origin, e2) * math.sin(u)
        double = v / 2 + math.sin(2 * v) / 4                      # ∫cos²
        i1 = big * math.sin(v) + small * double
        i2 = -big * math.cos(v) + small * math.sin(v) ** 2 / 2
        i3 = (big * big + small * small) * math.sin(v) + big * small * (double + v)
        if not big:                                               # минус значения в полюсе v = 90°
            i1 -= small * math.pi / 4
            i2 -= small / 2
            i3 -= small * small
        return -small * (oe * i1 + dot(s.origin, axis) * i2 + i3) * dtheta

    return sum(_integrate(edge, integrand) for edge in face.edges())


# --- сборка тела из объектов ---------------------------------------------------------------------------

class _Reader:
    def __init__(self, entities: dict[int, Entity]) -> None:
        self.entities = entities
        self.length, self.angle = self._units()

    def get(self, ref: Any) -> Entity:
        if not isinstance(ref, Ref) or int(ref) not in self.entities:
            raise StepError("в файле ссылка на отсутствующий объект")
        return self.entities[int(ref)]

    def _units(self) -> tuple[float, float]:
        """(множитель в мм, множитель в радианы)."""
        length = angle = None
        for entity in self.entities.values():
            if not entity.has("LENGTH_UNIT") and not entity.has("PLANE_ANGLE_UNIT"):
                continue
            is_length = entity.has("LENGTH_UNIT")
            if entity.has("SI_UNIT"):
                prefix = entity.parts["SI_UNIT"][0]
                if is_length:
                    scale = {".MILLI.": 1.0, ".CENTI.": 10.0, ".DECI.": 100.0, None: 1000.0}.get(prefix)
                else:
                    scale = 1.0 if prefix is None else None
            elif entity.has("CONVERSION_BASED_UNIT"):
                name = str(entity.parts["CONVERSION_BASED_UNIT"][0]).upper()
                scale = {"INCH": 25.4, "DEGREE": math.pi / 180}.get(name)
            else:
                scale = None
            if scale is None:
                continue
            if is_length:
                length = length or scale
            else:
                # CONVERSION_BASED_UNIT «DEGREE» опирается на SI-радиан, поэтому градус важнее
                angle = scale if angle is None or scale != 1.0 else angle
        return length or 1.0, 1.0 if angle is None else angle

    def point(self, ref: Any) -> Vec:
        coords = self.get(ref).args("CARTESIAN_POINT")[1]
        if len(coords) != 3:
            raise StepError("в файле двумерная точка там, где нужна трёхмерная")
        return (coords[0] * self.length, coords[1] * self.length, coords[2] * self.length)

    def direction(self, ref: Any) -> Vec:
        return unit(tuple(self.get(ref).args("DIRECTION")[1]))

    def vertex(self, ref: Any) -> Vec:
        return self.point(self.get(ref).args("VERTEX_POINT")[1])

    def placement(self, ref: Any) -> tuple[Vec, Vec, Vec]:
        args = self.get(ref).args("AXIS2_PLACEMENT_3D")
        axis = self.direction(args[2]) if args[2] is not None else (0.0, 0.0, 1.0)
        if args[3] is not None:
            x = self.direction(args[3])
        else:
            x = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
        return self.point(args[1]), axis, unit(sub(x, mul(axis, dot(x, axis))))

    def surface(self, ref: Any) -> Surface:
        entity = self.get(ref)
        if entity.has("PLANE"):
            return Surface("plane", *self.placement(entity.parts["PLANE"][1]))
        if entity.has("CYLINDRICAL_SURFACE"):
            args = entity.parts["CYLINDRICAL_SURFACE"]
            return Surface("cylinder", *self.placement(args[1]), radius=args[2] * self.length)
        if entity.has("CONICAL_SURFACE"):
            args = entity.parts["CONICAL_SURFACE"]
            return Surface("cone", *self.placement(args[1]), radius=args[2] * self.length,
                           slope=math.tan(args[3] * self.angle))
        if entity.has("TOROIDAL_SURFACE"):
            args = entity.parts["TOROIDAL_SURFACE"]
            major, minor = args[2] * self.length, args[3] * self.length
            if minor >= major:
                raise StepError("грань не поддерживается: самопересекающийся тор")
            return Surface("torus", *self.placement(args[1]), radius=major, minor=minor)
        if entity.has("SPHERICAL_SURFACE"):
            args = entity.parts["SPHERICAL_SURFACE"]
            return Surface("torus", *self.placement(args[1]), radius=0.0, minor=args[2] * self.length)
        names = {"SURFACE_OF_REVOLUTION": "поверхность вращения", "SURFACE_OF_LINEAR_EXTRUSION": "поверхность сдвига"}
        for key, name in names.items():
            if entity.has(key):
                raise StepError(f"грань не поддерживается: {name}")
        raise StepError("грань не поддерживается: сплайновая или другая сложная поверхность")

    def edge(self, ref: Any) -> Edge:
        oriented = self.get(ref).args("ORIENTED_EDGE")
        forward = oriented[4] == ".T."
        _, first, last, curve_ref, same = self.get(oriented[3]).args("EDGE_CURVE")
        start, end = self.vertex(first), self.vertex(last)
        curve = self.get(curve_ref)
        for wrapper in ("SURFACE_CURVE", "SEAM_CURVE", "INTERSECTION_CURVE"):
            if curve.has(wrapper):
                curve = self.get(curve.parts[wrapper][1])
                break
        if curve.has("LINE"):
            a, b = (start, end) if forward else (end, start)
            return Edge("line", a, b)
        if curve.has("CIRCLE"):
            args = curve.parts["CIRCLE"]
            center, axis, _ = self.placement(args[1])
            radius = args[2] * self.length
            # по ребру: от start к end против часовой стрелки вокруг оси при same_sense, иначе по часовой
            normal = axis if same == ".T." else mul(axis, -1.0)
            u, w = sub(start, center), sub(end, center)
            sweep = math.atan2(dot(cross(u, w), normal), dot(u, w)) % (2 * math.pi)
            if first == last or norm(sub(start, end)) < 1e-6:
                sweep = 2 * math.pi
            if forward:
                return Edge("arc", start, end, center, normal, radius, sweep)
            return Edge("arc", end, start, center, mul(normal, -1.0), radius, sweep)
        if curve.has("ELLIPSE"):
            args = curve.parts["ELLIPSE"]
            center, axis, major = self.placement(args[1])
            a, b = args[2] * self.length, args[3] * self.length
            normal = axis if same == ".T." else mul(axis, -1.0)
            minor_dir = cross(normal, major)

            def param(p: Vec) -> float:
                offset = sub(p, center)
                return math.atan2(dot(offset, minor_dir) / b, dot(offset, major) / a)

            t0 = param(start)
            sweep = (param(end) - t0) % (2 * math.pi)
            if first == last or norm(sub(start, end)) < 1e-6:
                sweep = 2 * math.pi
            edge = Edge("ellipse", start, end, center, normal, a, sweep, major, b, t0)
            return edge if forward else _reversed(edge)
        a, b = (start, end) if forward else (end, start)
        return Edge("other", a, b)

    def uses(self, ref: Any) -> list[tuple[int, bool]]:
        """(номер ребра EDGE_CURVE, идёт ли грань по нему в прямом направлении) для всех контуров грани."""
        found = []
        for bound_ref in self.get(ref).args("ADVANCED_FACE", "FACE_SURFACE")[1]:
            _, loop_ref, orientation = self.get(bound_ref).args("FACE_OUTER_BOUND", "FACE_BOUND")
            loop = self.get(loop_ref)
            if loop.has("VERTEX_LOOP"):
                continue
            for item in loop.args("EDGE_LOOP")[1]:
                oriented = self.get(item).args("ORIENTED_EDGE")
                found.append((int(oriented[3]), (oriented[4] == ".T.") == (orientation != ".F.")))
        return found

    def orient_tori(self, refs: list, faces: list[Face]) -> None:
        """Контуры тора и сферы развернуть по соседним граням.

        В замкнутой оболочке две грани обходят общее ребро навстречу друг другу. Запись Open CASCADE это нарушает
        у тора с same_sense .F. (вогнутое скругление), поэтому направление берётся у соседей.
        """
        others: dict[int, list[bool]] = {}
        for ref, face in zip(refs, faces):
            if face.surface.kind != "torus":
                for edge, forward in self.uses(ref):
                    others.setdefault(edge, []).append(forward)
        for ref, face in zip(refs, faces):
            if face.surface.kind != "torus":
                continue
            votes = [forward == other for edge, forward in self.uses(ref) for other in others.get(edge, [])]
            if votes and sum(votes) * 2 > len(votes):
                face.loops = [[_reversed(edge) for edge in reversed(loop)] for loop in face.loops]

    def face(self, ref: Any) -> Face:
        _, bounds, surface_ref, same = self.get(ref).args("ADVANCED_FACE", "FACE_SURFACE")
        face = Face(self.surface(surface_ref), same == ".T.")
        for bound_ref in bounds:
            _, loop_ref, orientation = self.get(bound_ref).args("FACE_OUTER_BOUND", "FACE_BOUND")
            loop = self.get(loop_ref)
            if loop.has("VERTEX_LOOP"):
                continue                                    # вершина конуса
            edges = [self.edge(item) for item in loop.args("EDGE_LOOP")[1]]
            if orientation == ".F.":
                edges = [_reversed(edge) for edge in reversed(edges)]
            face.loops.append(edges)
        return face

    def solid(self) -> Solid:
        solids = [e for e in self.entities.values() if e.has("MANIFOLD_SOLID_BREP")]
        if any(e.has("BREP_WITH_VOIDS") for e in self.entities.values()):
            raise StepError("в теле есть замкнутые внутренние полости: это не поддерживается")
        if not solids:
            raise StepError("в файле нет твёрдого тела (только поверхности или каркас)")
        if len(solids) > 1:
            raise StepError(f"в файле {len(solids)} тел (сборка): разбирается только одна деталь с одним телом")
        shell = self.get(solids[0].parts["MANIFOLD_SOLID_BREP"][1])
        refs = shell.args("CLOSED_SHELL")[1]
        faces = [self.face(item) for item in refs]
        self.orient_tori(refs, faces)
        return Solid(faces)


def _reversed(edge: Edge) -> Edge:
    if edge.kind == "arc":
        return Edge("arc", edge.end, edge.start, edge.center, mul(edge.normal, -1.0), edge.radius, edge.sweep)
    if edge.kind == "ellipse":
        return Edge("ellipse", edge.end, edge.start, edge.center, mul(edge.normal, -1.0), edge.radius, edge.sweep,
                    edge.major, edge.radius2, -(edge.t0 + edge.sweep))
    return Edge(edge.kind, edge.end, edge.start)


def parse_solid(text: str) -> Solid:
    try:
        return _Reader(parse_entities(text)).solid()
    except (IndexError, TypeError, ValueError, RecursionError) as exc:
        if isinstance(exc, StepError):
            raise
        raise StepError(f"файл STEP повреждён или записан непривычным образом ({exc})") from exc


def read_solid(path: str | Path) -> Solid:
    path = Path(path)
    if path.suffix.lower() not in (".stp", ".step"):
        raise StepError("нужен файл .stp или .step")
    try:
        if path.stat().st_size > MAX_BYTES:
            raise StepError(f"файл больше {MAX_BYTES // (1024 * 1024)} МБ: это не простая деталь")
        data = path.read_bytes()
    except OSError as exc:
        raise StepError(f"файл не прочитан: {exc}") from exc
    return parse_solid(data.decode("latin-1"))
