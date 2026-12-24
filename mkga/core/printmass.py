"""Оценка массы напечатанной детали (FDM): сплошная оболочка и заполнение внутри.

Модель (как в мод «Свои материалы», docs/MATERIALS.md):

    оболочка = площадь горизонтальных граней × толщина верха и низа + площадь остальных граней × толщина стенок
    оболочка не больше объёма детали
    материала = оболочка + (объём − оболочка) × заполнение
    масса = материала × плотность пластика

Горизонтальными («верх и низ») считаются плоские грани, нормаль которых ближе к оси печати, чем к плоскости стола
(угол до 45°); всё остальное, включая кривые поверхности, это стенки. Углы оболочки считаются дважды (оценка чуть
завышена), поддержки, кайма и башня не входят. Точную массу показывает слайсер.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import com_iface
from . import constants as C
from .kompas import com_errors

AXES = ("X", "Y", "Z")
_HORIZONTAL = math.cos(math.radians(45)) - 1e-9


class PrintError(ValueError):
    """Неверные настройки печати или деталь без объёма (текст для пользователя)."""


@dataclass(frozen=True)
class PrintSettings:
    infill: float = 15.0          # заполнение, %
    wall: float = 0.8             # толщина стенок, мм (2 периметра × 0,4)
    top_bottom: float = 0.8       # толщина верха и низа, мм (4 слоя × 0,2)
    axis: str = "Z"               # ось детали, смотрящая вверх на столе принтера

    def validate(self) -> "PrintSettings":
        if not 0.0 <= self.infill <= 100.0:
            raise PrintError("Заполнение задаётся от 0 до 100 %")
        for value in (self.wall, self.top_bottom):
            if not 0.0 <= value <= 50.0:
                raise PrintError("Толщина стенок, верха и низа задаётся от 0 до 50 мм")
        if self.axis not in AXES:
            raise PrintError("Ось печати: X, Y или Z")
        return self


@dataclass(frozen=True)
class Estimate:
    volume_mm3: float
    shell_mm3: float
    material_mm3: float           # сколько пластика уйдёт
    solid_g: float                # если бы деталь была сплошной
    printed_g: float
    density: float                # пластика, г/см³

    @property
    def effective_density(self) -> float:
        """Плотность, при которой КОМПАС покажет массу напечатанной детали."""
        return self.printed_g / self.volume_mm3 * 1000.0

    def text(self) -> str:
        return (f"сплошная {_g(self.solid_g)}, напечатанная около {_g(self.printed_g)} "
                f"(оболочка {self.shell_mm3 / self.volume_mm3:.0%} объёма)")


def _g(value: float) -> str:
    return (f"{value:.2f}" if value < 10 else f"{value:.1f}").replace(".", ",") + " г"


def estimate(volume_mm3: float, horizontal_mm2: float, other_mm2: float, density: float,
             settings: PrintSettings) -> Estimate:
    settings.validate()
    if not volume_mm3 > 0:
        raise PrintError("У детали нет объёма")
    if not horizontal_mm2 + other_mm2 > 0:
        raise PrintError("Не удалось прочитать площадь граней детали")
    if not density > 0:
        raise PrintError("Плотность должна быть положительной")
    shell = min(volume_mm3, horizontal_mm2 * settings.top_bottom + other_mm2 * settings.wall)
    material = shell + (volume_mm3 - shell) * settings.infill / 100.0
    return Estimate(volume_mm3, shell, material, volume_mm3 * density / 1000.0, material * density / 1000.0, density)


def split_areas(part, axis: str) -> tuple[float, float]:
    """(площадь горизонтальных плоских граней, площадь остальных) в мм² для оси печати `axis`."""
    index = AXES.index(axis)
    horizontal = other = 0.0
    with com_errors("площадь граней"):
        for face in part.faces():
            area = float(face.GetArea(C.ksLUnMM))
            if face.IsPlanar and abs(_normal(face)[index]) >= _HORIZONTAL:
                horizontal += area
            else:
                other += area
    return horizontal, other


def _normal(face) -> tuple[float, float, float]:
    surface = face.MathSurface
    u = (float(surface.ParamUMin) + float(surface.ParamUMax)) / 2
    v = (float(surface.ParamVMin) + float(surface.ParamVMax)) / 2
    normal = com_iface.out_doubles(3)
    com_iface.invoke_with_outs(surface, "GetNormal", u, v, *normal)
    return tuple(float(n.value) for n in normal)


def estimate_part(part, density: float, settings: PrintSettings) -> Estimate:
    """Оценка для открытой детали (:class:`mkga.core.model3d.Part`); деталь не меняется."""
    settings.validate()
    volume = part.volume_mm3
    horizontal, other = split_areas(part, settings.axis)
    return estimate(volume, horizontal, other, density, settings)
