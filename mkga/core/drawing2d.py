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
    flat: tuple | None = None        # габарит развёртки (x1, y1, z1, x2, y2, z2): только если просили unfold


@dataclass
class Report:
    sheet_format: str
    scale: float
    views: list
    dimensions: int
    warnings: list
    notes: list = field(default_factory=list)       # что агент решил сам (лист, виды): не замечания


def read_model(kompas: Kompas, path: Path, unfold: bool = False) -> ModelData:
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
            if unfold:
                data.flat = _flat_bounds(top)
    return data


def _flat_bounds(top) -> tuple:
    """Габарит развёртки листовой детали: «Параметры развёртки» с Unfold=True, потом назад (копия, не сохраняется).

    Живой v25 (23.12.2026): параметры берутся у контейнера листового металла, Unfold=True меняет габарит модели;
    UpdateParam это свойство, не метод. Ограничение: сгибы по k=0,4 (поправка КОМПАС по умолчанию).
    """
    try:
        params = com_iface.get(top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
    except Exception as exc:  # noqa: BLE001
        raise KompasError("unfold: у детали нет листового тела (развёртка только для листовых деталей)") from exc
    best = None
    with com_errors("габарит развёртки"):
        faces = list(com_iface.get(top, "IFeature7", "ModelObjects", C.o3d_face) or ())
        for face in faces:
            if not getattr(face, "IsPlanar", False):
                continue
            try:
                params.UnfoldPlane = face          # без неподвижной грани Unfold=True габарит не меняет (v25, 23.12.2026)
                params.FixedFaces = [face]
                params.Unfold = True
                bounds = tuple(read_bounds(top))
            except Exception:  # noqa: BLE001
                continue
            finally:
                try:
                    params.Unfold = False
                except Exception:  # noqa: BLE001
                    pass
            size = max(abs(bounds[i + 3] - bounds[i]) for i in range(3))
            if best is None or size > best[0] + 1e-6:
                best = (size, bounds)
    if best is None:
        raise KompasError("unfold: КОМПАС не развернул деталь ни от одной плоской грани")
    return best[1]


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


def _add_dimensions(items: list[_View], plan: dl.Layout, dims: list, warnings: list) -> int:
    by_name = {item.name: item for item in items}
    count = 0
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
        value = _nominal(dim)
        if value is not None and abs(value - expected) > 1e-3:
            warnings.append(f"размер на виде {spec.view}: КОМПАС показывает {value:g}, по модели {expected:g}")
    return count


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


def _technical_requirements(doc, lines: Sequence[str], box: dl.Box, warnings: list) -> None:
    text = "\n".join(f"{n} {t}" for n, t in enumerate(lines, 1))
    with com_errors("технические требования"):
        demand = doc.TechnicalDemand
        demand.Text.Str = text
        demand.AutoPlacement = False                 # проверено: с авторазмещением при разрезе блок уходит за рамку
        demand.BlocksGabarits = (box.x, box.y, box.x + box.w, box.y + box.h)    # плоский кортеж x1, y1, x2, y2
        if not demand.Update():
            warnings.append("технические требования не обновились")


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


def check_unfold(raw) -> bool:
    if raw is None or raw is False:
        return False
    if raw is True:
        return True
    raise dl.LayoutError("unfold: true или не указывать (главный вид станет развёрткой листовой детали)")


def flat_box(flat: Sequence[float], like: tuple) -> tuple:
    """Рамка вида развёртки (x0, y0, x1, y1, масштаб 1:1, вокруг начала вида) по габариту развёртки.

    Две большие стороны габарита; длинная идёт по горизонтали, если прежний вид был шире высоты. Положение
    начала вида после Rebuild живой проверкой не подтверждено, поэтому рамка центрирована.
    """
    dims = sorted((abs(flat[3] - flat[0]), abs(flat[4] - flat[1]), abs(flat[5] - flat[2])), reverse=True)[:2]
    long_side, short_side = dims
    wide = (like[2] - like[0]) >= (like[3] - like[1])
    w, h = (long_side, short_side) if wide else (short_side, long_side)
    return (-w / 2, -h / 2, w / 2, h / 2)


def flat_dimensions(item: _View, offset: float = 8.0) -> list:
    """Два габаритных размера вида развёртки: длина (снизу) и ширина (слева) по рамке вида."""
    x0, y0, x1, y1 = item.box
    return [dd.Linear(item.name, (x0, y0), (x1, y0), True, offset, abs(x1 - x0)),
            dd.Linear(item.name, (x0, y0), (x0, y1), False, offset, abs(y1 - y0))]


def _unfold_view(item: _View, model: ModelData, warnings: list) -> None:
    """Главный вид становится развёрткой с линиями сгибов (проверено на v25: Unfold, BendLinesVisible, Update, Rebuild)."""
    if model.flat is None:
        raise KompasError("unfold: габарит развёртки не прочитан")
    with com_errors("вид развёртки"):
        com_iface.put(item.view, "IAssociationView", "Unfold", True)
        com_iface.put(item.view, "IAssociationView", "BendLinesVisible", True)
        if not item.view.Update():
            raise KompasError("КОМПАС не обновил вид развёртки")
        com_iface.call(item.view, "IAssociationView", "Rebuild")       # без Rebuild геометрия вида не меняется
    item.box = flat_box(model.flat, item.box)
    warnings.append("рамка вида развёртки рассчитана по габариту развёртки: положение вида проверьте глазами")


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

    `spec`: format (auto, A4-A0; по умолчанию auto: самый маленький лист, где масштаб не мельче 1:5), notes (типовые ТТ), scale (строка ГОСТ или нет), unfold (bool: главный вид развёртка листовой детали), views, dimensions (bool), stamp (dict).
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
    want_unfold = check_unfold(spec.get("unfold"))
    requirements = dn.compose(dn.check_notes(spec.get("notes"))) + check_requirements(spec.get("requirements"))
    if len(requirements) > MAX_REQUIREMENTS:
        raise dl.LayoutError(f"технических требований не больше {MAX_REQUIREMENTS} (с пунктами из notes)")
    if section_source and section_source not in names:
        raise dl.LayoutError(f"разрез на виде {section_source}, а его нет в views")
    model = read_model(kompas, source, unfold=True) if want_unfold else read_model(kompas, source)
    warnings: list[str] = []
    notes: list[str] = []
    dims3 = (model.bbox[3] - model.bbox[0], model.bbox[4] - model.bbox[1], model.bbox[5] - model.bbox[2])
    main = main_orientation(dims3, check_main_view(spec.get("main_view")))
    if not explicit_views and dl.is_flat(dims3):
        names = ("front", "left")
        notes.append("деталь плоская (лист): главный вид лицом листа и вид сбоку, изометрия не строится; "
                        "нужные виды можно задать в views")
    if main != "front":
        notes.append(f"главным видом взята проекция модели «{ORIENTATIONS[main][0][1:]}»")
    if sheet_format == "auto":
        rows = sum(-(-len(t) // 55) for t in requirements)
        sheet_format, _fits = dl.auto_format(dims3, names, scale=scale, rows=rows, section=want_section)
        notes.append(f"лист подобран автоматически: {sheet_format}")
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        with com_errors("формат листа"):
            sheet = doc.LayoutSheets.Item(0)
            sheet.Format.Format = SHEET_FORMATS[sheet_format]
            sheet.Format.VerticalOrientation = sheet_format == "A4"
            if not sheet.Update():
                raise KompasError("КОМПАС не сменил формат листа")
        items = _add_views(kompas, doc, source, names, model, main)
        flat_names = set()
        if want_unfold:
            main_item = next(i for i in items if i.name == "front")
            _unfold_view(main_item, model, warnings)
            flat_names.add("front")
        if want_section:
            base, line = section_plan(items, model, section_source)
            items.append(_add_section(doc, source, base, line, model))
        sizes = {i.name: (i.box[2] - i.box[0], i.box[3] - i.box[1]) for i in items}
        planned = []
        if spec.get("dimensions", True):
            planned = dd.plan([dimension_view(i, model) for i in items if i.name not in {"iso", "section"} | flat_names])
            for i in items:
                if i.name in flat_names:
                    planned = flat_dimensions(i) + planned
        ladder = max((d.offset for d in planned if isinstance(d, dd.Linear)), default=0.0)
        reserved = []
        demand_box = None
        if requirements:
            rows = sum(-(-len(t) // 55) for t in requirements)       # перенос строк с запасом
            demand_box = dl.requirements_box(sheet_format, rows)
            reserved.append(demand_box)
        plan = dl.layout(sizes, sheet_format, scale, gap=ladder + 8.0, reserved=reserved)
        _move_views(items, plan)
        count = 0
        if planned:
            count = _add_dimensions(items, plan, planned, warnings)
        _fill_stamp(doc, model, spec.get("stamp") or {}, plan.scale, source.stem, warnings)
        if requirements:
            _technical_requirements(doc, requirements, demand_box, warnings)
        shown = list(names) + (["section"] if want_section else [])
        yield doc, Report(sheet_format, plan.scale, shown, count, warnings, notes)
    finally:
        kompas.close_document(doc)
