"""Какие размеры ставить на видах и где (ГОСТ 2.307), без КОМПАС.

Вход: для каждого вида габарит и окружности в миллиметрах модели в координатах вида (1:1) и то, какие оси модели
идут по горизонтали и вертикали. Выход: список размеров. Правила простые и честные:

- каждый габаритный размер (X, Y, Z) ставится один раз, на первом виде, где эта ось видна;
- диаметр ставится один раз на каждое значение, с числом одинаковых окружностей («2 отв.»);
- положение центров окружностей: от левого и нижнего края вида, каждое значение один раз на ось; когда их три и
  больше, цепочкой между соседними на одной линии (иначе лесенка из десятка этажей съедает масштаб листа);
- размерные линии идут лесенкой наружу от вида, меньшие ближе, габарит самый дальний.

Отступы размерных линий даны в миллиметрах ЛИСТА (не зависят от масштаба).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

FIRST_OFFSET, STEP = 10.0, 8.0       # первая размерная линия и шаг между ними, мм листа
_ROUND = 3
CHAIN_MIN = 3                        # от стольких внутренних координат на оси ставим цепочку


@dataclass(frozen=True)
class Circle:
    x: float
    y: float
    r: float
    hole: bool = True


@dataclass(frozen=True)
class View:
    name: str
    bbox: tuple[float, float, float, float]      # x0, y0, x1, y1 в координатах вида, мм модели
    h_axis: str                                  # ось модели по горизонтали вида: "x", "y" или "z"
    v_axis: str
    circles: tuple[Circle, ...] = ()
    levels: tuple = ()                           # (horizontal, координата): уступы, окружности видны с ребра


@dataclass(frozen=True)
class Linear:
    view: str
    p1: tuple[float, float]                      # точки модели в координатах вида
    p2: tuple[float, float]
    horizontal: bool
    offset: float                                # от края габарита наружу, мм листа (вниз или влево)
    value: float                                 # ожидаемый номинал, мм модели


@dataclass(frozen=True)
class Diameter:
    view: str
    center: tuple[float, float]
    radius: float
    count: int                                   # сколько таких окружностей на виде
    hole: bool = True

    @property
    def prefix(self) -> str:
        if self.count < 2:
            return ""
        return f"{self.count} отв. " if self.hole else f"{self.count}×"


def _ordered(values: Sequence[float]) -> list[float]:
    return sorted(set(round(v, _ROUND) for v in values))


def plan(views: Sequence[View], roomy: bool = False) -> list:
    """Размеры для видов в порядке их перечисления (первый вид главный). `roomy`: цепочки отверстий стоят дальше от
    вида, с запасом под числа тесных звеньев на полках (нужно, только когда такие звенья есть при выбранном масштабе)."""
    result: list = []
    overall_done: set[str] = set()
    positions_done: set[tuple[str, float]] = set()
    diameters_done: set[float] = set()
    for view in views:
        x0, y0, x1, y1 = view.bbox
        by_radius: dict[float, list[Circle]] = {}
        for circle in view.circles:
            by_radius.setdefault(round(circle.r, _ROUND), []).append(circle)
        for radius, same in sorted(by_radius.items()):
            if radius in diameters_done:
                continue
            diameters_done.add(radius)
            first = min(same, key=lambda c: (-c.y, c.x))
            result.append(Diameter(view.name, (first.x, first.y), radius, len(same), first.hole))
        for horizontal, axis, low, high in ((True, view.h_axis, x0, x1), (False, view.v_axis, y0, y1)):
            offset = FIRST_OFFSET
            centers = [c.x if horizontal else c.y for c in view.circles]
            centers += [value for is_h, value in view.levels if is_h == horizontal]
            values = _ordered(centers)
            span = round(high - low, _ROUND)
            interior = [v for v in values if 0 < round(v - low, _ROUND) < span
                        and (axis, round(v - low, _ROUND)) not in positions_done]
            if len(interior) >= CHAIN_MIN:
                if roomy:
                    offset += STEP              # место между контуром и цепочкой под числа на полках тесных звеньев
                stops = [low, *interior]
                for a, b in zip(stops, stops[1:]):
                    p1, p2 = ((a, y0), (b, y0)) if horizontal else ((x0, a), (x0, b))
                    result.append(Linear(view.name, p1, p2, horizontal, offset, round(b - a, _ROUND)))
                for v in interior:
                    positions_done.add((axis, round(v - low, _ROUND)))
                offset += (STEP if horizontal else 2 * STEP) if roomy else STEP      # у вертикальной цепочки полка уходит вбок
            for value in values:
                distance = round(value - low, _ROUND)
                if distance <= 0 or distance >= round(high - low, _ROUND) or (axis, distance) in positions_done:
                    continue
                positions_done.add((axis, distance))
                p1, p2 = ((low, y0), (value, y0)) if horizontal else ((x0, low), (x0, value))
                result.append(Linear(view.name, p1, p2, horizontal, offset, distance))
                offset += STEP
            if axis not in overall_done and high - low > 0:
                overall_done.add(axis)
                p1, p2 = ((low, y0), (high, y0)) if horizontal else ((x0, low), (x0, high))
                result.append(Linear(view.name, p1, p2, horizontal, offset, round(high - low, _ROUND)))
    return result


TEXT_CHAR_W = 3.0                    # ширина знака размерного числа, мм листа, с запасом


def crowded(planned: Sequence, scale: float) -> list[Linear]:
    """Линейные размеры, у которых размерная линия на листе короче своего числа: цифры слипаются с соседними
    (плита с рядом близких отверстий в мелком масштабе). Масштаб крупнее или другой лист это лечит."""
    out = []
    for item in planned:
        if isinstance(item, Linear):
            text = f"{item.value:g}"
            if abs(item.value) * scale < TEXT_CHAR_W * len(text) + 2.0:
                out.append(item)
    return out
