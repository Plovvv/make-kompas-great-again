"""Развёртка листовой детали в МОДЕЛИ: неподвижная грань и включённая развёртка (A25/A29).

Живой v25 (23.12.2026): вид чертежа разворачивается (`IAssociationView.Unfold`) только если в самой модели записаны
«Параметры развёртки» с неподвижной гранью (`UnfoldPlane`, `FixedFaces`) и `Unfold=True`; без них `Unfold` у вида не
закрепляется, а габарит модели при `Unfold=True` не меняется. Размеры и положение граней у разных деталей разные,
поэтому неподвижной берётся та плоская грань, от которой развёрнутая деталь получается самой большой.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from . import com_iface, constants as C, params3d
from .inspect3d import read_bounds
from .kompas import KompasError, com_errors


def _params(top):
    try:
        return com_iface.get(top, "ISheetMetalContainer", "SheetMetalBendUnfoldParameters")
    except Exception as exc:  # noqa: BLE001
        raise KompasError("unfold: у детали нет листового тела (развёртка только для листовых деталей)") from exc


def best_face_bounds(top, *, keep: bool = False) -> tuple:
    """Габарит развёртки (x1, y1, z1, x2, y2, z2): перебор плоских граней как неподвижных, берётся самый большой.

    `keep=False`: потом `Unfold=False` (документ остаётся как был, годится копия). `keep=True`: параметры лучшей грани
    остаются записанными с `Unfold=True` (для сохранения в модель).
    """
    params = _params(top)
    best = None
    with com_errors("габарит развёртки"):
        faces = [f for f in (com_iface.get(top, "IFeature7", "ModelObjects", C.o3d_face) or ())
                 if getattr(f, "IsPlanar", False)]
        for index, face in enumerate(faces):
            try:
                params.UnfoldPlane = face
                params.FixedFaces = [face]
                params.Unfold = True
                bounds = tuple(read_bounds(top))
            except Exception:  # noqa: BLE001
                continue
            finally:
                try:
                    params.Unfold = False
                except Exception:  # noqa: BLE001
                    pass
            size = max(abs(bounds[i + 3] - bounds[i]) for i in range(3))
            if best is None or size > best[0] + 1e-6:
                best = (size, bounds, index)
        if best is None:
            raise KompasError("unfold: КОМПАС не развернул деталь ни от одной плоской грани")
        if keep:
            face = faces[best[2]]
            params.UnfoldPlane = face
            params.FixedFaces = [face]
            params.Unfold = True
    return best[1]


def prepare_part(kompas, path: str | Path, session) -> None:
    """Записать в деталь `path` параметры развёртки (неподвижная грань, Unfold=True) и сохранить через сессию отката.

    Меняет файл человека: вызывать только после подтверждения; откат `mkga undo` вернёт прежний файл.
    """
    src = Path(path)
    with params3d._opened(kompas, src, read_only=False) as doc:
        best_face_bounds(doc.TopPart, keep=True)
        kompas.save_as(session, doc, src)


PrepareHook = Callable[..., None]
