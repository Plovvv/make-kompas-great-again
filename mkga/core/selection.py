"""Выделенное в активном документе КОМПАС (A27, M03, M07): что выбрал человек, словами и числами.

Только чтение. Факты v25.0.5.0 (проба 10.12.2026, docs/MODEL3D.md, раздел «Выделение»):

- менеджер выделения: `IKompasDocument3D.SelectionManager` (у чертежа `IKompasDocument2D1.SelectionManager`);
  `SelectedObjects` отдаёт кортеж при нескольких объектах, один объект или None;
- тип объекта: `ModelObjectType` (грань 6, ребро 7, плоскости 1-3, оси 71-73 и т. п.); `obj.Part` это IPart7
  владельца: у грани компонента сборки это сам компонент (`Reference` совпадает, `FileName` путь к детали);
- геометрия грани компонента читается в СИСТЕМЕ КООРДИНАТ ДЕТАЛИ: для координат сборки её надо перенести
  положением компонента (начало и оси `Placement`), что здесь и делается;
- ось цилиндрической грани напрямую не отдаётся: направление = векторное произведение нормалей в двух точках,
  центр = точка − r·нормаль. Точку и нормаль брать у `MathSurface` (одни параметры, нормаль цилиндра всегда
  радиально наружу); `face.GetPoint` берёт параметры грани, `face.GetNormal` смотрит по материалу (у отверстия к
  оси): вместе они дают сдвинутую ось. Отверстие: `NormalOrientation` False.
"""

from __future__ import annotations

import math
from typing import Any

from . import com_iface
from . import constants as C
from .kompas import Kompas, com_errors

FACE, EDGE = C.o3d_face, C.o3d_edge
_PLANES = {C.o3d_planeXOY: "XOY", C.o3d_planeXOZ: "XOZ", C.o3d_planeYOZ: "YOZ"}
_AXES = {C.o3d_axisOX: "OX", C.o3d_axisOY: "OY", C.o3d_axisOZ: "OZ"}


def _vec(obj, name: str, *args) -> tuple[float, float, float]:
    outs = com_iface.out_doubles(3)
    com_iface.invoke_with_outs(obj, name, *args, *outs)
    return tuple(round(float(o.value), 9) for o in outs)  # type: ignore[return-value]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return None if n < 1e-12 else tuple(round(c / n, 9) for c in v)


class _Frame:
    """Перенос из системы координат детали-компонента в систему сборки (начало + оси Placement).

    Компонент может лежать в подсборке (живой v25, 18.12.2026: петля в подсборке, повёрнутой на 180°): положение
    `Placement` у него внутри подсборки, поэтому положения складываются по цепочке `Parent` до верхней сборки
    `top` (или пока у родителя есть положение)."""

    _IDENT = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    def __init__(self, part, top=None) -> None:
        self.origin, self.axes = (0.0, 0.0, 0.0), self._IDENT
        top_ref = getattr(top, "Reference", None) if top is not None else None
        node, depth = part, 0
        while node is not None and depth < 16:
            if depth and top is not None and (node is top or (top_ref is not None
                                                                and getattr(node, "Reference", None) == top_ref)):
                break
            local = self._read(node)
            if local is None:
                break
            o, ax = local
            # сначала своё положение, потом положение родителя: world = parent ∘ self
            self.origin = tuple(o[i] + sum(ax[k][i] * self.origin[k] for k in range(3)) for i in range(3))
            self.axes = tuple(tuple(sum(ax[k][i] * a[k] for k in range(3)) for i in range(3)) for a in self.axes)
            try:
                node = getattr(node, "Parent", None)
            except Exception:  # noqa: BLE001 - родитель не читается: дальше не идём
                node = None
            depth += 1

    @staticmethod
    def _read(node):
        placement = getattr(node, "Placement", None)
        if placement is None:
            return None
        try:
            origin = _vec(placement, "GetOrigin")
            axes = tuple(_vec(placement, "GetVector", axis) for axis in (C.o3d_axisOX, C.o3d_axisOY, C.o3d_axisOZ))
        except Exception:     # noqa: BLE001 - у самой детали (не компонента) положения нет
            return None
        return origin, axes

    def point(self, p):
        return tuple(round(self.origin[i] + sum(self.axes[k][i] * p[k] for k in range(3)), 6) for i in range(3))

    def vector(self, v):
        return tuple(round(sum(self.axes[k][i] * v[k] for k in range(3)), 9) for i in range(3))


