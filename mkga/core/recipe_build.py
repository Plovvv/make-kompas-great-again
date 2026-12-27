"""Исполнитель рецепта детали: построение в СКРЫТОМ документе КОМПАСа (задача A02).

Рецепт это обычный словарь (`*.mkga.json` после разбора, формат: docs/AI_AND_VERSIONS.md, п. 4.1). Он
проверяется и вычисляется целиком ДО КОМПАСа (`evaluate` из `mkga.core.recipe`): все поля имеют известные
типы, поэтому здесь нет повторной проверки рецепта — только выполнение операций через проверенный слой
`mkga.core.model3d`.

    from mkga.core.recipe import parse          # текст -> рецепт (dict)
    from mkga.core.recipe_build import build

    result = build(parse(text), kompas)         # скрытая деталь, операции, свойства, проверка expect
    try:
        with ctx.session("Сохранить деталь") as s:
            result.part.save_as(s, path)        # единственный разрешённый способ записи файла
    finally:
        result.close()                          # документ создан нами, закрываем без сохранения

Правила, которые соблюдает этот модуль:

- документ всегда создаётся скрытым и строится заново; на диск здесь ничего не пишется;
- при ЛЮБОЙ ошибке (отказ КОМПАСа, `expect`) документ закрывается без сохранения, а наружу уходит
  `RecipeError` с номером операции и её `op` (например «операция 3 (cut_extrude): ...»);
- в формат не вводится ничего, чего нет в `model3d` (фаски, массивы, размеры эскиза);
- объём и габарит читаются теми же функциями ядра, что и у сохранённой детали (`mkga.core.inspect3d`).

Операции `model3d` проверены на живом КОМПАСе v24 (tests/test_live_model3d.py). Живой прогон самого
исполнителя (tests/test_live_recipe.py, `MKGA_LIVE_KOMPAS=1`) не выполнен; тесты без КОМПАСа —
`tests/test_recipe.py` (фейковая деталь `mkga.core.fake`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from . import embodiments, gear, inspect3d, params3d, variables
from .edges import EdgeSelectError, select_edges
from .expr import RecipeError
from .model3d import ModelError, Part
from .recipe import DEFAULT_VOLUME_TOL, evaluate, fix_hint

#: Допуск габарита по умолчанию, мм (допуск объёма берётся из `mkga.core.recipe`).
DEFAULT_BBOX_TOL_MM = 1e-3


@dataclass
class BuildResult:
    """Что получилось: живой скрытый документ и измеренная деталь.

    `part` остаётся открытым (владелец результата сам сохраняет и закрывает его: `part.save_as`, `close()`).
    `bbox_mm` это (x1, y1, z1, x2, y2, z2) в мм, `None` — габарит не прочитан (у детали нет тел).
    """

    part: Part
    volume_mm3: float
    bbox_mm: tuple[float, ...] | None
    tree: list[dict]
    variables: tuple[str, ...] = ()        # параметры, ставшие внешними переменными детали (A33)
    linked: tuple[str, ...] = ()           # что связано с переменными: «операция N: depth = L»
    flat_mm: tuple[float, ...] | None = None   # размер развёртки листа (длина, ширина), если была операция unfold
    embodiments: tuple[dict, ...] = ()     # исполнения: {"name", "params", "volume_mm3", "mass_g"} (A33)

    def close(self) -> None:
        """Закрыть созданный документ без сохранения (повторный вызов безопасен)."""
        self.part.close()

    def __enter__(self) -> "BuildResult":
        return self

    def __exit__(self, *exc) -> bool:
        self.close()
        return False


def build(recipe: dict, kompas) -> BuildResult:
    """Построить деталь по рецепту в новом скрытом документе и проверить её.

    `recipe` — словарь рецепта (выражения разрешены, они будут вычислены). При ошибке документ закрывается и
    бросается `mkga.core.expr.RecipeError`; при успехе документ открыт, а на диск ничего не записано.
    """
    data = evaluate(recipe)        # проверка и вычисление всех полей ДО КОМПАСа
    part = Part.new(kompas)
    try:
        made = _execute(part, data)
        variables, linked = _expose_variables(part, recipe, data, made)
        volume = _measure_volume(part)
        bbox = _measure_bounds(part)
        _check_expect(data.get("expect"), volume, bbox,
                      [op["plane"] for op in data["ops"] if op["op"] == "sketch"])
        embodiments = _build_embodiments(part, data, volume)
        tree = _read_tree(part)
    except BaseException:
        _close_quietly(part)       # созданный нами документ не оставляем открытым ни при какой ошибке
        raise
    return BuildResult(part=part, volume_mm3=volume, bbox_mm=bbox, tree=tree, variables=variables, linked=linked,
                       embodiments=embodiments, flat_mm=getattr(part, "flat_size", None))


# --- операции рецепта ---------------------------------------------------------------------------------

def _execute(part: Part, data: Mapping) -> dict[str, list]:
    """Выполнить операции по порядку, затем свойства (поля уже проверены и вычислены `evaluate`)."""
    sketches: dict[str, Any] = {}      # id эскиза -> построенный эскиз (выдавливание ссылается на него)
    features: dict[str, list] = {}     # id операции -> элементы дерева (для массивов и зеркала)
    for index, op in enumerate(data["ops"], 1):
        try:
            if op["op"] in _FEATURE_OPERATIONS:
                made = _FEATURE_OPERATIONS[op["op"]](part, op, sketches, features)
            else:
                made = _OPERATIONS[op["op"]](part, op, sketches)
            if op["op"] != "sketch" and "id" in op:
                features[op["id"]] = made if isinstance(made, list) else [made]
            if op["op"] in ("extrude", "cut_extrude"):
                features.setdefault(_BY_INDEX, {})[index] = made
        except Exception as exc:            # отказ КОМПАСа или ошибка фигуры — всё с номером операции
            raise RecipeError(f"операция {index} ({op['op']}): {_text_of(exc)}") from exc
    if "props" in data:
        try:
            _set_props(part, data["props"])
        except Exception as exc:
            raise RecipeError(f"props: {_text_of(exc)}") from exc
    return features


#: Ключ в словаре результатов `_execute`: выдавливания по номеру операции (для связи с переменными, A33).
_BY_INDEX = "\0by_index"


def _expose_variables(part: Part, recipe: Mapping, data: Mapping, made: Mapping) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Параметры из `variables` становятся внешними переменными детали; глубины выдавливаний связываются с ними.

    Размер после связи проверяется: объём не должен измениться (иначе связь неверна, и мы это не скрываем).
    """
    names = tuple(data.get("variables", ()))
    if not names:
        return (), ()
    values = data["params"]
    created: dict[str, Any] = {}
    for name in names:
        try:
            created[name] = variables.add_variable(part, name, values[name], "Параметр рецепта")
        except Exception as exc:
            raise RecipeError(f"переменная «{name}»: {_text_of(exc)}") from exc
    linked: list[str] = []
    before = _measure_volume(part)
    for index, raw in enumerate(recipe["ops"], 1):
        if raw.get("op") not in ("extrude", "cut_extrude") or raw.get("direction", "normal") != "normal" \
                or "depth2" in raw:
            continue
        expression = variables.linkable_expression(raw.get("depth"), names, values)
        feature = made.get(_BY_INDEX, {}).get(index)
        if expression is None or feature is None:
            continue
        var = variables.depth_variable(feature)
        if var is None:
            continue                       # переменной глубины нет (сквозной вырез и т. п.): остаётся числом
        try:
            variables.link_expression(var, expression)
        except Exception as exc:
            raise RecipeError(f"операция {index} ({raw['op']}): связь depth с переменной: {_text_of(exc)}") from exc
        linked.append(f"операция {index}: depth = {expression}")
    if linked:
        part.doc.RebuildDocument()
        after = _measure_volume(part)
        if abs(after - before) > 1e-6 * max(abs(before), 1.0):
            raise RecipeError(f"после связи размеров с переменными объём изменился: {before:.4f} → {after:.4f} мм³")
    return names, tuple(linked)


