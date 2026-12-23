"""Ассоциативный чертёж детали в КОМПАС: виды, размеры, основная надпись (задача A29).

Проверено на v25 (22.12.2026, `tests/test_live_drawing.py`): формат листа, `IViews.AddStandartViews` (типы проекций
1 главный, 3 сверху, 5 слева, 7 изометрия), `GetProjectionPoint` (координаты вида в мм модели относительно его
начала), линейные и диаметральные размеры при 1:1, 1:2 и 2:1, ячейки штампа 1, 2, 3, 5, 6, картинка листа.

Разрез и технические требования (этап 2, 23.12.2026, проверены на v25 пробой; код вызывается из `build`):
линия разреза `view.CutLines.Add()` с плоским `Points`, сам разрез `Views.Add(7)` (vt_Section) со свойствами
`SourceFileName`, `BaseView`, `BaseObject`, `Section`, `ProjectionLink`; технические требования
`doc.TechnicalDemand.Text.Str` + `Update()`.

Окружности берутся из рёбер модели (центр и ось), а не из объектов вида. Документ чертежа скрытый и наш.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from . import com_iface, constants as C, drawing_dims as dd, drawing_layout as dl, drawing_notes as dn
from .inspect3d import read_bounds
from .kompas import Kompas, KompasError, com_errors

PROJECTIONS = {"front": 1, "top": 3, "left": 5, "iso": 7}
DEFAULT_VIEWS = ("front", "top", "left", "iso")
SHEET_FORMATS = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "A4": 4}     # ksDocumentFormatEnum
PROJECTION_NAME = "#Спереди"
# Какая проекция МОДЕЛИ берётся главным видом: ось взгляда («глубина») у «Спереди» Z, у «Сверху» Y, у «Слева» X.
ORIENTATIONS = {"front": ("#Спереди", 2), "top": ("#Сверху", 1), "left": ("#Слева", 0)}
AXES = ("x", "y", "z")
_EPS = 1e-6


@dataclass
class ModelData:
    """Что нужно знать о детали: габарит, окружности (центр, ось, радиус) и свойства для основной надписи."""

    bbox: tuple[float, float, float, float, float, float]
    circles: list = field(default_factory=list)        # (центр xyz, ось xyz, радиус)
    title: str = ""
    marking: str = ""
    material: str = ""
    mass_g: float = 0.0


@dataclass
class Report:
    sheet_format: str
    scale: float
    views: list
    dimensions: int
    warnings: list
    notes: list = field(default_factory=list)       # что агент решил сам (лист, виды): не замечания


def read_model(kompas: Kompas, path: Path) -> ModelData:
    """Прочитать деталь по КОПИИ файла (открытую у человека деталь это не трогает)."""
    from . import params3d, selection
    from .model3d import Part

    with tempfile.TemporaryDirectory(prefix="mkga-drawing-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / path.name
        shutil.copy2(path, copy)
        with params3d._opened(kompas, copy, read_only=True) as doc:
            part = Part(kompas, doc, owned=False)
            top = part.top
            data = ModelData(bbox=tuple(read_bounds(top)), title=str(getattr(top, "Name", "") or ""),
                             marking=str(getattr(top, "Marking", "") or ""),
                             material=str(getattr(top, "Material", "") or ""), mass_g=float(part.mass_g))
            for edge in part.edges():
                if edge.kind != "circle":
                    continue
                axis = selection._circle_axis(edge.raw.MathCurve, selection._Frame(None))
                if axis:
                    data.circles.append((tuple(axis["axis_point"]), tuple(axis["axis_dir"]), edge.radius))
    return data


def _project(view, point: Sequence[float]) -> tuple[float, float]:
    outs = com_iface.out_doubles(2)
    com_iface.call(view, "IAssociationView", "GetProjectionPoint", *(float(v) for v in point), *outs)
    return float(outs[0].value), float(outs[1].value)


@dataclass
class _View:
    name: str
    view: object
    basis: tuple            # проекции единичных векторов X, Y, Z
    box: tuple              # x0, y0, x1, y1 в координатах вида (1:1)

    def project(self, point) -> tuple[float, float]:
        return (sum(point[i] * self.basis[i][0] for i in range(3)),
                sum(point[i] * self.basis[i][1] for i in range(3)))


def _describe(name: str, view, bbox) -> _View:
    origin = _project(view, (0, 0, 0))
    basis = []
    for i in range(3):
        unit = [0.0, 0.0, 0.0]
        unit[i] = 1.0
        px, py = _project(view, unit)
        basis.append((px - origin[0], py - origin[1]))
    out = _View(name, view, tuple(basis), (0, 0, 0, 0))
    corners = [out.project((x, y, z)) for x in (bbox[0], bbox[3]) for y in (bbox[1], bbox[4])
               for z in (bbox[2], bbox[5])]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    out.box = (min(xs), min(ys), max(xs), max(ys))
    return out


def _axis_of(basis, component: int) -> str:
    """Ось модели, идущая по горизонтали (component=0) или вертикали (1) вида."""
    return AXES[max(range(3), key=lambda i: abs(basis[i][component]))]


def dimension_view(item: _View, model: ModelData) -> dd.View:
    """Вид в терминах расстановки размеров: видны в лицо только окружности, ось которых смотрит на нас."""
    circles: dict[tuple, dd.Circle] = {}
    levels: set[tuple[bool, float]] = set()
    for center, axis, radius in model.circles:
        ax, ay = item.project(axis)
        x, y = item.project(center)
        if abs(ax) > _EPS or abs(ay) > _EPS:
            if abs(ax) <= _EPS:                    # ось идёт по вертикали вида: это уступ на своей высоте
                levels.add((False, round(y, 3)))
            elif abs(ay) <= _EPS:
                levels.add((True, round(x, 3)))
            continue
        circles[(round(x, 3), round(y, 3), round(radius, 3))] = dd.Circle(x, y, radius, hole=False)
    return dd.View(item.name, item.box, _axis_of(item.basis, 0), _axis_of(item.basis, 1), tuple(circles.values()),
                   tuple(sorted(levels)))


def main_orientation(dims: Sequence[float], requested: str = "auto") -> str:
    """Какая проекция модели станет главным видом: front, top или left.

    Лист (плоская деталь) должен смотреть на нас большой гранью, а толщина видна на виде сбоку: главным берётся
    проекция, у которой ось взгляда идёт по самому тонкому размеру. У остальных деталей прежний «Спереди».
    """
    if requested != "auto":
        return requested
    if not dl.is_flat(dims):
        return "front"
    thin = min(range(3), key=lambda i: dims[i])
    return next(name for name, (_projection, axis) in ORIENTATIONS.items() if axis == thin)


def _add_views(kompas: Kompas, doc, source: Path, names: Sequence[str], model: ModelData,
               orientation: str = "front") -> list[_View]:
    with com_errors("создание видов"):
        views = doc.ViewsAndLayersManager.Views
        before = int(views.Count)
        types = tuple(PROJECTIONS[n] for n in names)
        ok = views.AddStandartViews(str(source), ORIENTATIONS[orientation][0], types, 100.0, 100.0, 1.0, 20.0, 20.0)
        if not ok or int(views.Count) - before != len(names):
            raise KompasError(f"КОМПАС не построил виды детали {source.name}")
        return [_describe(name, views.View(before + i), model.bbox) for i, name in enumerate(names)]


def _move_views(items: list[_View], plan: dl.Layout) -> None:
    for item in items:
        cx, cy = plan.boxes[item.name].center
        mid_x, mid_y = (item.box[0] + item.box[2]) / 2, (item.box[1] + item.box[3]) / 2
        with com_errors(f"расстановка вида {item.name}"):
            item.view.Scale = plan.scale
            item.view.X = cx - mid_x * plan.scale
            item.view.Y = cy - mid_y * plan.scale
            if not item.view.Update():
                raise KompasError(f"КОМПАС не обновил вид {item.name}")


def _collection(view, member: str):
    return com_iface.get(view, "ISymbols2DContainer", member)


def _nominal(dim) -> float | None:
    try:
        return float(com_iface.get(dim, "IDimensionText", "NominalValue"))
    except Exception:      # noqa: BLE001 - проверка необязательна
        return None


def _set_prefix(dim, text: str) -> None:
    line = com_iface.get(dim, "IDimensionText", "Prefix")
    line.Str = text


def _add_dimensions(items: list[_View], plan: dl.Layout, dims: list, warnings: list, stagger: bool = False) -> int:
    by_name = {item.name: item for item in items}
    count = 0
    built: list = []
    for spec in dims:
        item = by_name[spec.view]
        with com_errors(f"размер на виде {spec.view}"):
            if isinstance(spec, dd.Linear):
                dim = _collection(item.view, "LineDimensions").Add()
                offset = spec.offset / plan.scale
                if spec.horizontal:
                    line = ((spec.p1[0] + spec.p2[0]) / 2, item.box[1] - offset)
                else:
                    line = (item.box[0] - offset, (spec.p1[1] + spec.p2[1]) / 2)
                for name, value in zip(("X1", "Y1", "X2", "Y2", "X3", "Y3"), (*spec.p1, *spec.p2, *line)):
                    setattr(dim, name, value)
                expected = spec.value
            else:
                dim = _collection(item.view, "DiametralDimensions").Add()
                dim.Xc, dim.Yc, dim.Radius = spec.center[0], spec.center[1], spec.radius
                dim.Angle = 45.0
                expected = 2 * spec.radius
                if spec.prefix:
                    _set_prefix(dim, spec.prefix)
            if not dim.Update():
                warnings.append(f"размер {expected:g} на виде {spec.view} не построился")
                continue
        count += 1
        if isinstance(spec, dd.Linear):
            built.append((spec, dim))
        value = _nominal(dim)
        if value is not None and abs(value - expected) > 1e-3:
            warnings.append(f"размер на виде {spec.view}: КОМПАС показывает {value:g}, по модели {expected:g}")
    if stagger:
        _stagger_chains(built, plan.scale, warnings)
    return count


SHELF_LENGTH = 3.0         # длина полки у числа тесного звена цепочки, мм листа
SHELF_LIFT = 7.0           # на сколько полка поднята над размерной линией (высота цифры около 7 мм, проверено)
SHELF_SIDE = 4.0           # у вертикальной цепочки полка уходит влево на столько
TEXT_HEIGHT = 7.4          # высота цифры размера в мм листа (IDimensionText.Height, v25)


def _text_width(dim, value: float) -> float:
    try:
        width = float(com_iface.get(dim, "IDimensionText", "Width"))
        if width > 0:
            return width
    except Exception:      # noqa: BLE001 - запасной расчёт по числу знаков
        pass
    return dd.TEXT_CHAR_W * len(f"{value:g}")


def tight_runs(lengths: Sequence[float], widths: Sequence[float]) -> list[list[int]]:
    """Серии подряд идущих тесных звеньев цепочки (длина линии на листе короче числа плюс 2 мм); одиночные не берутся."""
    runs: list[list[int]] = []
    current: list[int] = []
    for i, (length, width) in enumerate(zip(lengths, widths)):
        if length < width + 2.0:
            current.append(i)
        else:
            if len(current) > 1:
                runs.append(current)
            current = []
    if len(current) > 1:
        runs.append(current)
    return runs


def stagger_plan(lengths: Sequence[float], widths: Sequence[float]) -> list[int]:
    """Какие звенья цепочки вынести на полку в два яруса: в каждой серии тесных звеньев каждое второе, начиная со второго.
    Работает, пока числа одного яруса (через звено) не слипаются: 2 длины звена не короче числа плюс 2 мм."""
    out: list[int] = []
    for run in tight_runs(lengths, widths):
        if all(2 * lengths[i] >= widths[i] + 2.0 for i in run):
            out.extend(run[1::2])
    return out


def fan_runs(lengths: Sequence[float], widths: Sequence[float]) -> list[list[int]]:
    """Серии, где двух ярусов мало (звено меньше половины числа): все числа серии разводятся веером на полках с шагом
    «ширина числа плюс 1,5 мм» вокруг середины серии (проверено на v25: четыре звена 8,75 на A3 1:2)."""
    return [run for run in tight_runs(lengths, widths) if any(2 * lengths[i] < widths[i] + 2.0 for i in run)]


def _stagger_chains(built: list, scale: float, warnings: list) -> None:
    """Тесные звенья цепочки: числа соседних звеньев на полку выше и ниже или веером, чтобы не слипались. Набор свойств
    найден живой пробой v25 (TextType 2 «на полке», ShelfDirection, ShelfLength, затем сдвиг ShelfX/ShelfY и ещё Update).
    Сдвиги ShelfX и ShelfY в единицах вида (мм листа делятся на масштаб вида).
    Ссылки на размеры живут только до сохранения: вызывать до save_as и render."""
    groups: dict[tuple, list] = {}
    for spec, dim in built:
        groups.setdefault((spec.view, spec.horizontal, spec.offset), []).append((spec, dim))
    for (_view, horizontal, _offset), chain in groups.items():
        if len(chain) < dd.CHAIN_MIN:
            continue
        chain.sort(key=lambda sd: sd[0].p1[0] if horizontal else sd[0].p1[1])
        widths = [_text_width(dim, spec.value) for spec, dim in chain]
        lengths = [abs(spec.value) * scale for spec, _dim in chain]
        for index in stagger_plan(lengths, widths):
            try:
                _to_shelf(chain[index][1], horizontal, scale)
            except Exception:      # noqa: BLE001 - числа остаются на линии, предупреждение о тесноте уже есть
                warnings.append(f"число размера {chain[index][0].value:g} не удалось вынести на полку")
        for run in fan_runs(lengths, widths):
            step = (max(widths[i] for i in run) + 1.5) if horizontal else (TEXT_HEIGHT + 1.5)
            try:
                _fan_out([chain[i][1] for i in run], horizontal, scale, step)
            except Exception:      # noqa: BLE001
                warnings.append("числа тесных звеньев цепочки не удалось развести веером")


def _to_shelf(dim, horizontal: bool, scale: float = 1.0) -> None:
    put = lambda member, value: com_iface.put(dim, "IDimensionParams", member, value)      # noqa: E731
    put("TextType", 2)                                   # ksDTPOnShelf
    put("ShelfDirection", 1 if horizontal else -1)
    put("ShelfLength", SHELF_LENGTH)
    if not dim.Update():
        raise KompasError("КОМПАС не обновил размер с полкой")
    if horizontal:
        dim.ShelfY = dim.ShelfY + SHELF_LIFT / scale
    else:
        dim.ShelfX = dim.ShelfX - SHELF_SIDE / scale
    if not dim.Update():
        raise KompasError("КОМПАС не обновил размер после сдвига полки")


def _fan_out(dims: list, horizontal: bool, scale: float, step: float) -> None:
    """Все числа серии на полки, концы полок разведены вдоль цепочки с шагом `step` (мм листа) вокруг середины серии."""
    n = len(dims)
    for dim in dims:
        com_iface.put(dim, "IDimensionParams", "TextType", 2)
        com_iface.put(dim, "IDimensionParams", "ShelfDirection", 1 if horizontal else -1)
        com_iface.put(dim, "IDimensionParams", "ShelfLength", SHELF_LENGTH)
        if not dim.Update():
            raise KompasError("КОМПАС не обновил размер с полкой")
    centers = [dim.X3 if horizontal else dim.Y3 for dim in dims]
    middle = sum(centers) / n
    for i, dim in enumerate(dims):
        target = middle + (i - (n - 1) / 2) * step / scale
        if horizontal:
            dim.ShelfX = target
            dim.ShelfY = dim.ShelfY + SHELF_LIFT / scale
        else:
            dim.ShelfX = dim.ShelfX - SHELF_SIDE / scale
            dim.ShelfY = target
        if not dim.Update():
            raise KompasError("КОМПАС не обновил размер после сдвига полки")


def _fill_stamp(doc, model: ModelData, stamp: dict, scale: float, source_name: str, warnings: list) -> None:
    cells = {6: dl.scale_label(scale),         # сам КОМПАС пишет 2:1 как «1:0,5»
             1: stamp.get("name") or (model.title if model.title != "Деталь" else "") or source_name, 2: stamp.get("designation") or model.marking,
             3: stamp.get("material") or model.material,
             5: f"{model.mass_g / 1000:.3g}".replace(".", ",") if model.mass_g > 0 else ""}
    for cell, what in ((1, "наименование"), (2, "обозначение"), (3, "материал"), (5, "масса")):
        if not cells[cell]:
            warnings.append(f"в основной надписи пусто поле «{what}»: заполните его в детали или передайте в stamp")
    with com_errors("основная надпись"):
        block = doc.LayoutSheets.Item(0).Stamp
        for cell, text in cells.items():
            if text:
                block.Text(cell).Str = str(text)
        if not block.Update():
            warnings.append("основная надпись не обновилась")


SECTION_NAME = "A"
SECTION_VIEW_TYPE = 7          # LtViewType.vt_Section
MAX_REQUIREMENTS = 12


def section_plan(items: list[_View], model: ModelData, source: str | None = None):
    """Где провести линию разреза: (вид, (x1, y1, x2, y2) в координатах вида при 1:1).

    Разрез горизонтальный, по центру самой крупной окружности, видимой на виде в лицо (ось отверстия лежит в
    плоскости разреза); нет окружности: по середине вида. Линия выступает за габарит на 5 мм (ГОСТ 2.305).
    """
    candidates = [i for i in items if i.name in ("front", "top", "left") and (source is None or i.name == source)]
    if not candidates:
        raise dl.LayoutError("для разреза нужен вид front, top или left" + (f" ({source})" if source else ""))
    best = None
    for item in candidates:
        view = dimension_view(item, model)
        if view.circles:
            circle = max(view.circles, key=lambda c: c.r)
            if best is None or circle.r > best[2]:
                best = (item, circle.y, circle.r)
    if best is None:
        item = candidates[0]
        best = (item, (item.box[1] + item.box[3]) / 2, 0.0)
    item, y, _r = best
    return item, (item.box[0] - 5.0, y, item.box[2] + 5.0, y)


def _add_section(doc, source: Path, base: _View, line: tuple, model: ModelData) -> _View:
    """Линия разреза на виде `base` и вид-разрез «A-A». Пока без места на листе: его задаёт расстановка."""
    with com_errors("разрез"):
        views = doc.ViewsAndLayersManager.Views
        cut = base.view.CutLines.Add()
        cut.Points = tuple(float(v) for v in line)        # только плоский кортеж: X1..Y2 напрямую не ставятся
        cut.Text.Str = SECTION_NAME
        if not cut.Update():
            raise KompasError("КОМПАС не построил линию разреза")
        view = views.Add(SECTION_VIEW_TYPE)
        view.SourceFileName = str(source)
        view.BaseView = base.view
        view.BaseObject = cut
        view.Section = True
        view.ProjectionLink = False        # со связью КОМПАС ставит разрез на место проекции, поверх других видов
        view.X, view.Y, view.Scale = 100.0, 100.0, 1.0
        view.Name = f"{SECTION_NAME}-{SECTION_NAME}"
        if not view.Update():
            raise KompasError("КОМПАС не построил вид-разрез")
    return _describe("section", view, model.bbox)


DETAIL_VIEW_TYPE = 6                 # LtViewType.vt_Remote
MAX_DETAIL_RADIUS = 500.0


def check_detail(raw) -> dict | None:
    """`detail`: выносной элемент {view: front|top|left, center: [x, y, z] точка модели, radius: мм, scale: «2:1»}."""
    if not raw:
        return None
    if not isinstance(raw, dict) or set(raw) - {"view", "center", "radius", "scale"} or not {"center", "radius", "scale"} <= set(raw):
        raise dl.LayoutError('detail: объект с полями view, center [x, y, z], radius, scale (например "2:1")')
    view = raw.get("view", "front")
    center, radius = raw["center"], raw["radius"]
    if view not in ("front", "top", "left"):
        raise dl.LayoutError("detail.view: front, top или left")
    if not isinstance(center, (list, tuple)) or len(center) != 3 \
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in center):
        raise dl.LayoutError("detail.center: три числа, точка модели в миллиметрах")
    if isinstance(radius, bool) or not isinstance(radius, (int, float)) or not 0 < radius <= MAX_DETAIL_RADIUS:
        raise dl.LayoutError(f"detail.radius: число от 0 до {MAX_DETAIL_RADIUS:g} мм")
    return {"view": view, "center": tuple(float(v) for v in center), "radius": float(radius),
            "scale": dl.parse_scale(raw["scale"])}


def detail_letter(want_section: bool) -> str:
    return "Б" if want_section else "А"      # буква выносного элемента не должна совпасть с разрезом «A»


def _add_detail(doc, base: _View, letter: str, center: tuple, radius: float, scale: float, spot: dl.Box):
    """Контур выносного элемента на виде `base` и сам вид с собственным масштабом (проверено на v25: без BaseView и
    BaseObject вид недействителен; создавать надо ДО расстановки основных видов и сразу с конечным масштабом, иначе в
    виде нет содержимого или подпись выходит «1:0,25»). Центр круга на листе в центре `spot`."""
    xc, yc = center
    with com_errors("выносной элемент"):
        views = doc.ViewsAndLayersManager.Views
        mark = base.view.RemoteElements.Add()
        mark.Xc, mark.Yc, mark.Radius = float(xc), float(yc), float(radius)
        mark.TextUp.Str = letter
        if not mark.Update():
            raise KompasError("КОМПАС не построил контур выносного элемента")
        view = views.Add(DETAIL_VIEW_TYPE)
        view.BaseView = base.view
        view.BaseObject = mark
        view.Scale = float(scale)
        cx, cy = spot.center
        view.X, view.Y = cx - xc * scale, cy - yc * scale        # X, Y: начало координат вида (проверено: центр круга = X + xc·масштаб)
        if not view.Update():
            raise KompasError("КОМПАС не построил выносной элемент")
    return view


def _name_detail(view, letter: str) -> None:
    with com_errors("подпись выносного элемента"):
        view.Name = letter
        view.Update()


def flat_views(dims, depth: int, section_source, requirements, scale, section: bool) -> tuple:
    """Виды листовой детали: толщина сбоку (обычно) или снизу, смотря где масштаб на листе выходит крупнее
    (широкая пластина на книжном A4 лучше со второй проекцией под главным видом)."""
    if section_source in ("top", "left"):
        return ("front", section_source)
    best = None
    for names in (("front", "left"), ("front", "top")):
        if section_source and section_source not in names:
            continue
        try:
            sheet, got = dl.auto_format(dims, names, scale=scale, section=section, depth=depth, requirements=requirements)
        except dl.LayoutError:
            continue
        key = (list(dl.FORMATS).index(sheet), -got)                  # лист поменьше, затем масштаб покрупнее
        if best is None or key < best[0]:
            best = (key, names)
    return best[1] if best else ("front", "left")


GROW_SHEETS = {"A4": "A3", "A3": "A2"}          # при тесных размерах автолист растёт не дальше A2


def settle_sheet(sizes, sheet_format: str, scale, gap: float, requirements, planned, grow: bool, fixed=None):
    """Раскладка на листе; при тесных размерах и автолисте переход на следующий лист (до A2), и только если на нём тесных
    размеров не остаётся (а масштаб не крупнее 1:1): иначе лист остаётся, предупреждение сохраняется.
    Возвращает (лист, раскладка, место ТТ, листы, на которые перешли по очереди)."""
    grown: list[str] = []
    while True:
        try:
            plan, box = dl.layout_with_requirements(sizes, sheet_format, scale, gap, requirements, fixed=fixed)
            break
        except dl.LayoutError:             # лесенка размеров шире оценки автолиста: берём следующий лист
            if not (grow and not scale and sheet_format in GROW_SHEETS):
                raise
            sheet_format = GROW_SHEETS[sheet_format]
            grown.append(sheet_format)
    while grow and not scale and dd.crowded(planned, plan.scale) and sheet_format in GROW_SHEETS:
        bigger = GROW_SHEETS[sheet_format]
        try:
            other, other_box = dl.layout_with_requirements(sizes, bigger, scale, gap, requirements, fixed=fixed)
        except dl.LayoutError:
            break
        if other.scale <= plan.scale + 1e-12 or other.scale > 1.0:
            break
        if dd.crowded(planned, other.scale):
            break                          # и на листе побольше тесно (мелкий шаг, тонкая деталь): зря не растим
        sheet_format, plan, box = bigger, other, other_box
        grown.append(bigger)
    return sheet_format, plan, box, grown


def _set_sheet(doc, sheet_format: str) -> None:
    with com_errors("формат листа"):
        sheet = doc.LayoutSheets.Item(0)
        sheet.Format.Format = SHEET_FORMATS[sheet_format]
        sheet.Format.VerticalOrientation = sheet_format == "A4"
        if not sheet.Update():
            raise KompasError("КОМПАС не сменил формат листа")


def _technical_requirements(doc, lines: Sequence[str], box: dl.Box, warnings: list) -> None:
    text = "\n".join(f"{n} {t}" for n, t in enumerate(lines, 1))
    with com_errors("технические требования"):
        demand = doc.TechnicalDemand
        demand.Text.Str = text
        demand.AutoPlacement = False                 # проверено: с авторазмещением при разрезе блок уходит за рамку
        demand.BlocksGabarits = (box.x, box.y, box.x + box.w, box.y + box.h)    # плоский кортеж x1, y1, x2, y2
        if not demand.Update():
            warnings.append("технические требования не обновились")


_ROUGHNESS = re.compile(r"^(Ra\s*)?\d+([.,]\d+)?$")


def check_roughness(raw) -> str | None:
    """`general_roughness`: «10», «Ra 10» или «Ra 6,3»; пусто, если не задана (агент её сам не выдумывает)."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str) or not _ROUGHNESS.match(raw.strip()):
        raise dl.LayoutError("general_roughness: число Ra в мкм, например «10» или «Ra 6,3»")
    text = raw.strip()
    return text if text.startswith("Ra") else f"Ra {text}"


