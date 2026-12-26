"""Фейковый КОМПАС: для тестов, CI и запуска модов без КОМПАСа (`mkga run-dev --fake-kompas`).

Это настоящий класс `Kompas`, но вместо COM-объектов в нём простые заглушки. Поэтому код ядра и модов
(версия, активный документ, save_as, построение `mkga.core.model3d`, чтение сводки, картинка) выполняется
тот же самый.

Что фейк повторяет:

- документы: `Documents.Add/Open/Item/Count`, `Close(options)`, `save_as`, «документ уже открыт»
  (`Open` API7 возвращает уже открытый документ, API5-картинка повторно скрыто не открывает файл) и
  скрытый документ виден в `Documents.Count`, пока его не закрыли;
- построение детали: эскизы, выдавливание, вырез, вращение, резьба (`FakePart7` и его коллекции) —
  параметры и порядок вызовов записываются как на живом КОМПАСе;
- чтение детали (задача A03): дерево построения (`SubFeatures`, `Sketchs`, `Extrusions` с `Name`, `Plane`,
  `Sketch`, `Direction`, `ExtrusionType`, `Depth`, `OperationResult`), габарит (`IFeature7.ResultBodies` +
  `IBody7.GetGabarit`), переменные (`VariablesCount`, `Variable`), свойства документа;
- картинка (API5): `KompasObject.Document3D` -> `ksDocument3D.Open/RasterFormatParam/SaveAsToRasterFormat/
  close` через заглушки `mkga.core.api5.FakeApi5`, файл пишется настоящего формата (PNG/JPG);
- несколько тел (`fake_bodies_mm`): габарит сводки объединяет все тела, как `inspect3d.read_bounds`;
- сборка (задача A16, `FakeAssembly7`): `Parts.AddFromFile`/`Count`/`Part`, положение компонента (`Placement`,
  `SetOrigin`, `SetVector`, применяется только `UpdatePlacement`), `Fixed`, `MateConstraints.Add` (сопряжения только
  запоминаются, не решаются), масса = сумма масс деталей, габарит = объединение габаритов компонентов. Кроме вставки
  из файла это НЕ проверено на живом КОМПАС: фейк повторяет справку SDK, а не замер.

Чего фейк НЕ делает: он не заменяет проверку на живом КОМПАСе и **не строит настоящую геометрию**. Объём и
габарит считаются по упрощённой модели: контур эскиза это окружности и замкнутые ломаные, выдавливание по
нормали плоскости, вращение профиля по теореме Паппа. Вложенные контуры, дуги, самопересечения, фаски и
точные скругления не учитываются, частичное вращение даёт габарит как у полного. Этого достаточно, чтобы
исполнитель рецепта (A02) и сводка (A03) проверялись без КОМПАСа, но «сошлось на фейке» НЕ значит
«сошлось в КОМПАСе»: объём и габарит проверяются живым тестом.

Массу, объём и габарит можно задать вручную (`fake_mass_g`, `fake_volume_mm3`, `fake_bbox_mm`), а
несколько тел для сводки — списком `fake_bodies_mm`, если тесту нужны конкретные числа, а не расчёт по
записанным операциям.

    k = make_fake_kompas(version=(24, 0, 3, 0), documents=[FakeDocument("Деталь.m3d")])
"""

from __future__ import annotations

import copy
import math
from types import SimpleNamespace
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import constants as C
from .api5 import FakeApi5
from .kompas import Kompas

#: Допуск сравнения координат при сборке контура из отрезков (мм).
_EPS = 1e-9

#: Префиксы имён элементов дерева построения (как их называет КОМПАС).
_NAME_PREFIXES = {
    "sketch": "Эскиз",
    "extrusion": "Элемент выдавливания",
    "rotated": "Элемент вращения",
    "thread": "Условное изображение резьбы",
    "circle": "Окружность",
    "line": "Отрезок",
    "arc": "Дуга",
    "sheet": "Листовое тело",
    "sheetbend": "Отгиб",
    "sheetlinebend": "Сгиб по линии",
    "fillet": "Скругление",
    "chamfer": "Фаска",
    "polyline": "Ломаная",
    "spiral": "Спираль цилиндрическая",
    "evolution": "Кинематический элемент",
}

#: Имена объектов по умолчанию (плоскости и оси): их показывают как `Plane.Name` и `Axis.Name`.
_OBJECT_NAMES = {          # как на живом v25: имена зависят от языка КОМПАСа, сводка их не использует
    C.o3d_planeXOY: "Плоскость XY",
    C.o3d_planeXOZ: "Плоскость ZX",
    C.o3d_planeYOZ: "Плоскость ZY",
    C.o3d_axisOX: "Ось X",
    C.o3d_axisOY: "Ось Y",
    C.o3d_axisOZ: "Ось Z",
}

#: Плоскость эскиза -> (индекс оси 3D, знак) для x эскиза, y эскиза и нормали (прямое направление выдавливания).
#: Замер на живом v25 (01.12.2026): прямоугольник x 1..11, y 2..22, выдавливание на 3 мм даёт на XOY
#: (1, 2, 0)-(11, 22, 3), на XOZ (1, 0, -22)-(11, 3, -2), на YOZ (-3, -22, -11)-(0, -2, -1). То есть на XOZ
#: y эскиза идёт в -Z, а на YOZ x эскиза в -Z, y в -Y и нормаль в -X. Объём от знаков не зависит, габарит зависит.
_PLANE_MAP = {
    C.o3d_planeXOY: ((0, 1), (1, 1), (2, 1)),
    C.o3d_planeXOZ: ((0, 1), (2, -1), (1, 1)),
    C.o3d_planeYOZ: ((2, -1), (1, -1), (0, -1)),
}

#: Ось вращения -> индекс координаты вдоль оси.
_REVOLVE_AXIS_INDEX = {C.o3d_axisOX: 0, C.o3d_axisOY: 1, C.o3d_axisOZ: 2}


# --- пути документов -------------------------------------------------------------------------------
def _key(path: str | Path) -> str:
    """Сравнимый вид пути (Windows не различает регистр; фейк ведёт себя так же)."""
    try:
        return str(Path(str(path)).expanduser().resolve()).casefold()
    except (OSError, ValueError):
        return str(path).casefold()


# --- простая геометрия для объёма и габарита (приближение, см. docstring модуля) --------------------
def _near(a: Sequence[float], b: Sequence[float]) -> bool:
    return abs(float(a[0]) - float(b[0])) <= _EPS and abs(float(a[1]) - float(b[1])) <= _EPS


def _shoelace(points: Sequence[Sequence[float]]) -> float:
    """Знаковая площадь замкнутого контура (против часовой стрелки положительная)."""
    total = 0.0
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        total += float(x1) * float(y2) - float(x2) * float(y1)
    return total / 2.0


def _inside(points: Sequence[Sequence[float]], x: float, y: float) -> bool:
    """Лежит ли точка внутри замкнутого контура (правило чётности пересечений)."""
    result = False
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            result = not result
    return result


def _polygon_centroid(points: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    """(знаковая площадь, cx, cy) замкнутого контура; у вырожденного контура нули."""
    twice = cx = cy = 0.0
    count = len(points)
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % count]
        cross = float(x1) * float(y2) - float(x2) * float(y1)
        twice += cross
        cx += (float(x1) + float(x2)) * cross
        cy += (float(y1) + float(y2)) * cross
    if abs(twice) <= _EPS:
        return 0.0, 0.0, 0.0
    return twice / 2.0, cx / (3.0 * twice), cy / (3.0 * twice)


def _loops(segments: Iterable[Sequence[float]]) -> list[list[tuple[float, float]]]:
    """Собрать замкнутые контуры из отрезков (x1, y1, x2, y2); незамкнутые отрезки отбрасываются."""
    remaining = [(float(a), float(b), float(c), float(d)) for a, b, c, d in segments]
    loops: list[list[tuple[float, float]]] = []
    while remaining:
        x1, y1, x2, y2 = remaining.pop()
        points = [(x1, y1), (x2, y2)]
        while remaining and not (len(points) > 2 and _near(points[-1], points[0])):
            tail = points[-1]
            for index, (a, b, c, d) in enumerate(remaining):
                if _near(tail, (a, b)):
                    points.append((c, d))
                    remaining.pop(index)
                    break
                if _near(tail, (c, d)):
                    points.append((a, b))
                    remaining.pop(index)
                    break
            else:                       # цепочка оборвалась: контур не замкнут
                break
        if len(points) > 2 and _near(points[-1], points[0]):
            points.pop()
            if len(points) >= 3:
                loops.append(points)
    return loops


def _object_code(obj) -> int | None:
    """Номер объекта КОМПАСа из `DefaultObject(...)` (у фейка это пара («default-object», номер))."""
    if isinstance(obj, (tuple, list)) and len(obj) == 2 and isinstance(obj[1], int):
        return obj[1]
    return None


def _sketch_plane(sketch) -> tuple[int | None, float]:
    """(номер плоскости по умолчанию, смещение по нормали) для плоскости эскиза."""
    plane = sketch.Plane
    if isinstance(plane, FakeShape) and plane.kind == "plane":
        offset = float(plane.Offset) * (1 if plane.Direction else -1)
        return _object_code(plane.BasePlane), offset
    return _object_code(plane), 0.0


def _side_depth(shape: "FakeShape", normal_side: bool) -> float:
    """Глубина стороны выдавливания из записанных `SetSideParameters` (как её прочитает КОМПАС)."""
    for side, _end, depth in shape.sides:
        if side == bool(normal_side):
            return float(depth)
    return 0.0


def _extrusion_offsets(shape: "FakeShape") -> tuple[float, float]:
    """Смещения вдоль нормали эскиза (от плоскости эскиза): (от, до) в мм."""
    normal, reverse = _side_depth(shape, True), _side_depth(shape, False)
    direction = int(getattr(shape, "Direction", C.dtNormal) or C.dtNormal)
    if direction == C.dtBoth:
        return -reverse, normal
    if direction == C.dtReverse:
        return -reverse, 0.0
    if direction == C.dtMiddlePlane:
        return -normal / 2.0, normal / 2.0
    return 0.0, normal


def _is_through(shape: "FakeShape") -> bool:
    """Есть ли у операции сторона «через всё» (`ksEndTypeThroughAll`)."""
    return any(end == C.etThroughAll for _side, end, _depth in shape.sides)


def _axis_range(bbox: Sequence[float] | None, axis: int) -> tuple[float, float] | None:
    if bbox is None:
        return None
    return float(bbox[axis]), float(bbox[axis + 3])


def _axis_span(bbox: Sequence[float] | None, axis: int) -> float:
    rng = _axis_range(bbox, axis)
    return 0.0 if rng is None else max(0.0, rng[1] - rng[0])


def _overlap(lo: float, hi: float, rng: tuple[float, float] | None) -> float:
    """Длина пересечения [lo, hi] с габаритом тела (глубже тела вырез не режет)."""
    if rng is None:
        return 0.0
    start, end = max(min(lo, hi), rng[0]), min(max(lo, hi), rng[1])
    return max(0.0, end - start)