def _build_embodiments(part: Part, data: Mapping, base_volume: float) -> tuple[dict, ...]:
    """Исполнения: таблица переменных (строка 0 основное, дальше по исполнению), запись в менеджере, замер каждого.

    Значения исполнения ставятся строкой таблицы и пересборкой; объём и масса читаются при каждом и после возврата
    к основному варианту объём должен совпасть с исходным.
    """
    items = data.get("embodiments")
    if not items:
        return ()
    names = list(data["variables"])
    base = {name: data["params"][name] for name in names}
    rows = [("Основное", base)] + [(item["name"], {**base, **item["params"]}) for item in items]
    try:
        embodiments.build_table(part, names, rows)
        report = []
        for number, item in enumerate(items, 1):
            embodiments.apply_row(part, number)
            broken = params3d.broken_features(part.top)
            if broken:
                raise RecipeError(f"исполнение «{item['name']}» не построилось: {', '.join(broken)}")
            report.append({"name": item["name"], "params": dict(item["params"]),
                           "volume_mm3": _measure_volume(part), "mass_g": float(part.mass_g)})
        embodiments.apply_row(part, 0)
        back = _measure_volume(part)
        if abs(back - base_volume) > 1e-6 * base_volume:
            raise RecipeError(f"после возврата к основному варианту объём {back:.4f} вместо {base_volume:.4f} мм³")
        embodiments.register_embodiments(part, [item["name"] for item in items])
    except RecipeError:
        raise
    except Exception as exc:
        raise RecipeError(f"исполнения: {_text_of(exc)}") from exc
    return tuple(report)


