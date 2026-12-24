"""Расстановка чертежа на холсте: виды, размерные линии и надписи в пикселях, без наложений.

Модуль формы (`draw_<форма>`) говорит только, ЧТО показать: геометрию в миллиметрах и размеры `drawing.Dim` (между какими
точками, с какой стороны вида, какая подпись). Где пройдёт размерная линия и где встанет число, решается здесь, потому что
надписи на экране постоянного размера, а деталь может быть и 3 мм, и 1000 мм.

Правила:
- виды (группы пересекающейся геометрии) ставятся в ряд или столбиком, как они стояли в модуле формы;
- все размеры выносятся за контур вида и раскладываются по «этажам»: короткие ближе к детали, длинные дальше;
- число стоит на размерной линии (у вертикальной повёрнуто), а если не помещается между стрелками, выносится вбок;
- очень длинный вид (винт, профиль, стержень) укорачивается с разрывом там, где по длине ничего не меняется;
- ничего не должно пересекать надписи: это проверяет `overlaps()` и тест по всему каталогу.

Tk здесь не нужен: ширину надписи даёт функция `measure(text) -> (ширина, высота)` в пикселях.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from .drawing import CENTER, DIM, THIN, Arrow, Circle, Dim, Drawing, Line, Poly, Text

Box = tuple[float, float, float, float]          # x0, y0, x1, y1 в пикселях, y вниз
Measure = Callable[[str], tuple[float, float]]

MASK = "mask"                                     # fill у Poly: полоса разрыва цветом фона, без контура


@dataclass(frozen=True)
class Label(Text):
    """Готовая надпись: (x, y) центр, angle 0 или 90, box занимаемый прямоугольник."""

    angle: int = 0
    box: Box = (0.0, 0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Placed:
    prims: tuple            # Line, Circle, Poly, Arrow, Label в пикселях
    scale: float            # пикселей на миллиметр
    bounds: Box


def estimate(text: str, size: float = 9.0, unit: float = 96 / 72) -> tuple[float, float]:
    """Размер надписи с запасом, когда настоящего шрифта нет (SVG, тесты)."""
    px = size * unit
    return len(text) * px * 0.62, px * 1.35


# --- разбор на виды ----------------------------------------------------------------------------------------
def _extent(pr) -> Box:
    if isinstance(pr, Line):
        return min(pr.x1, pr.x2), min(pr.y1, pr.y2), max(pr.x1, pr.x2), max(pr.y1, pr.y2)
    if isinstance(pr, Circle):
        return pr.cx - pr.r, pr.cy - pr.r, pr.cx + pr.r, pr.cy + pr.r
    xs, ys = [p[0] for p in pr.points], [p[1] for p in pr.points]
    return min(xs), min(ys), max(xs), max(ys)


def _union(boxes) -> Box:
    boxes = list(boxes)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _touch(a: Box, b: Box, tol: float) -> bool:
    return a[0] <= b[2] + tol and b[0] <= a[2] + tol and a[1] <= b[3] + tol and b[1] <= a[3] + tol


class _View:
    def __init__(self) -> None:
        self.geom: list = []
        self.dims: list = []
        self.notes: list = []
        self.box: Box = (0, 0, 0, 0)
        self.cuts: list = []                      # (ось 0=x 1=y, начало, конец, коэффициент сжатия) в мм


def split_views(drawing: Drawing) -> tuple[list[_View], str]:
    """Виды чертежа и то, как они стоят: "row" (слева направо) или "column" (сверху вниз)."""
    geom = [p for p in drawing.prims if isinstance(p, (Line, Circle, Poly))]
    if not geom:
        return [], "row"
    # вид задаёт модуль формы своим прямоугольником в `_finish`: куски одного вида могут не касаться друг друга
    regions = drawing.regions or (drawing.bounds,)

    def home(pr) -> int:
        x0, y0, x1, y1 = _extent(pr)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return min(range(len(regions)), key=lambda i: (
            math.hypot(max(regions[i][0] - cx, 0.0, cx - regions[i][2]), max(regions[i][1] - cy, 0.0, cy - regions[i][3])),
            math.hypot((regions[i][0] + regions[i][2]) / 2 - cx, (regions[i][1] + regions[i][3]) / 2 - cy)))

    groups: dict[int, list] = {}
    for pr in geom:
        groups.setdefault(home(pr), []).append(pr)
    views = []
    for items in groups.values():
        v = _View()
        v.geom = items
        v.box = _union(_extent(p) for p in items)
        views.append(v)

    def apart(axis: int) -> bool:
        return all(a.box[axis + 2] < b.box[axis] or b.box[axis + 2] < a.box[axis]
                   for i, a in enumerate(views) for b in views[i + 1:])

    if apart(0):
        how = "row"
        views.sort(key=lambda v: v.box[0])
    elif apart(1):
        how = "column"
        views.sort(key=lambda v: -v.box[3])
    else:                                    # виды заходят друг на друга: оставить как нарисовано, одним видом
        whole = _View()
        whole.geom = geom
        whole.box = _union(v.box for v in views)
        views, how = [whole], "row"
    for pr in drawing.prims:
        if isinstance(pr, Dim):
            ends = ((pr.a, pr.feature), (pr.b, pr.feature)) if not pr.vertical else ((pr.feature, pr.a), (pr.feature, pr.b))

            def far(v, ends=ends):
                return sum(math.hypot(max(v.box[0] - x, 0.0, x - v.box[2]), max(v.box[1] - y, 0.0, y - v.box[3]))
                           for x, y in ends)

            min(views, key=far).dims.append(pr)
        elif isinstance(pr, Text):
            min(views, key=lambda v: math.hypot(max(v.box[0] - pr.x, 0.0, pr.x - v.box[2]),
                                                max(v.box[1] - pr.y, 0.0, pr.y - v.box[3]))).notes.append(pr)
    return views, how


# --- разрыв длинного вида ----------------------------------------------------------------------------------
LONG = 4.5           # вид длиннее своей ширины во столько раз укорачивается


def _find_cuts(view: _View) -> None:
    x0, y0, x1, y1 = view.box
    size = (x1 - x0, y1 - y0)
    axis = 0 if size[0] > size[1] else 1
    long_, short = size[axis], size[1 - axis]
    if short <= 0 or long_ <= LONG * short or not any(d.vertical == (axis == 1) for d in view.dims):
        return
    marks: set = set()
    for pr in view.geom:
        if isinstance(pr, Line):
            if pr.kind != CENTER:
                marks.update((pr.x1 if axis == 0 else pr.y1, pr.x2 if axis == 0 else pr.y2))
        else:
            e = _extent(pr)
            if isinstance(pr, Circle):
                marks.update((e[axis], e[axis + 2]))
            else:
                marks.update(p[axis] for p in pr.points)
    for d in view.dims:                            # концы размеров вдоль длинной оси тоже особые точки
        if d.vertical == (axis == 1):
            marks.update((d.a, d.b))
    pts = sorted(marks)
    gaps = sorted(((b - a, a, b) for a, b in zip(pts, pts[1:])), reverse=True)
    excess = long_ - LONG * short
    pad = 0.25 * short
    for length, a, b in gaps[:2]:
        room = length - 2 * pad - 0.4 * short
        if excess <= 0 or room <= 0:
            continue
        take = min(room, excess)
        lo, hi = a + pad, b - pad
        view.cuts.append((axis, lo, hi, (hi - lo - take) / (hi - lo)))
        excess -= take


def _squeeze(view: _View, axis: int, value: float) -> float:
    out = value
    for ax, lo, hi, k in view.cuts:
        if ax == axis and value > lo:
            out -= (min(value, hi) - lo) * (1.0 - k)
    return out


# --- геометрия пересечений ---------------------------------------------------------------------------------
def segment_hits_box(x1: float, y1: float, x2: float, y2: float, box: Box) -> bool:
    """Проходит ли отрезок через прямоугольник (касание края не считается)."""
    bx0, by0, bx1, by1 = box
    t0, t1 = 0.0, 1.0
    for p, q in ((-(x2 - x1), x1 - bx0), (x2 - x1, bx1 - x1), (-(y2 - y1), y1 - by0), (y2 - y1, by1 - y1)):
        if abs(p) < 1e-12:
            if q <= 0:
                return False
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 >= t1:
                return False
    return True


def _boxes_hit(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# --- размеры одного вида -----------------------------------------------------------------------------------
class _Sheet:
    """То, что уже поставлено у вида: по нему ищется свободное место следующему размеру."""

    def __init__(self, unit: float) -> None:
        self.unit = unit
        self.texts: list[Box] = []
        self.lines: list[tuple] = []                  # размерные и выносные
        self.dim_lines: list[tuple] = []              # только размерные: (side, v, u0, u1)

    def on_text(self, box: Box) -> bool:
        m = 2.0 * self.unit
        grown = (box[0] - m, box[1] - m, box[2] + m, box[3] + m)
        return any(_boxes_hit(grown, t) for t in self.texts)

    def crossings(self, box: Box, lines: list) -> int:
        """Сколько линий пришлось бы прервать: чужие под этой надписью и свои под чужими."""
        m = 1.0 * self.unit
        grown = (box[0] - m, box[1] - m, box[2] + m, box[3] + m)
        return (sum(1 for ln in self.lines if segment_hits_box(*ln, grown))
                + sum(1 for ln in lines for t in self.texts if segment_hits_box(*ln, t)))


def _place_dim(sheet: _Sheet, dim: Dim, side: str, edge: float, p_a, p_b, measure: Measure, out: list) -> None:
    """side: top, bottom, left, right; edge: край вида с этой стороны; p_a, p_b: точки детали (px)."""
    unit = sheet.unit
    horiz = side in ("top", "bottom")
    sign = -1.0 if side in ("top", "left") else 1.0             # наружу от вида (y вниз)
    tw, th = measure(dim.text)
    u = (lambda p: p[0]) if horiz else (lambda p: p[1])
    w = (lambda p: p[1]) if horiz else (lambda p: p[0])

    def xy(uu: float, vv: float) -> tuple[float, float]:        # vv: расстояние наружу от края вида
        return (uu, edge + sign * vv) if horiz else (edge + sign * vv, uu)

    def rect(u0: float, u1: float, v0: float, v1: float) -> Box:
        ax, ay = xy(u0, v0)
        bx, by = xy(u1, v1)
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    ends = sorted(((u(p_a), w(p_a)), (u(p_b), w(p_b))))
    (ua, wa), (ub, wb) = ends
    span = ub - ua
    arrow = 8.0 * unit
    inner_arrows = span >= 2 * arrow + 3 * unit
    tail = 0.0 if inner_arrows else arrow + 4 * unit
    mid = (ua + ub) / 2
    clear = 2.5 * unit
    spots = []                                                  # центры надписи вдоль линии, по порядку предпочтения
    if tw + 4 * unit <= span:
        spots += [mid, ua + tw / 2 + 2 * unit, ub - tw / 2 - 2 * unit]
    after = ub + (tail or 2 * unit) + tw / 2 + 3 * unit
    before = ua - (tail or 2 * unit) - tw / 2 - 3 * unit
    if not spots and tw <= span + 2 * arrow:                    # чуть шире размера: по центру читается лучше всего
        spots.append(mid)
    spots += [after, before]
    if mid not in spots:
        spots.append(mid)
    step = th + 9 * unit          # зазор до соседней линии: на Windows шрифт шире расчётного
    first = 12.0 * unit

    def candidate(tier: int, spot: float) -> tuple:
        v = first + tier * step
        u0 = min(ua - tail, spot - tw / 2)
        u1 = max(ub + tail, spot + tw / 2)
        box = rect(spot - tw / 2, spot + tw / 2, v + clear, v + clear + th)
        line = (*xy(u0, v), *xy(u1, v))
        exts = [(*_point(horiz, uu, ww), *xy(uu, v + 4 * unit)) for uu, ww in ((ua, wa), (ub, wb))]
        return v, spot, u0, u1, box, line, exts

    # первый этаж, где ничего ни с чем не пересекается; если такого нет (выносные соседних размеров неизбежны),
    # то самый близкий с наименьшим числом прерванных линий. Надпись на надпись не ставится никогда.
    chosen, best = None, None
    for tier in range(40):
        for order, spot in enumerate(spots):
            c = candidate(tier, spot)
            v, _, u0, u1, box, line, exts = c
            if sheet.on_text(box) or any(s == side and abs(vv - v) < step - 1 and min(u1, b1) - max(u0, b0) > 0.5
                                         and not (abs(u1 - b0) < 1 or abs(u0 - b1) < 1)
                                         for s, vv, b0, b1 in sheet.dim_lines):
                continue
            crossed = sheet.crossings(box, [line, *exts])
            if not crossed:
                chosen = c
                break
            cost = tier + 2.5 * crossed + 0.1 * order
            if best is None or cost < best[0]:
                best = (cost, c)
        if chosen or (best and tier > best[0]):
            break
    chosen = chosen or (best[1] if best else candidate(40, mid))
    v, spot, u0, u1, box, line, exts = chosen
    sheet.texts.append(box)
    sheet.lines.append(line)
    sheet.lines.extend(exts)
    sheet.dim_lines.append((side, v, u0, u1))
    for e in exts:
        out.append(Line(*e, DIM))
    out.append(Line(*line, DIM))
    for uu, direction in ((ua, 1.0), (ub, -1.0)):
        if not inner_arrows:
            direction = -direction
        x, y = xy(uu, v)
        out.append(Arrow(x, y, direction if horiz else 0.0, 0.0 if horiz else direction))
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    out.append(Label(cx, cy, dim.text, "center", DIM, 0 if horiz else 90, box))


def _place_inside(sheet: _Sheet, dim: Dim, p_a, p_b, geom_box: Box, geom: list, measure: Measure, out: list) -> None:
    """Размер по самой детали: стрелки между точками, число над линией внутри или на продолжении за видом."""
    unit = sheet.unit
    tw, th = measure(dim.text)
    (ua, y), (ub, _) = sorted((p_a, p_b))
    arrow = 8.0 * unit
    inner = ub - ua >= 2 * arrow + 3 * unit
    tail = 0.0 if inner else arrow + 4 * unit
    start, end = ua - tail, ub + tail
    cy = y - 2.5 * unit - th / 2
    box = ((ua + ub - tw) / 2, cy - th / 2, (ua + ub + tw) / 2, cy + th / 2)
    if tw + 4 * unit > ub - ua or sheet.on_text(box) or _covers(geom, box):
        if dim.inside > 0:
            left = max(geom_box[2], end) + 5 * unit
            box = (left, cy - th / 2, left + tw, cy + th / 2)
            end = box[2]
        else:
            right = min(geom_box[0], start) - 5 * unit
            box = (right - tw, cy - th / 2, right, cy + th / 2)
            start = box[0]
        while sheet.on_text(box):                                     # за уже стоящим числом
            step = dim.inside * (tw + 6 * unit)
            box = (box[0] + step, box[1], box[2] + step, box[3])
            start, end = min(start, box[0]), max(end, box[2])
    sheet.texts.append(box)
    sheet.lines.append((start, y, end, y))
    out.append(Line(start, y, end, y, DIM))
    for x, direction in ((ua, 1.0), (ub, -1.0)):
        out.append(Arrow(x, y, direction if inner else -direction, 0.0))
    out.append(Label((box[0] + box[2]) / 2, cy, dim.text, "center", DIM, 0, box))


def _point(horiz: bool, along: float, across: float) -> tuple[float, float]:
    return (along, across) if horiz else (across, along)


def _place_note(sheet: _Sheet, note: Text, at: tuple, geom_box: Box, measure: Measure, out: list, geom: list) -> None:
    """Пометка без размерной линии (например «M8»): за контуром вида, с выноской к своей точке."""
    unit = sheet.unit
    tw, th = measure(note.text)
    x, y = at
    left = x if note.anchor == "w" else x - tw / 2
    own = (left, y - th / 2, left + tw, y + th / 2)
    if not sheet.on_text(own) and not sheet.crossings(own, []) and not _covers(geom, own):
        sheet.texts.append(own)
        out.append(Label(left + tw / 2, y, note.text, "center", DIM, 0, own))
        return
    for k in range(0, 8):
        off = 14 * unit + k * (th + 4 * unit)
        for cx, cy in ((geom_box[2] + off + tw / 2, geom_box[1] - off), (geom_box[0] - off - tw / 2, geom_box[1] - off),
                       (geom_box[2] + off + tw / 2, geom_box[3] + off), (geom_box[0] - off - tw / 2, geom_box[3] + off)):
            box = (cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2)
            tip = (box[0] if cx > x else box[2], cy)
            leader = (x, y, *tip)
            if not sheet.on_text(box) and not sheet.crossings(box, [leader]):
                sheet.texts.append(box)
                sheet.lines.append(leader)
                out.append(Line(*leader, DIM))
                out.append(Label(cx, cy, note.text, "center", DIM, 0, box))
                return
    out.append(Label(x, y, note.text, "center", DIM, 0, (x - tw / 2, y - th / 2, x + tw / 2, y + th / 2)))


def _segments(prims: list) -> list[tuple]:
    """Все отрезки контуров и линий (окружности ломаной)."""
    found: list[tuple] = []
    for p in prims:
        if isinstance(p, Line):
            found.append((p.x1, p.y1, p.x2, p.y2))
        elif isinstance(p, Poly):
            found.extend((*a, *b) for a, b in zip(p.points, p.points[1:] + p.points[:1]))
        elif isinstance(p, Circle):
            ring = [(p.cx + p.r * math.cos(i * math.pi / 24), p.cy + p.r * math.sin(i * math.pi / 24)) for i in range(48)]
            found.extend((*a, *b) for a, b in zip(ring, ring[1:] + ring[:1]))
    return found


def _covers(prims: list, box: Box) -> bool:
    return any(segment_hits_box(*s, box) for s in _segments(prims))


def _view_prims(view: _View, scale: float, measure: Measure, unit: float) -> tuple[list, Box]:
    """Геометрия и размеры вида в пикселях (начало координат в нуле чертежа) и занимаемый прямоугольник."""
    def px(x: float, y: float) -> tuple[float, float]:
        return _squeeze(view, 0, x) * scale, -_squeeze(view, 1, y) * scale

    out: list = []
    for pr in view.geom:
        if isinstance(pr, Line):
            out.append(Line(*px(pr.x1, pr.y1), *px(pr.x2, pr.y2), pr.kind))
        elif isinstance(pr, Circle):
            out.append(Circle(*px(pr.cx, pr.cy), pr.r * scale, pr.kind))
        else:
            out.append(Poly(tuple(px(x, y) for x, y in pr.points), pr.fill, pr.hole, pr.kind))
    geom_box = _union(_extent(p) for p in out)
    view.geom_px = list(out)
    out.extend(_break_marks(view, out, px, unit))
    sheet = _Sheet(unit)
    dims = sorted(view.dims, key=lambda d: (abs(_squeeze(view, int(d.vertical), d.b) - _squeeze(view, int(d.vertical), d.a)),
                                            d.text))
    for d in (d for d in dims if d.inside):              # по детали: место у них одно, ставятся первыми
        _place_inside(sheet, d, px(d.a, d.feature), px(d.b, d.feature), geom_box, view.geom_px, measure, out)
    for d in (d for d in dims if not d.inside):
        if d.vertical:
            side = "right" if d.line >= d.feature else "left"
            p_a, p_b = px(d.feature, d.a), px(d.feature, d.b)
            edge = geom_box[2] if side == "right" else geom_box[0]
        else:
            side = "top" if d.line >= d.feature else "bottom"
            p_a, p_b = px(d.a, d.feature), px(d.b, d.feature)
            edge = geom_box[1] if side == "top" else geom_box[3]
        _place_dim(sheet, d, side, edge, p_a, p_b, measure, out)
    for note in view.notes:
        _place_note(sheet, note, px(note.x, note.y), geom_box, measure, out, view.geom_px)
    boxes = [geom_box]
    for p in out:
        if isinstance(p, Label):
            boxes.append(p.box)
        elif isinstance(p, Line) and p.kind == DIM:
            boxes.append(_extent(p))
    return out, _union(boxes)


def _break_marks(view: _View, prims: list, px, unit: float) -> list:
    """Две изломанные линии на месте выброшенного куска и полоса фона между ними."""
    marks: list = []
    for axis, lo, hi, k in view.cuts:
        mid = (lo + hi) / 2
        at = px(mid, 0.0)[0] if axis == 0 else px(0.0, mid)[1]
        across: list[float] = []
        for p in prims:
            if isinstance(p, Line) and p.kind != CENTER:
                pts = ((p.x1, p.y1), (p.x2, p.y2))
                segs = [pts]
            elif isinstance(p, Poly):
                segs = list(zip(p.points, p.points[1:] + p.points[:1]))
            else:
                continue
            for a, b in segs:
                ua, ub = a[axis], b[axis]
                if min(ua, ub) <= at <= max(ua, ub) and abs(ub - ua) > 1e-9:
                    t = (at - ua) / (ub - ua)
                    across.append(a[1 - axis] + (b[1 - axis] - a[1 - axis]) * t)
        if len(across) < 2:
            continue
        low, high = min(across) - 3 * unit, max(across) + 3 * unit
        half, wave = 3.0 * unit, 2.5 * unit
        c = (low + high) / 2

        def line(shift: float) -> list:
            pts = [(at + shift, low), (at + shift, c - wave), (at + shift + wave, c - wave / 3),
                   (at + shift - wave, c + wave / 3), (at + shift, c + wave), (at + shift, high)]
            return pts if axis == 0 else [(y, x) for x, y in pts]

        first, second = line(-half), line(half)
        marks.append(Poly(tuple(first + second[::-1]), MASK, False, THIN))
        for edge in (first, second):
            marks.extend(Line(*a, *b, THIN) for a, b in zip(edge, edge[1:]))
    return marks


# --- прерывание линий под числами --------------------------------------------------------------------------
def _cut_line(line: Line, boxes: list) -> list:
    """Куски линии вне надписей (по ЕСКД линия под размерным числом прерывается)."""
    dx, dy = line.x2 - line.x1, line.y2 - line.y1
    holes = []
    for bx0, by0, bx1, by1 in boxes:
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, line.x1 - bx0), (dx, bx1 - line.x1), (-dy, line.y1 - by0), (dy, by1 - line.y1)):
            if abs(p) < 1e-12:
                if q <= 0:
                    t1 = -1.0
            elif p < 0:
                t0 = max(t0, q / p)
            else:
                t1 = min(t1, q / p)
        if t0 < t1:
            holes.append((t0, t1))
    if not holes:
        return [line]
    pieces, at = [], 0.0
    for t0, t1 in sorted(holes) + [(1.0, 1.0)]:
        if t0 - at > 1e-6:
            pieces.append(Line(line.x1 + dx * at, line.y1 + dy * at, line.x1 + dx * t0, line.y1 + dy * t0, line.kind))
        at = max(at, t1)
    return pieces


def _break_under_text(prims: list, unit: float) -> list:
    boxes = [(b[0] - unit, b[1] - unit, b[2] + unit, b[3] + unit)
             for b in (p.box for p in prims if isinstance(p, Label))]
    out: list = []
    for p in prims:
        if isinstance(p, Line) and p.kind in (DIM, CENTER):
            out.extend(_cut_line(p, boxes))
        else:
            out.append(p)
    return out


# --- весь чертёж -------------------------------------------------------------------------------------------
def _moved(p, dx: float, dy: float):
    if isinstance(p, Line):
        return Line(p.x1 + dx, p.y1 + dy, p.x2 + dx, p.y2 + dy, p.kind)
    if isinstance(p, Circle):
        return Circle(p.cx + dx, p.cy + dy, p.r, p.kind)
    if isinstance(p, Poly):
        return Poly(tuple((x + dx, y + dy) for x, y in p.points), p.fill, p.hole, p.kind)
    if isinstance(p, Arrow):
        return Arrow(p.x + dx, p.y + dy, p.dx, p.dy)
    b = p.box
    return Label(p.x + dx, p.y + dy, p.text, p.anchor, p.kind, p.angle, (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy))


def _compose(views, how: str, scale: float, measure: Measure, unit: float) -> tuple[list, Box]:
    """Все виды при данном масштабе, расставленные в ряд или столбиком; виды выровнены по оси детали."""
    done = [(_view_prims(v, scale, measure, unit), v) for v in views]
    gap = 22.0 * unit
    out: list = []
    boxes: list = []
    cursor = 0.0
    for (prims, box), view in done:
        x0, y0, x1, y1 = view.box
        cx = (_squeeze(view, 0, x0) + _squeeze(view, 0, x1)) / 2 * scale
        cy = -(_squeeze(view, 1, y0) + _squeeze(view, 1, y1)) / 2 * scale
        if how == "row":
            dx, dy = cursor - box[0], -cy
            cursor += box[2] - box[0] + gap
        else:
            dx, dy = -cx, cursor - box[1]
            cursor += box[3] - box[1] + gap
        out.extend(_moved(p, dx, dy) for p in prims)
        boxes.append((box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy))
    return out, _union(boxes)


def _fit(views, how: str, avail_w: float, avail_h: float, measure: Measure, unit: float) -> tuple:
    """(примитивы, прямоугольник, масштаб): самый крупный масштаб, при котором всё помещается."""
    spans = [(max(_squeeze(v, 0, v.box[2]) - _squeeze(v, 0, v.box[0]), 1e-9),
              max(_squeeze(v, 1, v.box[3]) - _squeeze(v, 1, v.box[1]), 1e-9)) for v in views]
    geom_w = sum(s[0] for s in spans) if how == "row" else max(s[0] for s in spans)
    geom_h = max(s[1] for s in spans) if how == "row" else sum(s[1] for s in spans)
    lo, hi = 0.0, min(avail_w / geom_w, avail_h / geom_h)
    best = None
    for i in range(14):
        s = hi if i == 0 else (lo + hi) / 2
        prims, box = _compose(views, how, s, measure, unit)
        if box[2] - box[0] <= avail_w and box[3] - box[1] <= avail_h:
            lo, best = s, (prims, box, s)
            if i == 0:
                break
        else:
            hi = s
    if best is None:                                          # холст меньше, чем занимают одни надписи
        s = max(hi, 1e-6)
        best = (*_compose(views, how, s, measure, unit), s)
    return best


def layout(drawing: Drawing, width: float, height: float, measure: Measure | None = None, unit: float = 1.0) -> Placed:
    """Вписать чертёж в холст width x height пикселей. unit: масштаб экрана (1.0 = 96 dpi)."""
    measure = measure or (lambda text: estimate(text, unit=unit * 96 / 72))
    views, how = split_views(drawing)
    if not views:
        return Placed((), 1.0, (0.0, 0.0, 0.0, 0.0))
    margin = 8.0 * unit
    avail_w, avail_h = max(width - 2 * margin, 1.0), max(height - 2 * margin, 1.0)
    best = _fit(views, how, avail_w, avail_h, measure, unit)
    for v in views:
        _find_cuts(v)
    if any(v.cuts for v in views):
        cut = _fit(views, how, avail_w, avail_h, measure, unit)
        if cut[2] >= 1.2 * best[2]:               # разрыв только когда с ним заметно крупнее
            best = cut
    prims, box, s = best
    dx = (width - (box[2] - box[0])) / 2 - box[0]
    dy = (height - (box[3] - box[1])) / 2 - box[1]
    moved = _break_under_text([_moved(p, dx, dy) for p in prims], unit)
    return Placed(tuple(moved), s, (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy))


def overlaps(placed: Placed, width: float, height: float) -> list[str]:
    """Наложения в расставленном чертеже: надпись на надписи, на линии, на контуре, выход за холст."""
    labels = [p for p in placed.prims if isinstance(p, Label)]
    found: list[str] = []
    segments = _segments(placed.prims)
    for i, a in enumerate(labels):
        x0, y0, x1, y1 = a.box
        if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
            found.append(f"«{a.text}» вышла за холст")
        for b in labels[i + 1:]:
            if _boxes_hit(a.box, b.box):
                found.append(f"«{a.text}» на надписи «{b.text}»")
        inner = (x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5)
        if any(segment_hits_box(*s, inner) for s in segments):
            found.append(f"«{a.text}» на линии")
    return found