def _union(bbox: Sequence[float] | None, other: Sequence[float] | None) -> tuple[float, ...] | None:
    if other is None:
        return None if bbox is None else tuple(float(v) for v in bbox)
    if bbox is None:
        return tuple(float(v) for v in other)
    return (min(bbox[0], other[0]), min(bbox[1], other[1]), min(bbox[2], other[2]),
            max(bbox[3], other[3]), max(bbox[4], other[4]), max(bbox[5], other[5]))


def _saved_top(app: "FakeApp7", path: str | Path):
    """Построение сохранённой детали для `Open`: точный путь это она сама, копия с тем же именем — deepcopy."""
    if app is None:
        return None
    target = _key(path)
    if target in app.saved:
        return app.saved[target]
    name = Path(str(path)).name.casefold()
    for key, top in app.saved.items():
        try:
            if Path(str(key)).name.casefold() == name:
                return copy.deepcopy(top)
        except (AttributeError, TypeError):
            continue
    return None


# --- документы ---------------------------------------------------------------------------------------
class _FakeSpecObject:
    def __init__(self, doc: "FakeDocument", section: int):
        self.doc, self.Section = doc, section
        self.geometry = None

    def IncludeGeometry(self, geometry, fill_text: bool = True) -> bool:
        self.geometry = geometry
        return True

    def Update(self) -> bool:
        return True


class _FakeBaseObjects:
    def __init__(self, doc: "FakeDocument"):
        self.doc = doc

    def Add(self, section: int, attribute: float) -> _FakeSpecObject:
        self.doc.spec_sections.append(section)
        return _FakeSpecObject(self.doc, section)


class _FakeSpecDescription:
    def __init__(self, doc: "FakeDocument"):
        self.BaseObjects = _FakeBaseObjects(doc)


class _FakeSpecDescriptions:
    def __init__(self, doc: "FakeDocument"):
        self.doc = doc

    def Add(self, layout: str, style_id: int, name: str) -> _FakeSpecDescription:
        return _FakeSpecDescription(self.doc)


class FakeEmbodiment:
    """Запись исполнения: обозначение берётся из `fake_embodiments["markings"]` (по умолчанию пустое)."""

    def __init__(self, state: dict, index: int):
        self.state, self.index = state, index

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IEmbodiment", "GetMarking"):
            markings = self.state.get("markings") or []
            return markings[self.index] if self.index < len(markings) else ""
        raise NotImplementedError(f"фейк: {iface}.{member}")


class FakeDocument:
    """Документ-заглушка. SaveAs/Save записывают маленький файл, чтобы откат можно было проверить.

    Сохранённая деталь запоминается в приложении (`FakeApp7.saved`): если потом открыть этот файл, у
    документа будет ТА ЖЕ деталь с построением. Так на фейке можно проверить сводку (`summarize`) и
    «габарит/объём сохранённого файла» без КОМПАСа. Геометрия при этом остаётся приблизительной.
    """

    CONTENT = b"FAKE-KOMPAS-DOCUMENT"

    def __init__(self, name: str = "Документ1.m3d", path: str | Path | None = None):
        self.Name = name
        self.DocumentType = 4  # ksDocumentPart
        self._top: FakePart7 | None = None
        self.Path = str(path) if path else ""
        self.saved_to: list[str] = []
        self.Changed = False             # IKompasDocument.Changed: несохранённые изменения (A26)
        self.save_result = True  # False: имитировать отказ КОМПАСа
        self.closed_with: int | None = None
        self._owner: list | None = None  # список документов приложения (для Close)
        self._app: FakeApp7 | None = None
        self._hidden = False             # открыт скрыто через API5 (только для картинки)
        self.properties: dict[int, object] = {}     # свойства по номеру (5 наименование, 14 тип объекта)
        self.spec_sections: list[int] = []          # разделы созданных объектов спецификации
        self.selection_manager = FakeSelectionManager()   # выделение (A27): Select/SelectedObjects
        self.properties_xml = '<?xml version="1.0"?>\n<infObject>\n\t<property id="author" value="fake" type="string" />\n</infObject>\n'
        self.SpecificationDescriptions = _FakeSpecDescriptions(self)

    @property
    def FileName(self) -> str:
        """Путь документа (в разных версиях КОМПАСа он называется FileName, Path или PathName)."""
        return self.Path

    @property
    def TopPart(self) -> "FakePart7":
        if self._top is None:
            self._top = FakeAssembly7(self) if self.DocumentType == C.ksDocumentAssembly else FakePart7()
        return self._top

    def SaveAs(self, file_name: str) -> bool:
        if not self.save_result:
            return False
        target = Path(file_name)
        target.write_bytes(self.CONTENT)
        self.saved_to.append(file_name)
        self.Path = str(target.resolve())
        self.Changed = False
        if self._app is not None and self._top is not None:
            self._app.saved[_key(target)] = self._top
        return True

    def Save(self) -> bool:
        return self.SaveAs(self.Path) if self.Path else False

    def RebuildDocument(self) -> bool:
        """Пересборка (API7): на живом v25 всегда True; построение видно по `Valid` элементов."""
        self.rebuilds = getattr(self, "rebuilds", 0) + 1
        links = getattr(self.TopPart, "apply_variable_links", None)
        if links is not None:
            links()
        hook = getattr(self.TopPart, "on_rebuild", None)
        if hook is not None:
            hook()
        return True

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IPropertyKeeper", "SetPropertyValue"):
            prop, value = args[0], args[1]
            self.properties[int(prop.Id)] = value
            return True
        if (iface, member) == ("IPropertyKeeper", "GetPropertyValue"):
            prop = args[0]
            return self.properties.get(int(prop.Id))
        if (iface, member) == ("IPropertyKeeper", "Properties"):
            if kind == "get":
                return self.properties_xml
            self.properties_xml = args[0]
            return None
        if (iface, member) == ("IKompasDocument3D", "SelectionManager"):
            return self.selection_manager
        # менеджер исполнений (`IEmbodimentsManager`, A33): число записей и текущее; значения хранит таблица переменных
        if iface == "IEmbodimentsManager":
            emb = self.TopPart.__dict__.setdefault("fake_embodiments", {"names": ["Деталь"], "current": 0})
            if (kind, member) == ("get", "EmbodimentCount"):
                return len(emb["names"])
            if (kind, member) == ("get", "CurrentEmbodimentIndex"):
                return emb["current"]
            if (kind, member) == ("call", "AddEmbodiment"):
                emb["names"].append("Деталь")
                emb["current"] = len(emb["names"]) - 1
                return True
            if (kind, member) == ("get", "Embodiment"):
                return FakeEmbodiment(emb, int(args[0]))
            if (kind, member) == ("call", "SetCurrentEmbodiment"):
                emb["current"] = int(args[0])
                return True
        raise NotImplementedError(f"фейк: {iface}.{member}")

    def Close(self, close_options: int) -> bool:
        self.closed_with = close_options   # 0 = не сохранять, 1 = сохранить (DocumentCloseOptions)
        if self._owner is not None and self in self._owner:
            self._owner.remove(self)
        return True

    def select_objects(self, *objects) -> None:
        """Поместить объекты в выделение документа (A27): для тестов чтения выделения без КОМПАСа."""
        self.selection_manager.UnselectAll()
        for obj in objects:
            self.selection_manager.Select(obj)


class FakeDocuments:
    """Коллекция Documents: Count, Item, Add, Open (как на реальном КОМПАСе v24)."""

    def __init__(self, docs: list[FakeDocument], app: "FakeApp7 | None" = None):
        self._docs, self.app = docs, app

    @property
    def Count(self) -> int:
        return len(self._docs)

    def Item(self, index: int) -> FakeDocument:
        return self._docs[index]

    def Add(self, doc_type: int, visible: bool = True) -> FakeDocument:
        doc = FakeDocument("")           # новый документ без имени, как в настоящем КОМПАСе
        doc.DocumentType = doc_type
        return self._register(doc, visible)

    def Open(self, path: str, visible: bool = True, read_only: bool = False) -> FakeDocument:
        # Как API7 настоящего КОМПАСа: уже открытый файл не открывается вторым документом, а
        # возвращается существующий объект (inspect3d по этой идентичности отказывает и не закрывает чужое).
        target = _key(path)
        for opened in self._docs:
            if opened.Path and _key(opened.Path) == target:
                return opened
        doc = FakeDocument(Path(path).name, path)
        doc.visible = visible
        doc.read_only = read_only
        if self.app is not None:
            # сохранённая на фейке деталь открывается с тем же построением (сводка A03 проверяется без КОМПАСа),
            # а её копия из другой папки — с независимой копией построения (A26: правка копии не меняет оригинал)
            saved = _saved_top(self.app, path)
            if saved is not None:
                doc._top = saved
        if isinstance(doc._top, FakeAssembly7) or Path(path).suffix.lower() == ".a3d":
            doc.DocumentType = C.ksDocumentAssembly
        return self._register(doc, visible)

    def _register(self, doc: FakeDocument, visible: bool = True) -> FakeDocument:
        doc._owner = self._docs
        doc._app = self.app
        doc.visible = visible
        self._docs.append(doc)
        return doc


# --- объекты детали ----------------------------------------------------------------------------------
class FakeShape:
    """Объект эскиза или операции 3D: любые свойства записываются как атрибуты, вызовы запоминаются."""

    Valid, ObjectError = True, 0             # построен ли элемент и код ошибки (IFeature7); тест может менять

    def __init__(self, kind: str, args: tuple = (), update_result: bool = True):
        self.kind, self.args, self.update_result = kind, args, update_result
        self.Name: str | None = None
        self.calls: list = []
        self.indexed: dict[str, Any] = {}    # свойства, записанные через _put_indexed (Angle, RotatedType)
        self.sides: list[tuple[bool, int, float]] = []   # стороны выдавливания из SetSideParameters
        self.Sketch = None                   # эскиз выдавливания (как в КОМПАСе)
        self.Profile = None                  # профиль вращения (как в КОМПАСе)
        self.Axis = None                     # ось вращения (объект DefaultObject)
        self.Direction: int | None = None
        self.OperationResult = 1             # 1 тело, 2 вырез (как ksOperationResult)
        self.fake_variables: list[FakeVariable] = []   # переменные элемента (IFeature7.Variables)

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IFeature7", "Variables"):
            return tuple(self.fake_variables) or None
        if iface == "IFeature7" and kind == "get" and member in ("Name", "Valid", "ObjectError"):
            return getattr(self, member)
        raise NotImplementedError(f"фейк: {iface}.{member}")

    def Update(self) -> bool:
        self.calls.append("Update")
        return self.update_result

    def SetBasePoint(self, *args) -> bool:
        """Точка начала спирали (`ICylindricSpiral3D.SetBasePoint`)."""
        self.calls.append(("SetBasePoint", args))
        return True

    def SetSideParameters(self, *args) -> bool:
        self.calls.append(("SetSideParameters", args))
        if args:
            normal_side, end_type, depth = args[0], args[1], args[2]
            self.sides.append((bool(normal_side), int(end_type), float(depth)))
            if normal_side and int(end_type) == C.etBlind and not self.fake_variables:
                # как на живом v25: переменная «Расстояние 1» (v20) управляет глубиной
                self.fake_variables.append(FakeVariable(
                    "v20", float(depth), parameter_note="Расстояние 1", on_change=self._depth_changed))
        return True

    def _depth_changed(self, variable, value: float) -> None:
        if self.sides:
            normal_side, end_type, _ = self.sides[0]
            self.sides[0] = (normal_side, end_type, float(value))

    def ExtrusionType(self, normal_side: bool = True) -> int:
        """Тип окончания стороны (`ksEndTypeBlind` / `ksEndTypeThroughAll`); как свойство с параметром."""
        for side, end_type, _depth in self.sides:
            if side == bool(normal_side):
                return end_type
        return C.etBlind

    def Depth(self, normal_side: bool = True) -> float:
        """Глубина стороны выдавливания; как свойство с параметром `Normal`."""
        return _side_depth(self, normal_side)

    def _put_indexed_(self, name: str, *args) -> None:  # запись индексируемых свойств (см. model3d._put_indexed)
        self.calls.append(("put", name, args))
        self.indexed[name] = args[-1] if args else None
        setattr(self, name, self.indexed[name])       # на живом КОМПАСе это свойство, здесь обычный атрибут


