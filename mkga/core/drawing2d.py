"""Ассоциативный чертёж детали в КОМПАС: виды, размеры, основная надпись (задача A29).

Проверено на v25 (22.12.2026, `tools/probe_drawing_api.py`): формат листа, `IViews.AddStandartViews` (типы проекций
1 главный, 3 сверху, 5 слева, 7 изометрия по нумерации vp_*; 1 и 3 проверены), `GetProjectionPoint` (координаты
вида в мм модели относительно его начала), линейный размер (номинал при 1:1), ячейки штампа 1, 2, 3, 5.
ЕЩЁ НЕ ПРОВЕРЕНО живьём: типы 5 и 7, масштаб вида не 1:1, диаметральный размер, картинка листа.

Окружности берутся из рёбер модели (центр и ось), а не из объектов вида. Документ чертежа скрытый и наш.
"""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from . import com_iface, constants as C, drawing_dims as dd, drawing_layout as dl
from .inspect3d import read_bounds
from .kompas import Kompas, KompasError, com_errors

PROJECTIONS = {"front": 1, "top": 3, "left": 5, "iso": 7}
DEFAULT_VIEWS = ("front", "top", "left", "iso")
SHEET_FORMATS = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "A4": 4}     # ksDocumentFormatEnum
PROJECTION_NAME = "#Спереди"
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


def _add_views(kompas: Kompas, doc, source: Path, names: Sequence[str], model: ModelData) -> list[_View]:
    with com_errors("создание видов"):
        views = doc.ViewsAndLayersManager.Views
        before = int(views.Count)
        types = tuple(PROJECTIONS[n] for n in names)
        ok = views.AddStandartViews(str(source), PROJECTION_NAME, types, 100.0, 100.0, 1.0, 20.0, 20.0)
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
    with com_errors("основная надпись"):
        block = doc.LayoutSheets.Item(0).Stamp
        for cell, text in cells.items():
            if text:
                block.Text(cell).Str = str(text)
        if not block.Update():
            warnings.append("основная надпись не обновилась")


@contextlib.contextmanager
def build(kompas: Kompas, source: Path, spec: dict):
    """Построить чертёж детали `source` в НОВОМ скрытом документе; после блока он закрывается без сохранения.

    `spec`: format (A4-A0, по умолчанию A3), scale (строка ГОСТ или нет), views, dimensions (bool), stamp (dict).
    Отдаёт (документ, Report); сохраняет вызывающий через `kompas.save_as` в своей сессии.
    """
    sheet_format = spec.get("format") or "A3"
    if sheet_format not in SHEET_FORMATS:
        raise dl.LayoutError(f"формата {sheet_format} нет: есть A4, A3, A2, A1, A0")
    scale = dl.parse_scale(spec["scale"]) if spec.get("scale") else None
    names = tuple(spec.get("views") or DEFAULT_VIEWS)
    if "front" not in names or any(n not in PROJECTIONS for n in names) or len(set(names)) != len(names):
        raise dl.LayoutError("views: без повторов, обязателен front, допустимы " + ", ".join(PROJECTIONS))
    names = tuple(n for n in DEFAULT_VIEWS if n in names)
    model = read_model(kompas, source)
    warnings: list[str] = []
    doc = kompas.new_document(C.ksDocumentDrawing, False)
    try:
        with com_errors("формат листа"):
            sheet = doc.LayoutSheets.Item(0)
            sheet.Format.Format = SHEET_FORMATS[sheet_format]
            sheet.Format.VerticalOrientation = sheet_format == "A4"
            if not sheet.Update():
                raise KompasError("КОМПАС не сменил формат листа")
        items = _add_views(kompas, doc, source, names, model)
        sizes = {i.name: (i.box[2] - i.box[0], i.box[3] - i.box[1]) for i in items}
        planned = []
        if spec.get("dimensions", True):
            planned = dd.plan([dimension_view(i, model) for i in items if i.name != "iso"])
        ladder = max((d.offset for d in planned if isinstance(d, dd.Linear)), default=0.0)
        plan = dl.layout(sizes, sheet_format, scale, gap=ladder + 8.0)
        _move_views(items, plan)
        count = 0
        if planned:
            count = _add_dimensions(items, plan, planned, warnings)
        _fill_stamp(doc, model, spec.get("stamp") or {}, plan.scale, source.stem, warnings)
        yield doc, Report(sheet_format, plan.scale, list(names), count, warnings)
    finally:
        kompas.close_document(doc)
