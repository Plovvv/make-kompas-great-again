"""Операции A25 для `mkga.core.model3d.Part`: смещённая плоскость, массивы, зеркало, оболочка, кинематическая
операция и операция по сечениям.

Проверено на живом КОМПАСе v25 (22.12.2026) с расчётом объёма: `tests/test_live_features.py`. Имена
интерфейсов и свойств взяты из библиотеки типов API7 v25 (`tools/inspect_api.py`). На других версиях не проверено.

Константы ksObj3dTypeEnum объявлены здесь: `mkga/core/constants.py` генерируется на машине с КОМПАСом,
их ещё нужно добавить в группы `tools/gen_constants.py`.
"""

from __future__ import annotations

import math
from typing import Sequence

from . import com_iface
from . import constants as C
from .kompas import KompasError, com_errors

O3D_PLANE_OFFSET = 14      # o3d_planeOffset
O3D_LINEAR_PATTERN = 35    # o3d_meshCopy (массив по сетке)
O3D_CIRCULAR_PATTERN = 36  # o3d_circularCopy
O3D_MIRROR = 48            # o3d_mirrorOperation
O3D_BOSS_EVOLUTION, O3D_CUT_EVOLUTION = 46, 47   # base = 45 (model3d.O3D_BASE_EVOLUTION)
O3D_BASE_EVOLUTION_ = 45
O3D_BASE_LOFT, O3D_BOSS_LOFT, O3D_CUT_LOFT = 30, 31, 32
_AXIS_CODES = {"OX": C.o3d_axisOX, "OY": C.o3d_axisOY, "OZ": C.o3d_axisOZ}
_PLANE_CODES = {"XOY": C.o3d_planeXOY, "XOZ": C.o3d_planeXOZ, "YOZ": C.o3d_planeYOZ}
_KEEP_ANGLE = 1            # ksEvShiftKeepAngle


def plane_point(plane: str, u: float, v: float, offset: float = 0.0) -> tuple[float, float, float]:
    """Точка эскиза (u, v) в координатах детали (оси эскиза по замеру v25, docs/MODEL3D.md)."""
    if plane == "XOY":
        return (u, v, offset)
    if plane == "XOZ":
        return (u, offset, -v)
    return (-offset, -v, -u)


def _fail(message: str):
    from .model3d import ModelError
    raise ModelError(message)


def _check_built(feature, what: str, built=True) -> None:
    """`Update()` не показатель (docs/MODEL3D.md): смотрим и его, и `Valid`."""
    try:
        valid = bool(getattr(feature, "Valid", True))
    except Exception:          # noqa: BLE001
        valid = True
    if not built or not valid:
        _fail(f"КОМПАС не смог построить: {what}")


