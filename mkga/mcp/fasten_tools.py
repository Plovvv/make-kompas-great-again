"""Инструменты ИИ: набор крепежа в отверстия открытой сборки (A28 п. 3): `assembly_fasten_preview`, `assembly_fasten`.

Используют готовую расстановку мода «Каталог комплектующих» (`mkga_components.place`, `sets`, M03): детали набора
(винт, шайбы, гайка) создаются из каталога и ставятся в каждое выделенное отверстие на выделенную плоскую грань с
сопряжениями (`mkga.core.fasten`). Выделение: отверстия (цилиндрическая или коническая грань, круглое ребро) и одна
плоская опорная грань; паз здесь не поддерживается.

Запись, как у `assembly_part_add`: окно подтверждения, сборка сохранена и без несохранённых изменений, всё одной
сессией отката, файлы деталей лежат рядом со сборкой.
"""

from __future__ import annotations

import base64
import contextlib
import importlib
from pathlib import Path
from typing import Any

from ..core import api5, constants as C, fasten, model_edit, selection
from ..core.kompas import KompasError
from ..core.safe_io import SafeIOError
from .components import PACKAGE, ComponentsUnavailable, load_components
from .create_tools import _confirm_answer, _num
from .inplace_tools import SAVE_FIRST, _before_image, _Refused
from .read_tools import _connect, describe_selection
from .tools import Tool, ToolEnv, ToolResult, error_result, image_result, text_result

MAX_ITEMS = 6
MAX_HOLES = 40


def _mod(name: str):
    load_components()                         # путь к модулям мода попадает в sys.path
    return importlib.import_module(f"{PACKAGE}.{name}")


class _SharedSession:
    """`ctx.session` для мода: отдаёт общую сессию, фиксирует и откатывает её владелец (инструмент)."""

    def __init__(self, session):
        self._session = session

    @contextlib.contextmanager
    def __call__(self, title: str, dry_run: bool = False):
        yield self._session


def _make_set(sets, arguments: dict):
    items = arguments.get("items")
    if not isinstance(items, list) or not items:
        raise _Refused("Нужен items: список деталей набора снизу вверх, например "
                       "[{\"standard\": \"din-125-a\", \"size\": \"M6\"}, {\"standard\": \"din-912\", \"size\": \"M6\", \"length\": 20}]")
    if len(items) > MAX_ITEMS:
        raise _Refused(f"в наборе {len(items)} деталей, допустимо не больше {MAX_ITEMS}")
    out = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) - {"standard", "size", "length", "gap"} \
                or not isinstance(item.get("standard"), str) or not isinstance(item.get("size"), str):
            raise _Refused(f"items[{i}]: нужны standard и size (необязательно length и gap, мм)")
        try:
            out.append(sets.FastenerItem.from_dict(item))
        except (TypeError, ValueError) as e:
            raise _Refused(f"items[{i}]: {e}") from e
    seat = arguments.get("seat", 0)
    if isinstance(seat, bool) or not isinstance(seat, int):
        raise _Refused("seat это номер детали (с 0), которая ложится на плоскость")
    return sets.FastenerSet(str(arguments.get("name") or "Набор крепежа (ИИ)"), tuple(out), seat)


def _context(env: ToolEnv):
    kompas, problem = _connect(env)
    if kompas is None:
        raise _Refused(problem)
    doc = kompas.active_document
    if doc is None:
        raise _Refused("В КОМПАС нет открытого документа: откройте сборку и выделите отверстия и плоскость")
    if doc.DocumentType != C.ksDocumentAssembly:
        raise _Refused("Активный документ не сборка: набор ставится только в открытую сборку .a3d")
    path = api5.document_path(doc)
    if path is None or not path.is_file():
        raise _Refused("Сборка ещё ни разу не сохранена. " + SAVE_FIRST)
    changed = model_edit.is_changed(doc)
    if changed:
        raise _Refused("В открытой сборке есть несохранённые изменения. " + SAVE_FIRST)
    if changed is None:
        raise _Refused("Не удалось узнать, сохранена ли сборка: сохраните её и повторите")
    return kompas, doc, path


