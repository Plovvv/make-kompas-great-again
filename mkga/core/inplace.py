"""Деталь «по месту» в открытой сборке (A28): вставить файл детали и сопрячь её с выделенными гранями.

Агент читает выделенное (`selection`, инструмент `kompas_selection`), строит рецепт новой детали в её собственных
координатах и называет сопряжения: какая плоскость или ось детали к какому выделенному объекту. Здесь:

1. `parse_mates` проверяет описание сопряжений (без КОМПАС);
2. `plan_placement` по описаниям выделенного рассчитывает начало и оси компонента (без КОМПАС): плоскость детали
   ложится на выбранную плоскую грань (на `value` мм над ней по нормали грани), ось детали на ось отверстия;
3. `add_in_place` вставляет файл (`Parts.AddFromFile`), ставит компонент на рассчитанное место (`assembly._place`),
   добавляет сопряжения (как в `fasten`, живой v25 10.12.2026 и 18.12.2026) и после перестроения сверяет
   положение с сопряжениями. КОМПАС не сообщает об ошибке сопряжения (Update и Valid всегда True), поэтому
   проверка по положению обязательна: при расхождении компонент удаляется из сборки.

Документ не сохраняется: сохранение сборки делает вызывающий через сессию (`Kompas.save_as`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from . import com_iface
from . import constants as C
from . import selection
from .fasten import FastenError, _dot, _unit, placement_for, Seat
from .kompas import com_errors

PLANE_AXIS = {"XOY": 2, "XOZ": 1, "YOZ": 0}          # индекс оси нормали плоскости детали
AXIS_INDEX = {"OX": 0, "OY": 1, "OZ": 2}
_PLANE_CODES = {"XOY": C.o3d_planeXOY, "XOZ": C.o3d_planeXOZ, "YOZ": C.o3d_planeYOZ}
_AXIS_CODES = {"OX": C.o3d_axisOX, "OY": C.o3d_axisOY, "OZ": C.o3d_axisOZ}
_PLANE_TYPES = ("coincident", "distance", "parallel")
MATE_CONSTANTS = {"coincident": "mc_Coincidence", "parallel": "mc_Parallel", "distance": "mc_Distance",
                  "coaxial": "mc_Concentric"}
MAX_MATES = 8
TOL_MM = 1e-3
TOL_COS = 1e-6


@dataclass(frozen=True)
class InMate:
    type: str
    part: str            # XOY|XOZ|YOZ или OX|OY|OZ
    to: int              # номер в выделенном (с 0)
    value: float = 0.0
    at: tuple[float, float] | None = None     # coaxial: ось через эту точку детали (две другие координаты), иначе через начало


def parse_mates(mates: Any) -> list[InMate]:
    """Проверить список сопряжений от агента: `[{type, part, to, value?}]`."""
    if not isinstance(mates, (list, tuple)) or not mates:
        raise FastenError("нужен список mates: хотя бы одно сопряжение детали с выделенным объектом")
    if len(mates) > MAX_MATES:
        raise FastenError(f"сопряжений {len(mates)}, допустимо не больше {MAX_MATES}")
    out: list[InMate] = []
    for i, m in enumerate(mates, 1):
        where = f"mates[{i}]"
        if not isinstance(m, Mapping):
            raise FastenError(f"{where}: ожидается объект")
        extra = set(m) - {"type", "part", "to", "value", "at"}
        if extra:
            raise FastenError(f"{where}: лишние ключи {sorted(extra)}")
        kind = m.get("type")
        if kind not in MATE_CONSTANTS:
            raise FastenError(f"{where}: type {kind!r}, допустимо {', '.join(MATE_CONSTANTS)}")
        part = m.get("part")
        allowed = AXIS_INDEX if kind == "coaxial" else PLANE_AXIS
        if part not in allowed:
            raise FastenError(f"{where}: part {part!r} для {kind}, допустимо {', '.join(allowed)}")
        to = m.get("to")
        if isinstance(to, bool) or not isinstance(to, int) or to < 0:
            raise FastenError(f"{where}: to это номер выделенного объекта с 0")
        value = m.get("value")
        if kind == "distance":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                    or abs(value) > 10000:
                raise FastenError(f"{where}: для distance нужно число value в мм")
        elif "value" in m:
            raise FastenError(f"{where}: value только у distance")
        at = m.get("at")
        if at is not None:
            if kind != "coaxial" or not (isinstance(at, (list, tuple)) and len(at) == 2 and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) <= 10000
                    for v in at)):
                raise FastenError(f"{where}: at это [u, v] мм и только у coaxial")
            at = (float(at[0]), float(at[1]))
        out.append(InMate(kind, part, to, float(value or 0.0), at))
    return out


def _item(items: Sequence[Mapping[str, Any]], mate: InMate) -> Mapping[str, Any]:
    if mate.to >= len(items):
        raise FastenError(f"to={mate.to}: выделено только {len(items)} объектов (номера с 0)")
    item = items[mate.to]
    if mate.type == "coaxial":
        if "axis_point" not in item or "axis_dir" not in item:
            raise FastenError(f"to={mate.to}: для coaxial нужна цилиндрическая грань или круглое ребро с осью")
    elif item.get("surface") != "plane":
        raise FastenError(f"to={mate.to}: для {mate.type} нужна плоская грань")
    return item


def _frame(axis: int, normal) -> tuple:
    """Матрица (строки x, y, z мира; столбцы оси компонента) с осью номер `axis` вдоль `normal`."""
    origin, m = placement_for(Seat((0.0, 0.0, 0.0), tuple(normal), 0.0), 0.0)     # столбец Y = normal
    cols = [tuple(m[r][c] for r in range(3)) for c in range(3)]
    x, y, z = cols
    triple = {1: (x, y, z), 2: (z, x, y), 0: (y, z, x)}[axis]       # циклическая перестановка: правая тройка
    return tuple(tuple(triple[c][r] for c in range(3)) for r in range(3))


def _others(axis: int) -> tuple[int, int]:
    """Две другие оси детали в порядке правой тройки (a, b, axis)."""
    return (axis + 1) % 3, (axis + 2) % 3


def _local(frame, axis: int, at) -> tuple[float, float, float]:
    """Вектор из начала детали к точке `at` (две другие координаты) в мире: u·ось a + v·ось b."""
    a, b = _others(axis)
    ca, cb = (tuple(frame[r][c] for r in range(3)) for c in (a, b))
    return tuple(at[0] * ca[i] + at[1] * cb[i] for i in range(3))  # type: ignore[return-value]


def _rotate(frame, normal, angle: float):
    """Матрица `frame` (столбцы оси детали), повёрнутая на `angle` вокруг `normal` (формула Родрига)."""
    c, s = math.cos(angle), math.sin(angle)
    n = normal

    def rot(v):
        cross = (n[1] * v[2] - n[2] * v[1], n[2] * v[0] - n[0] * v[2], n[0] * v[1] - n[1] * v[0])
        d = _dot(n, v)
        return tuple(v[i] * c + cross[i] * s + n[i] * d * (1 - c) for i in range(3))

    cols = [rot(tuple(frame[r][k] for r in range(3))) for k in range(3)]
    clean = lambda v: 0.0 if abs(v) < 1e-12 else round(v, 12)     # noqa: E731
    return tuple(tuple(clean(cols[k][r]) for k in range(3)) for r in range(3))


def plan_placement(items: Sequence[Mapping[str, Any]], mates: Sequence[InMate]):
    """Начало и матрица компонента по сопряжениям и описаниям выделенного."""
    planes = [m for m in mates if m.type in _PLANE_TYPES]
    coax = [m for m in mates if m.type == "coaxial"]
    for m in mates:
        _item(items, m)
    if not planes:
        first = coax[0]
        if any(m.at for m in coax):
            raise FastenError("coaxial с at нужен вместе с сопряжением плоскости (coincident или distance)")
        hole = items[first.to]
        return tuple(float(v) for v in hole["axis_point"]), _frame(AXIS_INDEX[first.part], _unit(hole["axis_dir"]))
    first = planes[0]
    face = items[first.to]
    n = _unit(face["normal"])
    axis = PLANE_AXIS[first.part]
    frame = _frame(axis, n)
    point = tuple(face["point"])

    def on_plane(hole):
        d = _unit(hole["axis_dir"])
        if abs(abs(_dot(d, n)) - 1.0) > 1e-6:
            return None
        a = hole["axis_point"]
        t = _dot(n, tuple(point[i] - a[i] for i in range(3))) / _dot(n, d)
        return tuple(a[i] + t * d[i] for i in range(3))

    placed = [(m, on_plane(items[m.to])) for m in coax]
    with_at = [(m, p) for m, p in placed if m.at is not None]
    for m, p in with_at:
        if p is None:
            raise FastenError(f"to={m.to}: ось отверстия не перпендикулярна грани, на которую ложится деталь")
        if AXIS_INDEX[m.part] != axis:
            raise FastenError(f"coaxial {m.part} с at: ось должна быть нормалью плоскости детали ({first.part})")
    if len(with_at) >= 2:
        (m1, h1), (m2, h2) = with_at[0], with_at[1]
        du, dv = m2.at[0] - m1.at[0], m2.at[1] - m1.at[1]
        w0 = _local(frame, axis, (du, dv))
        target = tuple(h2[i] - h1[i] for i in range(3))
        if abs(math.sqrt(_dot(w0, w0)) - math.sqrt(_dot(target, target))) > 0.05:
            raise FastenError(
                f"расстояние между отверстиями детали {math.sqrt(_dot(w0, w0)):.3f} мм, между выделенными "
                f"{math.sqrt(_dot(target, target)):.3f} мм: шаблоны отверстий не совпадают")
        cross = (w0[1] * target[2] - w0[2] * target[1], w0[2] * target[0] - w0[0] * target[2],
                 w0[0] * target[1] - w0[1] * target[0])
        angle = math.atan2(_dot(n, cross), _dot(w0, target))
        frame = _rotate(frame, n, angle)
    offset = first.value if first.type == "distance" else 0.0
    if with_at:
        m1, h1 = with_at[0]
        shift = _local(frame, axis, m1.at)
        base = tuple(h1[i] - shift[i] for i in range(3))
    else:
        plain = [p for m, p in placed if p is not None]
        base = plain[0] if plain else point
    origin = tuple(round(base[i] + offset * n[i], 9) for i in range(3))
    return origin, frame


def check_pose(items: Sequence[Mapping[str, Any]], mates: Sequence[InMate], origin, axes) -> list[str]:
    """Сверить положение компонента с сопряжениями. `axes` оси X, Y, Z компонента в мире. Список расхождений."""
    problems: list[str] = []
    for m in mates:
        item = _item(items, m)
        if m.type == "coaxial":
            d = _unit(item["axis_dir"])
            mine = axes[AXIS_INDEX[m.part]]
            if abs(abs(_dot(d, _unit(mine))) - 1.0) > TOL_COS:
                problems.append(f"{m.part} не параллельна оси to={m.to}")
                continue
            line = origin
            if m.at is not None:
                shift = _local(tuple(tuple(axes[c][r] for c in range(3)) for r in range(3)), AXIS_INDEX[m.part], m.at)
                line = tuple(origin[i] + shift[i] for i in range(3))
            rel = tuple(line[i] - item["axis_point"][i] for i in range(3))
            along = _dot(rel, d)
            off = math.sqrt(max(0.0, _dot(rel, rel) - along * along))
            if off > TOL_MM:
                problems.append(f"{m.part} не на оси to={m.to}: смещение {off:.4f} мм")
        else:
            n = _unit(item["normal"])
            mine = _unit(axes[PLANE_AXIS[m.part]])
            if abs(abs(_dot(n, mine)) - 1.0) > TOL_COS:
                problems.append(f"{m.part} не параллельна грани to={m.to}")
                continue
            if _dot(n, mine) < 0:
                problems.append(f"нормаль {m.part} смотрит против нормали грани to={m.to}: деталь перевёрнута")
                continue
            if m.type == "parallel":
                continue
            dist = abs(_dot(n, tuple(origin[i] - item["point"][i] for i in range(3))))
            want = abs(m.value) if m.type == "distance" else 0.0
            if abs(dist - want) > TOL_MM:
                problems.append(f"{m.part} на расстоянии {dist:.4f} мм от to={m.to}, нужно {want:g}")
    return problems


def _part_hole_face(raw, top, mate: InMate, where: str):
    """Цилиндрическая грань вставленной детали на оси `mate.at` (положение компонента уже выставлено)."""
    from .assembly import _axes, _origin
    from .fasten import _faces
    axes, origin = _axes(raw), _origin(raw)
    axis = AXIS_INDEX[mate.part]
    shift = _local(tuple(tuple(axes[c][r] for c in range(3)) for r in range(3)), axis, mate.at)
    point = tuple(origin[i] + shift[i] for i in range(3))
    want = _unit(axes[axis])
    for face in _faces(raw):
        d = selection.describe(face, top)
        if d.get("surface") != "cylinder" or "axis_point" not in d:
            continue
        if abs(abs(_dot(_unit(d["axis_dir"]), want)) - 1.0) > TOL_COS:
            continue
        rel = tuple(point[i] - d["axis_point"][i] for i in range(3))
        along = _dot(rel, want)
        if math.sqrt(max(0.0, _dot(rel, rel) - along * along)) <= 0.01:
            return face
    raise FastenError(f"{where}: в детали нет цилиндрической грани (отверстия) на оси через {mate.at} вдоль {mate.part}")


def add_in_place(kompas, doc, part_path, mates: Sequence[InMate], *, rebuild: bool = True):
    """Вставить деталь `part_path` в открытую сборку `doc` по `mates` к выделенному в ней. Возвращает компонент.

    При любой ошибке вставленный компонент удаляется из сборки. Сборка не сохраняется."""
    from .assembly import AXIS_TOL, _axes, _mate_constant, _origin, _place, _rebuild    # noqa: F401
    with com_errors("сборка"):
        top = doc.TopPart
    raws = selection.selected_raw(doc)
    if not raws:
        raise FastenError("в сборке ничего не выделено: выделите грани, к которым ставить деталь")
    items = [selection.describe(r, top) for r in raws]
    where = f"деталь {getattr(part_path, 'name', part_path)}"
    origin, matrix = plan_placement(items, mates)
    with com_errors(f"{where}: вставка"):
        raw = top.Parts.AddFromFile(str(part_path), True, False)
    if raw is None:
        raise FastenError(f"{where}: КОМПАС не вставил файл")
    try:
        _place(raw, origin, matrix, where)
        with com_errors(f"{where}: сопряжения"):
            for m in mates:
                target = raws[m.to]
                if m.type == "coaxial" and m.at is not None:
                    mine = _part_hole_face(raw, top, m, where)
                else:
                    code = _AXIS_CODES[m.part] if m.type == "coaxial" else _PLANE_CODES[m.part]
                    mine = raw.DefaultObject(code)
                mate = top.MateConstraints.Add(_mate_constant(kompas, MATE_CONSTANTS[m.type]))
                mate.BaseObject1, mate.BaseObject2 = target, mine     # distance: BaseObject2 на +value по нормали
                if m.type == "distance":
                    mate.ParamValue = float(m.value)
                if m.type in _PLANE_TYPES:
                    # сонаправленно: тело детали снаружи материала (живой v25 23.12.2026: Alignment 0 переворачивал
                    # накладку внутрь основания)
                    mate.Alignment = 1
                mate.Update()
        if rebuild:
            _rebuild(top)
        got_axes = _axes(raw)
        problems = check_pose(items, mates, _origin(raw), got_axes)
        if problems:
            raise FastenError(f"{where}: сопряжения не удержали деталь: " + "; ".join(problems))
        return raw
    except BaseException:
        try:
            com_iface.call(raw, "IFeature7", "Delete")
        except Exception:        # noqa: BLE001 - удалить не удалось: исходная ошибка важнее
            pass
        raise
