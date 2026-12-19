"""Инструменты ИИ: размеры готовой детали (`part_params`) и их правка (`part_params_set`).

Нужны прежде всего для деталей, которые построили библиотеки КОМПАС («Механика: Пружины», «Валы и
механические передачи 3D»): параметры такой библиотеке без её окна не передать, а у готовой детали размеры
это обычные переменные (факты и проверка на v25: `mkga.core.params3d`). Правка идёт так же, как создание
детали (A05): предпросмотр в скрытом документе, картинка, окно подтверждения, запись одной сессией отката.
Исходный файл до «Разрешить» не меняется; открытый в КОМПАС файл не правится (его несохранённые изменения
пропали бы).
"""

from __future__ import annotations

import base64
import shutil
from pathlib import Path
from typing import Any

from ..core import api5, inspect3d, params3d
from ..core.kompas import KompasError
from ..core.safe_io import BackupStore, SafeIOError
from .create_tools import _confirm_answer, _temp_dir
from .read_tools import BadPath, _connect, _num, _readable, checked_part_path
from .tools import Tool, ToolEnv, ToolResult, error_result, image_result, text_result

MAX_CHANGES = 20
#: Картинка в результате не больше этого (base64 растёт на треть, весь результат ограничен 200 КБ):
#: PNG большого колеса z=125 при 150 dpi весит 1,4 МБ (v25, 16.12.2026), поэтому снимаем при 72 dpi,
#: а если и так много, отдаём результат без картинки.
MAX_IMAGE_BYTES = 120_000
IMAGE_DPI = 72


def _part_path(arguments: dict) -> Path:
    path = checked_part_path(arguments["path"])
    if path.suffix.lower() != ".m3d":
        raise BadPath("Размеры читаются и меняются только у детали .m3d (у сборки размеры в её деталях)")
    return path


def _param_line(param: params3d.Param) -> str:
    unit = f" {param.unit}" if param.unit == "мм" else param.unit
    line = f"- «{param.key}» = {_num(param.value)}{unit}"
    if param.driven:
        line += f" (= {param.expression}, вычисляется: меняйте переменную из выражения)"
    elif param.read_only:
        line += " (только чтение)"
    elif param.kind == "flag":
        line += " (признак, не размер)"
    if param.scope == "part" and param.note:
        line += f" — {param.note}"
    return line


def _params_text(params: list[params3d.Param]) -> str:
    part = [p for p in params if p.scope == "part"]
    feature = [p for p in params if p.scope == "feature"]
    lines = []
    if part:
        lines.append(f"Переменные детали ({len(part)}): обычно ими управляется вся деталь (у пружины из "
                     "библиотеки КОМПАС это D1, d, L, n). Меняйте в первую очередь их.")
        lines += [_param_line(p) for p in part]
    else:
        lines.append("Переменных детали нет.")
    editable = [p for p in feature if p.editable]
    if feature:
        lines.append(f"Размеры операций ({len(feature)}, можно менять {len(editable)}):")
        lines += [_param_line(p) for p in feature]
    if not params:
        lines.append("Размеров, которые можно прочитать, нет.")
    return "\n".join(lines)


def part_params(env: ToolEnv, arguments: dict) -> ToolResult:
    try:
        path = _part_path(arguments)
    except BadPath as e:
        return error_result(str(e))
    kompas, problem = _connect(env)
    if kompas is None:
        return error_result(problem)
    try:
        with _readable(env, kompas, path) as (source, note):
            params = params3d.read_part_params(kompas, source)
    except (KompasError, OSError) as e:
        return error_result(f"Не удалось прочитать размеры {path.name}: {e}")
    text = f"Размеры детали «{path.name}».\n{_params_text(params)}"
    if note:
        text += f"\n{note}"
    text += ("\nИзменить: part_params_set(path, changes=[{\"param\": ключ в кавычках «», \"value\": число}]), "
             "сначала с preview=true.")
    return text_result(text, {"file": path.name, "params": [p.as_dict() for p in params]})


def _bbox_text(bbox) -> str:
    return "—" if not bbox else ", ".join(_num(v) for v in bbox)


def _edit_text(path: Path, result: params3d.EditResult) -> list[str]:
    lines = [f"Изменения в «{path.name}»:"]
    for change in result.changed:
        unit = f" {change['unit']}" if change["unit"] else ""
        lines.append(f"- «{change['param']}»: {_num(change['old'])} → {_num(change['new'])}{unit}")
    lines += [
        f"Объём: {_num(result.volume_before)} → {_num(result.volume_after)} мм³.",
        f"Габарит, мм: {_bbox_text(result.bbox_before)} → {_bbox_text(result.bbox_after)}.",
        "Все элементы дерева построились.",
    ]
    return lines


