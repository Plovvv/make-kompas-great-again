"""Правка готовой детали как дельта к её дереву построения (A26).

Что можно изменить:

- `changes`: размеры операций и переменные детали (ключи из `params3d.read_params`);
- `circles`: окружности эскизов (радиус и центр), когда размера в эскизе нет;
- `ops`: новые операции рецепта в конец дерева (эскизы, выдавливание, отверстия, скругления, фаски и т. д.);
- `rename`: имена операций дерева (и новых операций по их `id`);
- `expect`: ожидаемые объём и габарит ПОСЛЕ правки.

Модуль только меняет уже открытый документ и проверяет результат: открытие, сохранение, подтверждение человека
и откат это дело вызывающего (`mkga.mcp.edit_tools`). Нераспознанные операции дерева не трогаются.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import api5, params3d
from .expr import RecipeError
from .inspect3d import _get, read_bounds
from .kompas import KompasError, com_errors
from .model3d import Part
from .recipe import evaluate_appended
from .recipe_build import _check_expect, _execute

__all__ = ["EditError", "Report", "find_open", "is_changed", "read_circles", "apply_edit", "prepare"]


class EditError(KompasError):
    """Правка не принята или не построилась."""


@dataclass
class Report:
    changed: list[dict] = field(default_factory=list)    # размеры: param, old, new, unit
    circles: list[dict] = field(default_factory=list)    # окружности: sketch, index, old, new
    added: list[str] = field(default_factory=list)       # имена новых элементов дерева
    renamed: list[dict] = field(default_factory=list)    # old, new
    volume_before: float = 0.0
    volume_after: float = 0.0
    bbox_before: tuple[float, ...] | None = None
    bbox_after: tuple[float, ...] | None = None


# --- открытый документ ------------------------------------------------------------------------------

def find_open(kompas, path: str | Path):
    """Документ КОМПАСа с этим файлом или None."""
    target = api5._key(path)
    with com_errors("чтение списка открытых документов"):
        docs = kompas.app7.Documents
        for i in range(int(docs.Count)):
            doc = docs.Item(i)
            opened = api5.document_path(doc)
            if opened is not None and api5._key(opened) == target:
                return doc
    return None


def is_changed(doc) -> bool | None:
    """Есть ли в документе несохранённые изменения (`IKompasDocument.Changed`); None: узнать не удалось."""
    try:
        value = doc.Changed
    except Exception:          # noqa: BLE001 - свойства в этой версии нет
        return None
    return bool(value) if isinstance(value, (bool, int)) else None


# --- проверка правки до КОМПАСа ----------------------------------------------------------------------

def prepare(edit: Mapping[str, Any]) -> dict:
    """Проверить правку без КОМПАСа и вычислить новые операции рецепта."""
    changes = list(edit.get("changes") or [])
    circles = list(edit.get("circles") or [])
    rename = list(edit.get("rename") or [])
    ops = edit.get("ops") or []
    if not (changes or circles or rename or ops or edit.get("props")):
        raise EditError("пустая правка: задайте changes, circles, ops или rename")
    for item in circles:
        if not str(item.get("sketch") or "").strip() or "index" not in item:
            raise EditError("circles: нужны sketch (имя эскиза) и index (номер окружности)")
        if not any(key in item for key in ("r", "x", "y")):
            raise EditError("circles: задайте r, x или y")
        if "r" in item and float(item["r"]) <= 0:
            raise EditError("circles: радиус должен быть больше нуля")
    for item in rename:
        if not str(item.get("feature") or "").strip() or not str(item.get("name") or "").strip():
            raise EditError("rename: нужны feature (имя в дереве или id новой операции) и name")
    data = None
    if ops or edit.get("expect") or edit.get("props"):
        recipe = {"schema": 1, "ops": ops}
        for key in ("params", "props", "expect"):
            if edit.get(key):
                recipe[key] = edit[key]
        data = evaluate_appended(recipe)
    return {"changes": changes, "circles": circles, "rename": rename, "data": data}


# --- окружности эскизов ------------------------------------------------------------------------------

def _sketches(top) -> dict:
    collection = top.Sketchs
    result = {}
    for i in range(int(collection.Count)):
        sketch = collection.Item(i)
        result[str(_get(sketch, "Name", default="") or f"sketch:{i + 1}")] = sketch
    return result


def _circle_list(view) -> list:
    circles = view.Circles
    return [circles.Item(i) for i in range(int(circles.Count))]


def read_circles(top) -> list[dict]:
    """Окружности всех эскизов: `[{"sketch", "index", "x", "y", "r"}]`.

    Эскиз открывается на редактирование и сразу закрывается, поэтому вызывать только для своего (копии) документа.
    """
    out = []
    with com_errors("чтение окружностей эскизов"):
        for name, sketch in _sketches(top).items():
            fragment = sketch.BeginEdit()
            try:
                view = fragment.ViewsAndLayersManager.Views.ActiveView
                for index, c in enumerate(_circle_list(view)):
                    out.append({"sketch": name, "index": index, "x": float(c.Xc), "y": float(c.Yc),
                                "r": float(c.Radius)})
            finally:
                sketch.EndEdit()
    return out


def _edit_circles(top, edits: Sequence[Mapping[str, Any]]) -> list[dict]:
    sketches = _sketches(top)
    done = []
    for item in edits:
        name, index = str(item["sketch"]).strip(), int(item["index"])
        sketch = sketches.get(name)
        if sketch is None:
            raise EditError(f"нет эскиза «{name}»; есть: {', '.join(sketches) or 'ни одного'}")
        with com_errors(f"правка эскиза {name}"):
            fragment = sketch.BeginEdit()
            try:
                circles = _circle_list(fragment.ViewsAndLayersManager.Views.ActiveView)
                if not 0 <= index < len(circles):
                    raise EditError(f"в эскизе «{name}» окружностей {len(circles)}, номера с 0")
                circle = circles[index]
                old = {"x": float(circle.Xc), "y": float(circle.Yc), "r": float(circle.Radius)}
                new = {key: float(item.get(key, old[key])) for key in old}
                circle.Xc, circle.Yc, circle.Radius = new["x"], new["y"], new["r"]
                circle.Update()
            finally:
                sketch.EndEdit()
            sketch.Update()
        done.append({"sketch": name, "index": index, "old": old, "new": new})
    return done


# --- имена -------------------------------------------------------------------------------------------

def _named_features(top) -> dict:
    """Элементы дерева по именам; повторы получают « #2», как в ключах `params3d`."""
    result: dict = {}
    seen: dict[str, int] = {}
    for feature in params3d.features(top):
        name = str(_get(feature, "Name", default="") or "")
        if not name:
            continue
        seen[name] = seen.get(name, 0) + 1
        result[name if seen[name] == 1 else f"{name} #{seen[name]}"] = feature
    return result