def _general_roughness(doc, text: str, warnings: list) -> None:
    """Неуказанная шероховатость в правом верхнем углу листа: doc.SpecRough, Text и Update (v25, проверено на копии)."""
    with com_errors("шероховатость"):
        spec = doc.SpecRough
        spec.Text = text
        if not spec.Update():
            warnings.append("неуказанная шероховатость не обновилась")


def check_requirements(raw) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)) or not all(isinstance(t, str) for t in raw):
        raise dl.LayoutError("requirements: список строк")
    lines = [t.strip() for t in raw if t.strip()]
    dn.reject_placeholders(lines)
    if len(lines) > MAX_REQUIREMENTS or any(len(t) > 300 or "\n" in t for t in lines):
        raise dl.LayoutError(f"requirements: не больше {MAX_REQUIREMENTS} пунктов по одной строке до 300 знаков")
    return lines


def check_main_view(raw) -> str:
    """`main_view`: auto (по умолчанию), front, top или left: проекция МОДЕЛИ, которая станет главным видом."""
    if raw in (None, "auto"):
        return "auto"
    if raw in ORIENTATIONS:
        return raw
    raise dl.LayoutError("main_view: auto, front, top или left")


def check_section(raw) -> tuple[bool, str | None]:
    """`section`: false/нет, true или {"view": "front|top|left"} -> (нужен, вид)."""
    if not raw:
        return False, None
    if raw is True:
        return True, None
    if isinstance(raw, dict) and set(raw) <= {"view"} and raw.get("view", "front") in ("front", "top", "left"):
        return True, raw.get("view")
    raise dl.LayoutError('section: true или {"view": "front" | "top" | "left"}')