def part_params_set(env: ToolEnv, arguments: dict) -> ToolResult:
    """Изменить размеры детали: предпросмотр (`preview`) или запись после окна подтверждения."""
    try:
        path = _part_path(arguments)
    except BadPath as e:
        return error_result(str(e))
    changes = arguments.get("changes") or []
    if len(changes) > MAX_CHANGES:
        return error_result(f"Не больше {MAX_CHANGES} изменений за раз")
    preview_only = bool(arguments.get("preview", False))
    if not preview_only and env.confirm is None:
        return error_result("Окно подтверждения недоступно: запись отключена")
    kompas, problem = _connect(env)
    if kompas is None:
        return error_result(problem)
    if api5.is_open(kompas, path):
        return error_result(f"Файл {path.name} открыт в КОМПАС: сохраните и закройте его, потом повторите "
                            "(открытый документ MKGA не правит, чтобы не потерять ваши несохранённые изменения)")

    before = path.stat()
    work = _temp_dir(env)
    edited, png = work / path.name, work / f"{path.stem}.png"
    try:
        store = BackupStore(work / "backups")      # служебное хранилище во временной папке
        session = store.begin("mcp", "Предпросмотр размеров (MCP)")
        try:
            result = params3d.edit_part_params(kompas, path, changes, session, edited)
            image = Path(inspect3d.render_image(kompas, edited, png, fmt="png", dpi=IMAGE_DPI,
                                                session=session)).read_bytes()
            session.commit()
        except params3d.ParamError as e:
            return error_result(f"Размеры не изменены: {e}")
        except KompasError as e:
            return error_result(f"Не удалось изменить размеры {path.name}: {e}")
        lines = _edit_text(path, result)
        data = {"file": path.name, "changed": result.changed, "volume_before_mm3": result.volume_before,
                "volume_after_mm3": result.volume_after,
                "bbox_after_mm": list(result.bbox_after) if result.bbox_after else None}
        if len(image) > MAX_IMAGE_BYTES:      # ответ должен уместиться: проверяем ДО записи файла
            lines.append("Картинка слишком большая для ответа и не приложена (её видно в окне подтверждения).")
        if preview_only:
            lines.append("Это предпросмотр: файл не изменён. Для записи повторите без preview.")
            return _result(lines, image, data)

        proposal = {
            "schema": 1,
            "title": f"Изменить размеры «{path.stem}»",
            "tool": "part_params_set",
            "changes": [{"kind": "replace", "path": str(path)}],
            "image_png_base64": base64.b64encode(image).decode("ascii"),
            "note": "\n".join(lines[1:]),
            "open": False,
        }
        try:
            allowed, _open = _confirm_answer(env.confirm(proposal))
        except Exception as e:  # noqa: BLE001 - сломанное окно это отказ
            out = error_result(f"Окно подтверждения не ответило: {e}. Файл не изменён")
            out.log.update(decision="refused", files=[])
            return out
        if not allowed:
            out = text_result(f"Пользователь отклонил изменение {path}. Файл не изменён.")
            out.log.update(decision="refused", files=[])
            return out

        now = path.stat() if path.exists() else None
        if now is None or (now.st_mtime_ns, now.st_size) != (before.st_mtime_ns, before.st_size) \
                or api5.is_open(kompas, path):
            return error_result(f"Пока ждали подтверждения, файл {path.name} изменился или открыт в КОМПАС: "
                                "ничего не записано, повторите")
        user_session = env.backups().begin("mcp", f"Изменить размеры {path.stem}")
        try:
            user_session.write_bytes(path, edited.read_bytes())
            user_session.commit()
        except (SafeIOError, OSError) as e:
            try:
                user_session.rollback()
            except (SafeIOError, OSError):
                pass
            return error_result(f"Не удалось записать {path}: {e}. Файл восстановлен")
        session_id = user_session.info.id
    finally:
        shutil.rmtree(work, ignore_errors=True)

    lines += [f"Файл записан: {path}",
              f"Откат: хаб MKGA → «История изменений» или команда `mkga undo {session_id}`."]
    data["session"] = session_id
    out = _result(lines, image, data)
    out.log.update(decision="allowed", files=[str(path)], session=session_id)
    return out


def _result(lines: list[str], image: bytes, data: dict) -> ToolResult:
    if len(image) > MAX_IMAGE_BYTES:
        return text_result("\n".join(lines), data)
    return image_result("\n".join(lines), image, data=data)


_PATH = {"type": "string", "maxLength": 1000,
         "description": "Полный путь к файлу детали .m3d на этом компьютере"}

TOOLS: list[Tool] = [
    Tool(
        name="part_params",
        description="Размеры готовой детали .m3d, которые можно изменить из кода: переменные детали и размеры "
                    "операций (глубина, угол, число витков и т. п.) с ключами для part_params_set. Подходит и для "
                    "деталей из библиотек КОМПАС (пружина: переменные D1, d, L, n; зубчатое колесо: ширина "
                    "венца это «Расстояние» выдавливания, число зубьев и модуль не меняются). Только чтение.",
        input_schema={"type": "object", "properties": {"path": _PATH}, "required": ["path"],
                      "additionalProperties": False},
        handler=part_params,
        writes=False,
    ),
    Tool(
        name="part_params_set",
        description="Изменить размеры готовой детали .m3d по ключам из part_params: деталь пересобирается в "
                    "скрытом документе, все элементы дерева должны построиться. preview=true: только объём, "
                    "габарит и картинка, файл не меняется. Без preview человек видит окно подтверждения, файл "
                    "заменяется одной сессией отката. Файл, открытый в КОМПАС, не правится. Размер, который "
                    "вычисляется выражением, не меняется: измените переменную из выражения.",
        input_schema={
            "type": "object",
            "properties": {
                "path": _PATH,
                "changes": {
                    "type": "array",
                    "description": "Список изменений {\"param\": ключ из part_params, \"value\": число в мм или "
                                   "градусах}; не больше 20",
                    "items": {
                        "type": "object",
                        "properties": {
                            "param": {"type": "string", "maxLength": 300},
                            "value": {"type": "number", "minimum": -1000000, "maximum": 1000000},
                        },
                        "required": ["param", "value"],
                        "additionalProperties": False,
                    },
                },
                "preview": {"type": "boolean",
                            "description": "true: только показать результат, файл не менять (по умолчанию false)"},
            },
            "required": ["path", "changes"],
            "additionalProperties": False,
        },
        handler=part_params_set,
        writes=True,
    ),
]
