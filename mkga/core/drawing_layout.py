"""Компоновка листа чертежа по ЕСКД: форматы, масштабы и расстановка видов. Без КОМПАС.

Размеры видов приходят в миллиметрах МОДЕЛИ (вид в масштабе 1:1), результат в миллиметрах ЛИСТА: начало в левом
нижнем углу листа, ось Y вверх. Расположение видов по ГОСТ 2.305 (метод первого угла): главный вид, под ним вид
сверху, справа от него вид слева; изометрия на свободном месте над основной надписью.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

# ГОСТ 2.301: размеры листа. A4 только книжный (основная надпись вдоль короткой стороны), остальные альбомные.
FORMATS = {"A4": (210.0, 297.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0),
           "A0": (1189.0, 841.0)}

# ГОСТ 2.302: масштабы увеличения, натуральный и уменьшения, от крупного к мелкому.
SCALES = (100.0, 50.0, 40.0, 20.0, 10.0, 5.0, 4.0, 2.5, 2.0, 1.0,
          1 / 2, 1 / 2.5, 1 / 4, 1 / 5, 1 / 10, 1 / 15, 1 / 20, 1 / 25, 1 / 40, 1 / 50, 1 / 75, 1 / 100,
          1 / 200, 1 / 400, 1 / 500, 1 / 800, 1 / 1000)

MARGIN_LEFT, MARGIN = 20.0, 5.0      # рамка по ГОСТ 2.104
TITLE_W, TITLE_H = 185.0, 55.0       # основная надпись, форма 1
DIM_GAP = 18.0                       # поле вокруг вида под размерные линии
FRAME_GAP = 5.0                      # отступ от рамки

VIEW_NAMES = ("front", "top", "left", "section", "iso", "detail")


class LayoutError(ValueError):
    """Виды не помещаются на листе; текст для человека и модели."""


def scale_label(scale: float) -> str:
    """0.4 -> «1:2,5», 2 -> «2:1»."""
    def num(x: float) -> str:
        return f"{round(x, 3):g}".replace(".", ",")
    return f"{num(scale)}:1" if scale >= 1 else f"1:{num(1 / scale)}"


def parse_scale(text: str) -> float:
    """«1:2,5» -> 0.4. Только масштабы ГОСТ 2.302."""
    try:
        a, b = str(text).replace(",", ".").split(":")
        value = float(a) / float(b)
    except (ValueError, ZeroDivisionError):
        raise LayoutError(f"масштаб «{text}» не распознан: нужен вид «1:2» или «2:1»") from None
    for scale in SCALES:
        if abs(scale - value) <= 1e-9 * scale:
            return scale
    raise LayoutError(f"масштаба {text} нет в ряду ГОСТ 2.302")


@dataclass(frozen=True)
class Box:
    """Прямоугольник вида на листе (без поля под размеры)."""

    x: float
    y: float
    w: float
    h: float

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2


@dataclass(frozen=True)
class Layout:
    sheet_format: str
    scale: float
    boxes: Mapping[str, Box]


def frame(sheet_format: str) -> tuple[float, float, float, float]:
    """Внутренняя рамка листа (x0, y0, x1, y1)."""
    width, height = FORMATS[sheet_format]
    return MARGIN_LEFT, MARGIN, width - MARGIN, height - MARGIN


def title_block(sheet_format: str) -> Box:
    _x0, y0, x1, _y1 = frame(sheet_format)
    return Box(x1 - TITLE_W, y0, TITLE_W, TITLE_H)


def _overlap(a: Box, b: Box, gap: float) -> bool:
    return a.x < b.x + b.w + gap and b.x < a.x + a.w + gap and a.y < b.y + b.h + gap and b.y < a.y + a.h + gap


REQUIREMENTS_LIFT = 15.0              # от основной надписи до технических требований (как ставит сам КОМПАС на A4)
DETAIL_PAD = (2.0, 12.0)              # подпись «А (2:1)» над выносным элементом
SECTION_PAD = (4.0, 14.0)             # у разреза под видом пусто 4 мм, над ним подпись «A-A(1:1)» около 14 мм


LINE_H = 8.0                          # высота строки требований с запасом, мм листа
CHAR_W = 3.0                          # ширина знака, мм листа, с запасом (шрифт чертёжный, около 3,5 мм высотой)


def _above_title(sheet_format: str, lines: int) -> Box:
    title = title_block(sheet_format)
    return Box(title.x + 5.0, title.y + title.h + REQUIREMENTS_LIFT, title.w - 5.0, LINE_H * lines + 5.0)


def _beside_title(sheet_format: str, lines: int) -> Box | None:
    title = title_block(sheet_format)
    x0, y0, _x1, _y1 = frame(sheet_format)
    width = title.x - (x0 + 5.0) - 10.0
    return Box(x0 + 5.0, y0 + 3.0, width, LINE_H * lines + 5.0) if width >= 120.0 else None


def requirements_box(sheet_format: str, lines: int) -> Box:
    """Место технических требований по умолчанию: колонка над основной надписью (ГОСТ 2.316, не шире надписи).
    Габариты задаются КОМПАСу: его авторазмещение при наличии разреза уносит блок за рамку листа."""
    return _above_title(sheet_format, lines)


def _rows(texts: Sequence[str], width: float) -> int:
    per_line = max(20, int((width - 6.0) / CHAR_W))
    return sum(-(-(len(t) + 3) // per_line) for t in texts)


def requirement_rows(texts: Sequence[str], sheet_format: str) -> int:
    """Сколько строк займут пункты (с номером «N ») в колонке над основной надписью, с запасом на перенос."""
    return _rows(texts, _above_title(sheet_format, 1).w)


def requirement_places(sheet_format: str, texts: Sequence[str], extra_rows: int = 0) -> list[Box]:
    """Где можно поставить требования, по предпочтению: над основной надписью, затем (вторая колонка, ГОСТ 2.316
    допускает, когда первой не хватает) слева от неё, если лист альбомный."""
    places = [_above_title(sheet_format, _rows(texts, _above_title(sheet_format, 1).w) + extra_rows)]
    beside = _beside_title(sheet_format, 1)
    if beside is not None:
        places.append(_beside_title(sheet_format, _rows(texts, beside.w) + extra_rows))
    return places


def layout_with_requirements(sizes, sheet_format: str, scale: float | None, gap: float, texts: Sequence[str],
                             extra_rows: int = 0, fixed=None) -> tuple[Layout, Box | None]:
    """Раскладка с местом под требования: колонка над основной надписью; слева от неё только если над надписью виды
    не помещаются или мельче AUTO_MIN_SCALE и слева выходит крупнее."""
    if not texts and not extra_rows:
        return layout(sizes, sheet_format, scale, gap=gap, fixed=fixed), None
    best: tuple[Layout, Box] | None = None
    error: LayoutError | None = None
    for box in requirement_places(sheet_format, texts, extra_rows):
        try:
            got = layout(sizes, sheet_format, scale, gap=gap, reserved=[box], fixed=fixed)
        except LayoutError as exc:
            error = exc
            continue
        if best is None or got.scale > best[0].scale + 1e-12:
            best = (got, box)
        if scale or got.scale >= AUTO_MIN_SCALE - 1e-12:       # над штампом вид читается: вторая колонка не нужна
            break
    if best is None:
        raise error or LayoutError("виды не помещаются")
    return best


def _place(sheet_format: str, sizes: Mapping[str, tuple[float, float]], scale: float, gap: float,
           shift: float, reserved: Sequence[Box] = (), fixed: Mapping[str, tuple[float, float]] | None = None
           ) -> dict[str, Box] | None:
    """`gap`: поле под размеры, мм; `shift`: доля свободного места, на которую главные виды отодвинуты от угла."""
    x0, y0, x1, y1 = frame(sheet_format)
    x0, y0, x1, y1 = x0 + FRAME_GAP, y0 + FRAME_GAP, x1 - FRAME_GAP, y1 - FRAME_GAP
    size = {name: (w * scale, h * scale) for name, (w, h) in sizes.items()}
    size.update(fixed or {})              # выносной элемент: размер на листе уже задан его собственным масштабом
    boxes: dict[str, Box] = {}

    front_w, front_h = size["front"]
    top_w, top_h = size.get("top", (0.0, 0.0))
    left_w, left_h = size.get("left", (0.0, 0.0))
    column_w = max(front_w, top_w)
    row_h = max(front_h, left_h)
    between = gap + 10.0               # размеры лежат только с одной стороны каждого вида
    used_w = gap + column_w + (between + left_w if "left" in size else 0.0) + gap
    used_h = gap + row_h + (between + top_h if "top" in size else 0.0) + gap
    dx = max(0.0, (x1 - x0 - used_w) * shift)
    dy = max(0.0, (y1 - y0 - used_h) * shift)
    front_x = x0 + dx + gap + (column_w - front_w) / 2
    front_y = y1 - dy - gap - row_h + (row_h - front_h) / 2
    boxes["front"] = Box(front_x, front_y, front_w, front_h)
    if "top" in size:
        boxes["top"] = Box(front_x + (front_w - top_w) / 2, y1 - dy - gap - row_h - between - top_h, top_w, top_h)
    if "left" in size:
        boxes["left"] = Box(x0 + dx + gap + column_w + between, front_y + (front_h - left_h) / 2, left_w, left_h)

    title = title_block(sheet_format)
    for box in boxes.values():
        if box.x - gap < x0 - FRAME_GAP or box.y - gap < y0 - FRAME_GAP or box.x + box.w > x1 or box.y + box.h > y1:
            return None
        padded = Box(box.x - gap, box.y - gap, box.w + gap, box.h + gap)      # размеры лежат слева и снизу вида
        if _overlap(padded, title, 0.0) or any(_overlap(padded, other, 2.0) for other in reserved):
            return None

    for name in ("section", "iso", "detail"):   # разрез, изометрия, выносной элемент: на свободном месте
        if name not in size:
            continue
        w, h = size[name]
        below, above = SECTION_PAD if name == "section" else DETAIL_PAD if name == "detail" else (0.0, 0.0)
        step = 5.0
        y = title.y + title.h + FRAME_GAP + below
        spot = None
        # ищем свободное место справа налево, снизу вверх (ближе к основной надписи)
        while spot is None and y + h + above <= y1:
            x = x1 - FRAME_GAP - w
            while x >= x0:
                candidate = Box(x, y, w, h)
                padded = Box(x, y - below, w, h + below + above)
                if not any(_overlap(padded, other, gap) for other in boxes.values()) \
                        and not any(_overlap(padded, other, 2.0) for other in reserved):
                    spot = candidate
                    break
                x -= step
            y += step
        if spot is None:
            return None
        boxes[name] = spot
    return boxes


def layout(sizes: Mapping[str, tuple[float, float]], sheet_format: str = "A3", scale: float | None = None,
           gap: float = DIM_GAP, reserved: Sequence[Box] = (),
           fixed: Mapping[str, tuple[float, float]] | None = None) -> Layout:
    """Расставить виды. `sizes`: имя вида (см. VIEW_NAMES) -> (ширина, высота) при 1:1; «front» обязателен.

    Без `scale` берётся самый крупный масштаб ГОСТ, при котором всё помещается без наложений.
    """
    if sheet_format not in FORMATS:
        raise LayoutError(f"формата {sheet_format} нет: есть {', '.join(FORMATS)}")
    if "front" not in sizes or any(name not in VIEW_NAMES for name in sizes):
        raise LayoutError("виды: обязателен front, допустимы " + ", ".join(VIEW_NAMES))
    if any(w <= 0 or h <= 0 for w, h in sizes.values()):
        raise LayoutError("у вида нулевой размер: деталь пустая или вид не построился")
    for candidate in ((scale,) if scale else SCALES):
        gap = max(gap, DIM_GAP)
        boxes = None
        for shift in (0.4, 0.2, 0.0):          # ближе к середине листа, если помещается
            boxes = _place(sheet_format, sizes, candidate, gap, shift, reserved, fixed)
            if boxes is not None:
                break
        if boxes is not None:
            return Layout(sheet_format, candidate, boxes)
    what = f"в масштабе {scale_label(scale)}" if scale else "ни в одном масштабе"
    raise LayoutError(f"виды не помещаются на {sheet_format} {what}: возьмите больший формат или меньше видов")


FLAT_RATIO = 0.25          # толщина не больше четверти второго по малости размера: листовая деталь, изометрия ей не нужна


def is_flat(dims: Sequence[float]) -> bool:
    thin, mid, _big = sorted(dims)
    return thin > 0 and thin <= FLAT_RATIO * mid


AUTO_MIN_SCALE = 1 / 5     # на таком масштабе мелкие детали ещё читаются; мельче берём лист побольше
_AUTO_GAP = 34.0           # поле под три размерные линии с запасом


def auto_format(dims: Sequence[float], names: Sequence[str], *, scale: float | None = None, rows: int = 0,
                section: bool = False, min_scale: float = AUTO_MIN_SCALE,
                depth: int | None = None, requirements: Sequence[str] = (),
                fixed: Mapping[str, tuple[float, float]] | None = None) -> tuple[str, float]:
    """Подобрать лист по габариту детали (dx, dy, dz, мм): самый маленький, где виды идут в масштабе не мельче
    `min_scale`; такого нет: лист с самым крупным масштабом. Какая ось модели станет глубиной главного вида,
    до построения неизвестно, поэтому берётся худший из трёх вариантов; если `depth` (0, 1, 2) известна, считается только она. Возвращает (формат, масштаб запаса)."""
    if len(dims) != 3 or any(d <= 0 for d in dims):
        raise LayoutError("у детали нулевой габарит: чертёж строить не из чего")
    best: tuple[str, float] | None = None
    for sheet in FORMATS:
        worst: float | None = None
        for axis in ((depth,) if depth is not None else range(3)):
            h, v = (dims[i] for i in range(3) if i != axis)
            if axis == 0:
                h, v = v, h              # «Слева»: по горизонтали Z модели, по вертикали Y
            d = dims[axis]
            sizes = {"front": (h, v)}
            if "top" in names:
                sizes["top"] = (h, d)
            if "left" in names:
                sizes["left"] = (d, v)
            if "iso" in names:
                a, b, c = sorted(dims, reverse=True)
                sizes["iso"] = (0.87 * (a + b), 0.5 * (a + b) + c)       # изометрия с осью Z вверх, с запасом
            if section:
                sizes["section"] = (h, v)
            try:
                got = layout_with_requirements(sizes, sheet, scale, _AUTO_GAP, requirements, rows, fixed)[0].scale
            except LayoutError:
                worst = None
                break
            worst = got if worst is None else min(worst, got)
        if worst is None:
            continue
        if scale or worst >= min_scale - 1e-12:
            return sheet, worst
        if best is None or worst > best[1]:
            best = (sheet, worst)
    if best is None:
        raise LayoutError("деталь не помещается ни на один лист A4-A0: уменьшите число видов или задайте масштаб")
    return best
