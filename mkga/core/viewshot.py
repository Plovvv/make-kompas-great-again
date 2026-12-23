"""Снимок ТЕКУЩЕГО вида активного 3D-документа КОМПАС для наброска (задача A37).

`SaveAsToRasterFormat` активного документа (API5, `ActiveDocument3D`) сохраняет то, что человек видит: свою
ориентацию и масштаб. Документ не открывается и не меняется, картинка пишется во временную папку и читается
оттуда (файлы человека не затрагиваются). Формат задаёт поле `format` параметра: PNG = 3 (без него выйдет BMP,
который модели не принимают). Проверено на живом v25: см. `docs/MODEL3D.md`, раздел «Снимок вида».
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from .api5 import PNG, Api5, _hook
from .kompas import KompasError

__all__ = ["ViewShot", "snapshot_active", "view_text"]


@dataclass
class ViewShot:
    png: bytes
    name: str = ""                       # имя активного документа
    bbox_mm: tuple[float, ...] | None = None   # габарит тела (x1, y1, z1, x2, y2, z2)
    orientation: str = ""                # название ориентации вида, если КОМПАС её отдал


def snapshot_active(kompas, dpi: int = 110) -> ViewShot:
    """PNG текущего вида активного 3D-документа. KompasError, если документа нет или КОМПАС отказал."""
    doc = kompas.active_document
    if doc is None:
        raise KompasError("Нет активного документа: откройте деталь или сборку и покажите нужный вид.")
    api = Api5()
    source = kompas.api5
    if _hook(source) is None and _hook(kompas) is not None:
        source = kompas
    kobj = api.query(source, "KompasObject")
    d3 = api.call(kobj, "ActiveDocument3D")
    if d3 is None:
        raise KompasError("Активный документ не 3D (деталь или сборка): снимок вида недоступен.")
    d3 = api.query(d3, "ksDocument3D")
    params = api.call(d3, "RasterFormatParam")
    if params is None:
        raise KompasError("КОМПАС не вернул параметры растрового экспорта")
    try:
        params.format = PNG
        params.colorBPP = 24
        params.extResolution = int(dpi)
        params.extScale = 1.0
    except Exception as e:  # noqa: BLE001
        raise KompasError(f"не удалось задать параметры картинки: {e}") from e
    with tempfile.TemporaryDirectory(prefix="mkga-viewshot-", ignore_cleanup_errors=True) as tmp:
        target = Path(tmp) / "view.png"
        if not api.call(d3, "SaveAsToRasterFormat", str(target), params):
            raise KompasError("КОМПАС не сохранил снимок вида")
        data = target.read_bytes() if target.is_file() else b""
    if not data.startswith(b"\x89PNG"):
        raise KompasError("КОМПАС вернул не PNG: снимок вида не получен")
    name = ""
    try:
        name = str(doc.Name or "")
    except Exception:  # noqa: BLE001
        pass
    return ViewShot(png=data, name=name, bbox_mm=_bounds(doc), orientation=_orientation(doc))


def _bounds(doc) -> tuple[float, ...] | None:
    """Габарит модели активного документа; None, если прочитать не вышло (снимок от этого не страдает)."""
    try:
        from .inspect3d import read_bounds
        return read_bounds(doc.TopPart)
    except Exception:  # noqa: BLE001
        return None


def _orientation(doc) -> str:
    """Название текущей ориентации вида по флагу `Current` проекций менеджера (проверено на v25).

    «Диметрия», «Спереди» и т.п. значит, что вид стоит в стандартной проекции. Если ни одна проекция не отмечена,
    человек повернул модель вручную. Пусто, если менеджер проекций недоступен.
    """
    try:
        manager = doc.ViewProjectionManager
        count = int(manager.Count)
        current = [str(manager.ViewProjection(i).Name).lstrip("#") for i in range(count)
                   if bool(manager.ViewProjection(i).Current)]
    except Exception:  # noqa: BLE001
        return ""
    if not current:
        return "произвольная (модель повёрнута вручную)"
    return current[0]


def view_text(shot: ViewShot) -> str:
    """Сведения о виде для задания: документ, габарит и оси, ориентация."""
    lines = []
    if shot.name:
        lines.append(f"Документ: {shot.name}.")
    if shot.orientation:
        lines.append(f"Ориентация вида: {shot.orientation}.")
    else:
        lines.append("Ориентация вида неизвестна: смотри на подписи и форму модели.")
    if shot.bbox_mm:
        x1, y1, z1, x2, y2, z2 = shot.bbox_mm
        lines.append(f"Габарит модели, мм: X {x1:g}…{x2:g}, Y {y1:g}…{y2:g}, Z {z1:g}…{z2:g}.")
    return " ".join(lines)