@contextlib.contextmanager
def build(kompas: Kompas, source: Path, spec: dict):
    """Построить чертёж детали `source` в НОВОМ скрытом документе; после блока он закрывается без сохранения.

    `spec`: format (auto, A4-A0; по умолчанию auto: самый маленький лист, где масштаб не мельче 1:5), notes (типовые ТТ), scale (строка ГОСТ или нет), views, dimensions (bool), stamp (dict).
    Отдаёт (документ, Report); сохраняет вызывающий через `kompas.save_as` в своей сессии.
    """
    sheet_format = spec.get("format") or "auto"
    if sheet_format != "auto" and sheet_format not in SHEET_FORMATS:
        raise dl.LayoutError(f"формата {sheet_format} нет: есть auto, A4, A3, A2, A1, A0")
    scale = dl.parse_scale(spec["scale"]) if spec.get("scale") else None
    explicit_views = bool(spec.get("views"))
    names = tuple(spec.get("views") or DEFAULT_VIEWS)
    if "front" not in names or any(n not in PROJECTIONS for n in names) or len(set(names)) != len(names):
        raise dl.LayoutError("views: без повторов, обязателен front, допустимы " + ", ".join(PROJECTIONS))
    names = tuple(n for n in DEFAULT_VIEWS if n in names)
    want_section, section_source = check_section(spec.get("section"))
    roughness = check_roughness(spec.get("general_roughness"))
    detail = check_detail(spec.get("detail"))
    if detail and detail["view"] not in names:
        raise dl.LayoutError(f"выносной элемент на виде {detail['view']}, а его нет в views")
    requirements = dn.compose(dn.check_notes(spec.get("notes"))) + check_requirements(spec.get("requirements"))
    if len(requirements) > MAX_REQUIREMENTS:
        raise dl.LayoutError(f"технических требований не больше {MAX_REQUIREMENTS} (с пунктами из notes)")
    if section_source and section_source not in names:
        raise dl.LayoutError(f"разрез на виде {section_source}, а его нет в views")
    model = read_model(kompas, source)
    warnings: list[str] = []
    notes: list[str] = []
    dims3 = (model.bbox[3] - model.bbox[0], model.bbox[4] - model.bbox[1], model.bbox[5] - model.bbox[2])
    main = main_orientation(dims3, check_main_view(spec.get("main_view")))
    if not explicit_views and dl.is_flat(dims3):
        names = (flat_views(dims3, ORIENTATIONS[main][1], section_source, requirements, scale, want_section)
                 if sheet_format == "auto" else ("front", "left"))
        side = "сбоку" if "left" in names else "снизу"
        notes.append(f"деталь плоская (лист): главный вид лицом листа и вид с толщиной {side}, изометрия не строится; "
                     "нужные виды можно задать в views")
    if main != "front":
        notes.append(f"главным видом взята проекция модели «{ORIENTATIONS[main][0][1:]}»")
    fixed = {"detail": (2 * detail["radius"] * detail["scale"],) * 2} if detail else None
    auto_sheet = sheet_format == "auto"
    if auto_sheet:
        sheet_format, _fits = dl.auto_format(dims3, names, scale=scale, section=want_section,
                                             depth=ORIENTATIONS[main][1],
                                             requirements=requirements, fixed=fixed)
        notes.append(f"лист подобран автоматически: {sheet_format}")
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        _set_sheet(doc, sheet_format)
        items = _add_views(kompas, doc, source, names, model, main)
        if want_section:
            base, line = section_plan(items, model, section_source)
            items.append(_add_section(doc, source, base, line, model))
        sizes = {i.name: (i.box[2] - i.box[0], i.box[3] - i.box[1]) for i in items}
        planned = []
        if spec.get("dimensions", True):
            dim_views = [dimension_view(i, model) for i in items if i.name not in ("iso", "section")]
            planned = dd.plan(dim_views)
        ladder = max((d.offset for d in planned if isinstance(d, dd.Linear)), default=0.0)
        sheet_format, plan, demand_box, grown = settle_sheet(sizes, sheet_format, scale, ladder + 8.0, requirements,
                                                             planned, grow=auto_sheet, fixed=fixed)
        roomy = False
        crowded = bool(planned) and dd.crowded(planned, plan.scale)
        if crowded:
            # тесные звенья цепочек: ставим цепочку дальше от вида, чтобы числам хватило места на полках; берём это,
            # только если масштаб от этого не падает
            wide = dd.plan(dim_views, roomy=True)
            if wide != planned:
                wide_ladder = max((d.offset for d in wide if isinstance(d, dd.Linear)), default=0.0)
                try:
                    again = settle_sheet(sizes, sheet_format, scale, wide_ladder + 8.0, requirements, wide, grow=False, fixed=fixed)
                except dl.LayoutError:
                    again = None
                if again is not None and again[1].scale >= plan.scale - 1e-12:
                    planned, (sheet_format, plan, demand_box, extra), roomy = wide, again, True
        for name in grown:
            _set_sheet(doc, name)
            notes.append(f"размеры были тесными, лист увеличен до {name}")
        tight = dd.crowded(planned, plan.scale)
        if detail and detail["scale"] <= plan.scale + 1e-12:
            raise dl.LayoutError(f"масштаб выносного элемента {dl.scale_label(detail['scale'])} должен быть крупнее "
                                 f"основного {dl.scale_label(plan.scale)}")
        detail_view = None
        if detail:
            base = next(i for i in items if i.name == detail["view"])
            xc, yc = base.project(detail["center"])
            if not (base.box[0] <= xc <= base.box[2] and base.box[1] <= yc <= base.box[3]):
                warnings.append("центр выносного элемента вне вида: проверьте center")
            detail_view = _add_detail(doc, base, detail_letter(want_section), (xc, yc), detail["radius"],
                                      detail["scale"], plan.boxes["detail"])
        _move_views(items, plan)
        if tight:
            values = ", ".join(sorted({f"{d.value:g}" for d in tight}, key=float))
            warnings.append(f"размеры {values} в масштабе {dl.scale_label(plan.scale)} слишком тесные, цифры могут слипнуться: "
                            "задайте масштаб крупнее или лист больше; мелкие элементы можно вынести выносным элементом (поле detail), "
                            "это решает человек")
        count = 0
        if planned:
            count = _add_dimensions(items, plan, planned, warnings, stagger=roomy or crowded)
        _fill_stamp(doc, model, spec.get("stamp") or {}, plan.scale, source.stem, warnings)
        if requirements:
            _technical_requirements(doc, requirements, demand_box, warnings)
        if roughness:
            _general_roughness(doc, roughness, warnings)
        if detail_view is not None:
            _name_detail(detail_view, detail_letter(want_section))
        shown = list(names) + (["section"] if want_section else []) + (["detail"] if detail else [])
        yield doc, Report(sheet_format, plan.scale, shown, count, warnings, notes)
    finally:
        kompas.close_document(doc)