class FakeAdd:
    """Коллекция с методом Add (Circles, LineSegments, Extrusions и т. п.).

    `items` — что отдаёт Count/Item, `record` — куда писать для `FakePart7.features` (как раньше `created`),
    `tree=True` добавляет объект в дерево построения (`SubFeatures`), `sketch` — эскиз, в котором фигура.
    """

    def __init__(self, kind: str, owner: "FakePart7", items: list | None = None, record: list | None = None,
                 tree: bool = False, sketch: "FakeSketch | None" = None):
        self.kind, self.owner = kind, owner
        self.items = [] if items is None else items
        self.record, self.tree, self.sketch = record, tree, sketch

    @property
    def Count(self) -> int:
        return len(self.items)

    def Item(self, index: int):
        return self.items[index]

    def Add(self, *args):
        shape = self._new(*args)
        shape.Name = self.owner.new_name(self.kind)
        self.items.append(shape)
        if self.record is not None:
            self.record.append(shape)
        if self.tree:
            self.owner.model_items.append(shape)
        if self.sketch is not None:
            self.sketch.shapes.append(shape)
        return shape

    def _new(self, *args) -> FakeShape:
        shape = FakeShape(self.kind, args, self.owner.update_result)
        if self.kind in ("extrusion", "rotated") and args and args[0] in (C.o3d_cutExtrusion, C.o3d_cutRotated):
            shape.OperationResult = 2
        return shape


class FakeView:
    def __init__(self, owner: "FakePart7", sketch: "FakeSketch | None" = None):
        existing = (lambda kind: [s for s in sketch.shapes if s.kind == kind]) if sketch is not None else (lambda _: None)
        self.Circles = FakeAdd("circle", owner, items=existing("circle"), record=owner.created, sketch=sketch)
        self.LineSegments = FakeAdd("line", owner, items=existing("line"), record=owner.created, sketch=sketch)
        self.Arcs = FakeAdd("arc", owner, items=existing("arc"), record=owner.created, sketch=sketch)
        self.PolyLines2D = FakeAdd("polyline", owner, items=existing("polyline"), record=owner.created, sketch=sketch)


class FakeSketch(FakeShape):
    """Эскиз: фигуры контура и, для фейка, приблизительная площадь, габарит и момент вращения."""

    def __init__(self, owner: "FakePart7", name: str = "Эскиз"):
        super().__init__("sketch", (), owner.update_result)
        self.Name = name
        self.Plane = None
        self.shapes: list[FakeShape] = []
        self.view = FakeView(owner, self)
        self.began, self.ended = False, False

    def BeginEdit(self):
        self.began = True
        views = type("Views", (), {"ActiveView": self.view})()
        return type("Fragment", (), {"ViewsAndLayersManager": type("M", (), {"Views": views})()})()

    def EndEdit(self) -> bool:
        self.ended = True
        return True

    # --- приблизительная геометрия контура (см. docstring модуля) ----------------------------------
    def circles(self) -> list[tuple[float, float, float]]:
        """Окружности контура: (xc, yc, радиус)."""
        return [(float(s.Xc), float(s.Yc), float(s.Radius)) for s in self.shapes
                if s.kind == "circle" and hasattr(s, "Radius")]

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        """Рёбра эскиза (`IFeature7.ModelObjects(o3d_edge)`): его отрезки."""
        if (iface, member) == ("IFeature7", "ModelObjects"):
            return tuple(self.view.LineSegments.items)
        raise NotImplementedError(f"фейк: у эскиза нет {iface}.{member}")

    def segments(self) -> list[tuple[float, float, float, float]]:
        """Отрезки контура: (x1, y1, x2, y2)."""
        out = [(float(s.X1), float(s.Y1), float(s.X2), float(s.Y2)) for s in self.shapes
               if s.kind == "line" and hasattr(s, "X1")]
        for s in self.shapes:                 # ломаная одним объектом (PolyLines2D): Points = [x1, y1, x2, ...]
            if s.kind == "polyline" and hasattr(s, "Points"):
                pts = list(zip(s.Points[0::2], s.Points[1::2]))
                if getattr(s, "Closed", False):
                    pts.append(pts[0])
                out += [(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:])]
        return out

    def loops(self) -> list[list[tuple[float, float]]]:
        """Замкнутые контуры из отрезков."""
        return _loops(self.segments())

    @property
    def area_mm2(self) -> float:
        """Площадь контура: окружности плюс знаковая площадь замкнутых ломаных (дуги не учитываются)."""
        loops = self.loops()
        area = sum(abs(_shoelace(loop)) for loop in loops)
        for x, y, radius in self.circles():
            # окружность внутри замкнутой ломаной (отверстие в колесе) вычитается, как у живого КОМПАС
            hole = any(_inside(loop, x, y) and abs(_shoelace(loop)) > math.pi * radius ** 2 for loop in loops)
            area += (-1 if hole else 1) * math.pi * radius ** 2
        return area

    def bbox_2d(self) -> tuple[float, float, float, float] | None:
        """Габарит контура в координатах эскиза (x1, y1, x2, y2) или None для пустого эскиза."""
        xs: list[float] = []
        ys: list[float] = []
        for shape in self.shapes:
            if shape.kind == "circle" or shape.kind == "arc":
                if all(hasattr(shape, attr) for attr in ("Xc", "Yc", "Radius")):
                    xs += [float(shape.Xc) - float(shape.Radius), float(shape.Xc) + float(shape.Radius)]
                    ys += [float(shape.Yc) - float(shape.Radius), float(shape.Yc) + float(shape.Radius)]
            elif shape.kind == "line" and hasattr(shape, "X1"):
                xs += [float(shape.X1), float(shape.X2)]
                ys += [float(shape.Y1), float(shape.Y2)]
            elif shape.kind == "polyline" and hasattr(shape, "Points"):
                xs += [float(v) for v in shape.Points[0::2]]
                ys += [float(v) for v in shape.Points[1::2]]
        if not xs:
            return None
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def path_length(self) -> float:
        """Длина траектории: отрезки и дуги эскиза."""
        total = sum(math.dist((a, b), (c, d)) for a, b, c, d in self.segments())
        for arc in self.shapes:
            if arc.kind == "arc" and hasattr(arc, "Radius"):
                total += float(arc.Radius) * math.radians((float(arc.Angle2) - float(arc.Angle1)) % 360.0)
        return total

    def revolution_moment(self, axis_code: int | None) -> float:
        """∫ r dA по профилю (мм3 на радиан): r это расстояние точки профиля от оси вращения."""
        axis = _REVOLVE_AXIS_INDEX.get(axis_code)
        if axis is None:
            return 0.0
        plane = _PLANE_MAP.get(_object_code(self.Plane))
        if plane is not None and axis in (plane[0][0], plane[1][0]):
            radial_is_u = plane[0][0] != axis  # ось вдоль y эскиза: радиус по x эскиза, и наоборот
        else:                                  # ось не в плоскости эскиза: прежнее приближение
            radial_is_u = axis != 0            # OY и OZ: радиус по координате u эскиза, OX: по v
        moment = 0.0
        for loop in self.loops():
            area, cx, cy = _polygon_centroid(loop)
            moment += area * (cx if radial_is_u else cy)
        for cx, cy, radius in self.circles():
            moment += math.pi * radius ** 2 * (cx if radial_is_u else cy)
        return moment


class _SketchCollection(FakeAdd):
    def __init__(self, owner: "FakePart7"):
        super().__init__("sketch", owner, items=owner.sketches, record=owner.created, tree=True)

    def _new(self, *args) -> FakeSketch:
        return FakeSketch(self.owner)          # имя выдаёт FakeAdd.Add, нумерация не должна идти два раза


class FakeEdge:
    def __init__(self, point: tuple[float, float, float]):
        self.point = point

    def _call_with_outs_(self, name: str, start: bool, *outs):
        for out, value in zip(outs, self.point):
            out.value = value
        return True


class FakeModelEdge:
    """Ребро тела для `Part.edges()` (A25): отрезок или окружность по `mkga.core.edges.Edge`."""

    IsSketchEdge = False

    def __init__(self, edge):
        self.edge = edge
        self.IsCircle, self.IsStraight, self.IsArc = edge.kind == "circle", edge.kind == "line", edge.kind == "arc"
        self.Curve3DType = {"line": 2, "circle": 3}.get(edge.kind, 5)
        self.MathCurve = type("MathCurve", (), {"Radius": edge.radius})()

    def GetLength(self, *args) -> float:
        return self.edge.length

    def _call_with_outs_(self, name: str, start: bool, *outs):
        for out, value in zip(outs, self.edge.start if start else self.edge.end):
            out.value = value
        return True


class FakeEdgeFeature(FakeShape):
    """Скругление или фаска на фейке: объём уменьшается по формулам `mkga.core.edges` (как на живом v25)."""

    def __init__(self, kind: str, owner: "FakePart7"):
        super().__init__(kind, (), owner.update_result)
        self.BaseObjects = None
        self.Radius1, self.Distance1, self.Distance2 = 1.0, 5.0, 5.0

    @property
    def Valid(self) -> bool:
        base = self.BaseObjects
        return bool(self.update_result and base is not None and (not isinstance(base, (list, tuple)) or base))

    def removed_mm3(self) -> float:
        from . import edges as E
        base = self.BaseObjects
        items = list(base) if isinstance(base, (list, tuple)) else [base]
        total = 0.0
        for item in items:
            edge = item.edge
            if self.kind == "fillet":
                r = float(self.Radius1)
                total += E.fillet_circle_removed(edge.radius, r) if edge.kind == "circle" else E.fillet_line_removed(r, edge.length)
            else:
                d1, d2 = float(self.Distance1), float(self.Distance2)
                if edge.raw == "hole":            # зенковка: фаска внутренней кромки отверстия
                    total += E.chamfer_hole_removed(edge.radius, d1)
                    continue
                total += (E.chamfer_circle_removed(edge.radius, d1) if edge.kind == "circle"
                          else E.chamfer_line_removed(d1, edge.length, d2))
        if self.kind == "chamfer" and abs(float(self.Distance1) - float(self.Distance2)) < 1e-12:
            # углы, где сходятся два ребра одной фаски, сняты один раз: + d³/3 на угол (как на живом v25)
            ends = [p for item in items if item.edge.kind == "line" for p in (item.edge.start, item.edge.end)]
            corners = sum(1 for i, p in enumerate(ends) for q in ends[i + 1:] if p == q)
            total -= corners * float(self.Distance1) ** 3 / 3.0
        return total


