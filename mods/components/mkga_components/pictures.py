"""Общий вид детали (изометрия): готовые картинки `data/iso/` из `tools/render_iso.py`, своя у каждого типоразмера.

Простому крепежу (винты, гайки, шайбы, штифты) картинка не нужна, поэтому её у них нет.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from mkga import png

FOLDER = Path(__file__).resolve().parent.parent / "data" / "iso"
_loaded: dict[Path, "Picture"] = {}
_numbers: dict[str, dict[str, int]] = {}


def places(width: int, height: int, unit: float = 1.0):
    """Где можно разместить общий вид: (сторона, место под чертёж (ширина, высота), прямоугольник картинки)."""
    least, pad, edge = 80 * unit, int(6 * unit), int(14 * unit)
    out = []
    side = int(min(0.32 * width, height))
    if side >= least and width - side >= 240 * unit:      # чертежу нужно не меньше, чем на самом тесном окне
        out.append(("справа", (width - side, height), (width - side, pad, width - edge, height - pad)))
    below = int(min(0.36 * height, 0.6 * width))
    if below >= least and height - below >= 220 * unit:
        out.append(("снизу", (width, height - below), (pad, height - below, width - pad, height - edge)))
    return out


class Picture:
    def __init__(self, path: Path):
        self.path = path
        self._source = None

    def size_for(self, max_width: int, max_height: int) -> tuple[int, int]:
        """Размер картинки в отведённом месте: пропорции сохраняются, увеличения нет; шаг 8, чтобы кэш работал."""
        if self._source is None:
            self._source = png.Downscaler(png.decode(self.path.read_bytes()))
        src = self._source.source
        k = min(1.0, max_width / src.width, max_height / src.height)
        width = max(8, int(src.width * k) // 8 * 8)
        return width, max(1, round(width * src.height / src.width))

    def photo(self, canvas, max_width: int, max_height: int):
        import tkinter as tk

        size = self.size_for(max_width, max_height)
        photos = canvas.__dict__.setdefault("_general_views", {})     # живут, пока жив холст
        key = (self.path, *size)
        if key not in photos:
            data = base64.b64encode(png.encode(self._source.size(*size)))
            photos[key] = tk.PhotoImage(master=canvas, data=data)
        return photos[key]


def _number(std_id: str, size: str | None) -> int:
    if not _numbers:
        path = FOLDER / "sizes.json"
        _numbers.update(json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})
    return _numbers.get(std_id, {}).get(size, 0)


def picture_for(standards, std, size: str | None = None) -> Picture | None:
    """Картинка типоразмера; для своего стандарта без картинки берётся картинка стандарта той же формы."""
    number = _number(std.id, size)
    path = FOLDER / (f"{std.id}~{number}.png" if number else f"{std.id}.png")
    if not path.is_file():
        path = next((FOLDER / f"{other.id}.png" for other in standards.values()
                     if other.shape == std.shape and (FOLDER / f"{other.id}.png").is_file()), None)
    if path is None:
        return None
    if path not in _loaded:
        _loaded[path] = Picture(path)
    return _loaded[path]
