"""Размеры готовой детали: чтение и правка переменных, в том числе у деталей из библиотек КОМПАС.

Зачем: ИИ-агент не может передать размеры библиотеке КОМПАС без её окна, но деталь, которую библиотека уже
построила, состоит из обычных операций с переменными. Их можно прочитать и изменить из кода (проверено на
КОМПАС-3D v25.0.5, 16.12.2026, отдельным экземпляром КОМПАС):

- пружина библиотеки «Механика: Пружины»: переменные ДЕТАЛИ `D1`, `d`, `L`, `n` управляют всей пружиной
  (спирали и эскизы связаны с ними выражениями), D1 = 30, d = 3, L = 80, n = 7,5 пересобрались без ошибок;
- колесо библиотеки «Валы и механические передачи 3D»: ширина венца это «Расстояние 2» операции выдавливания
  (90 → 60 мм, объём 10306 → 6822 см³, зубья на месте); число зубьев и модуль не меняются (зубья без истории);
- обычная деталь: переменные операций зовутся `v20`, `v41`, искать их по `ParameterNote` («Расстояние 1»).

Факты API (там же):

- переменные: `IFeature7.Variables(False, False)` у детали (`TopPart`) и у каждого элемента
  `IFeature7.SubFeatures(1, False, False)`; `IVariable7`: `Name`, `Value`, `Expression`, `ParameterNote`
  (бывает с пробелом в конце), `Note`, `External`, `ReadOnly`, `VariableType` (1 признак, 3 длина, 4 угол);
- запись `IVariable7.Value` поверх выражения ЗАМЕНЯЕТ выражение числом (связь с переменными детали теряется),
  поэтому такие переменные здесь не меняются: менять нужно переменную, от которой зависит выражение;
- пересборка `IKompasDocument3D.RebuildDocument()` (API7) работает и в скрытом неактивном документе;
  `IPart7.RebuildModel(True)` и `Update()` возвращают True, но модель НЕ пересобирают;
- запись `Value` и `RebuildDocument()` ошибок не дают никогда: построилось ли, видно только по `IFeature7.Valid`
  всех элементов (`ObjectError` бывает 0 и при ошибке); глубина −5 строится «в другую сторону» без ошибки;
- скрыто открытый документ становится активным: прежний активный документ возвращается сам (`Active = True`).
"""

from __future__ import annotations

import contextlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import com_iface
from .inspect3d import (_active_document, _close_hidden, _missing, _open_owned, _same_object, read_bounds)
from .kompas import KompasError, com_errors
from .model3d import Part

__all__ = ["Param", "ParamError", "EditResult", "read_params", "find", "apply", "rebuild", "broken_features",
           "read_part_params", "edit_part_params", "KINDS"]

#: `IVariable7.VariableType`: 1 признак, 3 длина, 4 угол (v25); остальное просто «число».
KINDS = {1: "flag", 3: "length", 4: "angle"}
_UNITS = {"length": "мм", "angle": "°"}
SEPARATOR = " / "


class ParamError(KompasError):
    """Изменение не принято: нет такого размера, он вычисляется выражением, значение неверно и т. п."""


@dataclass
class Param:
    """Один размер детали. `key` это то, что агент передаёт в правку."""

    key: str
    scope: str                     # "part" переменная детали, "feature" переменная элемента дерева
    feature: str | None
    name: str
    note: str
    value: float
    expression: str
    kind: str
    read_only: bool = False
    external: bool = False
    obj: Any = field(default=None, repr=False, compare=False)

    @property
    def driven(self) -> bool:
        """Значение вычисляется выражением (не просто число): менять надо переменную из выражения."""
        text = (self.expression or "").strip()
        if not text:
            return False
        try:
            float(text.replace(",", "."))
        except ValueError:
            return True
        return False

    @property
    def unit(self) -> str:
        """Единица для показа. У переменных детали тип ненадёжен (число витков `n` пружины из библиотеки
        на v25 помечено как длина), поэтому единица показывается только у размеров операций."""
        return _UNITS.get(self.kind, "") if self.scope == "feature" else ""

    @property
    def editable(self) -> bool:
        return not self.read_only and not self.driven and self.kind != "flag"

    def as_dict(self) -> dict:
        return {"key": self.key, "scope": self.scope, "feature": self.feature, "name": self.name,
                "note": self.note, "value": self.value, "expression": self.expression, "kind": self.kind,
                "unit": self.unit, "editable": self.editable, "driven": self.driven,
                "read_only": self.read_only, "external": self.external}


