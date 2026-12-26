"""Дочитать через КОМПАС то, чего нет в самом файле (старый формат). Только чтение.

Документ открывается скрыто и только для чтения и закрывается без сохранения. Уже открытый человеком документ
читается как есть и не закрывается.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from mkga.core import inspect3d
from mkga.core.api5 import find_open
from mkga.core.docinfo import DocInfo, clean
from mkga.core.drawing2d import SHEET_FORMATS
from mkga.core.kompas import com_errors

_FORMAT_NAMES = {code: name for name, code in SHEET_FORMATS.items()}
#: Графы основной надписи по ГОСТ 2.104: наименование, обозначение, материал.
_STAMP_NAME, _STAMP_DESIGNATION, _STAMP_MATERIAL = 1, 2, 3


def read_with_kompas(kompas, info: DocInfo) -> DocInfo:
    """Копия `info` со свойствами из КОМПАС. Ошибки КОМПАС идут наверх."""
    path = Path(info.path)
    already = find_open(kompas, path)
    if already is not None:
        return _read(kompas, already, info)
    active = inspect3d._active_document(kompas)
    doc = inspect3d._open_owned(kompas, path)
    try:
        return _read(kompas, doc, info)
    finally:
        inspect3d._close_hidden(doc, path)
        inspect3d._check_active(kompas, active, path)


def _read(kompas, doc, info: DocInfo) -> DocInfo:
    suffix = Path(info.path).suffix.lower()
    if suffix in (".m3d", ".a3d"):
        with com_errors(f"чтение свойств {info.path.name}"):
            top = doc.TopPart
            mass_g = float(top.Mass)
            return replace(info, problem="", name=clean(str(top.Name or "")),
                           designation=clean(str(top.Marking or "")), material=clean(str(top.Material or "")),
                           mass_kg=mass_g / 1000 if mass_g > 0 else None)
    with com_errors(f"чтение основной надписи {info.path.name}"):
        sheets = doc.LayoutSheets
        count = int(sheets.Count)
        texts, sheet_format = {}, ""
        if count:
            sheet_format = _FORMAT_NAMES.get(int(sheets.Item(0).Format.Format), "")
            stamp = sheets.Item(0).Stamp
            for cell in (_STAMP_NAME, _STAMP_DESIGNATION, _STAMP_MATERIAL):
                texts[cell] = clean(str(stamp.Text(cell).Str or "").replace("\n", " "))
    return replace(info, problem="", sheets=count or None, sheet_format=sheet_format,
                   name=texts.get(_STAMP_NAME, ""),
                   designation=texts.get(_STAMP_DESIGNATION, ""), material=texts.get(_STAMP_MATERIAL, ""))