class _EdgeFeatureCollection(FakeAdd):
    def _new(self, *args) -> FakeEdgeFeature:
        return FakeEdgeFeature(self.kind, self.owner)


class FakeFace:
    """Грань-заглушка: цилиндр заданного радиуса с двумя торцевыми кромками."""

    def __init__(self, radius: float, edge_points: list | None = None):
        self.Radius, self.IsCylinder, self.IsPlanar = radius, True, False
        points = edge_points or [(radius, 0.0, 0.0), (radius, -1000.0, 0.0)]
        self.LimitingEdges = tuple(FakeEdge(p) for p in points)


# --- выделение (задача A27): фейковые выделяемые объекты и менеджер ----------------------------------
class FakePlanarFace:
    """Плоская грань: точка и нормаль, как читает `features3d.planar_faces_at`."""

    IsPlanar, IsCylinder = True, False
    LimitingEdges = ()

    def __init__(self, point, normal):
        self.point, self.normal = point, normal
        self.MathSurface = self
        self.ParamUMin = self.ParamVMin = 0.0
        self.ParamUMax = self.ParamVMax = 1.0

    def GetArea(self, *args) -> float:
        return 0.0

    def _call_with_outs_(self, name: str, u: float, v: float, *outs):
        for out, value in zip(outs, self.point if name == "GetPoint" else self.normal):
            out.value = value
        return True


class FakeMathSurface:
    """Поверхность грани, как её читает `mkga.core.selection._face`: пределы параметров, точка и нормаль.

    Как на живом v25: нормаль поверхности цилиндра всегда радиально наружу (и у отверстия).
    """

    def __init__(self, u_range=(0.0, 1.0), v_range=(0.0, 1.0), face=None):
        self.ParamUMin, self.ParamUMax = float(u_range[0]), float(u_range[1])
        self.ParamVMin, self.ParamVMax = float(v_range[0]), float(v_range[1])
        self._face = face

    def _call_with_outs_(self, name: str, *args):
        if name not in ("GetPoint", "GetNormal") or self._face is None:
            raise NotImplementedError(f"фейк: поверхность.{name}")
        u, v = float(args[0]), float(args[1])
        face = self._face
        if name == "GetPoint":
            values = face._point_at(u, v)
        elif getattr(face, "IsCone", False):
            values = face._normal_at(u, v)
        elif face.IsCylinder:
            sign = -1.0 if getattr(face, "surface_normal_inward", False) else 1.0   # отверстие вращением (v25)
            values = (sign * math.cos(u), sign * math.sin(u), 0.0)
        else:
            values = face._normal
        for out, value in zip(args[2:], values):
            out.value = value
        return True


class FakeSelectedFace:
    """Выделяемая грань для `mkga.core.selection.read_selection`: плоская или цилиндрическая (отверстие).

    `point` это точка на плоскости (или ось цилиндра для `center`), `normal` нормаль плоскости; у цилиндра
    ось вдоль Z, центр `point`, радиус `radius`, `hole=True` даёт нормаль к оси (`NormalOrientation=False`).
    """

    ModelObjectType = C.o3d_face

    def __init__(self, surface: str, *, point=(0.0, 0.0, 0.0), normal=(0.0, 0.0, 1.0),
                 area: float = 1.0, radius: float | None = None, hole: bool = False, part=None,
                 slope: float = 1.0, height: float = 1.0):
        self.surface = surface
        self.IsPlanar = surface == "plane"
        self.IsCylinder = surface == "cylinder"
        # конус (зенковка): ось Z через `point`, радиус `radius` на уровне point[2], r(z) = radius + slope·(z − z0),
        # грань от z0 − height до z0 (параметр v), u угловой
        self.IsCone = surface == "cone"
        self.surface_normal_inward = False      # True: нормаль поверхности к оси, как у отверстия вращением (v25)
        self._slope, self._height = float(slope), float(height)
        self.Radius = float(radius or 0.0)
        self.NormalOrientation = not hole
        self._point = tuple(float(v) for v in point)
        self._normal = tuple(float(v) for v in normal)
        self._area = float(area)
        self.Part = part
        self.MathSurface = FakeMathSurface((0.0, 2.0 * math.pi) if self.IsCylinder or self.IsCone else (0.0, 1.0),
                                           (0.0, 1.0), face=self)

    def GetArea(self, units=1) -> float:
        return self._area

    def _point_at(self, u: float, v: float) -> tuple[float, float, float]:
        if self.IsCone:
            dz = -self._height * (1.0 - v)
            r = self.Radius + self._slope * dz
            return (self._point[0] + r * math.cos(u), self._point[1] + r * math.sin(u), self._point[2] + dz)
        if self.IsCylinder:
            return (self._point[0] + self.Radius * math.cos(u),
                    self._point[1] + self.Radius * math.sin(u), self._point[2])
        return self._point

    def _normal_at(self, u: float, v: float) -> tuple[float, float, float]:
        if self.IsCone:
            k = math.sqrt(1.0 + self._slope ** 2)
            return (math.cos(u) / k, math.sin(u) / k, -self._slope / k)
        if self.IsCylinder:
            sign = 1.0 if self.NormalOrientation else -1.0   # отверстие: нормаль к оси
            return (sign * math.cos(u), sign * math.sin(u), 0.0)
        return self._normal

    def _call_with_outs_(self, name: str, *args):
        if name not in ("GetPoint", "GetNormal"):
            raise NotImplementedError(f"фейк: грань.{name}")
        u, v = float(args[0]), float(args[1])
        values = self._point_at(u, v) if name == "GetPoint" else self._normal_at(u, v)
        for out, value in zip(args[2:], values):
            out.value = value
        return True


class FakeMathCurve:
    """IMathCurve3D ребра-заглушки: радиус и, у окружности с центром, точки GetPoint(t) в плоскости XY."""

    ParamMin, ParamMax = 0.0, 2.0 * math.pi

    def __init__(self, radius, center=None):
        self.Radius = radius
        self._center = None if center is None else tuple(float(v) for v in center)

    def _call_with_outs_(self, name: str, *args):
        if name != "GetPoint" or self._center is None:
            raise NotImplementedError(f"фейк: кривая.{name}")
        t, r, c = float(args[0]), float(self.Radius), self._center
        for out, value in zip(args[1:], (c[0] + r * math.cos(t), c[1] + r * math.sin(t), c[2])):
            out.value = value
        return True


class FakeSelectedEdge:
    """Выделяемое ребро для `mkga.core.selection.read_selection`: отрезок или окружность/дуга."""

    ModelObjectType = C.o3d_edge

    def __init__(self, curve: str = "line", *, start=(0.0, 0.0, 0.0), end=(0.0, 0.0, 0.0),
                 length: float = 0.0, radius: float | None = None, part=None, center=None):
        self.IsCircle = curve == "circle"
        self.IsStraight = curve == "line"
        self.IsArc = curve == "arc"
        self._start = tuple(float(v) for v in start)
        self._end = tuple(float(v) for v in end)
        self._length = float(length)
        self.Part = part
        # окружность с центром `center` в плоскости XY (ось Z), как ребро отверстия в плите на XOY
        self.MathCurve = FakeMathCurve(radius, center)

    @classmethod
    def hole_circle(cls, center, radius: float, part=None) -> "FakeSelectedEdge":
        """Ребро-окружность отверстия с осью Z: начало и конец в точке t = 0."""
        p = (center[0] + radius, center[1], center[2])
        return cls("circle", start=p, end=p, length=2 * math.pi * radius, radius=radius, part=part, center=center)

    def GetLength(self, units=1) -> float:
        return self._length

    def _call_with_outs_(self, name: str, start: bool, *outs):
        for out, value in zip(outs, self._start if start else self._end):
            out.value = value
        return True


class FakeSelectionManager:
    """ISelectionManager документа-заглушки: Select/Unselect/UnselectAll/IsSelected/SelectedObjects."""

    def __init__(self):
        self._selected: list = []

    def Select(self, objects) -> bool:
        items = list(objects) if isinstance(objects, (list, tuple)) else [objects]
        for obj in items:
            if obj is not None and obj not in self._selected:
                self._selected.append(obj)
        return True

    def Unselect(self, obj) -> bool:
        if obj in self._selected:
            self._selected.remove(obj)
        return True

    def UnselectAll(self) -> bool:
        self._selected.clear()
        return True

    def IsSelected(self, obj) -> bool:
        return obj in self._selected

    @property
    def SelectedObjects(self):
        """Как на живом v25: один объект, кортеж при нескольких или None, когда ничего не выделено."""
        if not self._selected:
            return None
        if len(self._selected) == 1:
            return self._selected[0]
        return tuple(self._selected)


class FakeThread(FakeShape):
    def __init__(self, owner: "FakePart7"):
        super().__init__("thread", (), owner.update_result)
        self.limits = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def _call_with_outs_(self, name: str, *outs):
        for out, value in zip(outs, self.limits):
            out.value = value
        return True


class _ThreadCollection(FakeAdd):
    def __init__(self, owner: "FakePart7"):
        super().__init__("thread", owner, items=owner.threads, record=owner.created, tree=True)

    def _new(self, *args) -> FakeThread:
        return FakeThread(self.owner)


class FakeBody:
    """Тело детали: отдаёт габарит в выходные параметры `IBody7.GetGabarit` (x1, y1, z1, x2, y2, z2)."""

    def __init__(self, bbox: Sequence[float]):
        self.bbox = tuple(float(v) for v in bbox)

    def _call_with_outs_(self, name: str, *outs):
        if name != "GetGabarit":
            raise NotImplementedError(f"фейк: тело.{name}")
        for out, value in zip(outs, self.bbox):
            out.value = value
        return True


class _FakeBodies:
    """Коллекция тел детали (`ResultBodies.Count/Item`) для многотельной детали на фейке."""

    def __init__(self, boxes: Iterable[Sequence[float]]):
        self._bodies = [FakeBody(box) for box in boxes]

    @property
    def Count(self) -> int:
        return len(self._bodies)

    def Item(self, index: int) -> FakeBody:
        return self._bodies[index]