@dataclass
class EditResult:
    """Итог правки: что изменено, объём и габарит до и после (мм³, мм)."""

    changed: list[dict]
    volume_before: float
    volume_after: float
    bbox_before: tuple[float, ...] | None
    bbox_after: tuple[float, ...] | None
    params_after: list[Param]


# --- чтение -----------------------------------------------------------------------------------------
def _get(obj, iface: str, member: str, *args, default=None):
    try:
        return com_iface.get(obj, iface, member, *args)
    except Exception as e:      # noqa: BLE001 - нет члена у этой версии или у заглушки: значение по умолчанию
        if _missing(e) or isinstance(e, (KompasError, NotImplementedError)):
            return default
        raise


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _variables(obj) -> list:
    return _as_list(_get(obj, "IFeature7", "Variables", False, False))


def features(top) -> list:
    """Все элементы дерева построения, включая вложенные (`SubFeatures(1, False, False)`)."""
    with com_errors("чтение дерева построения"):
        return _as_list(_get(top, "IFeature7", "SubFeatures", 1, False, False))


def _param(variable, scope: str, feature: str | None) -> Param | None:
    value = _number(_get(variable, "IVariable7", "Value"))
    if value is None:
        return None
    name = _text(_get(variable, "IVariable7", "Name"))
    note = _text(_get(variable, "IVariable7", "ParameterNote")) or _text(_get(variable, "IVariable7", "Note"))
    kind = KINDS.get(_number(_get(variable, "IVariable7", "VariableType")) or 0, "number")
    return Param(key="", scope=scope, feature=feature, name=name, note=note, value=value,
                 expression=_text(_get(variable, "IVariable7", "Expression")), kind=kind,
                 read_only=bool(_get(variable, "IVariable7", "ReadOnly", default=False)),
                 external=bool(_get(variable, "IVariable7", "External", default=False)), obj=variable)


def read_params(top) -> list[Param]:
    """Переменные детали, затем переменные элементов дерева по порядку; у каждой уникальный `key`.

    Ключ переменной детали это её имя (`n`, `D1`), у элемента «элемент / подпись» («Спираль / Число витков»);
    при повторе подписи в одном элементе добавляется имя переменной в квадратных скобках.
    """
    params: list[Param] = []
    with com_errors("чтение переменных детали"):
        for variable in _variables(top):
            param = _param(variable, "part", None)
            if param is not None and param.name:
                param.key = param.name
                params.append(param)
        seen_features: dict[str, int] = {}
        for feature in features(top):
            name = _text(_get(feature, "IFeature7", "Name")) or "Элемент"
            seen_features[name] = seen_features.get(name, 0) + 1
            if seen_features[name] > 1:
                name = f"{name} #{seen_features[name]}"
            own = [p for p in (_param(v, "feature", name) for v in _variables(feature)) if p is not None]
            labels = [p.note or p.name for p in own]
            for param, label in zip(own, labels):
                param.key = f"{name}{SEPARATOR}{label}"
                if labels.count(label) > 1:
                    param.key += f" [{param.name}]"
            params += own
    keys = [p.key for p in params]
    for param in params:                          # переменная детали с именем, как у ключа элемента: редкость
        if keys.count(param.key) > 1:
            param.key += f" [{param.scope}]"
    return params


def find(params: Sequence[Param], key: str) -> Param:
    """Размер по ключу; допускается и имя переменной детали без учёта регистра, если оно однозначно."""
    text = str(key).strip()
    exact = [p for p in params if p.key == text]
    if exact:
        return exact[0]
    loose = [p for p in params if p.key.casefold() == text.casefold()
             or (p.scope == "part" and p.name.casefold() == text.casefold())]
    if len(loose) == 1:
        return loose[0]
    if len(loose) > 1:
        raise ParamError(f"размер «{key}» неоднозначен: " + "; ".join(p.key for p in loose))
    raise ParamError(f"в детали нет размера «{key}»; ключи берите из part_params")


# --- правка -----------------------------------------------------------------------------------------
def _check_value(param: Param, value: Any) -> float:
    if isinstance(value, bool):
        raise ParamError(f"«{param.key}»: нужно число, получено {value!r}")
    number = _number(value)
    if number is None:
        raise ParamError(f"«{param.key}»: нужно конечное число, получено {value!r}")
    if abs(number) > 1e6:
        raise ParamError(f"«{param.key}»: значение {number:g} слишком велико")
    return number


