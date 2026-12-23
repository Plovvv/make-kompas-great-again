"""Инструменты ИИ: чертёж по модели (A29): `drawing_preview` и `drawing_create`.

Предпросмотр строит чертёж во временной папке; создание делает то же, показывает окно подтверждения и пишет
`.cdw` одной сессией отката. Документы человека не открываются для записи и не меняются: виды строятся по
сохранённому файлу детали, свойства читаются по его копии.
"""

from __future__ import annotations

import base64
import shutil
from dataclasses import dataclass
from pathlib import Path

from ..core import api5, constants as C, drawing2d, drawing_layout as dl, sheet_material as sm
from ..core.kompas import KompasError
from ..core.safe_io import BackupStore, SafeIOError
from .create_tools import _confirm_answer, _temp_dir
from .edit_tools import MAX_IMAGE_BYTES
from .read_tools import BadPath, _connect, checked_part_path
from .tools import Tool, ToolEnv, ToolResult, error_result, image_result, text_result


class _Refused(Exception):
    pass


def _source(env: ToolEnv, arguments: dict):
    raw = arguments.get("path")
    path = None
    if raw:
        try:
            path = checked_part_path(raw)
        except BadPath as e:
            raise _Refused(str(e)) from e
    kompas, problem = _connect(env)
    if kompas is None:
        raise _Refused(problem)
    if path is None:
        doc = kompas.active_document
        if doc is None or doc.DocumentType != C.ksDocumentPart:
            raise _Refused("Нужна деталь: откройте её в КОМПАС или передайте path")
        path = api5.document_path(doc)
        if path is None or not path.is_file():
            raise _Refused("Деталь ещё не сохранена: сохраните её (Ctrl+S) и повторите")
        if getattr(doc, "Changed", False):
            raise _Refused("В детали есть несохранённые изменения: сохраните её (Ctrl+S) и повторите")
    if path.suffix.lower() != ".m3d":
        raise _Refused(f"Чертёж строится по детали .m3d, а не {path.name}")
    return kompas, path


@dataclass
class _Built:
    report: drawing2d.Report
    content: bytes            # готовый .cdw
    image: bytes              # PNG листа или пусто


def _build(env: ToolEnv, kompas, path: Path, arguments: dict) -> _Built:
    work = _temp_dir(env)
    try:
        target = work / f"{path.stem}.cdw"
        store = BackupStore(work / "backups")
        session = store.begin("mcp", "Предпросмотр чертежа (MCP)")
        with drawing2d.build(kompas, path, arguments) as (doc, report):
            kompas.save_as(session, doc, target)
        session.commit()
        try:
            image = api5.render_drawing(kompas, target)
        except KompasError as e:
            report.warnings.append(f"картинку листа получить не удалось: {e}")
            image = b""
        return _Built(report, target.read_bytes(), image)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _lines(path: Path, report: drawing2d.Report) -> list[str]:
    lines = [f"Чертёж детали «{path.stem}»: лист {report.sheet_format}, масштаб {dl.scale_label(report.scale)}, "
             f"виды: {', '.join(report.views)}, размеров: {report.dimensions}."]
    lines += [f"{n[0].upper()}{n[1:]}." for n in report.notes]
    lines += [f"Внимание: {w}." for w in report.warnings]
    lines.append("Шероховатость и фамилии не заполняются, технические требования только заданные (общие допуски и радиусы через notes): "
                 "проверьте чертёж в КОМПАС.")
    return lines


def _result(lines: list[str], image: bytes, data: dict) -> ToolResult:
    if not image or len(image) > MAX_IMAGE_BYTES:
        return text_result("\n".join(lines), data)
    return image_result("\n".join(lines), image, data=data)


def _data(path: Path, report: drawing2d.Report) -> dict:
    return {"source": str(path), "format": report.sheet_format, "scale": dl.scale_label(report.scale),
            "views": report.views, "dimensions": report.dimensions, "warnings": report.warnings,
            "material": report.material,
            "notes": report.notes}