class FeatureOps:
    """Методы Part (self.top, self.kompas, self._additive приходят из model3d.Part)."""

    def offset_plane(self, plane: str, offset: float):
        """Плоскость, смещённая от XOY/XOZ/YOZ на `offset` мм вдоль нормали (знак задаёт сторону)."""
        with com_errors("смещённая плоскость"):
            planes = com_iface.get(self.top, "IAuxiliaryGeomContainer", "Planes3D")
            raw = planes.Add(O3D_PLANE_OFFSET)
            raw.BasePlane = self.top.DefaultObject(_PLANE_CODES[plane])
            raw.Offset = abs(float(offset))
            raw.Direction = offset > 0          # True = по нормали базовой плоскости (v25)
            built = raw.Update()
        _check_built(raw, "смещённую плоскость", built)
        return raw

    # --- массивы и зеркало ----------------------------------------------------------------------------
    def _pattern(self, what: str, kind: int, features: Sequence, **values):
        items = list(features)
        if not items:
            _fail(f"{what}: не выбрано ни одной операции")
        with com_errors(what):
            pattern = self.top.FeaturePatterns.Add(kind)
            pattern.InitialObjects = items[0] if len(items) == 1 else items
            for name, value in values.items():
                setattr(pattern, name, value)
            built = pattern.Update()
        _check_built(pattern, what, built)
        return pattern

    def pattern_circular(self, features: Sequence, count: int, *, axis: str = "OZ", angle: float = 360.0):
        """`count` экземпляров (вместе с исходным) вокруг оси детали на угле `angle`.

        Count1 это радиальный ряд, Count2/Step2 угловое направление; угол идёт против часовой стрелки (v25).
        `Step2` это угол от первого экземпляра до ПОСЛЕДНЕГО, а не между соседними (v25, 29.12.2026): при шаге вместо
        него все копии собирались в один сектор.
        """
        if count < 2 or not 0 < angle <= 360:
            _fail("круговой массив: нужно не меньше двух экземпляров и угол от 0 до 360 градусов")
        step = angle / count if angle >= 360 else angle / (count - 1)
        return self._pattern("круговой массив", O3D_CIRCULAR_PATTERN, features,
                             Axis=self.top.DefaultObject(_AXIS_CODES[axis]),
                             Count1=1, Count2=int(count), Step2=float(step * (count - 1)))

    def pattern_linear(self, features: Sequence, axis: str, count: int, step: float, *,
                       axis2: str | None = None, count2: int = 1, step2: float = 0.0):
        """Ряд (или прямоугольная сетка при `axis2`) вдоль осей детали; отрицательный шаг это обратное направление."""
        if count < 1 or count2 < 1 or count * count2 < 2 or not step or (count2 > 1 and not step2):
            _fail("линейный массив: нужно не меньше двух экземпляров и ненулевой шаг")
        values = dict(Axis1=self.top.DefaultObject(_AXIS_CODES[axis]), Count1=int(count), Step1=abs(float(step)),
                      Direction1=step > 0)      # True = по направлению оси (v25)
        if axis2 is not None and count2 > 1:
            values.update(Axis2=self.top.DefaultObject(_AXIS_CODES[axis2]), Count2=int(count2),
                          Step2=abs(float(step2)), Direction2=step2 > 0)
        return self._pattern("линейный массив", O3D_LINEAR_PATTERN, features, **values)

    def mirror(self, features: Sequence, plane: str):
        """Зеркальная копия операций относительно плоскости по умолчанию."""
        return self._pattern("зеркальный массив", O3D_MIRROR, features,
                             Plane=self.top.DefaultObject(_PLANE_CODES[plane]))

    # --- листовой металл -----------------------------------------------------------------------------------
    def sheet_body(self, sketch, thickness: float, radius: float = 0.0):
        """Листовое тело: замкнутый контур эскиза с толщиной `thickness` (по нормали эскиза), радиус сгибов `radius`.

        Живой v25 (23.12.2026): `ISheetMetalContainer` берётся QueryInterface от TopPart (com_iface),
        `SheetMetalBodies.Add()`, затем `Sketch`, `Thickness`, `Radius`; объём равен площади на толщину.
        """
        if thickness <= 0:
            _fail("толщина листа должна быть больше нуля")
        if radius < 0:
            _fail("радиус сгиба не может быть отрицательным")
        if self._additive:
            _fail("листовое тело: оно строится первой операцией детали")
        with com_errors("листовое тело"):
            bodies = com_iface.get(self.top, "ISheetMetalContainer", "SheetMetalBodies")
            body = bodies.Add()
            body.Sketch = sketch.raw
            body.Thickness = float(thickness)
            body.Radius = float(radius)
            built = body.Update()
        _check_built(body, "листовое тело", built)
        self._additive += 1
        self.sheet_thickness = float(thickness)
        self.sheet_base = (getattr(sketch, "plane", "XOY"), float(getattr(sketch, "offset", 0.0)))
        return body

    def sheet_line_bend(self, start, end, fixed, angle: float, radius: float, *, up: bool = True):
        """Сгиб листа по прямой `start`-`end` (команда «Сгиб по линии»), точки в координатах эскиза листа.

        `fixed`: точка листа на той стороне от линии, которая остаётся на месте; другая сторона отгибается на `angle`
        градусов вверх (+Z) или вниз. Длина развёртки не меняется, сгиб начинается от линии в сторону отгибаемой части.
        Живой v25 (26.12.2026): `SheetMetalLineBends.Add()`, `Faces` = грань в плоскости эскиза листа, `Line` = ребро
        эскиза с отрезком; `Direction` True это отгиб вниз, `BendLeftSideFixed` True оставляет сторону справа от
        направления отрезка. Только лист на XOY.
        """
        thickness = getattr(self, "sheet_thickness", None)
        if thickness is None:
            _fail("сгиб по линии: нет листового тела (сначала операция sheet)")
        plane, offset = self.sheet_base
        if plane != "XOY":
            _fail("сгиб по линии пока только для листа с эскизом на XOY")
        if not 0 < angle < 180 or radius <= 0:
            _fail("сгиб по линии: угол от 0 до 180, радиус больше нуля")
        dx, dy = end[0] - start[0], end[1] - start[1]
        side = (fixed[0] - start[0]) * dy - (fixed[1] - start[1]) * dx      # > 0: справа от направления отрезка
        if abs(side) <= 1e-9:
            _fail("сгиб по линии: точка fixed лежит на самой линии, укажите точку на неподвижной стороне")
        with self.sketch("XOY", offset) as sketch:
            sketch.line(start[0], start[1], end[0], end[1])
        before = self.volume_mm3
        with com_errors("сгиб по линии"):
            edges = com_iface.get(sketch.raw, "IFeature7", "ModelObjects", C.o3d_edge)
            line = edges[0] if isinstance(edges, (tuple, list)) else edges
            faces = self.planar_faces_at(2, "min", (0.0, 0.0, offset, 0.0, 0.0, offset))
        if line is None or not faces:
            _fail("сгиб по линии: не найдены отрезок эскиза или грань листа")
        with com_errors("сгиб по линии"):
            bend = com_iface.get(self.top, "ISheetMetalContainer", "SheetMetalLineBends").Add()
            bend.Faces = faces
            bend.Line = line
            bend.Angle = float(angle)
            bend.Radius = float(radius)
            bend.InternalRadius = True
            bend.Direction = not up
            bend.BendLeftSideFixed = side > 0
            built = bend.Update()
        _check_built(bend, "сгиб по линии", built)
        if abs(self.volume_mm3 - before) <= before * 1e-9:
            _fail("КОМПАС не построил сгиб (линия не пересекает лист?)")
        return bend

    def sheet_flange(self, edge, angle: float, length: float, radius: float, *, up: bool = True):
        """Отгиб листа по прямому ребру `edge` (mkga.core.edges.Edge): угол, прямая часть `length`, радиус.

        Живой v25 (23.12.2026): `SheetMetalBends.Add()`, `BendObject` = ребро, `Direction` True это отгиб в сторону
        +Z листа на XOY. Объём прироста: ширина × (толщина × length + угол × ((r+t)² − r²) / 2).
        """
        if edge.kind != "line":
            _fail("отгиб строится по прямому ребру")
        if not 0 < angle <= 180 or length <= 0 or radius < 0:
            _fail("отгиб: угол от 0 до 180, длина больше нуля, радиус не меньше нуля")
        before = self.volume_mm3
        with com_errors("отгиб листа"):
            bend = com_iface.get(self.top, "ISheetMetalContainer", "SheetMetalBends").Add()
            bend.BendObject = edge.raw
            bend.Angle = float(angle)
            bend.Length = float(length)
            bend.Radius = float(radius)
            bend.InternalRadius = True
            bend.Direction = bool(up)
            built = bend.Update()
        _check_built(bend, "отгиб листа", built)
        if self.volume_mm3 <= before * (1 + 1e-9):
            _fail("КОМПАС не построил отгиб (ребро не принадлежит листовому телу?)")
        return bend

    def sheet_unfold(self) -> tuple[float, float]:
        """Записать в модель параметры развёртки (неподвижная грань) и вернуть размер развёртки (длина, ширина), мм.

        Деталь остаётся согнутой (`Unfold=False`): параметры сохраняются в модели. Живой v25 (23.12.2026):
        без неподвижной грани `Unfold=True` габарит не меняет. Грань подбирается перебором плоских граней:
        у настоящей развёртки наименьший размер габарита равен толщине листа; из таких берётся самая длинная.
        """
        from . import inspect3d      # позже: inspect3d сам импортирует model3d, а тот этот модуль
        thickness = getattr(self, "sheet_thickness", None)
        if thickness is None:
            _fail("развёртка: нет листового тела (сначала операция sheet)")
        with com_errors("параметры развёртки"):
            params = com_iface.get(self.top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
            faces = [face for face in self.faces() if face.IsPlanar]
        best = None
        for face in faces:
            try:
                params.UnfoldPlane = face
                params.FixedFaces = [face]
                params.Unfold = True
                bounds = inspect3d.read_bounds(self.top)
            except Exception:      # noqa: BLE001 - эта грань не годится
                continue
            finally:
                try:
                    params.Unfold = False
                except Exception:  # noqa: BLE001
                    pass
            sizes = sorted(float(bounds[i + 3]) - float(bounds[i]) for i in range(3))
            if abs(sizes[0] - thickness) < 1e-3 and (best is None or (sizes[2], sizes[1]) > best[0]):
                best = ((sizes[2], sizes[1]), face)
        if best is None:
            _fail("КОМПАС не развернул деталь ни от одной плоской грани")
        with com_errors("параметры развёртки"):
            params.UnfoldPlane = best[1]
            params.FixedFaces = [best[1]]
            com_iface.call(params, "ISheetMetalBendUnfoldParameters", "UpdateParam")     # записать в модель
        self.flat_size = (round(best[0][0], 3), round(best[0][1], 3))
        return self.flat_size

    # --- оболочка ---------------------------------------------------------------------------------------
    def shell(self, thickness: float, open_faces: Sequence):
        """Оболочка толщиной `thickness` внутрь тела; `open_faces` удаляются (открытая сторона).

        Живой КОМПАС v25 (22.12.2026): dtReverse строит стенку внутрь, dtNormal наружу. Наружная стенка тоже
        может уменьшить объём (тело становится полым), поэтому результат проверяется ещё и по габариту.
        """
        if thickness <= 0:
            _fail("толщина оболочки должна быть больше нуля")
        if self._additive == 0:
            _fail("оболочка: сначала постройте тело")
        faces = list(open_faces)
        if not faces:
            _fail("оболочка: не выбрано ни одной открытой грани")
        from . import inspect3d      # позже: inspect3d сам импортирует model3d, а тот этот модуль
        before = self.volume_mm3
        bounds = inspect3d.read_bounds(self.top)
        with com_errors("оболочка"):
            shell = self.top.Shells.Add()
            shell.Thickness = float(thickness)
            shell.ThinType = C.dtReverse
            shell.DeletedFaces = faces[0] if len(faces) == 1 else faces
            built = shell.Update()
        _check_built(shell, "оболочку", built)
        after = inspect3d.read_bounds(self.top)
        grown = bounds is not None and after is not None and any(
            abs(float(a) - float(b)) > 1e-3 for a, b in zip(after, bounds))
        if grown or self.volume_mm3 >= before * (1 - 1e-9):
            _fail("КОМПАС не смог построить оболочку внутрь тела (толщина больше, чем позволяет деталь?)")
        return shell

    def planar_faces_at(self, axis: int, side: str, bounds: Sequence[float], tol: float = 1e-4) -> list:
        """Плоские грани на краю габарита: нормаль вдоль оси `axis` (0..2), координата max или min."""
        level = bounds[axis + 3] if side == "max" else bounds[axis]
        found = []
        with com_errors("поиск граней"):
            for face in self.faces():
                if not face.IsPlanar:
                    continue
                surface = face.MathSurface
                u = (float(surface.ParamUMin) + float(surface.ParamUMax)) / 2
                v = (float(surface.ParamVMin) + float(surface.ParamVMax)) / 2
                point, normal = com_iface.out_doubles(3), com_iface.out_doubles(3)
                com_iface.invoke_with_outs(surface, "GetPoint", u, v, *point)
                com_iface.invoke_with_outs(surface, "GetNormal", u, v, *normal)
                if abs(abs(float(normal[axis].value)) - 1) <= 1e-6 and abs(float(point[axis].value) - level) <= tol:
                    found.append(face)
        return found

    # --- кинематическая операция и по сечениям -----------------------------------------------------------
    def sweep(self, profile, path, *, cut: bool = False):
        """Эскиз `profile` вдоль траектории эскиза `path` (профиль перпендикулярен началу траектории)."""
        if cut and self._additive == 0:
            _fail("вырезать пока не из чего: сначала постройте тело")
        kind = O3D_CUT_EVOLUTION if cut else (O3D_BASE_EVOLUTION_ if self._additive == 0 else O3D_BOSS_EVOLUTION)
        with com_errors("кинематическая операция"):
            sweep = self.top.Evolutions.Add(kind)
            sweep.Sketch = profile.raw
            sweep.Edges = path.raw
            sweep.SketchShiftType = _KEEP_ANGLE
            built = sweep.Update()
        _check_built(sweep, "кинематическую операцию", built)
        if not cut:
            self._additive += 1
        return sweep

    def loft(self, sketches: Sequence, *, cut: bool = False):
        """Тело по сечениям (эскизы по порядку, на разных плоскостях)."""
        if len(sketches) < 2:
            _fail("по сечениям нужно не меньше двух эскизов")
        if cut and self._additive == 0:
            _fail("вырезать пока не из чего: сначала постройте тело")
        kind = O3D_CUT_LOFT if cut else (O3D_BASE_LOFT if self._additive == 0 else O3D_BOSS_LOFT)
        with com_errors("операция по сечениям"):
            loft = self.top.Lofts.Add(kind)
            loft.Sketchs = [s.raw for s in sketches]
            built = loft.Update()
        _check_built(loft, "операцию по сечениям", built)
        if not cut:
            self._additive += 1
        return loft

    # --- отверстия (из проверенных операций) ---------------------------------------------------------
    def circle_edges_around(self, plane: str, offset: float, centers: Sequence, radius: float,
                            tol: float = 1e-3) -> list:
        """Круговые рёбра радиуса `radius` с центрами в точках эскиза `centers` на плоскости эскиза."""
        axis = {"XOY": 2, "XOZ": 1, "YOZ": 0}[plane]
        points = [plane_point(plane, u, v, offset) for u, v in centers]
        found = []
        for edge in self.edges():
            if edge.kind != "circle" or abs(edge.radius - radius) > tol:
                continue
            if any(abs(edge.start[axis] - p[axis]) <= tol
                   and abs(math.dist(edge.start, p) - radius) <= tol for p in points):
                found.append(edge)
        return found
