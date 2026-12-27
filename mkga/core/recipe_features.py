"""Проверка и вычисление полей операций A25 рецепта: hole, массивы, mirror, shell, sweep, loft.

Только разбор (КОМПАС не нужен); построение в `mkga.core.recipe_build`. Общие помощники живут в
`mkga.core.recipe` (импорт по имени модуля, чтобы не было круга при загрузке).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from . import recipe as R
from .expr import RecipeError

KINDS = ("sheet_bend", "sheet", "rib", "hole", "pattern_circular", "pattern_linear", "mirror", "shell", "sweep", "loft", "unfold", "sheet_line_bend")
MAX_INSTANCES = 200
MAX_LOFT_SECTIONS = 20
_AXIS_PAIR = ("max", "min")


def declare(op: Mapping[str, Any], where: str, declared: set[str], features: set[str]) -> None:
    """Необязательный `id` операции: уникален среди эскизов и операций, на него ссылаются массивы."""
    if "id" not in op:
        return
    value = op["id"]
    if not isinstance(value, str) or not R._ID_RE.fullmatch(value):
        raise RecipeError(f"{where}: id {value!r} должен быть латинским идентификатором "
                          f"(буквы, цифры, подчёркивание; не длиннее 64 символов)")
    if value in declared or value in features:
        raise RecipeError(f"{where}: id {value!r} уже занят")
    features.add(value)


def _check_refs(op: Mapping[str, Any], where: str, features: set[str]) -> None:
    refs = R._require_field(op, "ops", where)
    if not isinstance(refs, list) or not refs:
        raise RecipeError(f"{where}: ops должен быть непустым списком id операций")
    for ref in refs:
        if not isinstance(ref, str) or ref not in features:
            raise RecipeError(f"{where}: ops: {ref!r} не является id операции, объявленным раньше "
                              f"(задайте id операции extrude, cut_extrude, revolve, hole, sweep или loft)")
    if len(set(refs)) != len(refs):
        raise RecipeError(f"{where}: ops содержит повторы")


def _choice(op: Mapping[str, Any], key: str, where: str, allowed, default=None):
    value = op.get(key, default)
    if value is None:
        raise RecipeError(f"{where}: нет обязательного поля {key}")
    if not isinstance(value, str) or value not in allowed:
        raise RecipeError(f"{where}: {key} {value!r}, допустимы {', '.join(allowed)}")
    return value


def _flag(op: Mapping[str, Any], key: str, where: str) -> bool:
    value = op.get(key, False)
    if not isinstance(value, bool):
        raise RecipeError(f"{where}: {key} должно быть true или false, получено {R._type_name(value)}")
    return value


def _sub(op: Mapping[str, Any], key: str, where: str, allowed: tuple[str, ...]) -> Mapping[str, Any]:
    body = R._require_object(op[key], f"{where}: {key}")
    unknown = [name for name in body if name not in allowed]
    if unknown:
        raise RecipeError(f"{where}: {key}: неизвестные поля {', '.join(map(str, unknown))} "
                          f"(допустимы {', '.join(allowed)})")
    return body


HOLE_PLACES = {
    "circle": ("count", "radius", "angle_deg", "cx", "cy"),
    "grid": ("nx", "ny", "dx", "dy", "cx", "cy"),
}


def _rules() -> dict[str, Any]:
    count = R._NumberRule(integer=True, minimum=1, maximum=MAX_INSTANCES, max_abs=None)
    ring = R._NumberRule(integer=True, minimum=2, maximum=MAX_INSTANCES, max_abs=None)
    return {
        "hole": {"diameter": R._POSITIVE, "depth": R._POSITIVE, "offset": R._EXPR},
        "circle": {"count": count, "radius": R._POSITIVE, "angle_deg": R._EXPR, "cx": R._EXPR, "cy": R._EXPR},
        "grid": {"nx": count, "ny": count, "dx": R._POSITIVE, "dy": R._POSITIVE, "cx": R._EXPR, "cy": R._EXPR},
        "counterbore": {"diameter": R._POSITIVE, "depth": R._POSITIVE},
        "countersink": {"diameter": R._POSITIVE},
        "pattern_circular": {"count": ring, "angle": R._ANGLE},
        "pattern_linear": {"count": count, "step": R._EXPR, "count2": count, "step2": R._EXPR},
        "shell": {"thickness": R._POSITIVE},
        "sheet_bend": {"angle": R._NumberRule(positive=True, maximum=180.0), "length": R._POSITIVE,
                       "radius": R._NumberRule(minimum=0.0)},
        "sheet": {"thickness": R._POSITIVE, "radius": R._POSITIVE},
        "sheet_line_bend": {"angle": R._NumberRule(positive=True, maximum=179.0), "radius": R._POSITIVE},
        "rib": {"thickness": R._POSITIVE, "offset": R._EXPR},
    }


def _bend_points(op: Mapping[str, Any], where: str) -> tuple[list, list]:
    """`line` это две точки [[x, y], [x, y]], `fixed` это одна точка [x, y]."""
    line = R._require_field(op, "line", where)
    fixed = R._require_field(op, "fixed", where)

    def pair(point) -> bool:
        return isinstance(point, (list, tuple)) and len(point) == 2

    if not (isinstance(line, (list, tuple)) and len(line) == 2 and all(pair(p) for p in line)):
        raise RecipeError(f"{where}: line это две точки [[x, y], [x, y]]")
    if not pair(fixed):
        raise RecipeError(f"{where}: fixed это точка [x, y] на неподвижной стороне")
    return list(line), list(fixed)


def validate_op(op: Mapping[str, Any], where: str, declared: set[str], features: set[str], bodies: int) -> int:
    """Проверить операцию из `KINDS`; вернуть, на сколько выросло число тел."""
    kind = op["op"]
    rules = _rules()
    if kind == "unfold":
        return 0
    if kind == "sheet_line_bend":
        R._require_body(bodies, where, "согнуть лист")
        _bend_points(op, where)
        R._numbers(op, where, rules["sheet_line_bend"], required=("angle",))
        if "direction" in op:
            _choice(op, "direction", where, ("up", "down"))
        return 0
    if kind == "sheet_bend":
        R._require_body(bodies, where, "сделать отгиб")
        R._validate_selector(R._require_field(op, "edges", where), f"{where}: edges")
        R._numbers(op, where, rules["sheet_bend"], required=("angle", "length"))
        if "direction" in op:
            _choice(op, "direction", where, ("up", "down"))
        return 0
    if kind == "sheet":
        if bodies:
            raise RecipeError(f"{where}: листовое тело строится первой операцией, тело уже есть")
        R._check_sketch_ref(op, where, declared)
        R._numbers(op, where, rules["sheet"], required=("thickness",))
        return 1
    if kind == "rib":
        R._require_body(bodies, where, "добавить ребро")
        _choice(op, "plane", where, R.PLANES)
        R._numbers(op, where, rules["rib"], required=("thickness",))
        _rib_points(op, where)
        return 0
    if kind == "hole":
        R._require_body(bodies, where, "сделать отверстие")
        _choice(op, "plane", where, R.PLANES)
        R._numbers(op, where, rules["hole"], required=("diameter",))
        places = [key for key in ("at", "circle", "grid") if key in op]
        if len(places) != 1:
            raise RecipeError(f"{where}: задайте ровно одно из at, circle, grid")
        if "at" in op:
            at = op["at"]
            if not isinstance(at, list) or not at or len(at) > MAX_INSTANCES:
                raise RecipeError(f"{where}: at должен быть списком точек [[x, y], ...] (до {MAX_INSTANCES})")
            for number, point in enumerate(at, 1):
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    raise RecipeError(f"{where}: at: точка {number} должна быть парой [x, y]")
                for value in point:
                    R._numeric(value, f"{where}: at: точка {number}", R._EXPR)
        else:
            name = places[0]
            body = _sub(op, name, where, HOLE_PLACES[name])
            required = ("count", "radius") if name == "circle" else ("nx", "ny", "dx", "dy")
            R._numbers(body, f"{where}: {name}", rules[name], required=required)
        for name in ("counterbore", "countersink"):
            if name in op:
                body = _sub(op, name, where, tuple(rules[name]))
                R._numbers(body, f"{where}: {name}", rules[name], required=tuple(rules[name]))
        if "counterbore" in op and "countersink" in op:
            raise RecipeError(f"{where}: counterbore и countersink вместе не строятся")
        if "direction" in op:
            _choice(op, "direction", where, ("normal", "reverse"))
        _flag(op, "thread", where)
        return 0
    if kind == "sweep":
        R._check_sketch_ref(op, where, declared)
        path = R._require_field(op, "path", where)
        if not isinstance(path, str) or path not in declared:
            raise RecipeError(f"{where}: path {path!r}: эскиз траектории не объявлен раньше")
        if path == op["sketch"]:
            raise RecipeError(f"{where}: path и sketch это разные эскизы")
        if _flag(op, "cut", where):
            R._require_body(bodies, where, "вырезать")
            return 0
        return 1
    if kind == "loft":
        names = R._require_field(op, "sketches", where)
        if (not isinstance(names, list) or not 2 <= len(names) <= MAX_LOFT_SECTIONS
                or any(not isinstance(n, str) or n not in declared for n in names) or len(set(names)) != len(names)):
            raise RecipeError(f"{where}: sketches это от 2 до {MAX_LOFT_SECTIONS} разных id эскизов, объявленных раньше")
        if _flag(op, "cut", where):
            R._require_body(bodies, where, "вырезать")
            return 0
        return 1
    if kind == "shell":
        R._require_body(bodies, where, "сделать оболочку")
        R._numbers(op, where, rules["shell"], required=("thickness",))
        for selector in _open_list(op, where):
            if (not isinstance(selector, dict) or len(selector) != 1 or next(iter(selector)) not in _AXIS_PAIR
                    or next(iter(selector.values())) not in R.AXIS_NAMES):
                raise RecipeError(f"{where}: open: грань задаётся как {{\"max\": \"z\"}} или {{\"min\": \"x\"}}")
        return 0
    # массивы и зеркало
    R._require_body(bodies, where, "копировать")
    _check_refs(op, where, features)
    if kind == "mirror":
        _choice(op, "plane", where, R.PLANES)
    elif kind == "pattern_circular":
        _choice(op, "axis", where, R.AXES, "OZ")
        R._numbers(op, where, rules[kind], required=("count",))
    else:
        axis = _choice(op, "axis", where, R.AXES)
        R._numbers(op, where, rules[kind], required=("count", "step"))
        second = [key for key in ("axis2", "count2", "step2") if key in op]
        if second and len(second) != 3:
            raise RecipeError(f"{where}: второе направление задаётся тремя полями: axis2, count2, step2")
        if second and _choice(op, "axis2", where, R.AXES) == axis:
            raise RecipeError(f"{where}: axis2 должна отличаться от axis")
    return 0


def _open_list(op: Mapping[str, Any], where: str) -> list:
    value = R._require_field(op, "open", where)
    items = value if isinstance(value, list) else [value]
    if not items or len(items) > 6:
        raise RecipeError(f"{where}: open: от 1 до 6 граней")
    return items


def evaluate_op(op: Mapping[str, Any], where: str, params: Mapping[str, float], out: dict[str, Any]) -> None:
    """Заполнить `out` вычисленными полями (структура уже проверена `validate_op`)."""
    kind = op["op"]
    rules = _rules()
    if "id" in op:
        out["id"] = op["id"]
    if kind == "hole":
        numbers = R._numbers(op, where, rules["hole"], params, required=("diameter",))
        offset = numbers.get("offset", 0.0)
        out["plane"] = op["plane"]
        out["offset"] = offset
        out["diameter"] = numbers["diameter"]
        out["at"] = _positions(op, where, params, rules)
        if "depth" in numbers:
            out["depth"] = numbers["depth"]
        # по умолчанию сверлим внутрь тела: от плоскости, смещённой вверх по нормали, назад
        out["direction"] = op.get("direction", "reverse" if offset > 0 else "normal")
        for name in ("counterbore", "countersink"):
            if name in op:
                out[name] = R._numbers(op[name], f"{where}: {name}", rules[name], params,
                                       required=tuple(rules[name]))
                if out[name]["diameter"] <= out["diameter"]:
                    raise RecipeError(f"{where}: {name}.diameter должен быть больше диаметра отверстия")
        if "counterbore" in out and "depth" in out and out["counterbore"]["depth"] >= out["depth"]:
            raise RecipeError(f"{where}: counterbore.depth должен быть меньше глубины отверстия")
        out["thread"] = bool(op.get("thread", False))
        return
    if kind == "unfold":
        return
    if kind == "sheet_line_bend":
        numbers = R._numbers(op, where, rules["sheet_line_bend"], params, required=("angle",))
        raw, keep = _bend_points(op, where)
        out["line"] = [[R._numeric(v, f"{where}: line", R._EXPR, params) for v in point] for point in raw]
        out["fixed"] = [R._numeric(v, f"{where}: fixed", R._EXPR, params) for v in keep]
        if out["line"][0] == out["line"][1]:
            raise RecipeError(f"{where}: line: точки совпадают")
        (x1, y1), (x2, y2) = out["line"]
        if abs((out["fixed"][0] - x1) * (y2 - y1) - (out["fixed"][1] - y1) * (x2 - x1)) <= 1e-9:
            raise RecipeError(f"{where}: fixed лежит на самой линии, укажите точку на неподвижной стороне")
        out["angle"], out["radius"] = numbers["angle"], numbers.get("radius")
        out["direction"] = op.get("direction", "up")
        return
    if kind == "sheet_bend":
        numbers = R._numbers(op, where, rules["sheet_bend"], params, required=("angle", "length"))
        out["edges"] = R._evaluate_selector(op["edges"], f"{where}: edges", params)
        out["angle"], out["length"], out["radius"] = numbers["angle"], numbers["length"], numbers.get("radius")
        out["direction"] = op.get("direction", "up")
        return
    if kind == "sheet":
        numbers = R._numbers(op, where, rules["sheet"], params, required=("thickness",))
        out["sketch"], out["thickness"] = op["sketch"], numbers["thickness"]
        out["radius"] = numbers.get("radius", numbers["thickness"])
        return
    if kind == "rib":
        numbers = R._numbers(op, where, rules["rib"], params, required=("thickness",))
        out["plane"], out["thickness"], out["offset"] = op["plane"], numbers["thickness"], numbers.get("offset", 0.0)
        out["points"] = [[R._numeric(v, f"{where}: points", R._EXPR, params) for v in point]
                         for point in _rib_points(op, where)]
        return
    if kind == "sweep":
        out["sketch"], out["path"], out["cut"] = op["sketch"], op["path"], bool(op.get("cut", False))
        return
    if kind == "loft":
        out["sketches"], out["cut"] = list(op["sketches"]), bool(op.get("cut", False))
        return
    if kind == "shell":
        out["thickness"] = R._numbers(op, where, rules["shell"], params, required=("thickness",))["thickness"]
        out["open"] = [dict(item) for item in _open_list(op, where)]
        return
    out["ops"] = list(op["ops"])
    if kind == "mirror":
        out["plane"] = op["plane"]
        return
    numbers = R._numbers(op, where, rules[kind], params)
    if kind == "pattern_circular":
        out["axis"] = op.get("axis", "OZ")
        out["count"] = numbers["count"]
        out["angle"] = numbers.get("angle", 360.0)
        return
    out["axis"], out["count"], out["step"] = op["axis"], numbers["count"], numbers["step"]
    if "axis2" in op:
        out["axis2"], out["count2"], out["step2"] = op["axis2"], numbers["count2"], numbers["step2"]
    total = out["count"] * out.get("count2", 1)
    if not out["step"] or ("step2" in out and not out["step2"]):
        raise RecipeError(f"{where}: шаг массива не может быть нулевым")
    if not 2 <= total <= MAX_INSTANCES:
        raise RecipeError(f"{where}: экземпляров {total}, нужно от 2 до {MAX_INSTANCES}")


def _rib_points(op: Mapping[str, Any], where: str) -> list:
    points = R._require_field(op, "points", where)
    if not isinstance(points, list) or not 3 <= len(points) <= 64:
        raise RecipeError(f"{where}: points должен быть списком из 3-64 точек [[x, y], ...] контура ребра "
                          f"(например, треугольник: основание на детали и скос)")
    for number, point in enumerate(points, 1):
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise RecipeError(f"{where}: points: точка {number} должна быть парой [x, y]")
        for value in point:
            R._numeric(value, f"{where}: points: точка {number}", R._EXPR)
    return points


def _positions(op: Mapping[str, Any], where: str, params: Mapping[str, float], rules) -> list[list[float]]:
    """Центры отверстий в координатах эскиза."""
    def num(value, what, rule=R._EXPR):
        return R._numeric(value, f"{where}: {what}", rule, params)

    if "at" in op:
        points = [[num(p[0], "at"), num(p[1], "at")] for p in op["at"]]
    elif "circle" in op:
        v = R._numbers(op["circle"], f"{where}: circle", rules["circle"], params, required=("count", "radius"))
        cx, cy, start = v.get("cx", 0.0), v.get("cy", 0.0), v.get("angle_deg", 0.0)
        points = []
        for i in range(v["count"]):
            a = math.radians(start + 360.0 * i / v["count"])
            points.append([round(cx + v["radius"] * math.cos(a), 9), round(cy + v["radius"] * math.sin(a), 9)])
    else:
        v = R._numbers(op["grid"], f"{where}: grid", rules["grid"], params, required=("nx", "ny", "dx", "dy"))
        cx, cy = v.get("cx", 0.0), v.get("cy", 0.0)
        if v["nx"] * v["ny"] > MAX_INSTANCES:
            raise RecipeError(f"{where}: grid: отверстий {v['nx'] * v['ny']}, не больше {MAX_INSTANCES}")
        points = [[cx + (i - (v["nx"] - 1) / 2) * v["dx"], cy + (j - (v["ny"] - 1) / 2) * v["dy"]]
                  for j in range(v["ny"]) for i in range(v["nx"])]
    sizes = [num(op["diameter"], "diameter", R._POSITIVE)]
    sizes += [num(op[n]["diameter"], n, R._POSITIVE) for n in ("counterbore", "countersink") if n in op]
    diameter = max(sizes)
    for i, a in enumerate(points):
        if any(math.dist(a, b) < diameter - 1e-9 for b in points[i + 1:]):
            raise RecipeError(f"{where}: отверстия пересекаются (расстояние между центрами меньше {diameter:g} мм)")
    return points