def _op_sketch(part: Part, op: Mapping, sketches: dict[str, Any]) -> None:
    """Эскиз: создаётся здесь и живёт до конца рецепта (`sketch` следующих операций ссылается на `id`)."""
    with part.sketch(op["plane"], op.get("offset", 0.0)) as sketch:
        for number, shape in enumerate(op["shapes"], 1):
            (kind, args), = shape.items()      # у фигуры ровно один ключ (вид фигуры)
            try:
                _SHAPES[kind](sketch, args)
            except Exception as exc:
                raise RecipeError(f"фигура {number} ({kind}): {_text_of(exc)}") from exc
    sketches[op["id"]] = sketch


def _op_extrude(part: Part, op: Mapping, sketches: dict[str, Any]) -> None:
    """Выдавливание; при `middle` глубина это общая толщина, поэтому `depth2` не передаётся."""
    direction = op["direction"]
    depth2 = None if direction == "middle" else op.get("depth2")
    return part.extrude(sketches[op["sketch"]], op["depth"], direction=direction, depth2=depth2)


def _op_cut_extrude(part: Part, op: Mapping, sketches: dict[str, Any]) -> None:
    """Вырез выдавливанием: без `depth` это «через всё»."""
    return part.cut_extrude(sketches[op["sketch"]], op.get("depth"), direction=op["direction"],
                            depth2=op.get("depth2"))


def _op_revolve(part: Part, op: Mapping, sketches: dict[str, Any]) -> None:
    """Вращение профиля вокруг оси детали."""
    return part.revolve(sketches[op["sketch"]], axis=op["axis"], angle=op["angle"], cut=op["cut"])


def _op_thread(part: Part, op: Mapping, _sketches: dict[str, Any]) -> None:
    """Условное изображение резьбы (объём детали не меняет)."""
    start_near = tuple(op["start_near"]) if "start_near" in op else None
    part.thread(op["radius"], op.get("length"), start_near=start_near, face_index=op["face_index"])


def _op_fillet(part: Part, op: Mapping, _sketches: dict[str, Any]) -> None:
    """Скругление выбранных рёбер (селектор уже вычислен `evaluate`)."""
    try:
        return part.fillet(select_edges(part.edges(), op["edges"]), op["radius"])
    except EdgeSelectError as exc:
        raise RecipeError(fix_hint(str(exc), "edge_selection")) from exc
    except ModelError as exc:
        raise RecipeError(fix_hint(str(exc), "edge_size", what="радиус")) from exc


def _op_chamfer(part: Part, op: Mapping, _sketches: dict[str, Any]) -> None:
    """Фаска по катетам distance и необязательному distance2 на выбранных рёбрах."""
    try:
        return part.chamfer(select_edges(part.edges(), op["edges"]), op["distance"], op.get("distance2"))
    except EdgeSelectError as exc:
        raise RecipeError(fix_hint(str(exc), "edge_selection")) from exc
    except ModelError as exc:
        raise RecipeError(fix_hint(str(exc), "edge_size", what="катет фаски")) from exc