def _pick(doc):
    """Отверстия (без повторов одной оси) и одна плоскость из выделенного: объекты КОМПАС и описания."""
    top = doc.TopPart
    holes, axes, planes, items = [], [], [], []
    for obj in selection.selected_raw(doc):
        d = selection.describe(obj, top)
        items.append(d)
        if fasten.is_hole(d):
            if any(fasten.same_axis(d, other) for other in axes):
                continue                       # грань и зенковка одного отверстия
            holes.append(obj)
            axes.append(d)
        elif d.get("surface") == "plane":
            planes.append(obj)
    if not holes or len(planes) != 1:
        raise _Refused("Выделите отверстия (цилиндрические грани или круглые рёбра) и ОДНУ плоскую опорную грань. "
                       "Сейчас: " + selection.summary(items))
    if len(holes) > MAX_HOLES:
        raise _Refused(f"отверстий {len(holes)}, допустимо не больше {MAX_HOLES}")
    return holes, planes[0], items


def _prepare(env: ToolEnv, arguments: dict):
    try:
        components = load_components()
        sets = _mod("sets")
        std_set = _make_set(sets, arguments)
        sets.resolve(components.catalog.standards, std_set)
    except ComponentsUnavailable as e:
        raise _Refused(str(e)) from e
    except sets.SetError as e:
        raise _Refused(f"Набор не принят: {e}") from e
    kompas, doc, path = _context(env)
    holes, plane, items = _pick(doc)
    return components, sets, std_set, kompas, doc, path, holes, plane, items


def _lines(sets, standards, std_set, holes_n: int, path: Path, items) -> list[str]:
    lines = [f"Набор «{std_set.name}» в {holes_n} отверстий сборки «{path.name}»: "
             + sets.stack_text(standards, std_set, top_down=True)]
    warning = sets.screw_warning(standards, std_set)
    if warning:
        lines.append("Внимание: " + warning)
    lines.append("Выделенное: " + selection.summary(items))
    return lines