def _face(face, frame: _Frame) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": "face", "area_mm2": round(float(face.GetArea(C.ksLUnMM)), 6)}
    surface = face.MathSurface
    u0, u1 = float(surface.ParamUMin), float(surface.ParamUMax)
    v0, v1 = float(surface.ParamVMin), float(surface.ParamVMax)
    um, vm = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    # face.GetPoint берёт параметры ГРАНИ (обрезает до края), face.GetNormal параметры поверхности и смотрит
    # по материалу; у surface обе согласованы, нормаль цилиндра всегда радиально наружу (живой v25, 10.12.2026).
    point = _vec(surface, "GetPoint", um, vm)
    if face.IsPlanar:
        out.update(surface="plane", point=frame.point(point), normal=frame.vector(_vec(face, "GetNormal", um, vm)))
    elif face.IsCylinder:
        r = float(face.Radius)
        inward = not bool(face.NormalOrientation)            # отверстие: материал снаружи
        center, axis = _cylinder_axis(surface, (u0, u1), (v0, v1), point, r)
        out.update(surface="cylinder", radius=round(r, 9), hole=inward, axis_point=frame.point(center),
                   axis_dir=frame.vector(axis))
    elif _is_cone(face):
        rev = _revolution(surface, (u0, u1), (v0, v1))
        if rev is None:
            out.update(surface="other", point=frame.point(point), normal=frame.vector(_vec(surface, "GetNormal", um, vm)))
        else:
            axis_point, axis_dir, rings = rev
            out.update(surface="cone", axis_point=frame.point(axis_point), axis_dir=frame.vector(axis_dir),
                       rings=rings)
    else:
        out.update(surface="other", point=frame.point(point), normal=frame.vector(_vec(surface, "GetNormal", um, vm)))
    return out


def _cylinder_axis(surface, u_range, v_range, point, r):
    """Ось цилиндра без расчёта на знак нормали и на то, какой параметр угловой (живой v25, 18.12.2026: у
    отверстия, сделанного вращением, нормаль смотрит к оси; у других граней угловым может быть v).

    Берутся нормали в трёх точках одной окружности (по тому параметру, вдоль которого нормаль поворачивается):
    ось перпендикулярна их разностям, центр это пересечение линий нормалей."""
    (u0, u1), (v0, v1) = u_range, v_range
    um, vm = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    for angular_u in (True, False):
        def at(f):
            uv = (u0 + (u1 - u0) * f, vm) if angular_u else (um, v0 + (v1 - v0) * f)
            return _vec(surface, "GetPoint", *uv), _vec(surface, "GetNormal", *uv)
        (p1, n1), (p2, n2), (_p3, n3) = at(0.2), at(0.5), at(0.8)
        axis = _unit(_cross(tuple(n1[i] - n2[i] for i in range(3)), tuple(n1[i] - n3[i] for i in range(3))))
        if axis is None:
            axis = _unit(_cross(n1, n2))
        if axis is None:
            continue
        w = tuple(p1[i] - p2[i] for i in range(3))
        a, b, c = _dot(n1, n1), _dot(n1, n2), _dot(n2, n2)
        d, e = _dot(n1, w), _dot(n2, w)
        den = a * c - b * b
        if abs(den) < 1e-12:
            continue
        s_ = (b * e - c * d) / den
        return tuple(round(p1[i] + s_ * n1[i], 9) for i in range(3)), axis
    normal = _vec(surface, "GetNormal", um, vm)       # запасной путь: нормаль наружу
    return tuple(point[i] - r * normal[i] for i in range(3)), (0.0, 0.0, 1.0)


def _is_cone(face) -> bool:
    try:
        return bool(face.IsCone)
    except Exception:          # noqa: BLE001 - у грани нет признака конуса
        return False


def _revolution(surface, u_range, v_range):
    """Ось конуса (поверхности вращения) и два «кольца» (t, r): t по оси от `axis_point`, r радиус (зенковка, 18.12.2026).

    Нормали поверхности вращения на одной окружности одинаково наклонены к оси, поэтому ось перпендикулярна их
    разностям; линия нормали проходит через ось. Какой из параметров угловой, заранее не известно: пробуются оба.
    Всё в координатах детали (поверхность), перенос в сборку делает вызывающий."""
    def sample(angular_first: bool, level: float, frac: float):
        a0, a1 = u_range if angular_first else v_range
        b0, b1 = v_range if angular_first else u_range
        a, b = a0 + (a1 - a0) * frac, b0 + (b1 - b0) * level
        uv = (a, b) if angular_first else (b, a)
        return _vec(surface, "GetPoint", *uv), _vec(surface, "GetNormal", *uv)

    for angular_first in (True, False):
        try:
            ring = [sample(angular_first, 0.5, f) for f in (0.1, 0.4, 0.7)]
        except Exception:      # noqa: BLE001
            return None
        (p1, n1), (p2, n2), (_p3, n3) = ring
        axis = _unit(_cross(tuple(n1[i] - n2[i] for i in range(3)), tuple(n1[i] - n3[i] for i in range(3))))
        if axis is None:
            continue
        # точка оси: ближайшая точка линии нормали p1 + s·n1 к линии p2 + t·n2
        w = tuple(p1[i] - p2[i] for i in range(3))
        a, b, c = _dot(n1, n1), _dot(n1, n2), _dot(n2, n2)
        d, e = _dot(n1, w), _dot(n2, w)
        den = a * c - b * b
        if abs(den) < 1e-12:
            continue
        s_ = (b * e - c * d) / den
        center = tuple(p1[i] + s_ * n1[i] for i in range(3))
        rings = []
        for level in (0.2, 0.8):
            p, _n = sample(angular_first, level, 0.25)
            rel = tuple(p[i] - center[i] for i in range(3))
            t = _dot(rel, axis)
            r = math.sqrt(max(0.0, _dot(rel, rel) - t * t))
            rings.append((round(t, 9), round(r, 9)))
        return center, axis, rings
    return None


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _edge(edge, frame: _Frame) -> dict[str, Any]:
    kind = "circle" if edge.IsCircle else "line" if edge.IsStraight else "arc" if edge.IsArc else "other"
    out: dict[str, Any] = {"kind": "edge", "curve": kind, "length_mm": round(float(edge.GetLength(C.ksLUnMM)), 6),
                           "start": frame.point(_vec(edge, "GetPoint", True)),
                           "end": frame.point(_vec(edge, "GetPoint", False))}
    if kind in ("circle", "arc"):
        curve = edge.MathCurve
        out["radius"] = round(float(curve.Radius), 9)
        if kind == "circle":
            out.update(_circle_axis(curve, frame))
    return out