class FakeVariable:
    """Переменная детали или операции (`IVariable7`): так её читают `IFeature7.Variable` и `Variables`.

    `on_change(variable, value)` вызывается при записи `Value` (тест решает, что станет с моделью);
    запись `Value`, как на живом v25, заменяет выражение числом.
    """

    def __init__(self, name: str, value: float, note: str = "", *, parameter_note: str = "",
                 expression: str | None = None, variable_type: int = 3, read_only: bool = False,
                 external: bool = False, on_change=None):
        self.Name, self.Value, self.Note = name, float(value), note
        self.ParameterNote = parameter_note
        self.Expression = f"{float(value):g}" if expression is None else expression
        self.VariableType, self.ReadOnly, self.External = variable_type, read_only, external
        self.on_change = on_change

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if kind == "put" and member == "Value":
            self.Value = float(args[-1])
            self.Expression = f"{self.Value:g}"
            self.linked_expression = None
            if self.on_change is not None:
                self.on_change(self, self.Value)
            return None
        if kind == "put":
            setattr(self, member, args[-1])
            if member == "Expression":
                self.linked_expression = args[-1]
            return None
        if hasattr(self, member):
            return getattr(self, member)
        raise NotImplementedError(f"фейк: {iface}.{member}")


class FakeVariableTable:
    """`IVariableTable` как на живом v25: колонки по именам переменных, строки значений, `ApplyVars(строка)`."""

    def __init__(self, part: "FakePart7"):
        self.part, self.columns, self.rows = part, [], []

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (kind, member) == ("call", "AddColumn"):
            self.columns.append(str(args[0]))
            return len(self.columns)
        if (kind, member) == ("call", "AddRow"):
            self.rows.append([0.0] * len(self.columns))
            return len(self.rows) - 1
        if (kind, member) == ("put", "Cell"):
            self.rows[int(args[0])][int(args[1])] = float(args[2])
            return None
        if (kind, member) == ("get", "Cell"):
            return self.rows[int(args[0])][int(args[1])]
        if (kind, member) == ("get", "RowsCount"):
            return len(self.rows) if self.columns else -1
        if (kind, member) == ("get", "VarNames"):
            return tuple(self.columns)
        if (kind, member) == ("get", "TableRow"):
            return tuple(self.rows[int(args[0])])
        if (kind, member) == ("call", "ApplyVars"):
            row = self.rows[int(args[0])]
            for name, value in zip(self.columns, row):
                for var in self.part.variables:
                    if var.Name == name:
                        var.Value = float(value)
            return True
        raise NotImplementedError(f"фейк: {iface}.{member}")


class FakeDefaultObject(tuple):
    """`DefaultObject(номер)` как на живом КОМПАСе: пара («объект по умолчанию», номер) плюс имя.

    Сравнивается с обычным кортежем (старые тесты), а чтение дерева получает `.Name` (плоскость, ось) и
    `.Reference` (у живого КОМПАСа он одинаков у объекта по умолчанию и у плоскости эскиза).
    """

    def __new__(cls, object_type: int):
        obj = super().__new__(cls, ("default-object", int(object_type)))
        obj._name = _OBJECT_NAMES.get(int(object_type), f"Объект {object_type}")
        return obj

    @property
    def Name(self) -> str:
        return self._name

    @property
    def Reference(self) -> int:
        return 0x40000000 + self[1]

    def __deepcopy__(self, memo):
        return self                    # неизменяемый объект: копия построения ссылается на тот же


class FakeOrigin:
    """«Начало координат»: на живом v25 первый элемент `SubFeatures`, тип объекта o3d_pointCS (4)."""

    Name = "Начало координат"
    ModelObjectType = 4
    Valid = True

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IFeature7", "Variables"):
            return None
        if iface == "IFeature7" and member in ("Name", "Valid"):
            return getattr(self, member)
        raise NotImplementedError(f"фейк: {iface}.{member}")