def assembly_fasten_preview(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        components, sets, std_set, _k, _d, path, holes, _plane, items = _prepare(env, arguments)
    except _Refused as e:
        return error_result(str(e))
    lines = _lines(sets, components.catalog.standards, std_set, len(holes), path, items)
    lines.append(describe_selection(items))
    lines.append("Детали создаются из каталога и ставятся с сопряжениями при assembly_fasten; сейчас ничего не записано.")
    return text_result("\n".join(lines), {"holes": len(holes), "stack": sets.stack_text(
        components.catalog.standards, std_set, top_down=True)})


def assembly_fasten(env: ToolEnv, arguments: dict) -> ToolResult:
    if env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    try:
        components, sets, std_set, kompas, doc, path, holes, plane, items = _prepare(env, arguments)
        place = _mod("place")
        builder = components.builder_module
        folder = path.parent
        standards = components.catalog.standards
        files = []
        for std, size, _dims, length in sets.resolve(standards, std_set):
            files.append(builder.plan(builder.Request(std, size, length, folder, open_after=False)).path)
    except _Refused as e:
        return error_result(str(e))
    except builder.BuildError as e:
        return error_result(f"Набор не принят: {e}")

    before = _before_image(env, kompas, path)
    lines = _lines(sets, standards, std_set, len(holes), path, items)
    new_files = [p for p in dict.fromkeys(files) if not p.exists()]
    proposal = {
        "schema": 1,
        "title": f"Поставить набор «{std_set.name}» в {len(holes)} отверстий сборки «{path.stem}»",
        "tool": "assembly_fasten",
        "changes": [*({"kind": "create", "path": str(p)} for p in new_files),
                    {"kind": "replace", "path": str(path)}],
        "note": "\n".join(lines),
        "open": False,
    }
    if before is not None:
        proposal["image_before_png_base64"] = base64.b64encode(before).decode("ascii")
        proposal["image_png_base64"] = proposal["image_before_png_base64"]
    try:
        allowed, _open = _confirm_answer(env.confirm(proposal))
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        out = error_result(f"Окно подтверждения не ответило: {e}. Сборка не изменена")
        out.log.update(decision="refused", files=[])
        return out
    if not allowed:
        out = text_result(f"Пользователь отклонил набор крепежа в {path}. Сборка не изменена.")
        out.log.update(decision="refused", files=[])
        return out

    dirty = ("Сборка в КОМПАС могла измениться, но НЕ сохранена, файл прежний: закройте её без сохранения и "
             "откройте снова.")
    session = None
    try:
        doc_now = kompas.active_document
        if doc_now is None or api5.document_path(doc_now) != path or model_edit.is_changed(doc_now):
            raise _Refused("Пока ждали подтверждения, активный документ или сборка изменились: повторите")
        holes, plane, items_now = _pick(doc_now)
        if items_now != items:
            raise _Refused("Пока ждали подтверждения, выделение изменилось: ничего не записано, повторите")
        session = env.backups().begin("mcp", f"Набор крепежа в сборку {path.stem}")
        shared = _SharedSession(session)
        placed = place.place_many(kompas, shared, standards, doc_now, folder, std_set, holes, plane)
        kompas.save_as(session, doc_now, path)
        session.commit()
    except _Refused as e:
        _rollback(session)
        return error_result(str(e))
    except (place.PlaceError, sets.SetError, fasten.FastenError, builder.BuildError, KompasError, SafeIOError,
            OSError) as e:
        _rollback(session)
        return error_result(f"Набор не поставлен: {e}. {dirty}")
    except BaseException:
        _rollback(session)
        raise
    session_id = session.info.id
    text = "\n".join([
        f"Поставлено {len(placed)} деталей в {len(holes)} отверстий, положение сверено, сборка сохранена: {path}",
        *[f"  новый файл детали: {p}" for p in new_files],
        f"Откат: закройте сборку в КОМПАС, потом хаб MKGA → «История изменений» или `mkga undo {session_id}`."])
    data = {"files": [*map(str, new_files), str(path)], "session": session_id, "components": len(placed)}
    out = text_result(text, data)
    out.log.update(decision="allowed", files=data["files"], session=session_id)
    return out


def _rollback(session) -> None:
    if session is not None:
        with contextlib.suppress(SafeIOError, OSError):
            session.rollback()


_ITEMS = {
    "type": "array", "minItems": 1, "maxItems": MAX_ITEMS,
    "description": "Детали набора снизу вверх: [{standard (id из catalog_search), size, length (для винта), "
                   "gap (зазор до следующей детали выше, мм)}]. Не больше одного винта; значения только из таблиц "
                   "каталога (catalog_describe).",
    "items": {"type": "object", "properties": {
        "standard": {"type": "string"}, "size": {"type": "string"}, "length": {"type": "number"},
        "gap": {"type": "number", "minimum": 0}},
        "required": ["standard", "size"], "additionalProperties": False},
}
_PROPS = {"items": _ITEMS,
          "seat": {"type": "integer", "minimum": 0,
                   "description": "Номер детали (с 0, снизу), которая ложится на выделенную плоскость; по умолчанию 0."},
          "name": {"type": "string", "maxLength": 100}}

TOOLS: list[Tool] = [
    Tool(
        name="assembly_fasten_preview",
        description="Набор крепежа в отверстия открытой сборки, проверка: какие детали каталога и как встанут в "
                    "выделенные отверстия (цилиндрические грани или круглые рёбра) на выделенную плоскую грань. "
                    "Выделение читается из КОМПАС (kompas_selection). Ничего не записывает.",
        input_schema={"type": "object", "properties": _PROPS, "required": ["items"], "additionalProperties": False},
        handler=assembly_fasten_preview,
        writes=False,
    ),
    Tool(
        name="assembly_fasten",
        description="Поставить набор крепежа из каталога (винт, шайбы, гайка) в каждое выделенное отверстие открытой "
                    "сборки с сопряжениями: после окна подтверждения создаёт файлы деталей рядом со сборкой, "
                    "ставит, сверяет положение и сохраняет сборку одной сессией отката. Сначала assembly_fasten_preview.",
        input_schema={"type": "object", "properties": _PROPS, "required": ["items"], "additionalProperties": False},
        handler=assembly_fasten,
        writes=True,
    ),
]