def _sheet_fields(report: drawing2d.Report) -> list[dict]:
    """Поля окна подтверждения: человек поправляет сортамент и марку до записи."""
    plan = report.sheet
    if plan is None or not plan.denominator:
        return []
    return [{"key": "sheet_top", "label": "Материал: сортамент (пусто: только марка)", "value": plan.numerator,
             "choices": plan.numerators},
            {"key": "sheet_bottom", "label": "Материал: марка и стандарт", "value": plan.denominator,
             "choices": plan.denominators}]


def _edited_material(fields: list[dict], values) -> str | None:
    """Новый текст графы, если человек изменил поля; None: оставить как построено."""
    if not fields or not isinstance(values, dict):
        return None
    before = {f["key"]: f["value"] for f in fields}
    after = {key: sm.clean_part(values.get(key, value)) for key, value in before.items()}
    if after == before or not after["sheet_bottom"]:
        return None
    return sm.compose(after["sheet_top"], after["sheet_bottom"])


def _prepare(env: ToolEnv, arguments: dict):
    kompas, path = _source(env, arguments)
    return kompas, path, _build(env, kompas, path, arguments)


def drawing_preview(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        _kompas, path, built = _prepare(env, arguments)
    except (_Refused, dl.LayoutError) as e:
        return error_result(str(e))
    except (KompasError, OSError) as e:
        return error_result(f"Чертёж не построился: {e}")
    lines = _lines(path, built.report)
    lines.append("Это предпросмотр: файлы не записаны. Для записи вызовите drawing_create.")
    return _result(lines, built.image, _data(path, built.report))


def drawing_create(env: ToolEnv, arguments: dict) -> ToolResult:
    if env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    try:
        kompas, path, built = _prepare(env, arguments)
    except (_Refused, dl.LayoutError) as e:
        return error_result(str(e))
    except (KompasError, OSError) as e:
        return error_result(f"Чертёж не построился: {e}")

    target = path.with_suffix(".cdw")
    if target.is_symlink() or target.is_dir():
        return error_result(f"Нельзя записать чертёж по пути {target}")
    if target.exists() and not arguments.get("replace"):
        return error_result(f"Файл уже есть: {target}. Спросите пользователя и передайте replace=true")
    lines = _lines(path, built.report)
    proposal = {
        "schema": 1,
        "title": f"Чертёж детали «{path.stem}»",
        "tool": "drawing_create",
        "changes": [{"kind": "replace" if target.exists() else "create", "path": str(target)}],
        "note": "\n".join(lines),
        "open": False,
    }
    if built.image:
        proposal["image_png_base64"] = base64.b64encode(built.image).decode("ascii")
    fields = _sheet_fields(built.report)
    if fields:
        proposal["fields"] = fields
    try:
        answer = env.confirm(proposal)
        allowed, _open = _confirm_answer(answer)
    except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
        out = error_result(f"Окно подтверждения не ответило: {e}. Ничего не записано")
        out.log.update(decision="refused", files=[])
        return out
    if not allowed:
        out = text_result("Пользователь отклонил создание чертежа. Ничего не записано.")
        out.log.update(decision="refused", files=[])
        return out
    material = _edited_material(fields, getattr(answer, "values", None))
    if material is not None:
        stamp = {k: v for k, v in (arguments.get("stamp") or {}).items() if k != "sheet"}
        try:
            built = _build(env, kompas, path, {**arguments, "stamp": {**stamp, "material": material}})
        except (dl.LayoutError, KompasError, OSError) as e:
            return error_result(f"Чертёж с исправленным материалом не построился: {e}. Ничего не записано")
        lines = _lines(path, built.report) + ["Материал исправлен человеком в окне подтверждения."]
    try:
        session = env.backups().begin("mcp", f"Чертёж детали {path.stem}")
        try:
            session.write_bytes(target, built.content)
            session.commit()
        except BaseException:
            session.rollback()
            raise
    except (SafeIOError, OSError) as e:
        return error_result(f"Не удалось записать чертёж: {e}")
    lines.append(f"Файл записан: {target}")
    lines.append(f"Откат: хаб MKGA → «История изменений» или `mkga undo {session.info.id}`.")
    data = _data(path, built.report)
    data.update(path=str(target), session=session.info.id)
    out = _result(lines, built.image, data)
    out.log.update(decision="allowed", files=[str(target)], session=session.info.id)
    return out


_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "maxLength": 1000,
                 "description": "Полный путь к детали .m3d; без него берётся деталь, активная в КОМПАС"},
        "format": {"type": "string", "enum": ["auto", "A4", "A3", "A2", "A1", "A0"],
                   "description": "Лист; по умолчанию auto: самый маленький, где виды идут в масштабе не мельче 1:5"},
        "scale": {"type": "string", "maxLength": 20, "description": "Масштаб ГОСТ 2.302, например 1:2; без него "
                                                                   "самый крупный из помещающихся"},
        "main_view": {"type": "string", "enum": ["auto", "front", "top", "left"],
                      "description": "Какая проекция модели станет главным видом; auto: у листовой детали та, что смотрит "
                                     "на большую грань, у остальных front"},
        "views": {"type": "array", "items": {"type": "string", "enum": ["front", "top", "left", "iso"]},
                  "description": "Виды; front обязателен, по умолчанию все четыре"},
        "section": {"description": "Разрез A-A: true или {\"view\": \"front\"|\"top\"|\"left\"}; плоскость горизонтальная, "
                                   "через ось самого крупного отверстия, виден в лицо на выбранном виде",
                    "oneOf": [{"type": "boolean"}, {"type": "object", "properties": {
                        "view": {"type": "string", "enum": ["front", "top", "left"]}}, "additionalProperties": False}]},
        "notes": {"type": "object", "additionalProperties": False, "properties": {
            "reference_sizes": {"type": "boolean", "description": "«*Размеры для справок.»"},
            "general_tolerances": {"type": "boolean", "description": "«Неуказанные предельные отклонения размеров H14, h14, ±IT14/2.»"},
            "fillet_radius": {"type": "number", "description": "«Неуказанные радиусы скруглений N мм», радиус задаёт человек"},
            "through_holes": {"type": "boolean", "description": "«Все отверстия являются сквозными и определяются толщиной материала.» (листовая деталь)"},
            "bend_radius": {"type": "number", "description": "«Радиусы гибки всех сгибов N мм.» (гнутая деталь)"},
            "bend_angle": {"type": "number", "description": "К bend_radius: «, углы N°»; угол задаёт человек"},
            "bend_angle_tolerance": {"type": "number", "description": "К bend_angle: «±T°»; допуск задаёт человек"}},
            "description": "Типовые технические требования; ставятся перед requirements. Включайте только то, что верно для детали"},
        "requirements": {"type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 300},
                         "description": "Технические требования, по пункту на строку, без номеров"},
        "general_roughness": {"type": "string", "maxLength": 20,
                              "description": "Неуказанная шероховатость в углу листа: «10» или «Ra 6,3». Ставится только если задана"},
        "dimensions": {"type": "boolean", "description": "Ставить размеры (по умолчанию да)"},
        "stamp": {"type": "object", "properties": {
            "name": {"type": "string", "maxLength": 200}, "designation": {"type": "string", "maxLength": 200},
            "material": {"type": "string", "maxLength": 200},
            "sheet": {"type": "object", "additionalProperties": False, "properties": {
                "thickness": {"type": "number", "description": "Толщина листа, мм; у листового тела берётся из модели"},
                "rolled": {"type": "string", "enum": ["hot", "cold"], "description": "Горячекатаный (ГОСТ 19903) или "
                           "холоднокатаный (ГОСТ 19904); по модели не различить, спрашивайте человека"}},
                "description": "Деталь из листа: графа «Материал» пишется дробью «Лист толщина ГОСТ / марка ГОСТ». "
                               "Для листового тела это делается само; material отменяет"}}, "additionalProperties": False,
            "description": "Основная надпись; пустые поля берутся из детали"},
        "replace": {"type": "boolean", "description": "Заменить существующий чертёж с тем же именем"},
    },
    "additionalProperties": False,
}

TOOLS: list[Tool] = [
    Tool(name="drawing_preview",
         description="Показать чертёж детали по ЕСКД (виды, размеры, основная надпись), не записывая файлы.",
         input_schema=_SCHEMA, handler=drawing_preview, writes=False),
    Tool(name="drawing_create",
         description="Создать чертёж .cdw рядом с деталью: виды, разрез, размеры, технические требования, основная надпись. Человек подтверждает.",
         input_schema=_SCHEMA, handler=drawing_create, writes=True),
]