class FakePart7:
    """IPart7 без настоящей геометрии: запоминает построение и считает УПРОЩЁННЫЙ объём и габарит.

    Объём и габарит нужны тестам ядра, рецепта (A02) и сводки (A03) и НЕ заменяют живой КОМПАС.
    Значения можно переопределить: `fake_mass_g` (граммы), `fake_volume_mm3`, `fake_bbox_mm` (6 чисел, мм).
    """

    def __init__(self) -> None:
        self.created: list[FakeShape] = []           # всё, что создано (для features)
        self.sketches: list[FakeSketch] = []
        self.extrusions: list[FakeShape] = []
        self.rotateds: list[FakeShape] = []
        self.threads: list[FakeThread] = []
        self.model_items: list[FakeShape] = []       # дерево построения по порядку (SubFeatures)
        self._names: dict[str, int] = {}
        self.update_result = True      # False: имитировать отказ КОМПАСа построить операцию
        self.Name, self.Marking = "", ""
        self.Material, self.Density = "Сталь 10 ГОСТ 1050-2013", 7.856
        self.fake_mass_g: float | None = None        # None: масса по упрощённому объёму и плотности
        self.fake_volume_mm3: float | None = None    # None: объём по записанным операциям
        self.fake_bbox_mm: tuple[float, ...] | None = None   # None: габарит по записанным операциям
        self.fake_bodies_mm: list[tuple[float, ...]] | None = None  # несколько тел для сводки (габарит = объединение)
        self.variables: list[FakeVariable] = []
        self.fake_color = 9474192            # цвет по умолчанию как у новой детали на v24
        self.advanced_color: tuple | None = None
        self.material_accepted = True
        self.fake_cylinder_radii: list[float] | None = None   # радиусы цилиндрических граней; None: вывести из эскизов
        self.fake_cylinder_edges: dict[float, list] = {}   # точки торцевых кромок по радиусу (по умолчанию y = 0 и y = -1000)
        self.Sketchs = _SketchCollection(self)
        self.Extrusions = FakeAdd("extrusion", self, items=self.extrusions, record=self.created, tree=True)
        self.Rotateds = FakeAdd("rotated", self, items=self.rotateds, record=self.created, tree=True)
        self.Threads = _ThreadCollection(self)
        self.fake_edges: list | None = None   # рёбра тела (mkga.core.edges.Edge); None: 12 рёбер габарита
        self.Fillets = _EdgeFeatureCollection("fillet", self, record=self.created, tree=True)
        self.Chamfers = _EdgeFeatureCollection("chamfer", self, record=self.created, tree=True)
        self.spirals: list[FakeShape] = []
        self.Spirals3D = FakeAdd("spiral", self, items=self.spirals, record=self.created, tree=True)
        self.Evolutions = FakeAdd("evolution", self, record=self.created, tree=True)
        self.planes: list[FakeShape] = []             # смещённые плоскости (A25)
        self.Planes3D = FakeAdd("plane", self, items=self.planes, record=self.created)
        self.FeaturePatterns = FakeAdd("pattern", self, record=self.created, tree=True)
        self.Shells = FakeAdd("shell", self, record=self.created, tree=True)
        self.SheetMetalBodies = FakeAdd("sheet", self, record=self.created, tree=True)
        self.SheetMetalBends = FakeAdd("sheetbend", self, record=self.created, tree=True)
        self.SheetMetalLineBends = FakeAdd("sheetlinebend", self, record=self.created, tree=True)
        self.SheetMetalBendUnfoldParameters = SimpleNamespace(UnfoldPlane=None, FixedFaces=None, Unfold=False,
                                                              _iface_=lambda *args: True)
        self.Lofts = FakeAdd("loft", self, record=self.created, tree=True)

    # --- имена и дерево построения ------------------------------------------------------------------
    def new_name(self, kind: str) -> str:
        """Имя нового элемента как в КОМПАСе: «Эскиз:1», «Элемент выдавливания:2» (нумерация по типу)."""
        prefix = _NAME_PREFIXES.get(kind, "Элемент")
        self._names[kind] = self._names.get(kind, 0) + 1
        return f"{prefix}:{self._names[kind]}"

    def _box_faces(self) -> list:
        """Шесть плоских граней по габариту (для выбора открытой грани оболочки)."""
        bbox = self.bbox_mm
        if bbox is None:
            return []
        faces = []
        for axis in range(3):
            for side in (0, 3):
                point = [(bbox[i] + bbox[i + 3]) / 2 for i in range(3)]
                point[axis] = bbox[axis + side]
                normal = [0.0] * 3
                normal[axis] = 1.0 if side else -1.0
                faces.append(FakePlanarFace(tuple(point), tuple(normal)))
        return faces

    def SubFeatures(self, *args) -> tuple[FakeShape, ...]:
        """Элементы дерева построения по порядку (`IPart7.SubFeatures(0, False, False)`)."""
        return (FakeOrigin(), *self.model_items)

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        """Замена QueryInterface-вызовов (mkga.core.com_iface) для фейка."""
        if (iface, member) == ("IFeature7", "ModelObjects") and args and args[-1] == C.o3d_edge:
            return tuple(FakeModelEdge(e) for e in self._edges())
        if (iface, member) == ("IFeature7", "ModelObjects"):
            if self.fake_cylinder_radii is not None:
                return tuple(FakeFace(r, self.fake_cylinder_edges.get(r)) for r in self.fake_cylinder_radii)
            return tuple(self._auto_faces()) + tuple(self._box_faces())
        if (iface, member) == ("IFeature7", "ResultBodies"):
            if self.fake_bodies_mm is not None:
                return _FakeBodies(self.fake_bodies_mm)
            bbox = self.bbox_mm
            return None if bbox is None else FakeBody(bbox)
        if (iface, member) == ("ISheetMetalContainer", "SheetMetalBodies"):
            return self.SheetMetalBodies
        if (iface, member) == ("ISheetMetalContainer", "SheetMetalBends"):
            return self.SheetMetalBends
        if (iface, member) == ("ISheetMetalContainer", "SheetMetalLineBends"):
            return self.SheetMetalLineBends
        if (iface, member) == ("ISheetMetalContainer", "SheetMetalBendUnfoldParameters"):
            return self.SheetMetalBendUnfoldParameters
        if (iface, member) == ("IAuxiliaryGeomContainer", "Planes3D"):
            return self.Planes3D
        if (iface, member) == ("IAuxiliaryGeomContainer", "Spirals3D"):
            return self.Spirals3D
        if (iface, member) == ("IFeature7", "Variables"):
            return tuple(self.variables) or None
        if (iface, member) == ("IFeature7", "Name"):
            return self.Name
        if (iface, member) == ("IPart7", "AddVariable"):
            return self.AddVariable(*args)
        if (iface, member) == ("IPart7", "VariableTable"):
            return self.__dict__.setdefault("fake_variable_table", FakeVariableTable(self))
        if (iface, member) == ("IFeature7", "VariablesCount"):
            return len(self.variables)
        if (iface, member) == ("IFeature7", "Variable"):
            index = int(args[-1]) if args else 0
            return self.variables[index]
        if (iface, member) == ("IFeature7", "SubFeatures"):
            return self.SubFeatures(*args)
        if iface == "IColorParam7":
            if (kind, member) == ("call", "SetAdvancedColor"):
                self.advanced_color = tuple(args)
                self.fake_color = int(args[0])
                return True
            if (kind, member) == ("get", "Color"):
                return self.fake_color
        raise NotImplementedError(f"фейк: {iface}.{member}")

    def _edges(self) -> list:
        from .edges import box_edges
        if self.fake_edges is not None:
            return list(self.fake_edges)
        bbox = self._material()[1]
        return [] if bbox is None else box_edges(*bbox) + self._hole_edges()

    def _hole_edges(self) -> list:
        """Кромки отверстий на плоскости эскиза круговых вырезов (для зенковки)."""
        from .edges import Edge
        from .features3d import plane_point
        out: list = []
        for item in self.model_items:
            if item.kind != "extrusion" or item.OperationResult != 2 or not isinstance(item.Sketch, FakeSketch):
                continue
            code, offset = _sketch_plane(item.Sketch)
            name = {C.o3d_planeXOY: "XOY", C.o3d_planeXOZ: "XOZ", C.o3d_planeYOZ: "YOZ"}.get(code)
            for u, v, r in item.Sketch.circles():
                if name:
                    start = plane_point(name, u + r, v, offset)
                    out.append(Edge(100 + len(out), "circle", start, start, 2 * math.pi * r, r, "hole"))
        return out

    def _auto_faces(self) -> list[FakeFace]:
        """Цилиндры, которые получились бы из эскизов: вертикальные отрезки профиля (при вращении) и окружности."""
        faces: dict[float, list] = {}
        for shape in self.created:
            if shape.kind == "line" and hasattr(shape, "X1") and shape.X1 == shape.X2 and shape.X1 > 0:
                faces.setdefault(float(shape.X1), []).extend([(shape.X1, shape.Y1, 0.0), (shape.X2, shape.Y2, 0.0)])
            elif shape.kind == "circle" and hasattr(shape, "Radius"):
                faces.setdefault(float(shape.Radius), [])
        return [FakeFace(r, pts or None) for r, pts in faces.items()]

    # --- переменные (как IFeature7.AddVariable / VariablesCount / Variable) -------------------------
    def AddVariable(self, name: str, value: float, note: str = "") -> FakeVariable | None:
        if any(v.Name == name for v in self.variables):
            return None                      # имя занято: живой КОМПАС тоже не создаёт
        variable = FakeVariable(name, value, note)
        self.variables.append(variable)
        return variable

    def apply_variable_links(self) -> None:
        """Пересборка: переменные элементов, связанные выражением над переменными детали, берут новое значение."""
        import re
        values = {v.Name: float(v.Value) for v in self.variables}
        for item in self.model_items:
            for var in getattr(item, "fake_variables", ()):
                expression = getattr(var, "linked_expression", None)
                if not expression:
                    continue
                try:
                    number = float(eval(re.sub(r"[A-Za-z_]\w*", lambda m: repr(values[m.group()]), expression),  # noqa: S307
                                        {"__builtins__": {}}, {}))
                except Exception:  # noqa: BLE001 - выражение с неизвестным именем: значение не меняется
                    continue
                var.Value = number
                if var.on_change is not None:
                    var.on_change(var, number)

    # --- измерения: УПРОЩЁННАЯ геометрия (см. docstring модуля) -------------------------------------
    def _material(self) -> tuple[float, tuple[float, ...] | None]:
        """Объём (мм3) и габарит (x1, y1, z1, x2, y2, z2) по записанным операциям; приближение."""
        volume = 0.0
        bbox: tuple[float, ...] | None = None
        deltas: dict[int, float] = {}     # изменение объёма по элементам (для массивов и зеркала)
        bores: dict[tuple, list] = {}     # круговые вырезы: (ось, плоскость, центр) -> (радиус, от, до)
        for item in self.model_items:
            before = volume
            if item.kind == "extrusion":
                sketch = item.Sketch
                if not isinstance(sketch, FakeSketch) or sketch.bbox_2d() is None:
                    continue
                code, offset = _sketch_plane(sketch)
                axes = _PLANE_MAP.get(code)
                if axes is None:
                    continue
                normal_axis, sign = axes[2]
                area = sketch.area_mm2
                offsets = _extrusion_offsets(item)
                if item.OperationResult == 2 and item.Direction in (C.dtNormal, C.dtReverse, C.dtBoth):
                    offsets = tuple(-v for v in offsets)   # вырез КОМПАСа «вперёд» идёт против нормали
                low, high = sorted(sign * (v + offset) for v in offsets)
                if item.OperationResult == 2:            # вырез: уменьшает объём, габарит не меняет
                    if _is_through(item):
                        span = _axis_span(bbox, normal_axis)
                    else:
                        span = _overlap(low, high, _axis_range(bbox, normal_axis))
                    volume -= area * span
                    # соосные круговые вырезы (отверстие и цековка) не считаются дважды
                    lo, hi = _axis_range(bbox, normal_axis) or (0.0, 0.0)
                    if not _is_through(item):
                        lo, hi = max(lo, low), min(hi, high)
                    for x, y, r in sketch.circles():
                        key = (normal_axis, code, round(x, 6), round(y, 6))
                        for r2, lo2, hi2 in bores.get(key, ()):
                            volume += math.pi * min(r, r2) ** 2 * max(0.0, min(hi, hi2) - max(lo, lo2))
                        bores.setdefault(key, []).append((r, lo, hi))
                else:
                    volume += area * (high - low)
                    bbox = _union(bbox, self._extrusion_bbox(sketch, axes, low, high))
            elif item.kind == "sheet":      # листовое тело: контур на толщину по нормали эскиза
                sketch = getattr(item, "Sketch", None)
                axes = _PLANE_MAP.get(_sketch_plane(sketch)[0]) if isinstance(sketch, FakeSketch) else None
                if axes is None or sketch.bbox_2d() is None:
                    continue
                low, high = sorted(axes[2][1] * (v + _sketch_plane(sketch)[1]) for v in (0.0, float(item.Thickness)))
                volume += sketch.area_mm2 * (high - low)
                bbox = _union(bbox, self._extrusion_bbox(sketch, axes, low, high))
            elif item.kind == "sheetbend" and bbox is not None:     # отгиб по ребру (формула проверена на v25)
                sheet = next((i for i in self.model_items if i.kind == "sheet"), None)
                edge = getattr(getattr(item, "BendObject", None), "edge", None)
                if sheet is None or edge is None:
                    continue
                t, r, ln = float(sheet.Thickness), float(item.Radius), float(item.Length)
                volume += edge.length * (t * ln + math.radians(float(item.Angle)) * ((r + t) ** 2 - r ** 2) / 2)
                reach = r + t + ln
                lo, hi = (list(bbox[:3]), list(bbox[3:]))
                hi[0] = max(hi[0], max(edge.start[0], edge.end[0]) + r + t)
                if item.Direction:
                    hi[2] = max(hi[2], bbox[5] + reach)
                else:
                    lo[2] = min(lo[2], bbox[2] - reach)
                bbox = (*lo, *hi)
            elif item.kind == "sheetlinebend":      # сгиб по линии: развёртка та же, объём по нейтральному слою k=0,4
                sheet = next((i for i in self.model_items if i.kind == "sheet"), None)
                line = getattr(item, "Line", None)
                if sheet is None or line is None:
                    continue
                t, r = float(sheet.Thickness), float(item.Radius)
                length = math.hypot(line.X2 - line.X1, line.Y2 - line.Y1)
                volume += math.radians(float(item.Angle)) * length * (((r + t) ** 2 - r ** 2) / 2 - (r + 0.4 * t) * t)
            elif item.kind == "rotated":
                profile = item.Profile
                if not isinstance(profile, FakeSketch) or profile.bbox_2d() is None:
                    continue
                axis_code = _object_code(item.Axis)
                angle = float(item.indexed.get("Angle", getattr(item, "Angle", 360.0)) or 360.0)
                part_volume = abs(profile.revolution_moment(axis_code) * math.radians(angle))
                if item.OperationResult == 2:
                    volume -= part_volume
                else:
                    volume += part_volume
                    bbox = _union(bbox, self._revolve_bbox(profile, axis_code,
                                                           _PLANE_MAP.get(_object_code(profile.Plane))))
            elif item.kind == "evolution":
                # пружина: круглое сечение на XOZ вдоль цилиндрической спирали оси OZ (как Part.spring)
                spiral, sketch = getattr(item, "Edges", None), getattr(item, "Sketch", None)
                if isinstance(spiral, FakeSketch) and isinstance(sketch, FakeSketch):
                    moved = sketch.area_mm2 * spiral.path_length
                    volume += -moved if item.args[0] == 47 else moved
                    bbox = _union(bbox, self._sketch_box3d(spiral))
                    continue
                circles = sketch.circles() if isinstance(sketch, FakeSketch) else []
                if spiral is None or len(circles) != 1:
                    continue
                d, r = float(spiral.Diameter), circles[0][2]
                height = float(spiral.Step) * float(spiral.TurnsCount)
                volume += math.pi * r ** 2 * math.pi * d * float(spiral.TurnsCount)
                bbox = _union(bbox, (-(d / 2 + r), -(d / 2 + r), -r, d / 2 + r, d / 2 + r, height + r))
            elif item.kind in ("fillet", "chamfer") and item.Valid:
                volume -= item.removed_mm3()
            elif item.kind == "loft":
                sketches = item.Sketchs
                if not all(isinstance(k, FakeSketch) for k in sketches):
                    continue
                for first, second in zip(sketches, sketches[1:]):
                    h = abs(_sketch_plane(second)[1] - _sketch_plane(first)[1])
                    a, b = first.area_mm2, second.area_mm2
                    part_volume = h / 3 * (a + b + math.sqrt(a * b))
                    volume += -part_volume if item.args[0] == 32 else part_volume
                    bbox = _union(bbox, _union(self._sketch_box3d(first), self._sketch_box3d(second)))
            elif item.kind == "pattern":
                items = item.InitialObjects
                items = items if isinstance(items, list) else [items]
                if item.args[0] == 36:
                    copies = int(item.Count2)
                elif item.args[0] == 35:
                    copies = int(item.Count1) * int(getattr(item, "Count2", 1))
                else:
                    copies = 2
                volume += (copies - 1) * sum(deltas.get(id(i), 0.0) for i in items)
            elif item.kind == "shell" and bbox is not None:
                faces = item.DeletedFaces
                faces = faces if isinstance(faces, list) else [faces]
                sizes = [bbox[i + 3] - bbox[i] for i in range(3)]
                for axis in range(3):     # стенка с двух сторон, кроме открытых граней
                    closed = 2 - sum(1 for f in faces if abs(f.normal[axis]) > 0.5)
                    sizes[axis] -= closed * float(item.Thickness)
                inner = math.prod(max(0.0, v) for v in sizes)
                volume = volume - inner if item.ThinType == C.dtReverse else volume + inner
            deltas[id(item)] = volume - before
            # резьба объём не меняет: как и на живом КОМПАСе
        return max(0.0, volume), bbox

    def _sketch_box3d(self, sketch: "FakeSketch") -> tuple[float, ...] | None:
        from .features3d import plane_point
        box = sketch.bbox_2d()
        code, offset = _sketch_plane(sketch)
        name = {C.o3d_planeXOY: "XOY", C.o3d_planeXOZ: "XOZ", C.o3d_planeYOZ: "YOZ"}.get(code)
        if box is None or name is None:
            return None
        a, b = plane_point(name, box[0], box[1], offset), plane_point(name, box[2], box[3], offset)
        return tuple(min(a[i], b[i]) for i in range(3)) + tuple(max(a[i], b[i]) for i in range(3))

    @staticmethod
    def _extrusion_bbox(sketch: FakeSketch, axes: Sequence[int], low: float, high: float) -> tuple[float, ...] | None:
        box = sketch.bbox_2d()
        if box is None:
            return None
        (first, s1), (second, s2), (normal, _sign) = axes      # low/high уже со знаком нормали
        result = [0.0] * 6
        result[first], result[first + 3] = sorted((s1 * box[0], s1 * box[2]))
        result[second], result[second + 3] = sorted((s2 * box[1], s2 * box[3]))
        result[normal], result[normal + 3] = min(low, high), max(low, high)
        return tuple(result)

    @staticmethod
    def _revolve_bbox(sketch: FakeSketch, axis_code: int | None,
                      plane: Sequence | None = None) -> tuple[float, ...] | None:
        """Габарит тела вращения: как у полного оборота (частичное вращение на фейке не уточняется)."""
        axis = _REVOLVE_AXIS_INDEX.get(axis_code)
        box = sketch.bbox_2d()
        if axis is None or box is None:
            return None
        if plane is not None and axis in (plane[0][0], plane[1][0]):
            # Углы профиля в 3D (профиль лежит в плоскости эскиза): вдоль оси их диапазон, поперёк радиус.
            (a1, s1), (a2, s2) = plane[0], plane[1]
            corners = []
            for u in (box[0], box[2]):
                for v in (box[1], box[3]):
                    point = [0.0, 0.0, 0.0]
                    point[a1] += s1 * u
                    point[a2] += s2 * v
                    corners.append(point)
            radius = max(abs(c[i]) for c in corners for i in range(3) if i != axis)
            result = [0.0] * 6
            result[axis], result[axis + 3] = min(c[axis] for c in corners), max(c[axis] for c in corners)
            for other in range(3):
                if other != axis:
                    result[other], result[other + 3] = -radius, radius
            return tuple(result)
        u1, v1, u2, v2 = box
        if axis == 1:                    # OY: радиус по u, длина по v
            radius, axial = max(abs(u1), abs(u2)), (v1, v2)
        elif axis == 0:                  # OX: радиус по v, длина по u
            radius, axial = max(abs(v1), abs(v2)), (u1, u2)
        else:                            # OZ: радиус по u, длина по v
            radius, axial = max(abs(u1), abs(u2)), (v1, v2)
        result = [0.0] * 6
        result[axis], result[axis + 3] = axial
        for other in range(3):
            if other != axis:
                result[other], result[other + 3] = -radius, radius
        return tuple(result)

    @property
    def volume_mm3(self) -> float:
        """Объём по упрощённой модели (мм3); `fake_volume_mm3` переопределяет."""
        if self.fake_volume_mm3 is not None:
            return float(self.fake_volume_mm3)
        return self._material()[0]

    @property
    def bbox_mm(self) -> tuple[float, ...] | None:
        """Габарит (x1, y1, z1, x2, y2, z2) по упрощённой модели; `fake_bbox_mm` переопределяет."""
        if self.fake_bbox_mm is not None:
            return tuple(float(v) for v in self.fake_bbox_mm)
        params = self.__dict__.get("SheetMetalBendUnfoldParameters")
        if params is not None and params.Unfold and params.FixedFaces:
            return self._flat_bbox()
        return self._material()[1]

    def _flat_bbox(self) -> tuple[float, ...] | None:
        """Развёртка: лист плюс отгибы, уложенные в плоскость по нейтральному слою k=0,4 (как у КОМПАСа)."""
        sheet = next((i for i in self.model_items if i.kind == "sheet"), None)
        if sheet is None:
            return self._material()[1]
        t = float(sheet.Thickness)
        bends = [i for i in self.model_items if i.kind == "sheetbend"]
        flat = [i for i in self.model_items if i.kind != "sheetbend"]
        self.model_items[:], saved = flat, list(self.model_items)
        try:
            box = list(self._material()[1])
        finally:
            self.model_items[:] = saved
        for bend in bends:
            box[3] += float(bend.Length) + math.radians(float(bend.Angle)) * (float(bend.Radius) + 0.4 * t)
        return tuple(box)

    @property
    def Mass(self) -> float:
        if self.fake_mass_g is not None:
            return float(self.fake_mass_g)
        return self.volume_mm3 * float(self.Density) / 1000.0

    # --- свойства и прочее --------------------------------------------------------------------------
    def DefaultObject(self, object_type: int):
        return FakeDefaultObject(object_type)

    def SetMaterial(self, name: str, density: float) -> bool:
        if not self.material_accepted:
            return False
        self.Material, self.Density = name, density
        return True

    def Update(self) -> bool:
        return False                   # как на реальном КОМПАСе: после успешного пересчёта бывает False

    def features(self, kind: str) -> list[FakeShape]:
        return [s for s in self.created if s.kind == kind]



