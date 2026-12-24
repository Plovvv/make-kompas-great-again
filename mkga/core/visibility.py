"""Видимость компонентов активной сборки (M07): «оставить только выделенное», «скрыть», «вернуть как было».

Меняется только видимость в памяти КОМПАС: файл не сохраняется, сохраняет человек. До первого изменения
прежняя видимость всех компонентов верхнего уровня записывается снимком в папку данных мода, поэтому «вернуть как
было» работает и после закрытия окна мода, и возвращает в том числе компоненты, скрытые человеком заранее.

Уровень: скрываются компоненты ВЕРХНЕГО уровня сборки. Выделенное внутри подсборки оставляет или скрывает всю
подсборку: видимость вложенных компонентов КОМПАС может брать из файла подсборки, и точный возврат для неё не
гарантирован.

Проверено на живом v25.0.5.0 (24.12.2026, `tools/probe_visibility.py`, `tests/test_live_visibility.py`):
`IPart7.Hidden` + `IPart7.Update()` пишутся и читаются; `Reference` и `Parent` читаются; выделенный компонент
приходит с `ModelObjectType` 104, грань и вложенный компонент сводятся к компоненту верхнего уровня;
`IKompasDocument.Changed` становится True. Раздел спецификации через `IPropertyKeeper` компонента не читается (None),
поэтому крепёж определяется по файлу детали. Скорость: 52 компонента быстрее 2 с; 203 компонента с выключенной перерисовкой окна: скрыть 6,0 с, вернуть 6,1 с
(в первом прогоне без этого было 25-30 с, в замере 8,7 с: время зависит от состояния КОМПАС).
Не проверено: «Отменить» КОМПАС, `InheritVisible` со значением True.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..ui import dock
from . import com_iface, inspect3d, selection
from . import constants as C
from .api5 import document_path
from .kompas import Kompas, KompasError, com_errors
from .settings import Settings

FASTENER_SECTION = 25                       # раздел спецификации «Стандартные изделия»
FASTENERS_SAME, FASTENERS_KEEP, FASTENERS_HIDE = "same", "keep", "hide"
MODE_ONLY, MODE_HIDE = "only", "hide"
_SNAPSHOTS = "snapshots"
QUIET_FROM = 20                             # с какого числа изменений выключать перерисовку окна КОМПАС
_WM_SETREDRAW, _REDRAW_ALL = 0x000B, 0x0001 | 0x0004 | 0x0080 | 0x0400
_ASSEMBLY_TYPES = (C.ksDocumentAssembly, C.ksDocumentTechnologyAssembly)


@dataclass
class Component:
    """Компонент верхнего уровня открытой сборки. `raw` живёт только в потоке, где получен."""

    raw: Any
    name: str
    file: str
    place: str          # положение строкой: различает одинаковые детали (10 одинаковых болтов)
    hidden: bool
    inherit: bool | None


@dataclass
class View:
    """Открытая сборка и то, что в ней выделено."""

    doc: Any
    key: str
    title: str
    components: list[Component]
    selected: set[int] = field(default_factory=set)      # номера в `components`


@dataclass
class Preview:
    title: str
    total: int
    hidden: int
    selected: int
    hide_only: int       # сколько скроет «оставить только выделенное»
    hide_selected: int   # сколько скроет «скрыть выделенное»
    has_snapshot: bool


@dataclass
class Result:
    total: int
    hidden: int = 0
    shown: int = 0
    missing: int = 0
    failed: list[str] = field(default_factory=list)
    became_changed: bool = False


class NoAssembly(KompasError):
    """Активный документ не сборка (или документов нет)."""


def _ref(obj) -> Any:
    try:
        return obj.Reference
    except Exception:  # noqa: BLE001 - у объекта нет Reference
        return None


def _place(part) -> str:
    frame = selection._Frame._read(part)
    if frame is None:
        return ""
    origin, axes = frame
    return ";".join(f"{v:.3f}" for v in (*origin, *axes[0], *axes[1]))


def _inherit(part) -> bool | None:
    try:
        return bool(part.InheritVisible)
    except Exception:  # noqa: BLE001 - свойства нет в этой версии
        return None


def _component(part, light: bool) -> Component:
    return Component(raw=part, name="" if light else str(part.Name or ""), file=str(part.FileName or ""),
                     place="" if light else _place(part), hidden=bool(part.Hidden),
                     inherit=None if light else _inherit(part))


def read(kompas: Kompas, *, light: bool = False) -> View:
    """Компоненты активной сборки и номера тех, что выделены (в дереве или на виде).

    `light`: только для подсказки в окне (без имён и положений, меньше вызовов на большой сборке); менять
    видимость по такому чтению нельзя."""
    with com_errors("чтение сборки"):
        doc = kompas.app7.ActiveDocument
        if doc is None:
            raise NoAssembly("Нет открытого документа")
        if int(doc.DocumentType) not in _ASSEMBLY_TYPES:
            raise NoAssembly("Активный документ не сборка: откройте сборку .a3d")
        top = doc.TopPart
        parts = top.Parts
        raws = [parts.Part(i) for i in range(int(parts.Count))]
        components = [_component(p, light) for p in raws]
        path = document_path(doc)
        title = str(doc.Name or (path.name if path else "Сборка"))
        view = View(doc=doc, key=str(path or title).casefold(), title=title, components=components)
        by_ref = {_ref(p): i for i, p in enumerate(raws) if _ref(p) is not None}
        for obj in selection.selected_raw(doc):
            index = _top_index(obj, raws, by_ref)
            if index is not None:
                view.selected.add(index)
    return view


def _is_component(obj) -> bool:
    try:
        return isinstance(obj.FileName, str) and obj.Marking is not None
    except Exception:  # noqa: BLE001 - грань, ребро, плоскость: не компонент
        return False


def _top_index(obj, raws: list, by_ref: dict) -> int | None:
    """Номер компонента верхнего уровня, которому принадлежит выделенный объект (None: сама сборка)."""
    node = obj if _is_component(obj) else getattr(obj, "Part", None)
    for _depth in range(16):
        if node is None:
            return None
        ref = _ref(node)
        if ref is not None and ref in by_ref:
            return by_ref[ref]
        for i, raw in enumerate(raws):
            if raw is node:
                return i
        try:
            node = node.Parent
        except Exception:  # noqa: BLE001 - выше не подняться
            return None
    return None


# --- крепёж -----------------------------------------------------------------------------------
def spec_fasteners(doc) -> set[str]:
    """Файлы деталей из объектов спецификации сборки с разделом «Стандартные изделия» (живой v25: у деталей
    из чужих библиотек раздел записан только там). Быстро, документы не открывает."""
    found: set[str] = set()
    try:
        descriptions = doc.SpecificationDescriptions
        for i in range(int(descriptions.Count)):
            objects = descriptions.Item(i).BaseObjects
            for j in range(int(objects.Count)):
                obj = objects.Item(j)
                with contextlib.suppress(Exception):
                    if int(obj.Section) != FASTENER_SECTION:
                        continue
                    geometry = obj.Geometry
                    for part in geometry if isinstance(geometry, (tuple, list)) else [geometry]:
                        found.add(str(part.FileName).casefold())
    except Exception:  # noqa: BLE001 - у сборки нет спецификации
        pass
    return found


def _section_of_component(part) -> int | None:
    xml = com_iface.get(part, "IPropertyKeeper", "Properties")
    if not isinstance(xml, str):
        return None
    match = inspect3d._SPEC_SECTION.search(xml)
    return int(match.group(1)) if match else None


def _section_of_file(kompas: Kompas, file: str) -> int | None:
    """Раздел из свойств файла детали: открыть скрыто на чтение и закрыть (уже открытую деталь не трогаем)."""
    src = Path(file)
    if not src.is_file() or inspect3d.is_open(kompas, src):
        return None
    active = inspect3d._active_document(kompas)
    doc = inspect3d._open_owned(kompas, src)
    try:
        return inspect3d._spec_section(doc)
    finally:
        with contextlib.suppress(Exception):
            inspect3d._close_hidden(doc, src)
        inspect3d._check_active(kompas, active, src)


def fasteners(kompas: Kompas, view: View, cache: dict[str, bool], *, open_files: bool = True) -> set[int]:
    """Номера компонентов-крепежа. `cache` (файл -> крепёж или нет) переживает повторные вызовы.

    `open_files=False`: только дешёвые источники (спецификация сборки и кэш), для подсказки в окне.
    """
    listed = spec_fasteners(view.doc)
    found: set[int] = set()
    for i, comp in enumerate(view.components):
        if not comp.file or comp.file.casefold().endswith(".a3d"):
            continue
        key = comp.file.casefold()
        if key in listed:
            found.add(i)
            continue
        if key not in cache:
            section = None
            try:
                section = _section_of_component(comp.raw)
            except Exception:  # noqa: BLE001 - свойства компонента не читаются: смотрим файл
                pass
            if section is None:
                if not open_files:
                    continue
                try:
                    section = _section_of_file(kompas, comp.file)
                except KompasError:
                    section = None
            cache[key] = section == FASTENER_SECTION
        if cache[key]:
            found.add(i)
    return found


# --- что скрыть -------------------------------------------------------------------------------
def plan(view: View, mode: str, fastener_mode: str = FASTENERS_SAME, fastener_set: set[int] = frozenset()) -> dict[int, bool]:
    """{номер компонента: скрыт после действия}. Только компоненты, у которых видимость меняется.

    «Только выделенное»: выделенные становятся видимыми, остальные скрываются. «Скрыть выделенное»: выделенные
    скрываются, остальные не трогаются. Крепёж «не трогать»: невыделенный (для «только») и выделенный (для
    «скрыть») крепёж остаётся как есть. «Скрывать»: скрывается весь крепёж; в «только выделенное» выделенный
    крепёж остаётся видимым (его выбрали явно).
    """
    after: dict[int, bool] = {}
    for i, comp in enumerate(view.components):
        fastener = i in fastener_set
        chosen = i in view.selected
        hidden = comp.hidden
        if mode == MODE_ONLY:
            if chosen:
                hidden = False
            elif not (fastener and fastener_mode == FASTENERS_KEEP):
                hidden = True
        else:
            if chosen and not (fastener and fastener_mode == FASTENERS_KEEP):
                hidden = True
            if fastener and fastener_mode == FASTENERS_HIDE:
                hidden = True
        if hidden != comp.hidden:
            after[i] = hidden
    return after


def preview(view: View, fastener_mode: str, fastener_set: set[int], has_snapshot: bool) -> Preview:
    def count(mode: str) -> int:
        if not view.selected:
            return 0
        return sum(1 for hidden in plan(view, mode, fastener_mode, fastener_set).values() if hidden)

    return Preview(title=view.title, total=len(view.components), hidden=sum(c.hidden for c in view.components),
                   selected=len(view.selected), hide_only=count(MODE_ONLY), hide_selected=count(MODE_HIDE),
                   has_snapshot=has_snapshot)


# --- снимок -----------------------------------------------------------------------------------
def _entry(comp: Component) -> dict[str, Any]:
    return {"name": comp.name, "file": comp.file, "place": comp.place, "hidden": comp.hidden,
            "inherit": comp.inherit}


def match(entries: list[dict], components: list[Component]) -> dict[int, int]:
    """{номер записи снимка: номер компонента}. Сначала файл, имя и положение; потом файл и имя по порядку."""
    result: dict[int, int] = {}
    free = set(range(len(components)))
    for exact in (True, False):
        pool: dict[tuple, list[int]] = {}
        for i in sorted(free):
            c = components[i]
            pool.setdefault((c.file.casefold(), c.name, c.place if exact else None), []).append(i)
        for n, e in enumerate(entries):
            if n in result:
                continue
            queue = pool.get((str(e["file"]).casefold(), e["name"], e["place"] if exact else None))
            if queue:
                result[n] = queue.pop(0)
                free.discard(result[n])
    return result


class Snapshots:
    """Снимки видимости по сборкам в папке данных мода (переживают закрытие окна и КОМПАС)."""

    def __init__(self, data_dir: str | Path, log=lambda _m: None):
        self._store = Settings(Path(data_dir) / "visibility.json", log=log)

    def get(self, key: str) -> dict | None:
        return (self._store.get(_SNAPSHOTS) or {}).get(key)

    def put(self, key: str, value: dict | None) -> None:
        data = dict(self._store.get(_SNAPSHOTS) or {})
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        self._store.set(_SNAPSHOTS, data)

    def remember(self, view: View) -> None:
        """Записать состояние ДО изменения. Старые записи не переписываются; снимок берётся заново, только если
        всё уже выглядит как в нём (прошлые скрытия вернули или документ закрыли без сохранения)."""
        old = self.get(view.key)
        entries = list(old["components"]) if old else []
        pairs = match(entries, view.components)
        if old and len(pairs) == len(entries) and all(
                entries[n]["hidden"] == view.components[i].hidden for n, i in pairs.items()):
            entries, pairs = [], {}
        known = set(pairs.values())
        entries += [_entry(c) for i, c in enumerate(view.components) if i not in known]
        stamp = old["taken_at"] if old and pairs else datetime.now().isoformat(timespec="seconds")
        self.put(view.key, {"title": view.title, "taken_at": stamp, "components": entries})


# --- изменение --------------------------------------------------------------------------------
def _set_hidden(comp: Component, hidden: bool, inherit: bool | None = None) -> bool:
    """Записать видимость и проверить чтением. True: получилось."""
    try:
        comp.raw.Hidden = hidden
        if inherit:
            comp.raw.InheritVisible = True
        comp.raw.Update()
        ok = bool(comp.raw.Hidden) == hidden
    except Exception:  # noqa: BLE001 - КОМПАС отказал для этого компонента: назовём его и пойдём дальше
        return False
    if ok:
        comp.hidden = hidden
    return ok


def _changed(doc) -> bool:
    try:
        return bool(doc.Changed)
    except Exception:  # noqa: BLE001
        return False


@contextlib.contextmanager
def quiet_window(changes: int):
    """Не перерисовывать окно КОМПАС, пока меняется видимость многих компонентов.

    Замер на живом v25 (24.12.2026, `tools/probe_visibility_speed.py`, 202 компонента): 8,7 с с перерисовкой,
    5,7 с без неё, картинка после та же. Быстрее не выходит: без `Update()` каждого компонента на экране ничего
    не скрывается. Перерисовка всегда включается обратно; пока она выключена, окно мода нельзя закрывать
    (поток оборвётся и окно КОМПАС останется замершим).
    """
    hwnd = None
    if os.name == "nt" and changes >= QUIET_FROM:
        with contextlib.suppress(OSError):
            hwnd = dock.Win32().find_kompas()
    if not hwnd:
        yield
        return
    user32 = ctypes.windll.user32
    user32.SendMessageW(hwnd, _WM_SETREDRAW, 0, 0)
    try:
        yield
    finally:
        user32.SendMessageW(hwnd, _WM_SETREDRAW, 1, 0)
        user32.RedrawWindow(hwnd, None, None, _REDRAW_ALL)


def apply(view: View, mode: str, snapshots: Snapshots, fastener_mode: str = FASTENERS_SAME,
          fastener_set: set[int] = frozenset()) -> Result:
    """Оставить только выделенное или скрыть выделенное. Снимок пишется на диск ДО первого изменения."""
    if not view.selected:
        raise KompasError("Ничего не выделено: выделите компоненты на виде или в дереве")
    changes = plan(view, mode, fastener_mode, fastener_set)
    result = Result(total=len(view.components))
    if not changes:
        return result
    snapshots.remember(view)
    before = _changed(view.doc)
    with quiet_window(len(changes)):
        for i, hidden in changes.items():
            comp = view.components[i]
            if not _set_hidden(comp, hidden):
                result.failed.append(comp.name or comp.file)
            elif hidden:
                result.hidden += 1
            else:
                result.shown += 1
    result.became_changed = not before and _changed(view.doc)
    return result


def restore(view: View, snapshots: Snapshots) -> Result:
    """Вернуть видимость из снимка. Снимок удаляется, только если вернулось всё."""
    snap = snapshots.get(view.key)
    if not snap:
        raise KompasError("Возвращать нечего: для этой сборки мод ничего не скрывал")
    entries = snap["components"]
    pairs = match(entries, view.components)
    result = Result(total=len(view.components), missing=len(entries) - len(pairs))
    before = _changed(view.doc)
    todo = []
    for n, i in pairs.items():
        comp, was = view.components[i], entries[n]
        inherit_back = bool(was.get("inherit")) and comp.inherit is False
        if comp.hidden != was["hidden"] or inherit_back:
            todo.append((comp, was))
    with quiet_window(len(todo)):
        for comp, was in todo:
            if not _set_hidden(comp, was["hidden"], was.get("inherit")):
                result.failed.append(comp.name or comp.file)
            elif was["hidden"]:
                result.hidden += 1
            else:
                result.shown += 1
    result.became_changed = not before and _changed(view.doc)
    if not result.missing and not result.failed:
        snapshots.put(view.key, None)
    return result