def _circle_axis(curve, frame: _Frame) -> dict[str, Any]:
    """Ось ребра-окружности (соосность по ребру, замечание владельца 16.12.2026): три точки кривой.

    `MathCurve.GetPoint(t)` даёт точку в координатах ДЕТАЛИ (живой v25, 16.12.2026: (11.3, 5, 0) при
    координатах сборки (111.3, 55, 0)), поэтому центр и ось переносятся положением компонента. Центр = середина
    точек при t и t + полпериода, ось = векторное произведение радиусов в t и t + четверть периода."""
    try:
        t0, t1 = float(curve.ParamMin), float(curve.ParamMax)
        p0 = _vec(curve, "GetPoint", t0)
        p1 = _vec(curve, "GetPoint", t0 + (t1 - t0) / 4.0)
        p2 = _vec(curve, "GetPoint", t0 + (t1 - t0) / 2.0)
    except Exception:          # noqa: BLE001 - ось не прочиталась: ребро просто описывается без неё
        return {}
    center = tuple((p0[i] + p2[i]) / 2.0 for i in range(3))
    axis = _unit(_cross(tuple(p0[i] - center[i] for i in range(3)), tuple(p1[i] - center[i] for i in range(3))))
    if axis is None:
        return {}
    return {"axis_point": frame.point(center), "axis_dir": frame.vector(axis)}


def describe(obj, top=None) -> dict[str, Any]:
    """Один выделенный объект: вид, геометрия в системе координат документа и компонент-владелец."""
    code = int(getattr(obj, "ModelObjectType", -1))
    part = getattr(obj, "Part", None)
    in_component = part is not None and top is not None and getattr(part, "Reference", None) != getattr(top, "Reference", None)
    frame = _Frame(part, top) if in_component else _Frame(None)
    if code == FACE:
        out = _face(obj, frame)
    elif code == EDGE:
        out = _edge(obj, frame)
    elif code in _PLANES:
        out = {"kind": "plane", "name": _PLANES[code]}
    elif code in _AXES:
        out = {"kind": "axis", "name": _AXES[code]}
    else:
        out = {"kind": "other", "model_object_type": code, "type": int(getattr(obj, "Type", -1))}
    if in_component:
        out["component"] = {"name": str(getattr(part, "Name", "")), "file": str(getattr(part, "FileName", ""))}
    return out


def selected_raw(doc) -> list:
    """Объекты, выделенные в документе (3D: деталь или сборка)."""
    with com_errors("чтение выделения"):
        manager = com_iface.get(doc, "IKompasDocument3D", "SelectionManager")
        raw = manager.SelectedObjects
    if raw is None:
        return []
    if isinstance(raw, (tuple, list)):
        return [o for o in raw if o is not None]
    return [raw]


def read_selection(kompas: Kompas, doc=None) -> list[dict[str, Any]]:
    """Описание выделенного в активном 3D-документе (или в `doc`). Пустой список: ничего не выделено."""
    with com_errors("активный документ"):
        doc = doc if doc is not None else kompas.app7.ActiveDocument
        if doc is None:
            return []
        top = doc.TopPart
    return [describe(obj, top) for obj in selected_raw(doc)]


def summary(items: list[dict[str, Any]]) -> str:
    """«Выделено: 2 грани, 1 ребро» для строки над запросом."""
    if not items:
        return "Ничего не выделено"
    words = {"face": ("грань", "грани", "граней"), "edge": ("ребро", "ребра", "рёбер"),
             "plane": ("плоскость", "плоскости", "плоскостей"), "axis": ("ось", "оси", "осей"),
             "other": ("объект", "объекта", "объектов")}
    counts: dict[str, int] = {}
    for item in items:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    parts = []
    for kind, n in counts.items():
        one, few, many = words.get(kind, words["other"])
        form = one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many
        parts.append(f"{n} {form}")
    return "Выделено: " + ", ".join(parts)