# --- сборка (задача A16): НЕ проверено на живом КОМПАС, кроме Documents.Add и Parts.AddFromFile ----------
def _transform_box(box: Sequence[float], origin: Sequence[float], axes: Sequence[Sequence[float]]) -> tuple[float, ...]:
    """Габарит детали после переноса в `origin` и поворота (столбцы `axes` это оси детали в сборке)."""
    corners = [(x, y, z) for x in (box[0], box[3]) for y in (box[1], box[4]) for z in (box[2], box[5])]
    moved = [[origin[i] + sum(axes[k][i] * c[k] for k in range(3)) for i in range(3)] for c in corners]
    return (min(p[0] for p in moved), min(p[1] for p in moved), min(p[2] for p in moved),
            max(p[0] for p in moved), max(p[1] for p in moved), max(p[2] for p in moved))


class FakePlacement3D:
    """IPlacement3D: начало и оси локальной системы координат компонента (копия; применяет UpdatePlacement)."""

    _AXIS_INDEX = {C.o3d_axisOX: 0, C.o3d_axisOY: 1, C.o3d_axisOZ: 2}
    #: Для тестов: "z_as_y" изображает то, что видели на живом v25 (06.12.2026) после SetVector X, Y, Z при
    #: повороте вокруг OX: ось Z читалась (0, 0, -1). Модель: SetVector(OZ) пишет в Y, Z = X × Y.
    quirk: str | None = None

    def __init__(self, origin=(0.0, 0.0, 0.0), axes=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))):
        self.origin = [float(v) for v in origin]
        self.axes = [[float(v) for v in axis] for axis in axes]

    def copy(self) -> "FakePlacement3D":
        return FakePlacement3D(self.origin, self.axes)

    def SetOrigin(self, x: float, y: float, z: float) -> bool:
        self.origin = [float(x), float(y), float(z)]
        return True

    def SetVector(self, axis: int, x: float, y: float, z: float) -> bool:
        index = self._AXIS_INDEX[axis]
        if self.quirk == "z_as_y" and index == 2:
            index = 1
        self.axes[index] = [float(x), float(y), float(z)]
        if self.quirk == "z_as_y":
            (a1, a2, a3), (b1, b2, b3) = self.axes[0], self.axes[1]
            self.axes[2] = [a2 * b3 - a3 * b2, a3 * b1 - a1 * b3, a1 * b2 - a2 * b1]
        return True

    def _call_with_outs_(self, name: str, *args):
        if name == "GetOrigin":
            values, outs = self.origin, args
        elif name == "GetVector":
            values, outs = self.axes[self._AXIS_INDEX[args[0]]], args[1:]
        else:
            raise NotImplementedError(f"фейк: IPlacement3D.{name}")
        for out, value in zip(outs, values):
            out.value = value
        return True


class FakeComponent7:
    """Компонент сборки (IPart7 вставки): файл, положение, фиксация; масса и габарит берутся из детали-источника."""

    def __init__(self, path: str, source: "FakePart7 | None"):
        self.FileName = str(path)
        self.source = source
        self.Name = Path(str(path)).stem
        self.Marking = ""
        self.Fixed = False
        self.placement = FakePlacement3D()
        self._pending: FakePlacement3D | None = None
        self.placement_updates = 0
        self._parts: "FakeParts7 | None" = None   # коллекция, куда вставлен компонент (для Delete)
        self._hidden = False                      # видимость (M07): IModelObject.Hidden
        self.InheritVisible = False
        self.Parent = None                        # тест может задать подсборку-владельца

    @property
    def Hidden(self) -> bool:
        return self._hidden

    @Hidden.setter
    def Hidden(self, value: bool) -> None:
        doc = getattr(self._parts.owner, "doc", None) if self._parts is not None else None
        if doc is not None and bool(value) != self._hidden:
            doc.Changed = True
        self._hidden = bool(value)

    def Update(self) -> bool:
        return True

    def _delete(self) -> bool:
        """Удалить компонент из сборки (M03: отмена расстановки). Живой v25: только `IFeature7.Delete`, у IPart7
        метода нет (простое обращение raw.Delete при позднем связывании уже удаляет и отдаёт bool)."""
        if self._parts is not None and self in self._parts.items:
            self._parts.items.remove(self)
        return True

    @property
    def Placement(self) -> FakePlacement3D:
        """Как в КОМПАС: отдаётся объект положения; изменение вступает в силу только после UpdatePlacement."""
        self._pending = self.placement.copy()
        return self._pending

    def UpdatePlacement(self, redraw: bool = True) -> bool:
        if self._pending is not None:
            self.placement = self._pending.copy()
        self.placement_updates += 1
        return False          # как живой v25 (06.12.2026): всегда False, хотя положение применяется

    def DefaultObject(self, object_type: int):
        return ("component-object", self.Name, int(object_type))

    #: Грани компонента для `IFeature7.ModelObjects(o3d_face)`: функция (компонент) -> грани; по умолчанию граней нет.
    fake_faces = None


    @property
    def Mass(self) -> float:
        return float(self.source.Mass) if self.source is not None else 0.0

    @property
    def Parts(self):
        """У вставленной подсборки: её компоненты (как IPart7 подсборки)."""
        parts = getattr(self.source, "Parts", None)
        if parts is None:
            raise AttributeError("Parts")
        return parts

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IFeature7", "Delete"):
            return self._delete()
        if (iface, member) == ("IFeature7", "ModelObjects"):
            return tuple(self.fake_faces(self)) if self.fake_faces is not None else ()
        # Тела вставки в её собственной системе координат (на живом КОМПАС НЕ проверено); у подсборки тел нет.
        if (iface, member) == ("IFeature7", "ResultBodies"):
            if self.source is None or isinstance(self.source, FakeAssembly7):
                raise NotImplementedError("фейк: у вставки подсборки нет ResultBodies")
            box = self.source.bbox_mm
            return None if box is None else FakeBody(box)
        raise NotImplementedError(f"фейк: {iface}.{member}")

    def bbox(self) -> tuple[float, ...] | None:
        box = self.source.bbox_mm if self.source is not None else None
        if box is None:
            return None
        return _transform_box(box, self.placement.origin, self.placement.axes)