def apply(params: Sequence[Param], changes: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Записать новые значения (`IVariable7.Value`). До пересборки модель не меняется.

    Сначала проверяются ВСЕ изменения, потом пишутся: неверное изменение не оставит половину записанной.
    """
    planned: list[tuple[Param, float]] = []
    for change in changes:
        if not isinstance(change, Mapping) or "param" not in change or "value" not in change:
            raise ParamError("каждое изменение это {\"param\": ключ из part_params, \"value\": число}")
        param = find(params, change["param"])
        if param.read_only:
            raise ParamError(f"«{param.key}» только для чтения")
        if param.kind == "flag":
            raise ParamError(f"«{param.key}» это признак, а не размер: его здесь не меняют")
        if param.driven:
            raise ParamError(f"«{param.key}» вычисляется выражением «{param.expression}»: измените переменную "
                             "из этого выражения (иначе связь размеров детали потеряется)")
        if any(other is param for other, _ in planned):
            raise ParamError(f"«{param.key}» задан дважды")
        planned.append((param, _check_value(param, change["value"])))
    if not planned:
        raise ParamError("нет изменений")
    changed = []
    for param, value in planned:
        with com_errors(f"запись размера «{param.key}»"):
            com_iface.put(param.obj, "IVariable7", "Value", float(value))
        changed.append({"param": param.key, "old": param.value, "new": value, "unit": param.unit})
    return changed


def rebuild(doc) -> None:
    """Пересобрать документ (`RebuildDocument`, API7): у `IPart7.RebuildModel` пересборки нет (v25)."""
    with com_errors("пересборка детали"):
        doc.RebuildDocument()


def broken_features(top) -> list[str]:
    """Элементы дерева, которые после пересборки не построились (`Valid` False), с кодом `ObjectError`."""
    broken = []
    for feature in features(top):
        if bool(_get(feature, "IFeature7", "Valid", default=True)):
            continue
        name = _text(_get(feature, "IFeature7", "Name")) or "Элемент"
        code = _get(feature, "IFeature7", "ObjectError", default=0) or 0
        broken.append(f"{name} (код ошибки {code})" if code else name)
    return broken


# --- целиком: открыть файл, прочитать или изменить, закрыть -------------------------------------------
@contextlib.contextmanager
def _opened(kompas, src: Path, *, read_only: bool):
    """Открыть деталь скрыто (документ точно наш), потом закрыть без сохранения и вернуть активный документ."""
    active = _active_document(kompas)
    doc = _open_owned(kompas, src, read_only=read_only)
    try:
        yield doc
    finally:
        with contextlib.suppress(Exception):
            _close_hidden(doc, src)
        after = _active_document(kompas)
        if active is not None and not _same_object(active, after):
            with contextlib.suppress(Exception):     # скрытый документ сделал себя активным: вернуть как было
                active.Active = True


def read_part_params(kompas, path: str | Path) -> list[Param]:
    """Размеры сохранённой детали (файл открывается скрыто, только для чтения)."""
    src = Path(path)
    with _opened(kompas, src, read_only=True) as doc:
        params = read_params(doc.TopPart)
        for param in params:
            param.obj = None                      # COM-объекты закрытого документа не отдаём наружу
        return params


def _measure(kompas, doc) -> tuple[float, tuple[float, ...] | None]:
    part = Part(kompas, doc, owned=False)
    volume = part.volume_mm3
    try:
        bbox = tuple(read_bounds(part.top))
    except KompasError:
        bbox = None
    return volume, bbox


def edit_part_params(kompas, path: str | Path, changes: Iterable[Mapping[str, Any]], session,
                     save_to: str | Path) -> EditResult:
    """Открыть деталь скрыто, изменить размеры, пересобрать и сохранить результат в `save_to` (через сессию).

    Исходный файл не меняется: документ сохраняется в ДРУГОЙ путь и закрывается. Не построился хоть один
    элемент: `ParamError` со списком, ничего не сохранено.
    """
    src = Path(path)
    with _opened(kompas, src, read_only=False) as doc:
        top = doc.TopPart
        volume_before, bbox_before = _measure(kompas, doc)
        params = read_params(top)
        changed = apply(params, changes)
        rebuild(doc)
        broken = broken_features(top)
        if broken:
            raise ParamError("после изменения не построились: " + "; ".join(broken)
                             + ". Ничего не сохранено, верните значения или выберите другие")
        volume_after, bbox_after = _measure(kompas, doc)
        after = read_params(top)
        kompas.save_as(session, doc, save_to)
    for param in after:
        param.obj = None
    return EditResult(changed=changed, volume_before=volume_before, volume_after=volume_after,
                      bbox_before=bbox_before, bbox_after=bbox_after, params_after=after)
