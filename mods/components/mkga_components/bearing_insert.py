"""Видимая вставка корпусных подшипников KP и KFL: уплотнение, внутреннее кольцо, стопорные винты.

Ось вала OY, передний торец кольца в плоскости XOZ (y = 0), всё тело в y <= 0. Из таблицы: ширина кольца Lk и
положение его заднего торца. Остального (диаметры кольца и уплотнения, винты) в таблице нет, поэтому это простое
правило по «пролёту» span = R − d/2, где R это радиус корпуса вставки:
  - внутреннее кольцо: радиус d/2 + 0,40·span;
  - проточка под уплотнение (на обоих торцах корпуса): до d/2 + 0,70·span;
  - канавка по границе вставки и корпуса (спереди): от d/2 + 0,85·span шириной 0,05·span;
  - глубина проточки h = min(0,1 ширины корпуса, 0,8 расстояния от заднего торца корпуса до конца кольца),
    канавки h/2;
  - два стопорных отверстия (без резьбы) в выступающей части кольца: радиус min(0,35·L, 0,1·d), где L это длина
    кольца от дна проточки до переднего торца.
"""
from __future__ import annotations

import math
from typing import NamedTuple

from .shapes import ShapeError
from .shape_pulley_gt2 import _set_screw_hole_volume


class Insert(NamedTuple):
    bore: float      # радиус отверстия вала
    ring: float      # наружный радиус внутреннего кольца
    seal: float      # наружный радиус проточки уплотнения
    groove: float    # внутренний радиус канавки
    groove_out: float
    depth: float     # глубина проточки
    front: float     # выступ кольца перед корпусом
    width: float     # ширина корпуса по оси
    length: float    # ширина кольца Lk
    screw: float     # радиус стопорного отверстия


def insert(d: float, housing_radius: float, front: float, width: float, ring_length: float) -> Insert:
    bore = d / 2
    span = housing_radius - bore
    rear = front + width - ring_length                  # задний торец кольца утоплен от заднего торца корпуса
    if rear <= 0:
        raise ShapeError("задний торец кольца должен быть внутри корпуса")
    depth = min(0.1 * width, 0.8 * rear)
    return Insert(bore, bore + 0.4 * span, bore + 0.7 * span, bore + 0.85 * span, bore + 0.9 * span, depth,
                  front, width, ring_length, min(0.35 * (front + depth), 0.1 * d))


def volume_change(i: Insert) -> float:
    """Добавка к объёму корпуса, посчитанного сплошным и без отверстия вала (кольцо, проточки, отверстия)."""
    return (math.pi * i.ring ** 2 * (i.length - i.width)
            - 2 * i.depth * math.pi * (i.seal ** 2 - i.ring ** 2)
            - math.pi * (i.groove_out ** 2 - i.groove ** 2) * i.depth / 2
            - math.pi * i.bore ** 2 * i.length
            - 2 * _set_screw_hole_volume(i.screw, i.bore, i.ring))


def _circles(part, z: float, plane_radii):
    with part.sketch("XOZ") as sk:               # вторая координата эскиза на XOZ равна -z
        for radius in plane_radii:
            sk.circle(0, -z, radius)
    return sk


def build(part, i: Insert, z: float) -> None:
    """Добавить вставку к уже построенному сплошному корпусу (ось вала на высоте z)."""
    back = i.front + i.width
    part.cut_extrude(_circles(part, z, (i.seal,)), direction="both")          # гнездо под вставку
    part.extrude(_circles(part, z, (i.seal, i.ring)), back - i.depth, direction="reverse")
    part.extrude(_circles(part, z, (i.ring,)), i.length, direction="reverse")  # внутреннее кольцо
    # от плоскости XOZ: перед корпусом здесь пусто, поэтому вырез на front + h даёт проточку глубиной h
    part.cut_extrude(_circles(part, z, (i.seal, i.ring)), i.front + i.depth, direction="reverse")
    part.cut_extrude(_circles(part, z, (i.groove_out, i.groove)), i.front + i.depth / 2, direction="reverse")
    part.cut_extrude(_circles(part, z, (i.bore,)), direction="both")


def screws(part, i: Insert, z: float, second_up: bool) -> None:
    """Два стопорных отверстия в кольце: вдоль X, второе напротив или под 90° (вдоль Z, только при z = 0)."""
    y = -(i.front + i.depth) / 2
    reach = (i.ring + i.seal) / 2                 # за кольцом, но не до наружного кольца
    with part.sketch("YOZ") as sk:                # эскиз YOZ: x -> -Z, y -> -Y
        sk.circle(-z, -y, i.screw)
    part.cut_extrude(sk, reach, direction="normal")
    if second_up:
        with part.sketch("XOY") as sk:
            sk.circle(0, y, i.screw)
        part.cut_extrude(sk, reach, direction="normal")
    else:
        part.cut_extrude(sk, reach, direction="reverse")


def draw_circles(i: Insert) -> tuple[float, ...]:
    """Радиусы окружностей вида вдоль оси."""
    return i.groove_out, i.groove, i.seal, i.ring, i.bore
