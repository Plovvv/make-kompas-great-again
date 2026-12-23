"""Набросок поверх снимка вида (задача A37): фигуры, отрисовка в PNG и текстовое описание. Без интерфейса.

Человек рисует на снимке модели (окно `mods/agent/mkga_agent/sketch_ui.py`), результат прикладывается к заданию
ИИ-агенту как обычное вложение (`mkga.ai.attachments`). Рисует чистый Python на PNG (Pillow в поставку не входит,
`mkga.png` читает и пишет RGBA).

Подписи это нумерованные метки: на картинке кружок с цифрой, а текст метки идёт в описании (`describe`) рядом с
картинкой. Так агент получает надпись точным текстом, а не распознаёт её по пикселям.

Координаты фигур в пикселях исходного снимка (не экрана), поэтому набросок не зависит от масштаба окна.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from mkga import png

#: виды фигур: перо, маркер (полупрозрачный), линия, круг (эллипс по рамке), прямоугольник, метка с номером
KINDS = ("pen", "marker", "line", "circle", "rect", "label")
KIND_TITLES = {"pen": "перо", "marker": "маркер", "line": "линия", "circle": "круг", "rect": "прямоугольник",
               "label": "метка"}
#: цвета наброска (красный виден на светлой и тёмной модели; остальные для различия пометок)
COLORS = {"красный": (230, 40, 40), "синий": (30, 90, 230), "зелёный": (20, 160, 60), "жёлтый": (250, 200, 0)}
MARKER_ALPHA = 0.38
MAX_SIDE = 4096


@dataclass
class Shape:
    kind: str
    points: list[tuple[float, float]]
    color: tuple[int, int, int] = (230, 40, 40)
    width: int = 4
    text: str = ""            # подпись метки
    number: int = 0           # номер метки (1, 2, ...)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"неизвестный вид фигуры: {self.kind}")


@dataclass
class Sketch:
    """Набросок: список фигур, отмена и повтор, обрезка (рамка в пикселях снимка)."""

    shapes: list[Shape] = field(default_factory=list)
    crop: tuple[int, int, int, int] | None = None     # (x1, y1, x2, y2)
    _redo: list[Shape] = field(default_factory=list, repr=False)

    def add(self, shape: Shape) -> Shape:
        if shape.kind == "label":
            shape.number = 1 + max([s.number for s in self.shapes if s.kind == "label"] or [0])
        self.shapes.append(shape)
        self._redo.clear()
        return shape

    def undo(self) -> bool:
        if not self.shapes:
            return False
        self._redo.append(self.shapes.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self.shapes.append(self._redo.pop())
        return True

    def remove_at(self, x: float, y: float, reach: float = 10.0) -> bool:
        """Ластик: убрать верхнюю фигуру рядом с точкой (след остаётся в повторе)."""
        for index in range(len(self.shapes) - 1, -1, -1):
            if _distance(self.shapes[index], x, y) <= reach + self.shapes[index].width / 2:
                self._redo.append(self.shapes.pop(index))
                return True
        return False

    @property
    def labels(self) -> list[Shape]:
        return [s for s in self.shapes if s.kind == "label"]


# --------------------------------------------------------------------------- расстояния для ластика

def _seg_distance(px: float, py: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _outline(shape: Shape) -> list[tuple[float, float]]:
    """Ломаная контура фигуры (замкнутая для прямоугольника и круга)."""
    pts = shape.points
    if shape.kind in ("pen", "marker", "line"):
        return list(pts)
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    if shape.kind == "rect":
        return [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]
    if shape.kind == "circle":
        cx, cy, rx, ry = (x1 + x2) / 2, (y1 + y2) / 2, abs(x2 - x1) / 2, abs(y2 - y1) / 2
        steps = max(24, int(2 * math.pi * max(rx, ry) / 4))
        return [(cx + rx * math.cos(2 * math.pi * i / steps), cy + ry * math.sin(2 * math.pi * i / steps))
                for i in range(steps + 1)]
    return [pts[0]]


def _distance(shape: Shape, x: float, y: float) -> float:
    if shape.kind == "label":
        return math.hypot(x - shape.points[0][0], y - shape.points[0][1]) - LABEL_RADIUS
    line = _outline(shape)
    if len(line) == 1:
        return math.hypot(x - line[0][0], y - line[0][1])
    return min(_seg_distance(x, y, line[i], line[i + 1]) for i in range(len(line) - 1))


# --------------------------------------------------------------------------- отрисовка

LABEL_RADIUS = 14
# цифры 3x5 (строки сверху вниз, бит 4 = левая клетка)
_DIGITS = {
    "0": (7, 5, 5, 5, 7), "1": (2, 6, 2, 2, 7), "2": (7, 1, 7, 4, 7), "3": (7, 1, 7, 1, 7), "4": (5, 5, 7, 1, 1),
    "5": (7, 4, 7, 1, 7), "6": (7, 4, 7, 5, 7), "7": (7, 1, 1, 2, 2), "8": (7, 5, 7, 5, 7), "9": (7, 5, 7, 1, 7),
}


def _disc(cover: set[int], width: int, height: int, cx: float, cy: float, radius: float) -> None:
    x0, x1 = max(0, int(cx - radius)), min(width - 1, int(cx + radius + 1))
    y0, y1 = max(0, int(cy - radius)), min(height - 1, int(cy + radius + 1))
    r2 = radius * radius
    for y in range(y0, y1 + 1):
        dy = y - cy
        for x in range(x0, x1 + 1):
            if (x - cx) ** 2 + dy * dy <= r2:
                cover.add(y * width + x)


def _stroke(cover: set[int], width: int, height: int, line: list[tuple[float, float]], thickness: float) -> None:
    radius = max(0.5, thickness / 2)
    if len(line) == 1:
        _disc(cover, width, height, line[0][0], line[0][1], radius)
        return
    step = max(1.0, radius / 2)
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        count = max(1, int(math.hypot(bx - ax, by - ay) / step))
        for i in range(count + 1):
            t = i / count
            _disc(cover, width, height, ax + (bx - ax) * t, ay + (by - ay) * t, radius)


def _blend(buf: bytearray, cover: set[int], color: tuple[int, int, int], alpha: float) -> None:
    inv = 1.0 - alpha
    r, g, b = color
    for index in cover:
        i = index * 4
        buf[i] = int(buf[i] * inv + r * alpha)
        buf[i + 1] = int(buf[i + 1] * inv + g * alpha)
        buf[i + 2] = int(buf[i + 2] * inv + b * alpha)
        buf[i + 3] = 255


def _draw_label(buf: bytearray, width: int, height: int, shape: Shape) -> None:
    cx, cy = shape.points[0]
    disc: set[int] = set()
    _disc(disc, width, height, cx, cy, LABEL_RADIUS)
    ring: set[int] = set()
    _disc(ring, width, height, cx, cy, LABEL_RADIUS + 2)
    _blend(buf, ring, (255, 255, 255), 1.0)
    _blend(buf, disc, shape.color, 1.0)
    text = str(shape.number)
    scale = 3
    full = len(text) * 4 * scale - scale
    ox, oy = int(cx - full / 2), int(cy - 5 * scale / 2)
    ink: set[int] = set()
    for n, ch in enumerate(text):
        for row, bits in enumerate(_DIGITS.get(ch, _DIGITS["0"])):
            for col in range(3):
                if bits & (4 >> col):
                    for sy in range(scale):
                        for sx in range(scale):
                            x, y = ox + (n * 4 + col) * scale + sx, oy + row * scale + sy
                            if 0 <= x < width and 0 <= y < height:
                                ink.add(y * width + x)
    _blend(buf, ink, (255, 255, 255), 1.0)


def render(base: bytes, shapes: list[Shape], crop: tuple[int, int, int, int] | None = None) -> bytes:
    """PNG снимка с нарисованными фигурами; `crop` обрезает результат (рамка в пикселях снимка)."""
    px = png.decode(base)
    width, height = px.width, px.height
    buf = bytearray(px.rgba)
    for shape in shapes:
        if shape.kind == "label":
            _draw_label(buf, width, height, shape)
            continue
        cover: set[int] = set()
        _stroke(cover, width, height, _outline(shape), shape.width * (3 if shape.kind == "marker" else 1))
        _blend(buf, cover, shape.color, MARKER_ALPHA if shape.kind == "marker" else 1.0)
    if crop is not None:
        x1, y1, x2, y2 = _clamp_crop(crop, width, height)
        stride = width * 4
        rows = [bytes(buf[y * stride + x1 * 4:y * stride + x2 * 4]) for y in range(y1, y2)]
        return png.encode(png.Pixels(x2 - x1, y2 - y1, b"".join(rows)))
    return png.encode(png.Pixels(width, height, bytes(buf)))


def _clamp_crop(crop: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int, int, int]:
    x1, x2 = sorted((int(round(crop[0])), int(round(crop[2]))))
    y1, y2 = sorted((int(round(crop[1])), int(round(crop[3]))))
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width, x2), min(height, y2)
    if x2 - x1 < 8 or y2 - y1 < 8:
        raise ValueError("рамка обрезки слишком мала")
    return x1, y1, x2, y2


# --------------------------------------------------------------------------- описание для модели

def describe(sketch: Sketch, view_text: str = "") -> str:
    """Текст к картинке: что приложено, метки и сведения о виде (ориентация, габарит модели)."""
    lines = ["Набросок человека поверх снимка текущего вида модели в КОМПАС."]
    kinds = [KIND_TITLES[s.kind] for s in sketch.shapes if s.kind != "label"]
    if kinds:
        counts = {k: kinds.count(k) for k in dict.fromkeys(kinds)}
        lines.append("Нарисовано: " + ", ".join(f"{k} ×{n}" if n > 1 else k for k, n in counts.items()) + ".")
    if sketch.crop is not None:
        lines.append("Снимок обрезан по рамке человека.")
    for shape in sketch.labels:
        lines.append(f"Метка {shape.number}: {shape.text.strip() or '(без подписи)'}")
    if view_text:
        lines.append(view_text)
    lines.append("Набросок показывает место и форму, размеры на нём не измеряй: размеры бери из задания или "
                 "спроси у человека.")
    return "\n".join(lines)
