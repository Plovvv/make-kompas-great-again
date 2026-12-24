"""Отрисовка значков Lucide в raster.Image под любой размер: разбор SVG-пути в ломаные и штрих с круглыми концами.

Считается только окрестность каждого отрезка, поэтому значок в десятки пикселей рисуется за миллисекунды.
"""

from __future__ import annotations

import math
import re

from . import lucide, raster

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
Point = tuple[float, float]


def parse_path(d: str) -> list[list[Point]]:
    """SVG path -> список ломаных."""
    tokens: list[str] = []
    cmd = ""
    count = 0
    for match in _TOKEN.finditer(d):
        token = match.group()
        if token.isalpha():
            cmd, count = token, 0
            tokens.append(token)
            continue
        # флаги дуги (4-й и 5-й аргументы) это один знак 0 или 1
        while cmd in "Aa" and count % 7 in (3, 4) and len(token) > 1 and token[0] in "01":
            tokens.append(token[0])
            token, count = token[1:], count + 1
        if token:
            tokens.append(token)
            count += 1

    lines: list[list[Point]] = []
    line: list[Point] = []
    x = y = sx = sy = 0.0
    last_ctrl: Point | None = None
    i, cmd = 0, ""

    def num() -> float:
        nonlocal i
        i += 1
        return float(tokens[i - 1])

    def add(px: float, py: float) -> None:
        line.append((px, py))

    def cubic(p1: Point, p2: Point, p3: Point) -> None:
        x0, y0 = line[-1]
        for k in range(1, 13):
            t = k / 12
            u = 1 - t
            add(u ** 3 * x0 + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                u ** 3 * y0 + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1])

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        ctrl = None
        if c == "M":
            x, y = num() + ox, num() + oy
            if len(line) > 1:
                lines.append(line)
            line = [(x, y)]
            sx, sy = x, y
            cmd = "l" if rel else "L"
        elif c == "Z":
            add(sx, sy)
            x, y = sx, sy
            lines.append(line)
            line = [(x, y)]
        elif c in "LHV":
            if c == "L":
                x, y = num() + ox, num() + oy
            elif c == "H":
                x = num() + ox
            else:
                y = num() + oy
            add(x, y)
        elif c in "CS":
            if c == "C":
                p1 = (num() + ox, num() + oy)
            else:
                p1 = (2 * x - last_ctrl[0], 2 * y - last_ctrl[1]) if last_ctrl else (x, y)
            p2 = (num() + ox, num() + oy)
            x, y = num() + ox, num() + oy
            cubic(p1, p2, (x, y))
            ctrl = p2
        elif c == "Q":
            q = (num() + ox, num() + oy)
            ex, ey = num() + ox, num() + oy
            cubic((x + 2 / 3 * (q[0] - x), y + 2 / 3 * (q[1] - y)),
                  (ex + 2 / 3 * (q[0] - ex), ey + 2 / 3 * (q[1] - ey)), (ex, ey))
            x, y = ex, ey
        elif c == "A":
            rx, ry, phi = num(), num(), math.radians(num())
            large, sweep = int(num()), int(num())
            ex, ey = num() + ox, num() + oy
            for px, py in _arc(x, y, ex, ey, rx, ry, phi, large, sweep):
                add(px, py)
            x, y = ex, ey
        else:
            raise ValueError(f"команда пути {cmd!r} не поддерживается")
        last_ctrl = ctrl
    if len(line) > 1:
        lines.append(line)
    return lines


