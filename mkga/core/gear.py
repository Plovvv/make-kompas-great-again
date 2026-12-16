"""Контур прямозубого цилиндрического колеса с эвольвентным зубом (чистый Python, КОМПАС не нужен).

Зачем: ИИ-агент строит зубчатое колесо сам обычными операциями (эскиз-ломаная и выдавливание), а не через
библиотеку КОМПАС «Валы и механические передачи 3D»: у библиотеки нет способа передать параметры без её окна
(проверено на v25, 16.12.2026). Контур это замкнутая ломаная, поэтому площадь торца считается точно (формула
площади многоугольника), и объём построенной детали сверяется с расчётом так же строго, как у остальных рецептов.

Исходный контур по ГОСТ 13755-2015 (ISO 53): угол профиля α = 20°, высота головки ha* = 1, радиальный зазор
c* = 0,25. Обозначения:

    r  = m·z/2               делительный радиус
    rb = r·cos α             основной радиус
    ra = r + m·(1 + x)       радиус вершин
    rf = r − m·(1,25 − x)    радиус впадин

Эвольвентная часть боковой стороны идёт от max(rb, rf) до ra; ниже основной окружности (бывает при z < 42)
сторона продолжается радиальным отрезком до окружности впадин. Подрезание ножки при малом z (z < 17 без
смещения) и переходная кривая (галтель) не строятся: контур упрощённый, для зацепления и сборок его хватает,
для изготовления колесо по-прежнему считают по ГОСТ 16532.
"""

from __future__ import annotations

import math

__all__ = ["GearError", "outline", "area", "radii", "MIN_TEETH", "MAX_TEETH"]

MIN_TEETH = 6
MAX_TEETH = 300
HA, C = 1.0, 0.25          # высота головки и радиальный зазор в модулях (исходный контур)
FLANK_POINTS = 7           # точек на эвольвентной части одной стороны зуба
TIP_POINTS = 3           # промежуточных точек на дуге вершины (средняя лежит на оси зуба)
ROOT_POINTS = 3            # промежуточных точек на дуге впадины


class GearError(ValueError):
    """Колесо с такими параметрами не построить (заострённый зуб, нет места во впадине и т. п.)."""


def _inv(a: float) -> float:
    return math.tan(a) - a


def radii(z: int, module: float, pressure_angle: float = 20.0, shift: float = 0.0) -> dict[str, float]:
    """Радиусы колеса в мм: делительный `r`, основной `rb`, вершин `ra`, впадин `rf`."""
    _check(z, module, pressure_angle, shift)
    r = module * z / 2.0
    return {"r": r, "rb": r * math.cos(math.radians(pressure_angle)),
            "ra": r + module * (HA + shift), "rf": r - module * (HA + C - shift)}


def _check(z, module, pressure_angle, shift) -> None:
    if isinstance(z, bool) or not float(z).is_integer():
        raise GearError(f"число зубьев z должно быть целым, получено {z}")
    if not MIN_TEETH <= int(z) <= MAX_TEETH:
        raise GearError(f"число зубьев z = {int(z)}: допустимо от {MIN_TEETH} до {MAX_TEETH}")
    if not module > 0:
        raise GearError(f"модуль должен быть больше нуля, получено {module}")
    if not 10.0 <= pressure_angle <= 35.0:
        raise GearError(f"угол профиля {pressure_angle}°: допустимо от 10 до 35")
    if not -1.0 <= shift <= 1.5:
        raise GearError(f"коэффициент смещения x = {shift}: допустимо от −1 до 1,5")


def outline(z: int, module: float, *, pressure_angle: float = 20.0, shift: float = 0.0,
            cx: float = 0.0, cy: float = 0.0, angle_deg: float = 0.0) -> list[tuple[float, float]]:
    """Точки замкнутого контура колеса против часовой стрелки (последняя точка не повторяет первую).

    Ось первого зуба повёрнута на `angle_deg` от оси x эскиза, центр колеса в (`cx`, `cy`).
    """
    rad = radii(z, module, pressure_angle, shift)
    z = int(z)
    r, rb, ra, rf = rad["r"], rad["rb"], rad["ra"], rad["rf"]
    if rf <= 0:
        raise GearError(f"радиус впадин {rf:.3f} мм не больше нуля: увеличьте z или смещение x")
    alpha = math.radians(pressure_angle)
    base_half = (math.pi / 2 + 2 * shift * math.tan(alpha)) / z + _inv(alpha)   # ψ без inv(α_R)

    def half_angle(radius: float) -> float:
        """Половина угловой толщины зуба на радиусе `radius` (радиус не меньше основного)."""
        return base_half - _inv(math.acos(min(1.0, rb / radius)))

    start = max(rb, rf)
    tip_half = half_angle(ra)
    if tip_half <= 0:
        raise GearError("зуб заострён (вершина уже нуля): уменьшите смещение x или увеличьте z")
    root_half = half_angle(start)
    pitch = 2 * math.pi / z
    if pitch - 2 * root_half <= 1e-9:
        raise GearError("впадина между зубьями закрыта: уменьшите смещение x")

    # Радиусы эвольвентной части: равномерно по углу развёртки (точнее у ножки, где кривизна больше).
    t0 = math.sqrt(max(0.0, (start / rb) ** 2 - 1))
    t1 = math.sqrt((ra / rb) ** 2 - 1)
    flank_r = [rb * math.sqrt(1 + (t0 + (t1 - t0) * i / (FLANK_POINTS - 1)) ** 2) for i in range(FLANK_POINTS)]
    flank_r[0], flank_r[-1] = start, ra
    flank = [(radius, half_angle(radius)) for radius in flank_r]

    polar: list[tuple[float, float]] = []
    for k in range(z):
        centre = math.radians(angle_deg) + k * pitch
        if rf < rb:                                       # радиальный участок ниже основной окружности
            polar.append((rf, centre - root_half))
        polar += [(radius, centre - psi) for radius, psi in flank]
        polar += [(ra, centre - tip_half + 2 * tip_half * (i + 1) / (TIP_POINTS + 1)) for i in range(TIP_POINTS)]
        polar += [(radius, centre + psi) for radius, psi in reversed(flank)]
        if rf < rb:
            polar.append((rf, centre + root_half))
        gap0, gap1 = centre + root_half, centre + pitch - root_half
        polar += [(rf, gap0 + (gap1 - gap0) * (i + 1) / (ROOT_POINTS + 1)) for i in range(ROOT_POINTS)]
    return [(cx + radius * math.cos(phi), cy + radius * math.sin(phi)) for radius, phi in polar]


def area(z: int, module: float, pressure_angle: float = 20.0, shift: float = 0.0) -> float:
    """Площадь торца колеса (мм²) ровно по контуру `outline` (формула площади многоугольника)."""
    pts = outline(z, module, pressure_angle=pressure_angle, shift=shift)
    total = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        total += x1 * y2 - x2 * y1
    return total / 2.0
