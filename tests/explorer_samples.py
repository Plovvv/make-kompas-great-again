"""Выдуманные документы в том же виде, как их пишет КОМПАС v24/v25 (ZIP с FileInfo и MetaProductInfo)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

FLAT = (".cdw", ".spw", ".frw")


def _props(values: dict) -> str:
    out = []
    for key, value in values.items():
        if isinstance(value, dict):
            out.append(f'<property id="{key}" type="empty">{_props(value)}</property>')
        else:
            out.append(f'<property id="{key}" value={quoteattr(str(value))} type="string"/>')
    return "".join(out)


def make(path: Path, *, version: int = 24, name: str = "", base: str = "", number: str = "", material: str = "",
         mass: float = 0, sheet_format: str = "", sheets: int = 0) -> Path:
    values: dict = {"name": name, "marking": {"base": base, "embodimentDelimiter": "-", "embodimentNumber": number,
                                              "documentDelimiter": " ", "documentNumber": ""},
                    "material": {"name": material, "density": "7856"}, "mass": mass}
    if sheet_format:
        values["format"] = sheet_format
    if sheets:
        values["sheetsNumber"] = sheets
    body = _props(values)
    if path.suffix.lower() in FLAT:
        content = f'<infObject type="embodiment" id="e"/><document id="doc">{body}</document>'
    else:
        content = f'<infObject type="embodiment" id="e">{body}</infObject><document id="doc"/>'
    xml = f'<?xml version="1.0"?><document version="{version}.1"><product id="p" thisDocument="doc">{content}' \
          '</product></document>'
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("FileInfo", f"[FileInfo]\r\nAppFullVersion={version}.0.3.1\r\n".encode("utf-16"))
        archive.writestr("MetaProductInfo", xml.encode("utf-16"))
    return path


def demo_project(folder: Path) -> Path:
    """Небольшой выдуманный проект для снимков окна и тестов."""
    steel, alu = "Сталь 20 ГОСТ 1050-2013", "Д16Т ГОСТ 4784-2019"
    make(folder / "Стол сварочный.a3d", version=25, name="Стол сварочный", base="СТ.000", mass=48.6)
    make(folder / "СТ.000СБ - Стол сварочный.cdw", version=25, name="Стол сварочный@/Сборочный чертеж",
         base="СТ.000СБ", mass=48.6, sheet_format="A2", sheets=1)
    make(folder / "СТ.000 - Стол сварочный.spw", version=25, name="Стол сварочный", base="СТ.000",
         sheet_format="A4", sheets=2)
    parts = folder / "Детали"
    make(parts / "Столешница.m3d", version=25, name="Столешница", base="СТ.001", material=steel, mass=31.2)
    make(parts / "Ножка.m3d", version=25, name="Ножка", base="СТ.002", material=steel, mass=3.4)
    make(parts / "Ножка длинная.m3d", version=24, name="Ножка", base="СТ.002", number="01", material=steel, mass=3.9)
    make(parts / "Косынка.m3d", version=24, name="Косынка", base="СТ.003", material=steel, mass=0.18)
    make(parts / "Заглушка.m3d", version=24, name="Заглушка", material="Полиамид ПА6", mass=0.012)
    make(parts / "Упор.m3d", version=25, name="Упор", base="СТ.004", material=alu, mass=0.64)
    drawings = folder / "Чертежи"
    make(drawings / "СТ.001 - Столешница.cdw", version=25, name="Столешница", base="СТ.001",
         material="Лист$d8 ГОСТ 19903-2015;Ст3сп ГОСТ 14637-89$", mass=31.2, sheet_format="A3", sheets=1)
    make(drawings / "СТ.002 - Ножка.cdw", version=24, name="Ножка", base="СТ.002", material=steel, mass=3.4,
         sheet_format="A4", sheets=1)
    (folder / "Старая плита.m3d").write_bytes(b"\xd0\xcf\x11\xe0 old format")
    return folder