def _arc(x1, y1, x2, y2, rx, ry, phi, large, sweep) -> list[Point]:
    """Дуга эллипса SVG (конечные точки -> центр, F.6.5 спецификации)."""
    if not rx or not ry:
        return [(x2, y2)]
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cos * dx + sin * dy, -sin * dx + cos * dy
    rx, ry = abs(rx), abs(ry)
    scale = xp * xp / (rx * rx) + yp * yp / (ry * ry)
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    den = rx * rx * yp * yp + ry * ry * xp * xp
    k = math.sqrt(max(0.0, rx * rx * ry * ry - den) / den) if den else 0.0
    if large == sweep:
        k = -k
    cxp, cyp = k * rx * yp / ry, -k * ry * xp / rx
    cx = cos * cxp - sin * cyp + (x1 + x2) / 2
    cy = sin * cxp + cos * cyp + (y1 + y2) / 2
    a1 = math.atan2((yp - cyp) / ry, (xp - cxp) / rx)
    delta = math.atan2((-yp - cyp) / ry, (-xp - cxp) / rx) - a1
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    steps = max(4, int(abs(delta) / (math.pi / 16)) + 1)
    out = []
    for i in range(1, steps + 1):
        a = a1 + delta * i / steps
        out.append((cx + rx * cos * math.cos(a) - ry * sin * math.sin(a),
                    cy + rx * sin * math.cos(a) + ry * cos * math.sin(a)))
    return out


def icon_lines(name: str) -> list[list[Point]]:
    """Ломаные значка в поле 24x24."""
    lines: list[list[Point]] = []
    for element in lucide.ICONS[name]:
        kind = element[0]
        if kind == "path":
            lines += parse_path(element[1])
        elif kind == "circle":
            _, cx, cy, r = element
            lines.append([(cx + r * math.cos(math.tau * i / 32), cy + r * math.sin(math.tau * i / 32))
                          for i in range(33)])
        else:
            _, x, y, w, h, r = element
            d = (f"M{x + r} {y}H{x + w - r}A{r} {r} 0 0 1 {x + w} {y + r}V{y + h - r}"
                 f"A{r} {r} 0 0 1 {x + w - r} {y + h}H{x + r}A{r} {r} 0 0 1 {x} {y + h - r}V{y + r}"
                 f"A{r} {r} 0 0 1 {x + r} {y}Z")
            lines += parse_path(d)
    return lines


def draw_icon(image: raster.Image, name: str, x: float, y: float, size: float, color: str, *,
              stroke: float = 2.0, filled: bool = False) -> None:
    """Нарисовать значок в квадрат (x, y, size). `stroke` в единицах поля 24x24."""
    k = size / 24.0
    half = max(stroke * k, 1.1) / 2.0
    lines = [[(x + px * k, y + py * k) for px, py in line] for line in icon_lines(name)]
    cover: dict[int, float] = {}
    w, h = image.w, image.h
    for line in lines:
        for (ax, ay), (bx, by) in zip(line, line[1:]):
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy or 1e-9
            for py in range(max(0, int(min(ay, by) - half - 1)), min(h, int(max(ay, by) + half + 2))):
                for px in range(max(0, int(min(ax, bx) - half - 1)), min(w, int(max(ax, bx) + half + 2))):
                    t = max(0.0, min(1.0, ((px + 0.5 - ax) * dx + (py + 0.5 - ay) * dy) / length))
                    cov = 0.5 + half - math.hypot(px + 0.5 - ax - t * dx, py + 0.5 - ay - t * dy)
                    if cov > 0.0 and cov > cover.get(py * w + px, 0.0):
                        cover[py * w + px] = min(1.0, cov)
    if filled:      # чётно-нечётная заливка внутри контуров (звезда «в избранном»)
        for py in range(h):
            cy = py + 0.5
            xs = sorted(ax + (cy - ay) * (bx - ax) / (by - ay)
                        for line in lines for (ax, ay), (bx, by) in zip(line, line[1:]) if (ay <= cy) != (by <= cy))
            for left, right in zip(xs[::2], xs[1::2]):
                for px in range(max(0, round(left)), min(w, round(right))):
                    cover[py * w + px] = 1.0
    rgb = raster.parse_color(color)
    for pixel, alpha in cover.items():
        image._over(pixel, rgb, alpha)