def _op_spring(part: Part, op: Mapping, _sketches: dict[str, Any]) -> None:
    """Витая пружина вдоль +Z (спираль и кинематическая операция, mkga.core.model3d.Part.spring)."""
    part.spring(op["diameter"], op["wire"], op["pitch"], op["turns"], right=op["hand"] == "right")


def _op_sheet(part: Part, op: Mapping, sketches, _features) -> Any:
    """Листовое тело из замкнутого контура эскиза: толщина листа и радиус сгиба."""
    return part.sheet_body(sketches[op["sketch"]], op["thickness"], op["radius"])


def _op_sheet_bend(part: Part, op: Mapping, _sketches, _features) -> Any:
    """Отгиб листа по ребру, выбранному селектором; радиус по умолчанию равен толщине листа."""
    try:
        found = select_edges(part.edges(), op["edges"])
    except EdgeSelectError as exc:
        raise RecipeError(fix_hint(str(exc), "edge_selection")) from exc
    if len(found) != 1:
        raise RecipeError(f"отгиб: селектор нашёл рёбер {len(found)}, нужно ровно одно (уточните max/min/at/parallel)")
    radius = op["radius"] if op["radius"] is not None else getattr(part, "sheet_thickness", None)
    if radius is None:
        raise RecipeError("отгиб: нет листового тела (сначала операция sheet)")
    return part.sheet_flange(found[0], op["angle"], op["length"], radius, up=op["direction"] == "up")


def _op_sheet_line_bend(part: Part, op: Mapping, _sketches, _features) -> Any:
    """Сгиб листа по линии; радиус по умолчанию равен толщине листа."""
    radius = op["radius"] if op["radius"] is not None else getattr(part, "sheet_thickness", None)
    if radius is None:
        raise RecipeError("сгиб по линии: нет листового тела (сначала операция sheet)")
    start, end = op["line"]
    return part.sheet_line_bend(start, end, op["fixed"], op["angle"], radius, up=op["direction"] == "up")


def _op_unfold(part: Part, _op: Mapping, _sketches, _features) -> Any:
    """Параметры развёртки в модели; размер развёртки остаётся в `part.flat_size`."""
    return part.sheet_unfold()


def _op_rib(part: Part, op: Mapping, _sketches, _features) -> Any:
    """Ребро жёсткости: замкнутый контур на плоскости, выдавленный симметрично на толщину ребра.

    IRib КОМПАСа толщины не имеет, поэтому ребро строится проверенным выдавливанием `middle` (приплавляется к телу).
    """
    with part.sketch(op["plane"], op["offset"]) as sketch:
        sketch.polyline([tuple(point) for point in op["points"]], closed=True)
    return part.extrude(sketch, op["thickness"], direction="middle")


def _op_hole(part: Part, op: Mapping, _sketches, _features) -> list:
    """Отверстия из проверенных операций: вырез по окружностям, цековка вторым вырезом, зенковка фаской."""
    plane, offset, centers, direction = op["plane"], op["offset"], op["at"], op["direction"]
    radius = op["diameter"] / 2

    def cut(r: float, depth, way: str):
        with part.sketch(plane, offset) as sketch:
            for u, v in centers:
                sketch.circle(u, v, r)
        return part.cut_extrude(sketch, depth, direction=way)

    depth = op.get("depth")
    made = [cut(radius, depth, "both" if depth is None else direction)]
    if "counterbore" in op:
        made.append(cut(op["counterbore"]["diameter"] / 2, op["counterbore"]["depth"], direction))
    if "countersink" in op:
        edges = part.circle_edges_around(plane, offset, centers, radius)
        if len(edges) != len(centers):
            raise ModelError(f"зенковка: найдено {len(edges)} кромок отверстий из {len(centers)}; "
                             "плоскость отверстия должна совпадать с гранью детали (plane, offset)")
        made.append(part.chamfer(edges, (op["countersink"]["diameter"] - op["diameter"]) / 2))
    if op["thread"]:
        part.thread_all(radius)
    return made


