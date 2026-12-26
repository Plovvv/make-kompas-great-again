"""Свойства документа КОМПАС из самого файла, без КОМПАСа (мод «Обозреватель проекта», M08).

Файлы `.m3d`, `.a3d`, `.cdw`, `.spw` у КОМПАС v24 и v25 это ZIP. Читаются только две записи: `FileInfo` (версия
КОМПАС) и `MetaProductInfo` (XML со свойствами изделия и документа). Формат не документирован производителем и
описан по настоящим файлам v24 и v25 (docs/EXPLORER.md), поэтому всё, что не распознано, не додумывается: поле
остаётся пустым, а у файла появляется `problem`. Модуль ничего не пишет.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

#: Тип документа по расширению.
KINDS = {".m3d": "Деталь", ".a3d": "Сборка", ".cdw": "Чертёж", ".spw": "Спецификация", ".frw": "Фрагмент"}
#: Расширения, у которых свойства и листы берутся из записи самого документа (2D), а не изделия.
_FLAT = {".cdw", ".spw", ".frw"}
#: Защита от чужих файлов: запись больше этого не читается.
MAX_ENTRY_BYTES = 64 * 1024 * 1024

OLD_FORMAT = "Старый формат: нужен КОМПАС"
NO_PROPERTIES = "Нет свойств в файле: нужен КОМПАС"
BROKEN = "Не удалось прочитать файл"


@dataclass
class DocInfo:
    path: Path
    kind: str
    version: str = ""          # "v24"
    designation: str = ""
    name: str = ""
    material: str = ""
    mass_kg: float | None = None
    sheet_format: str = ""     # только чертежи и спецификации
    sheets: int | None = None
    mtime: float = 0.0
    problem: str = ""          # пусто: всё, что есть в файле, прочитано

    @property
    def needs_kompas(self) -> bool:
        return bool(self.problem)


class _Unreadable(Exception):
    pass


def read_info(path: str | Path) -> DocInfo:
    """Прочитать свойства файла. Не бросает: причина неудачи в `DocInfo.problem`."""
    path = Path(path)
    suffix = path.suffix.lower()
    info = DocInfo(path=path, kind=KINDS.get(suffix, suffix.lstrip(".").upper()))
    try:
        info.mtime = path.stat().st_mtime
        with path.open("rb") as stream:
            if stream.read(2) != b"PK":
                info.problem = OLD_FORMAT
                return info
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "FileInfo" in names:
                info.version = _version(_text(_entry(archive, "FileInfo")))
            if "MetaProductInfo" not in names:
                info.problem = NO_PROPERTIES
                return info
            _fill(info, _xml(_entry(archive, "MetaProductInfo")), flat=suffix in _FLAT)
    except _Unreadable as e:
        info.problem = f"{BROKEN}: {e}"
    except PermissionError:
        info.problem = f"{BROKEN}: нет доступа или файл занят"
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, ValueError) as e:
        info.problem = f"{BROKEN}: файл повреждён или недоступен ({type(e).__name__})"
    return info


def _entry(archive: zipfile.ZipFile, name: str) -> bytes:
    if archive.getinfo(name).file_size > MAX_ENTRY_BYTES:
        raise _Unreadable(f"запись {name} слишком большая")
    return archive.read(name)


def _text(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8-sig", "replace")


def _version(file_info: str) -> str:
    found = re.search(r"^AppFullVersion=(\d+)\.", file_info, re.M)
    return f"v{found.group(1)}" if found else ""


def _xml(raw: bytes) -> ET.Element:
    text = _text(raw).lstrip("\ufeff")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise _Unreadable("неожиданный DOCTYPE в свойствах")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise _Unreadable("запись свойств не читается") from None


def _properties(element: ET.Element | None) -> dict[str, ET.Element]:
    return {} if element is None else {p.get("id", ""): p for p in element.findall("property")}


def _value(props: dict[str, ET.Element], name: str) -> str:
    node = props.get(name)
    return "" if node is None else (node.get("value") or "")


def _parts(props: dict[str, ET.Element], name: str) -> dict[str, str]:
    node = props.get(name)
    return {} if node is None else {p.get("id", ""): p.get("value") or "" for p in node.findall("property")}


def designation(props: dict[str, ET.Element]) -> str:
    """Обозначение: хранится частями (база, номер исполнения, дополнительный номер, код документа)."""
    parts = _parts(props, "marking")
    if not parts:
        return clean(_value(props, "marking"))
    text = parts.get("base", "")
    for delimiter, number, fallback in (("embodimentDelimiter", "embodimentNumber", "-"),
                                        ("additionalDelimiter", "additionalNumber", "."),
                                        ("documentDelimiter", "documentNumber", " ")):
        if parts.get(number, "").strip():
            text += parts.get(delimiter, fallback) + parts[number]
    return clean(text)


def clean(text: str) -> str:
    """Убрать разметку КОМПАС: `@/` и `@` это переносы строк, `$d числитель;знаменатель$` это дробь."""
    text = re.sub(r"\$[a-z]([^$;]*);([^$]*)\$", r" \1 / \2", text)
    text = text.replace("@/", " ").replace("@", " ").replace("$", "")
    return " ".join(text.split())


def _fill(info: DocInfo, root: ET.Element, *, flat: bool) -> None:
    product = root.find("product")
    if product is None:
        info.problem = NO_PROPERTIES
        return
    chosen: dict[str, ET.Element] = {}
    if flat:  # свойства самого документа (штамп чертежа)
        this = product.get("thisDocument")
        for document in product.findall("document"):
            if document.get("id") == this:
                chosen = _properties(document)
    if not (_value(chosen, "name") or designation(chosen)):
        embodiments = [_properties(e) for e in product.findall("infObject") if e.get("type") == "embodiment"]
        base = [e for e in embodiments if not _parts(e, "marking").get("embodimentNumber", "").strip()]
        fallback = (base or embodiments or [{}])[0]
        chosen = {**fallback, **{k: v for k, v in chosen.items() if v.get("value") or len(v)}}
    if not chosen:
        info.problem = NO_PROPERTIES
        return
    info.designation = designation(chosen)
    info.name = clean(_value(chosen, "name"))
    info.material = clean(_parts(chosen, "material").get("name", ""))
    try:
        mass = float(_value(chosen, "mass"))
    except ValueError:
        mass = 0.0
    info.mass_kg = mass if mass > 0 else None
    if flat:
        info.sheet_format = _value(chosen, "format")
        sheets = _value(chosen, "sheetsNumber")
        info.sheets = int(sheets) if sheets.isdigit() else None
