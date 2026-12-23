"""Постановка детали в отверстие открытой сборки (M03, шаг 1: ядро без окна).

Деталь каталога построена по правилу форм: ось OY, верх в плоскости XOZ (y = 0), тело ниже. Её ставят так:
ось OY компонента на оси отверстия, ось Y смотрит по нормали опорной плоскости наружу (тело уходит в материал),
плоскость XOZ компонента на `seat_mm` над опорной плоскостью (`seat_mm` это расстояние от верха детали до её
опорной грани: высота головки винта, толщина шайбы).

Порядок (живой v25, 10.12.2026, docs/MODEL3D.md «Выделение» и «Сборки»):
1. геометрия отверстия и плоскости читается `selection.describe` в координатах сборки (у грани компонента
   координаты детали переносятся положением компонента);
2. компонент вставляется (`Parts.AddFromFile`), сразу получает рассчитанное положение (`assembly._place`: начало и
   оси, проверка чтением обратно);
3. по желанию добавляются сопряжения: соосность оси OY компонента с гранью отверстия (или его круглым ребром:
   КОМПАС принимает ребро-окружность в соосности, живой v25 16.12.2026) и расстояние от опорной
   грани до XOZ компонента. Сопряжения держат деталь при перестроении; КОМПАС не сообщает об их ошибке
   (Update и Valid всегда True), поэтому после перестроения положение сверяется ещё раз.

Винт с потайной головкой (`countersunk`, замечание владельца 18.12.2026): начало детали это верх головки, конус
90° ниже. Если у отверстия есть соосная зенковка 90° (коническая грань той же детали или выделенная сама), винт
ставится так, чтобы конус головки лёг на конус зенковки (касание по конусу), и держится сопряжением «совпадение»
этих конических граней (mc_Coincidence, Alignment 0) вместо «на расстоянии»: mc_Tangency конусов КОМПАС v25 считает
недействительным (Valid False) и винт не держит (живой v25, 18.12.2026). Без зенковки верх головки касается плоскости на `seat_mm`, как раньше.

Файлы и документы пользователя этот модуль не сохраняет: сохранение сборки делает вызывающий через сессию.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from . import com_iface
from . import constants as C
from . import selection
from .kompas import KompasError, com_errors

TOL_MM = 1e-4
#: В пазу КОМПАС держит винт по двум расстояниям с остаточной ошибкой до 0,00018 мм поперёк паза
SLOT_TOL_MM = 1e-3


class FastenError(KompasError):
    """Выделение не подходит или КОМПАС поставил деталь не туда (текст понятен человеку)."""


@dataclass(frozen=True)
class Seat:
    """Куда ставить: точка на опорной плоскости на оси отверстия и нормаль плоскости наружу (координаты сборки)."""

    point: tuple[float, float, float]
    normal: tuple[float, float, float]
    radius: float


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _unit(v) -> tuple[float, float, float]:
    n = math.sqrt(_dot(v, v))
    if n < 1e-12:
        raise FastenError("нулевой вектор")
    return tuple(c / n for c in v)  # type: ignore[return-value]


def is_hole(item: Mapping[str, Any]) -> bool:
    """Отверстие задано цилиндрической гранью, конической гранью зенковки или круглым ребром (кромкой) с осью."""
    if item.get("surface") in ("cylinder", "cone"):
        return True
    return item.get("kind") == "edge" and item.get("curve") == "circle" and "axis_point" in item


def same_axis(a: Mapping[str, Any], b: Mapping[str, Any], tol_mm: float = 0.01) -> bool:
    """Две выделенные грани (или ребра) одного отверстия: оси совпадают (например стенка и зенковка)."""
    if "axis_point" not in a or "axis_point" not in b:
        return False
    da, db = _unit(a["axis_dir"]), _unit(b["axis_dir"])
    if abs(abs(_dot(da, db)) - 1.0) > 1e-6:
        return False
    rel = tuple(b["axis_point"][i] - a["axis_point"][i] for i in range(3))
    along = _dot(rel, da)
    return math.sqrt(max(0.0, _dot(rel, rel) - along * along)) <= tol_mm


def slot_from(wall_a: Mapping[str, Any], wall_b: Mapping[str, Any]) -> dict[str, Any]:
    """Паз из описаний двух скруглённых стенок (цилиндры с параллельными осями и равными радиусами).

    Возвращает «отверстие» по оси посередине между стенками: `axis_point`, `axis_dir`, `radius` и `slot_half`
    (половина расстояния между осями скруглений). Круглые рёбра сюда не годятся: у них нет оси."""
    for w in (wall_a, wall_b):
        if w.get("surface") != "cylinder" or "axis_point" not in w:
            raise FastenError("паз задают две скруглённые стенки (цилиндрические грани), рёбра для паза не годятся")
    da, db = _unit(wall_a["axis_dir"]), _unit(wall_b["axis_dir"])
    if abs(abs(_dot(da, db)) - 1.0) > 1e-6:
        raise FastenError("оси скруглений не параллельны: это не паз")
    ra, rb = float(wall_a.get("radius", 0.0)), float(wall_b.get("radius", 0.0))
    if abs(ra - rb) > 0.01:
        raise FastenError(f"радиусы скруглений разные ({ra:g} и {rb:g} мм): это не паз")
    a, b = wall_a["axis_point"], wall_b["axis_point"]
    rel = tuple(b[i] - a[i] for i in range(3))
    along = _dot(rel, da)
    across = tuple(rel[i] - along * da[i] for i in range(3))
    dist = math.sqrt(_dot(across, across))
    if dist < 0.01:
        raise FastenError("две стенки на одной оси: это одно отверстие, а не паз")
    mid = tuple(round(a[i] + across[i] / 2.0, 9) for i in range(3))
    return {"kind": "face", "surface": "cylinder", "axis_point": mid, "axis_dir": da, "radius": ra,
            "slot_half": round(dist / 2.0, 9)}


def seat_from(hole: Mapping[str, Any], plane: Mapping[str, Any]) -> Seat:
    """Посадочное место из описаний `selection.describe`: цилиндрическая грань (или ребро-окружность) и плоскость."""
    if not is_hole(hole):
        raise FastenError("первым нужна цилиндрическая или коническая грань отверстия или его круглое ребро")
    if plane.get("surface") != "plane":
        raise FastenError("вторым нужна плоская опорная грань")
    a, d = hole["axis_point"], _unit(hole["axis_dir"])
    p, n = plane["point"], _unit(plane["normal"])
    cos = _dot(n, d)
    if abs(cos) < 1.0 - 1e-6:
        raise FastenError(f"ось отверстия не перпендикулярна плоскости (cos = {cos:.4f})")
    t = _dot(n, tuple(p[i] - a[i] for i in range(3))) / cos
    point = tuple(round(a[i] + t * d[i], 9) for i in range(3))
    return Seat(point, n, float(hole.get("radius", 0.0)))  # type: ignore[arg-type]


def order_planes(a: Mapping[str, Any], b: Mapping[str, Any], swap: bool = False) -> tuple[int, float]:
    """Две опорные грани пакета (описания `selection.describe`): (номер верхней, толщина пакета, мм).

    Грани должны быть параллельны и смотреть наружу в разные стороны (пластина между ними). Верхней считается
    грань с нормалью вдоль +Y сборки КОМПАС; если нормали не вдоль Y, то первая из выделенных. `swap` меняет
    верх и низ местами."""
    for d in (a, b):
        if d.get("surface") != "plane":
            raise FastenError("верхняя и нижняя грани должны быть плоскими")
    na, nb = _unit(a["normal"]), _unit(b["normal"])
    if _dot(na, nb) > -1.0 + 1e-6:
        raise FastenError("верхняя и нижняя грани должны быть параллельны и смотреть в разные стороны "
                          "(грани одной пластины или пакета)")
    pa, pb = a["point"], b["point"]
    dist = _dot(tuple(pa[i] - pb[i] for i in range(3)), na)
    if dist < 1e-6:
        raise FastenError("грани смотрят друг на друга или совпадают: между ними нет материала")
    upper = (0 if na[1] > 0 else 1) if abs(na[1]) > 0.5 else 0
    return (1 - upper if swap else upper), round(dist, 9)


def seat_from_selection(items: Sequence[Mapping[str, Any]]) -> Seat:
    """Из выделенного человеком: одна цилиндрическая грань и одна плоская (в любом порядке)."""
    holes = [i for i in items if is_hole(i)]
    planes = [i for i in items if i.get("surface") == "plane"]
    if len(holes) != 1 or len(planes) != 1:
        raise FastenError("выделите одну цилиндрическую грань (или круглое ребро) отверстия и одну плоскую опорную грань")
    return seat_from(holes[0], planes[0])


#: Допуски поиска зенковки: соосность (мм и косинус) и угол конуса 90° (наклон образующей dr/dh = 1).
_COAX_MM, _COAX_COS, _SLOPE_TOL = 0.01, 1e-6, 0.02


def countersink_height(seat: Seat, cone: Mapping[str, Any], head: Mapping[str, float]) -> float | None:
    """Где встанет верх потайной головки над плоскостью, если конус головки лёг на конус зенковки, мм.

    `cone` это описание `selection.describe` конической грани (ось и два кольца (t, r)), `head` размеры головки
    dk, k, d (конус 90°: dk/2 на высоте rim = k − (dk − d)/2 под верхом). None: грань не соосна отверстию, угол
    не 90° или конус раскрывается не к плоскости (это не зенковка)."""
    if cone.get("surface") != "cone" or "rings" not in cone:
        return None
    a, d = cone["axis_point"], _unit(cone["axis_dir"])
    n = seat.normal
    if abs(abs(_dot(d, n)) - 1.0) > _COAX_COS:
        return None
    rel = tuple(seat.point[i] - a[i] for i in range(3))
    along = _dot(rel, d)
    off = math.sqrt(max(0.0, _dot(rel, rel) - along * along))
    if off > _COAX_MM:
        return None
    sign = 1.0 if _dot(d, n) > 0 else -1.0
    (t1, r1), (t2, r2) = cone["rings"][:2]
    h1, h2 = sign * (t1 - along), sign * (t2 - along)    # высота колец над плоскостью по её нормали
    if abs(h2 - h1) < 1e-9:
        return None
    slope = (r2 - r1) / (h2 - h1)
    if abs(slope - 1.0) > _SLOPE_TOL:                    # не 90° или раскрывается внутрь материала
        return None
    rc = r1 - h1                                         # радиус зенковки на уровне плоскости
    dk, k, dd = float(head["dk"]), float(head["k"]), float(head["d"])
    rim = k - (dk - dd) / 2.0
    return round(dk / 2.0 + rim - rc, 9)


def placement_for(seat: Seat, seat_mm: float) -> tuple[tuple[float, float, float], tuple]:
    """Начало и матрица (столбцы: оси X, Y, Z компонента в координатах сборки) для детали в этом месте."""
    y = seat.normal
    ref = (1.0, 0.0, 0.0) if abs(y[0]) < 0.9 else (0.0, 0.0, 1.0)
    z = _unit((ref[1] * y[2] - ref[2] * y[1], ref[2] * y[0] - ref[0] * y[2], ref[0] * y[1] - ref[1] * y[0]))
    x = _unit((y[1] * z[2] - y[2] * z[1], y[2] * z[0] - y[0] * z[2], y[0] * z[1] - y[1] * z[0]))
    clean = lambda v: tuple(0.0 if abs(c) < 1e-12 else round(c, 12) for c in v)  # noqa: E731
    x, y, z = clean(x), clean(y), clean(z)
    matrix = tuple(tuple((x, y, z)[col][row] for col in range(3)) for row in range(3))
    origin = tuple(round(seat.point[i] + seat_mm * y[i], 9) for i in range(3))
    return origin, matrix  # type: ignore[return-value]


def _check_position(raw, origin, axis_y, where: str, tol: float = TOL_MM) -> None:
    from .assembly import _axes, _origin
    got = _origin(raw)
    if max(abs(a - b) for a, b in zip(got, origin)) > tol:
        raise FastenError(f"{where}: деталь встала в {got}, а должна в {tuple(origin)}")
    y = _axes(raw)[1]
    if max(abs(a - b) for a, b in zip(y, axis_y)) > 1e-6:
        raise FastenError(f"{where}: ось детали {y} вместо {tuple(axis_y)} (деталь перевёрнута)")


def _faces(owner) -> list:
    """Грани детали или компонента (IFeature7.ModelObjects); пусто, если не читаются."""
    if owner is None:
        return []
    try:
        raw = com_iface.get(owner, "IFeature7", "ModelObjects", C.o3d_face)
    except Exception:          # noqa: BLE001 - у владельца нет граней (сама сборка и т. п.)
        return []
    if raw is None:
        return []
    return list(raw) if isinstance(raw, (tuple, list)) else [raw]


def _is_cone(face) -> bool:
    try:
        return bool(face.IsCone)
    except Exception:          # noqa: BLE001
        return False


def find_countersink(top, seat: Seat, hole_raw, hole_desc, plane_raw, head, seat_mm: float):
    """Коническая грань зенковки отверстия и высота верха головки над плоскостью; (None, None), если её нет.

    Смотрится выделенная грань (если человек выделил саму зенковку) и конические грани детали отверстия и детали
    плоскости. Зенковка подходит, если головка в ней встанет не дальше высоты головки k от места по набору."""
    candidates: list = []
    if hole_desc.get("surface") == "cone":
        candidates.append(hole_raw)
    seen = set()
    for owner in (getattr(hole_raw, "Part", None), getattr(plane_raw, "Part", None)):
        key = getattr(owner, "Reference", id(owner))
        if owner is None or key in seen:
            continue
        seen.add(key)
        candidates.extend(f for f in _faces(owner) if _is_cone(f))
    best = None
    for face in candidates:
        try:
            h = countersink_height(seat, selection.describe(face, top), head)
        except Exception:      # noqa: BLE001 - грань не читается: не зенковка
            continue
        if h is None or abs(h - seat_mm) > float(head["k"]) + 1e-9:
            continue
        if best is None or abs(h - seat_mm) < abs(best[1] - seat_mm):
            best = (face, h)
    return best if best is not None else (None, None)


def _head_cone(raw):
    """Коническая грань головки потайного винта в компоненте: самая большая коническая (фаска конца меньше)."""
    cones = [f for f in _faces(raw) if _is_cone(f)]
    if not cones:
        return None
    return max(cones, key=lambda f: float(f.GetArea(C.ksLUnMM)))


def place_in_hole(kompas, doc, part_path, hole_raw, plane_raw, seat_mm: float = 0.0, *,
                  mates: bool = True, rebuild: bool = True, countersunk: Mapping[str, float] | None = None,
                  flip: bool = False):
    """Вставить деталь из `part_path` в открытую сборку `doc` в отверстие `hole_raw` к плоскости `plane_raw`.

    `hole_raw`, `plane_raw`: грани КОМПАС (например из `selection.selected_raw(doc)`). `countersunk`: размеры
    потайной головки (dk, k, d), если деталь это потайной винт: тогда она садится в зенковку касанием конусов.
    `flip`: ось OY детали против нормали плоскости (самоконтрящаяся гайка под стенкой), начало всё так же на
    `seat_mm` над плоскостью.
    Возвращает вставленный компонент (IPart7). Документ не сохраняется."""
    from .assembly import _mate_constant, _place, _rebuild
    with com_errors("сборка"):
        top = doc.TopPart
    slot = isinstance(hole_raw, (tuple, list))
    if slot:
        if len(hole_raw) != 2:
            raise FastenError("паз задают ровно две скруглённые стенки")
        hole_desc = slot_from(selection.describe(hole_raw[0], top), selection.describe(hole_raw[1], top))
    else:
        hole_desc = selection.describe(hole_raw, top)
    seat = seat_from(hole_desc, selection.describe(plane_raw, top))
    sink = None
    if countersunk is not None and not slot:      # в пазу потайной винт садится верхом на плоскость
        with com_errors("поиск зенковки"):
            sink, h = find_countersink(top, seat, hole_raw, hole_desc, plane_raw, countersunk, float(seat_mm))
        if sink is not None:
            seat_mm = h
    if flip:
        flipped = Seat(seat.point, tuple(-c for c in seat.normal), seat.radius)  # type: ignore[arg-type]
        origin, matrix = placement_for(flipped, -float(seat_mm))
        axis_y = flipped.normal
    else:
        origin, matrix = placement_for(seat, float(seat_mm))
        axis_y = seat.normal
    where = f"деталь {getattr(part_path, 'name', part_path)}"
    with com_errors(f"{where}: вставка"):
        raw = top.Parts.AddFromFile(str(part_path), True, False)
    if raw is None:
        raise FastenError(f"{where}: КОМПАС не вставил файл")
    try:
        return _fit(kompas, top, raw, hole_raw, plane_raw, sink, axis_y, origin, matrix, float(seat_mm), mates,
                    rebuild, where, slot=(float(hole_desc["slot_half"]), float(hole_desc["radius"])) if slot else None)
    except BaseException:
        try:                     # не оставлять в сборке деталь, поставленную не туда (18.12.2026)
            com_iface.call(raw, "IFeature7", "Delete")
        except Exception:        # noqa: BLE001 - удалить не удалось: исходная ошибка важнее
            pass
        raise


def _fit(kompas, top, raw, hole_raw, plane_raw, sink, axis_y, origin, matrix, seat_mm, mates, rebuild, where,
         slot=None):
    """Положение, сопряжения, перестроение и проверка вставленного компонента (см. `place_in_hole`)."""
    from .assembly import _mate_constant, _place, _rebuild
    _place(raw, origin, matrix, where)
    if mates:
        with com_errors(f"{where}: сопряжения"):
            if slot is not None:
                # Паз: ось винта на расстоянии a + r от каждой стенки (КОМПАС мерит от поверхности, не от оси
                # скругления), Alignment не трогать: с 1 второе сопряжение недействительно (живой v25, 18.12.2026)
                half, radius = slot
                for wall in hole_raw:
                    dm = top.MateConstraints.Add(_mate_constant(kompas, "mc_Distance"))
                    dm.BaseObject1, dm.BaseObject2 = wall, raw.DefaultObject(C.o3d_axisOY)
                    dm.ParamValue = half + radius
                    dm.Update()
                    if not getattr(dm, "Valid", True):
                        raise FastenError(f"{where}: КОМПАС не принял сопряжение со стенкой паза")
            else:
                coax = top.MateConstraints.Add(_mate_constant(kompas, "mc_Concentric"))
                coax.BaseObject1, coax.BaseObject2 = hole_raw, raw.DefaultObject(C.o3d_axisOY)
                coax.Update()
        head = _head_cone(raw) if sink is not None else None
        held = False
        if head is not None:
            # «Касание» конусов КОМПАС v25 принимает (Update True), но оно недействительно (Valid False) и винт
            # не держит; держит «совпадение» конических граней с Alignment 0 (живой v25, 18.12.2026,
            # tools/probe_csk_mates.py; Alignment 1 уводит винт на -12,6 мм)
            with com_errors(f"{where}: посадка в зенковку"):
                fit = top.MateConstraints.Add(_mate_constant(kompas, "mc_Coincidence"))
                fit.BaseObject1, fit.BaseObject2 = sink, head
                fit.Alignment = 0
                fit.Update()
                held = bool(getattr(fit, "Valid", True))
                if not held:
                    com_iface.call(fit, "IFeature7", "Delete")
        if not held:
            with com_errors(f"{where}: сопряжения"):
                dist = top.MateConstraints.Add(_mate_constant(kompas, "mc_Distance"))
                # КОМПАС кладёт BaseObject2 на +value по нормали BaseObject1 (живой v25, 10.12.2026)
                dist.BaseObject1, dist.BaseObject2 = plane_raw, raw.DefaultObject(C.o3d_planeXOZ)
                dist.ParamValue = float(seat_mm)
                dist.Update()
    if rebuild:
        _rebuild(top)
    _check_position(raw, origin, axis_y, where, tol=SLOT_TOL_MM if slot is not None else TOL_MM)
    return raw
