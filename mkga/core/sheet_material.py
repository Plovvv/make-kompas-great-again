"""Запись материала листовой детали для графы «Материал» основной надписи: сортамент и марка дробью. Без КОМПАС.

    Лист $d4 ГОСТ 19903-2015;Ст3сп ГОСТ 380-2005$

`$d числитель;знаменатель$` это управляющие символы текста КОМПАС (habr.com/ru/company/ascon/blog/457702).

Что решается само, а что нет:
- толщину берём из листового тела; у обычного выдавливания она только предложение (нужно согласие человека);
- сортамент: горячекатаный ГОСТ 19903-2015 или холоднокатаный ГОСТ 19904-90. По модели их не различить, поэтому
  сам он выбирается только там, где толщина есть лишь в одном из них;
- марка и её стандарт берутся из материала модели; чужой стандарт вместо записанного не подставляется.
Диапазоны толщин взяты из описаний области действия стандартов, ряды номинальных толщин не проверяются.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HOT, COLD = "hot", "cold"
ROLLED = {HOT: ("ГОСТ 19903-2015", 0.4, 160.0, "горячекатаный"),
          COLD: ("ГОСТ 19904-90", 0.35, 5.0, "холоднокатаный")}
GRADE_STANDARD = "ГОСТ 380-2005"                 # марки Ст0…Ст6
THIN_SHEET = ("ГОСТ 16523-97", 3.9)              # техусловия тонкого листа: до 3,9 мм
THICK_SHEET = ("ГОСТ 14637-2024", 4.0)           # толстого: от 4 мм (с 03.2025 вместо 14637-89)
_STEEL_STANDARDS = {"380", "535", "1050", "1435", "4041", "4543", "5632", "14637", "14959", "16523", "19281"}
_STANDARD = re.compile(r"^(?P<grade>.*?)\s+(?P<standard>(?:ГОСТ(?:\s+Р)?|ТУ)\s*[\d.]+(?:\s*-\s*\d+)*)\s*$")
_CARBON = re.compile(r"^(?:Ст|Сталь)\s*[0-6](?:кп|пс|сп|Гпс|Гсп)?$")


class SheetError(ValueError):
    """Неверные данные о листе (текст для пользователя)."""


@dataclass
class Plan:
    thickness: float
    numerator: str = ""                                   # «4 ГОСТ 19903-2015»; пусто: не решено
    denominator: str = ""                                 # «Ст3сп ГОСТ 380-2005»
    numerators: list = field(default_factory=list)        # варианты для окна подтверждения
    denominators: list = field(default_factory=list)
    notes: list = field(default_factory=list)             # что решено само
    warnings: list = field(default_factory=list)          # что решать человеку

    @property
    def text(self) -> str:
        """Текст ячейки штампа; пусто, пока сортамент или марка не определены."""
        return compose(self.numerator, self.denominator) if self.numerator and self.denominator else ""


def number(value: float) -> str:
    return f"{round(float(value), 3):g}".replace(".", ",")


def clean_part(value: str) -> str:
    """Часть дроби без управляющих символов КОМПАС."""
    return " ".join(str(value or "").replace("$", " ").replace(";", " ").replace("@", " ").split())


def compose(numerator: str, denominator: str) -> str:
    top, bottom = clean_part(numerator), clean_part(denominator)
    if not top:
        return bottom
    return f"Лист $d{top};{bottom}$"


def split_grade(material: str) -> tuple[str, str]:
    """«Ст3сп ГОСТ 380-2005» -> («Ст3сп», «ГОСТ 380-2005»); без стандарта второе пусто."""
    text = " ".join(str(material or "").split())
    found = _STANDARD.match(text)
    return (found["grade"], found["standard"]) if found else (text, "")


def is_steel(grade: str, standard: str) -> bool:
    if re.match(r"(?:Сталь|Ст)\s*\d", grade):
        return True
    digits = re.search(r"\d+", standard)
    return bool(digits) and digits.group() in _STEEL_STANDARDS


def is_composed(material: str) -> bool:
    """В модели уже лежит готовая запись сортамента (из библиотеки материалов КОМПАС)."""
    return "$d" in str(material or "")


def plan(material: str, thickness: float, rolled: str | None = None) -> Plan | None:
    """Что записать для листа. None: материал уже записан дробью, его не трогаем."""
    if rolled is not None and rolled not in ROLLED:
        raise SheetError("sheet.rolled: hot (горячекатаный) или cold (холоднокатаный)")
    if thickness <= 0:
        raise SheetError("sheet.thickness: число больше 0")
    if is_composed(material):
        return None
    out = Plan(thickness=float(thickness))
    grade, standard = split_grade(material)
    if not grade:
        out.warnings.append("в модели не задан материал, запись листа не составлена")
        return out
    if not is_steel(grade, standard):
        out.warnings.append(f"материал «{grade}» не похож на сталь: стандарты стального листа к нему не подходят, "
                            "запись сортамента не составлена")
        return out
    carbon = bool(_CARBON.match(grade))
    if not standard and carbon:
        standard = GRADE_STANDARD
        out.notes.append(f"стандарт марки {grade}: {GRADE_STANDARD}")
    if not standard:
        out.warnings.append(f"у материала «{grade}» нет стандарта: допишите его в материале детали или в stamp.material")
        return out
    out.denominator = f"{grade} {standard}"
    out.denominators = [out.denominator]
    if carbon:
        if thickness >= THICK_SHEET[1]:
            out.denominators.append(f"{grade} {THICK_SHEET[0]}")
        elif thickness <= THIN_SHEET[1]:
            out.denominators.append(f"{grade} {THIN_SHEET[0]}")
        out.denominators = list(dict.fromkeys(out.denominators))

    fitting = [key for key, (_s, low, high, _n) in ROLLED.items() if low <= thickness <= high]
    out.numerators = [f"{number(thickness)} {ROLLED[key][0]}" for key in fitting]
    if not fitting:
        out.warnings.append(f"толщины {number(thickness)} мм нет в сортаменте стального листа")
    elif rolled is not None:
        if rolled not in fitting:
            standard_, low, high, name = ROLLED[rolled]
            raise SheetError(f"{name} лист ({standard_}) бывает от {number(low)} до {number(high)} мм, "
                             f"а толщина {number(thickness)} мм")
        out.numerator = f"{number(thickness)} {ROLLED[rolled][0]}"
    elif len(fitting) == 1:
        out.numerator = out.numerators[0]
        out.notes.append(f"лист {number(thickness)} мм бывает только {ROLLED[fitting[0]][3]}м")
    else:
        out.warnings.append(f"лист {number(thickness)} мм бывает горячекатаным ({ROLLED[HOT][0]}) и холоднокатаным "
                            f"({ROLLED[COLD][0]}): спросите человека и передайте stamp.sheet.rolled")
    return out