def _op_pattern_circular(part: Part, op: Mapping, _sketches, features) -> Any:
    return part.pattern_circular(_initial(op, features), op["count"], axis=op["axis"], angle=op["angle"])


def _op_pattern_linear(part: Part, op: Mapping, _sketches, features) -> Any:
    return part.pattern_linear(_initial(op, features), op["axis"], op["count"], op["step"],
                               axis2=op.get("axis2"), count2=op.get("count2", 1), step2=op.get("step2", 0.0))


def _op_mirror(part: Part, op: Mapping, _sketches, features) -> Any:
    return part.mirror(_initial(op, features), op["plane"])


def _initial(op: Mapping, features: Mapping[str, list]) -> list:
    return [item for name in op["ops"] for item in features[name]]


def _op_shell(part: Part, op: Mapping, _sketches, _features) -> Any:
    bounds = _measure_bounds(part)
    if bounds is None:
        raise ModelError("оболочка: не прочитан габарит детали")
    faces = []
    for selector in op["open"]:
        (side, axis), = selector.items()
        found = part.planar_faces_at("xyz".index(axis), side, bounds)
        if not found:
            raise ModelError(f"оболочка: нет плоской грани на краю {side} по оси {axis}")
        faces.extend(found)
    return part.shell(op["thickness"], faces)


def _op_sweep(part: Part, op: Mapping, sketches, _features) -> Any:
    return part.sweep(sketches[op["sketch"]], sketches[op["path"]], cut=op["cut"])


def _op_loft(part: Part, op: Mapping, sketches, _features) -> Any:
    return part.loft([sketches[name] for name in op["sketches"]], cut=op["cut"])


_FEATURE_OPERATIONS = {
    "sheet": _op_sheet,
    "sheet_bend": _op_sheet_bend,
    "unfold": _op_unfold,
    "sheet_line_bend": _op_sheet_line_bend,
    "rib": _op_rib,
    "hole": _op_hole,
    "pattern_circular": _op_pattern_circular,
    "pattern_linear": _op_pattern_linear,
    "mirror": _op_mirror,
    "shell": _op_shell,
    "sweep": _op_sweep,
    "loft": _op_loft,
}


_OPERATIONS = {
    "sketch": _op_sketch,
    "extrude": _op_extrude,
    "cut_extrude": _op_cut_extrude,
    "revolve": _op_revolve,
    "thread": _op_thread,
    "fillet": _op_fillet,
    "chamfer": _op_chamfer,
    "spring": _op_spring,
}


def _set_props(part: Part, props: Mapping) -> None:
    """Свойства детали: порядок фиксирован, чтобы результат не зависел от порядка ключей JSON."""
    if "title" in props:
        part.set_title(props["title"])
    if "marking" in props:
        part.set_properties(marking=props["marking"])
    if "material" in props:
        material = props["material"]
        part.set_properties(material=material["name"], density=material["density_g_cm3"])
    if "spec_section" in props:
        part.set_spec_section(props["spec_section"])
    if "object_type" in props:
        part.set_object_type(props["object_type"])
    if "color" in props:
        part.set_color(tuple(props["color"]))


# --- фигуры эскиза (ровно то, что умеет mkga.core.model3d.Sketch) -------------------------------------

_SHAPES = {
    "circle": lambda sketch, a: sketch.circle(a["x"], a["y"], a["r"]),
    "line": lambda sketch, a: sketch.line(a["x1"], a["y1"], a["x2"], a["y2"]),
    "arc": lambda sketch, a: sketch.arc(a["cx"], a["cy"], a["r"], a["start_deg"], a["end_deg"]),
    "polyline": lambda sketch, a: sketch.polyline([tuple(point) for point in a["points"]],
                                                  closed=a["closed"]),
    "rect": lambda sketch, a: sketch.rect(a["x"], a["y"], a["w"], a["h"]),
    # зубчатое колесо: замкнутая ломаная эвольвентного контура (mkga.core.gear), площадь торца = gear_area(...)
    "gear": lambda sketch, a: sketch.polyline_object(
        gear.outline(a["z"], a["module"], pressure_angle=a["pressure_angle"], shift=a["shift"],
                     cx=a["cx"], cy=a["cy"], angle_deg=a["angle_deg"]), closed=True),
    # у многоугольника `evaluate` заполнил cx, cy, angle_deg и оставил ровно один размер:
    # circumradius или across_flats (второй тогда отсутствует)
    "polygon": lambda sketch, a: sketch.regular_polygon(
        a["sides"], cx=a["cx"], cy=a["cy"], circumradius=a.get("circumradius"),
        across_flats=a.get("across_flats"), rotation=a["angle_deg"]),
}