class FakeParts7:
    """IParts7: Count, Part(i), AddFromFile(путь, внешний, перерисовать)."""

    def __init__(self, owner: "FakeAssembly7"):
        self.owner = owner
        self.items: list[FakeComponent7] = []

    @property
    def Count(self) -> int:
        return len(self.items)

    def Part(self, index: int) -> FakeComponent7:
        return self.items[index]

    Item = Part

    def AddFromFile(self, path: str, external: bool = True, redraw: bool = True):
        if not Path(str(path)).is_file():
            return None                          # файла нет: компонент не вставлен
        app = self.owner.app
        source = app.saved.get(_key(path)) if app is not None else None
        component = FakeComponent7(str(path), source)
        component._parts = self
        self.items.append(component)
        return component


class FakeMate:
    """Сопряжение: только запоминается (фейк не решает сопряжения и не двигает компоненты)."""

    def __init__(self, constraint_type: int):
        self.ConstraintType = constraint_type
        self.BaseObject1 = self.BaseObject2 = None
        self.ParamValue = 0.0
        self.Fixed = False
        self.Alignment = 2
        self.Valid = True
        self.update_result = True

    def Update(self) -> bool:
        return self.update_result


class FakeMates:
    def __init__(self):
        self.items: list[FakeMate] = []

    @property
    def Count(self) -> int:
        return len(self.items)

    def Add(self, constraint_type: int) -> FakeMate:
        mate = FakeMate(constraint_type)
        self.items.append(mate)
        return mate


class FakeAssembly7:
    """IPart7 верхнего уровня сборки: компоненты, сопряжения, масса (сумма) и габарит (объединение компонентов)."""

    fake_bbox_mm: tuple[float, ...] | None = None   # задать габарит сборки вручную
    bounds_supported = False      # как живой v25 (06.12.2026): у сборки нет ResultBodies («у детали нет тел»)

    def __init__(self, doc: "FakeDocument | None" = None):
        self.doc = doc
        self.Parts = FakeParts7(self)
        self.MateConstraints = FakeMates()
        self.Name, self.Marking = "", ""
        self.Density = 7.856
        self.rebuilds = 0

    @property
    def app(self) -> "FakeApp7 | None":
        return self.doc._app if self.doc is not None else None

    @property
    def Mass(self) -> float:
        return sum(component.Mass for component in self.Parts.items)

    @property
    def bbox_mm(self) -> tuple[float, ...] | None:
        if self.fake_bbox_mm is not None:
            return tuple(self.fake_bbox_mm)
        boxes = [box for box in (c.bbox() for c in self.Parts.items) if box is not None]
        return _union(None, None) if not boxes else tuple(
            f(b[i] for b in boxes) for f, i in ((min, 0), (min, 1), (min, 2), (max, 3), (max, 4), (max, 5)))

    def DefaultObject(self, object_type: int):
        return FakeDefaultObject(object_type)

    def RebuildModel(self, redraw: bool = True) -> bool:
        self.rebuilds += 1
        return True

    def Update(self) -> bool:
        return False

    def SubFeatures(self, *args):
        return ()

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IFeature7", "ResultBodies"):
            if not self.bounds_supported:
                raise NotImplementedError("фейк: у сборки нет ResultBodies")
            box = self.bbox_mm
            return None if box is None else FakeBody(box)
        raise NotImplementedError(f"фейк: {iface}.{member}")


# --- приложение и API5 --------------------------------------------------------------------------------
class _FakeConverter:
    def Convert(self, source: str, target: str, command: int, show_param: bool) -> bool:
        if not Path(source).is_file():
            return False
        Path(target).write_bytes(b"%PDF-1.4\n%fake\n%%EOF\n")
        return True


class FakeApp7:
    """IApplication: только то, что подтверждено на реальном КОМПАСе v24."""

    #: Признак фейка: ядро не включает на нём запрет непроверенных операций сборки (mkga.core.assembly).
    is_fake = True
    #: Типы сопряжений фейка (MateConstraintType). Значения УСЛОВНЫЕ: настоящие печатает tools/probe_assembly_api.py.
    MATE_CONSTANTS = {"mc_Coincidence": 1001, "mc_Parallel": 1002, "mc_Perpendicular": 1003,
                      "mc_Distance": 1004, "mc_Angle": 1005, "mc_Concentric": 1006, "mc_Tangency": 1007}

    def mate_constant(self, name: str) -> int:
        return self.MATE_CONSTANTS[name]

    def __init__(self, version: tuple[int, int, int, int], documents: list[FakeDocument]):
        self._version = version
        self.documents = documents
        self.saved: dict[str, FakePart7] = {}     # путь -> сохранённая деталь (открывается с построением)
        self.Documents = FakeDocuments(documents, self)
        for d in documents:
            d._owner = documents
            d._app = self
        self.active: FakeDocument | None = documents[0] if documents else None
        self.Visible = True

    @property
    def ActiveDocument(self) -> FakeDocument | None:
        return self.active

    def GetSystemVersion(self):
        return (True, *self._version)

    def Converter(self, library: str) -> "_FakeConverter":
        """`IApplication.Converter(путь_к_dll)`: у фейка есть только заглушка PDF (M05)."""
        return _FakeConverter()

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("IPropertyMng", "GetProperties"):
            return tuple(type("FakeProperty", (), {"Id": float(pid), "Name": name})()
                         for pid, name in ((5, "Наименование"), (14, "Тип объекта"), (7, "Примечание")))
        raise NotImplementedError(f"фейк: {iface}.{member}")

    def ApplicationName(self, full_name: bool = True) -> str:
        return f"КОМПАС-3D v{self._version[0]}" if full_name else "KOMPAS-3D"


class _FakeImageExport:
    """API5-экспорт картинки для фейка: заглушки настоящего формата (`api5.FakeApi5`) и поведение КОМПАСа.

    Повторено то, что подтверждено на v25: уже открытый документ скрыто не открывается повторно (`Open`
    возвращает False), скрыто открытый документ виден в `Documents.Count`, пока его не закрыли, а `close`
    вызывается всегда. Формат задаёт поле `format` параметра, а не расширение файла.
    """

    def __init__(self, app: FakeApp7 | None = None):
        self.app = app
        self.api = FakeApi5()
        self.hidden: list[FakeDocument] = []

    # доступ к тому, что запомнили заглушки (для тестов и отладки)
    @property
    def opened(self) -> list[str]:
        return self.api.opened

    @property
    def rendered(self) -> list[Path]:
        return self.api.rendered

    @property
    def params(self) -> list[dict]:
        return self.api.params

    @property
    def closed(self) -> int:
        return self.api.closed

    @property
    def open_result(self) -> bool:
        return self.api.open_result

    @open_result.setter
    def open_result(self, value: bool) -> None:
        self.api.open_result = bool(value)

    @property
    def save_result(self) -> bool:
        return self.api.save_result

    @save_result.setter
    def save_result(self, value: bool) -> None:
        self.api.save_result = bool(value)

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        if (iface, member) == ("KompasObject", "Document3D"):
            return self                    # дальше вызываются члены ksDocument3D уже на этой заглушке
        if (iface, member) == ("ksDocument3D", "Open"):
            path = Path(str(args[0]))
            if self.is_open(path):
                return False            # настоящий КОМПАС: «документ уже открыт»
            opened = self.api._iface_(iface, kind, member, args)
            if opened:
                self.hidden.append(self._hidden_document(path))
            return opened
        if iface == "ksDocument3D" and member in ("close", "Close"):
            self._close_hidden()
            return self.api._iface_(iface, kind, member, args)
        return self.api._iface_(iface, kind, member, args)

    def is_open(self, path: str | Path) -> bool:
        """Открыт ли файл (видимо в Documents или скрыто сейчас)."""
        target = _key(path)
        if any(_key(doc.Path) == target and doc.Path for doc in self._documents()):
            return True
        return any(doc.Path and _key(doc.Path) == target for doc in self.hidden)

    def _documents(self) -> list[FakeDocument]:
        return self.app.documents if self.app is not None else []

    def _hidden_document(self, path: Path) -> FakeDocument:
        doc = FakeDocument(path.name, path)
        doc._hidden = True
        if self.app is not None:
            doc._app = self.app
            saved = _saved_top(self.app, path)
            if saved is not None:
                doc._top = saved
            if isinstance(doc._top, FakeAssembly7) or path.suffix.lower() == ".a3d":
                doc.DocumentType = C.ksDocumentAssembly
            doc._owner = self.app.documents
            self.app.documents.append(doc)
        return doc

    def _close_hidden(self) -> None:
        while self.hidden:
            doc = self.hidden.pop()
            doc.closed_with = 0
            if self.app is not None and doc in self.app.documents:
                self.app.documents.remove(doc)


class _Recorder:
    """Заглушка API5: запоминает вызовы ksMessage и т.п. Остальное не подтверждено, не выдумываем."""

    def __init__(self, study: bool = False, home: bool = False, spds: bool = False,
                 version: tuple[int, int, int, int] = (24, 0, 3, 0),
                 image: _FakeImageExport | None = None) -> None:
        self.messages: list[str] = []
        self._version = version
        self.image = image if image is not None else _FakeImageExport()
        # свойства редакции (на реальном КОМПАСе это свойства API5, не методы)
        self.ksIsStudyVersion = study
        self.ksIsHomeVersion = home
        self.ksIsSpdsVersion = spds

    def ksMessage(self, text: str) -> None:
        self.messages.append(text)

    def ksGetSystemVersion(self, *outs) -> int:
        """Как настоящий метод API5: пишет версию в выходные параметры (.value), возвращает код результата."""
        for out, value in zip(outs, self._version):
            out.value = value
        return 1

    def _iface_(self, iface: str, kind: str, member: str, args: tuple):
        """API5 по номеру члена (mkga.core.api5): у фейка всё уходит в заглушку картинки."""
        return self.image._iface_(iface, kind, member, args)

    # короткий доступ к тому, что сделала заглушка картинки (для тестов ядра и рецепта)
    @property
    def opened(self) -> list[str]:
        return self.image.opened

    @property
    def rendered(self) -> list[Path]:
        return self.image.rendered

    @property
    def params(self) -> list[dict]:
        return self.image.params

    @property
    def closed(self) -> int:
        return self.image.closed

    @property
    def open_result(self) -> bool:
        return self.image.open_result

    @open_result.setter
    def open_result(self, value: bool) -> None:
        self.image.open_result = value

    def is_open(self, path: str | Path) -> bool:
        """Открыт ли файл в фейковом КОМПАСе (для проверок «документ уже открыт»)."""
        return self.image.is_open(path)


def make_fake_kompas(
    version: tuple[int, int, int, int] = (24, 0, 3, 0),
    documents: list[FakeDocument] | None = None,
    study: bool = False,
    home: bool = False,
) -> Kompas:
    docs = list(documents or [])
    app7: Any = FakeApp7(version, docs)
    api7 = type("FakeApi7", (), {"Application": app7})()
    image = _FakeImageExport(app7)
    app7.api5 = image                              # для тестов: k.app7.api5.rendered и т.п.
    return Kompas(api5=_Recorder(study=study, home=home, version=version, image=image), api7=api7, app7=app7)