def _rename(top, items: Sequence[Mapping[str, Any]], made: Mapping[str, list]) -> list[dict]:
    tree = _named_features(top)
    plan = []
    for item in items:                       # сначала найти всё, потом менять: имена могут пересекаться
        key, new = str(item["feature"]).strip(), str(item["name"]).strip()
        feature = made[key][0] if made.get(key) else tree.get(key)
        if feature is None:
            raise EditError(f"нет операции «{key}»; есть: {', '.join(tree) or 'ни одной'}")
        plan.append((feature, str(_get(feature, "Name", default=key) or key), new))
    with com_errors("переименование операций"):
        for feature, _old, new in plan:
            feature.Name = new
            feature.Update()
    return [{"old": old, "new": new} for _feature, old, new in plan]


# --- применение --------------------------------------------------------------------------------------

def _measure(part: Part) -> tuple[float, tuple[float, ...] | None]:
    volume = part.volume_mm3
    try:
        bbox = tuple(read_bounds(part.top))
    except KompasError:
        bbox = None
    return volume, bbox


def _check_broken(top, stage: str) -> None:
    broken = params3d.broken_features(top)
    if broken:
        raise EditError(f"{stage} не построились: " + "; ".join(broken))


def apply_edit(kompas, doc, prepared: Mapping[str, Any]) -> Report:
    """Применить подготовленную `prepare` правку к открытому документу-детали. Документ НЕ сохраняется."""
    part = Part.existing(kompas, doc)
    top = part.top
    report = Report()
    report.volume_before, report.bbox_before = _measure(part)
    already = set(params3d.broken_features(top))
    if already:
        raise EditError("в детали уже есть непостроенные элементы: " + "; ".join(sorted(already)))

    if prepared["changes"]:
        report.changed = params3d.apply(params3d.read_params(top), prepared["changes"])
    if prepared["circles"]:
        report.circles = _edit_circles(top, prepared["circles"])
    if report.changed or report.circles:
        params3d.rebuild(doc)
        _check_broken(top, "после изменения размеров")

    made: dict[str, list] = {}
    data = prepared["data"]
    if data is not None:
        before = set(_named_features(top))
        made = _execute(part, data)
        params3d.rebuild(doc)
        _check_broken(top, "после новых операций")
        report.added = [name for name in _named_features(top) if name not in before]

    if prepared["rename"]:
        report.renamed = _rename(top, prepared["rename"], made)
        renames = {item["old"]: item["new"] for item in report.renamed}
        report.added = [renames.get(name, name) for name in report.added]

    report.volume_after, report.bbox_after = _measure(part)
    if report.volume_after <= 0:
        raise EditError("после правки у детали не осталось объёма")
    if data is not None:
        planes = [op["plane"] for op in data["ops"] if op["op"] == "sketch"]
        _check_expect(data.get("expect"), report.volume_after, report.bbox_after, planes)
    return report