# --- измерения и проверка expect ----------------------------------------------------------------------

def _measure_volume(part: Part) -> float:
    """Объём построенной детали (мм3); не положительный объём это ошибка рецепта."""
    try:
        volume = float(part.volume_mm3)
    except Exception as exc:
        raise RecipeError(f"не удалось измерить объём: {_text_of(exc)}") from exc
    if not math.isfinite(volume) or volume <= 0:
        raise RecipeError(f"объём построенной детали должен быть больше нуля, получено {volume}")
    return volume


def _measure_bounds(part: Part) -> tuple[float, ...] | None:
    """Габарит (x1, y1, z1, x2, y2, z2) в мм через mkga.core.inspect3d (IBody7.GetGabarit)."""
    try:
        bounds = inspect3d.read_bounds(part.top)
    except Exception as exc:
        raise RecipeError(f"не удалось прочитать габарит: {_text_of(exc)}") from exc
    if bounds is None:
        return None
    values = tuple(float(v) for v in bounds)
    if len(values) != 6 or not all(math.isfinite(v) for v in values):
        raise RecipeError(f"габарит: ожидалось 6 конечных чисел, получено {values!r}")
    return values


def _read_tree(part: Part) -> list[dict]:
    """Дерево построения детали (mkga.core.inspect3d.read_tree)."""
    try:
        return [dict(item) for item in inspect3d.read_tree(part.top)]
    except Exception as exc:
        raise RecipeError(f"не удалось прочитать дерево построения: {_text_of(exc)}") from exc


def _check_expect(expect: Any, volume: float, bbox: tuple[float, ...] | None, planes: Sequence[str] = ()) -> None:
    """Сверить объём и габарит с полем `expect` рецепта (допуски уже проверены `evaluate`).

    Ошибка несёт подсказку «Как исправить: ...» (`recipe.fix_hint`): по отношению объёмов и по габариту с учётом
    плоскостей эскизов `planes`."""
    if expect is None:
        return
    expected_volume = expect.get("volume_mm3")
    if expected_volume is not None:
        tol = expect.get("volume_tol", DEFAULT_VOLUME_TOL)
        error = abs(volume - expected_volume) / expected_volume
        if error > tol:
            raise RecipeError(fix_hint(f"объём {volume:.4f} мм³ отличается от ожидаемого {expected_volume:.4f} мм³ "
                                       f"на {error:.2e} (допуск {tol:.0e})", "volume",
                                       actual=volume, expected=expected_volume))
    if "bbox_mm" in expect:
        if bbox is None:
            raise RecipeError("expect.bbox_mm задан, но у детали не прочитан габарит")
        values = expect["bbox_mm"]
        tol = expect.get("bbox_tol_mm", DEFAULT_BBOX_TOL_MM)
        differences = [abs(got - want) for got, want in zip(bbox, values)]
        if max(differences) > tol:
            raise RecipeError(fix_hint(f"габарит {_fmt_bounds(bbox)} отличается от ожидаемого {_fmt_bounds(values)} "
                                       f"больше чем на {tol:g} мм (допуск bbox_tol_mm)", "bbox",
                                       actual=bbox, expected=values, planes=planes, tol=tol))


def _fmt_bounds(values: Sequence[float]) -> str:
    return "(" + ", ".join(f"{float(v):g}" for v in values) + ")"


def _text_of(exc: BaseException) -> str:
    """Текст ошибки для сообщения (пустое сообщение не должно давать «операция 2 (extrude): »)."""
    text = str(exc).strip()
    return text or type(exc).__name__


def _close_quietly(part: Part) -> None:
    """Закрыть созданный документ; ошибку закрытия не подменяет исходную причину."""
    try:
        part.close()
    except Exception:      # noqa: BLE001 - исходная ошибка важнее
        pass
