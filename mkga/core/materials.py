"""Своя библиотека материалов (M10): формат, проверка, обмен файлом, разбор `Graphic.dns`.

Библиотека это собственные данные MKGA (`%APPDATA%\\MKGA\\materials\\library.json`), а не файлы пользователя,
поэтому пишется напрямую, но атомарно. Здесь нет COM: применение материала к деталям делают
`assembly_bulk.build_material_copies` (детали сборки, на копиях) и :func:`apply_to_open_part` (открытая деталь).

Правило проекта: плотность без источника в библиотеку из поставки не попадает (`SEED`).
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable

FORMAT = "mkga-materials"
FORMAT_VERSION = 1
MIN_DENSITY, MAX_DENSITY = 0.05, 25.0
GROUPS = ("Металлы", "Пластики", "3D-печать", "Резина", "Дерево", "Прочее")
CSV_COLUMNS = ("name", "density", "group", "source", "note", "hatch", "color")
CSV_HEADERS_RU = ("Наименование", "Плотность, г/см³", "Группа", "Источник плотности", "Заметка", "Штриховка", "Цвет")


class MaterialError(ValueError):
    """Материал или файл обмена не прошёл проверку (текст для пользователя)."""


@dataclass(frozen=True)
class Material:
    """Одна запись библиотеки. `name` это то, что попадёт в свойство «Материал» (штамп, спецификация)."""

    name: str
    density: float                # г/см³
    group: str = "Прочее"
    source: str = ""              # откуда плотность: стандарт, паспорт производителя, ссылка
    note: str = ""
    hatch: str = ""               # штриховка для разреза: номер стиля или имя из Graphic.dns (необязательно)
    color: str = ""               # цвет детали #RRGGBB (необязательно)
    favorite: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def key(self) -> str:
        return self.name.strip().casefold()


def parse_number(value: Any) -> float:
    """«7,85», «7.85», 7.85 -> 7.85; иначе MaterialError."""
    if isinstance(value, bool):
        raise MaterialError("Плотность должна быть числом")
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value or "").strip().replace(",", ".").replace(" ", "")
        try:
            number = float(text)
        except ValueError:
            raise MaterialError(f"Плотность «{value}» не число") from None
    if not math.isfinite(number):
        raise MaterialError("Плотность должна быть конечным числом")
    return number


def validate(m: Material) -> Material:
    """Проверить и привести запись (обрезать пробелы). Ошибка MaterialError с понятным текстом."""
    name = " ".join(str(m.name or "").split())
    if not name:
        raise MaterialError("Укажите наименование материала")
    if len(name) > 120:
        raise MaterialError("Наименование длиннее 120 символов")
    if re.search(r"[|=\r\n\t]", name):
        raise MaterialError("В наименовании нельзя «|», «=» и переносы строк (так записан файл плотностей КОМПАС)")
    density = parse_number(m.density)
    if not MIN_DENSITY <= density <= MAX_DENSITY:
        raise MaterialError(f"Плотность {density:g} г/см³ вне разумных пределов ({MIN_DENSITY:g}-{MAX_DENSITY:g})")
    color = str(m.color or "").strip()
    if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise MaterialError("Цвет задаётся как #RRGGBB")
    return replace(m, name=name, density=density, group=(m.group or "Прочее").strip() or "Прочее",
                   source=str(m.source or "").strip(), note=str(m.note or "").strip(),
                   hatch=str(m.hatch or "").strip(), color=color.upper(), favorite=bool(m.favorite))


def from_dict(data: dict[str, Any]) -> Material:
    known = {f for f in Material.__dataclass_fields__}
    try:
        return validate(Material(**{k: v for k, v in data.items() if k in known}))
    except TypeError as e:
        raise MaterialError(f"Неверная запись материала: {e}") from None


# --- обмен файлом ----------------------------------------------------------------------------------

def to_json(materials: Iterable[Material]) -> str:
    return json.dumps({"format": FORMAT, "version": FORMAT_VERSION, "materials": [m.as_dict() for m in materials]},
                      ensure_ascii=False, indent=2) + "\n"


def to_csv(materials: Iterable[Material]) -> bytes:
    """CSV для русского Excel: UTF-8 с BOM, разделитель `;`, десятичная запятая, русские заголовки."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_HEADERS_RU)
    for m in materials:
        writer.writerow([m.name, f"{m.density:g}".replace(".", ","), m.group, m.source, m.note, m.hatch, m.color])
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


def parse_exchange(text: str) -> tuple[list[Material], list[str]]:
    """Прочитать JSON или CSV обмена: (материалы, замечания о пропущенных строках)."""
    text = text.lstrip("\ufeff")
    problems: list[str] = []
    result: list[Material] = []
    if text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
        except ValueError as e:
            raise MaterialError(f"Файл не разобран как JSON: {e}") from None
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise MaterialError("Это не файл библиотеки материалов MKGA (нет поля format = mkga-materials)")
        if int(data.get("version") or 0) > FORMAT_VERSION:
            raise MaterialError("Файл сделан более новой версией MKGA: обновите мод")
        rows: list[dict] = [r for r in data.get("materials") or [] if isinstance(r, dict)]
    else:
        reader = csv.reader(io.StringIO(text), delimiter=";")
        lines = [r for r in reader if any(c.strip() for c in r)]
        if not lines:
            raise MaterialError("Файл пустой")
        header = [c.strip().casefold() for c in lines[0]]
        names = {**dict(zip((h.casefold() for h in CSV_HEADERS_RU), CSV_COLUMNS)), **{c: c for c in CSV_COLUMNS}}
        index = {names[h]: i for i, h in enumerate(header) if h in names}
        if "name" not in index or "density" not in index:
            raise MaterialError("В CSV нужны столбцы «Наименование» и «Плотность, г/см³»")
        rows = [{col: row[i].strip() for col, i in index.items() if i < len(row)} for row in lines[1:]]
    for number, row in enumerate(rows, start=1):
        try:
            result.append(from_dict(row))
        except MaterialError as e:
            problems.append(f"Запись {number} ({row.get('name', '?')}): {e}")
    return result, problems


@dataclass
class ImportPlan:
    """Что даст импорт: новые, совпавшие целиком и спорные (то же имя, другая плотность или поля)."""

    add: list[Material] = field(default_factory=list)
    same: list[Material] = field(default_factory=list)
    conflicts: list[tuple[Material, Material]] = field(default_factory=list)      # (в библиотеке, во входящем)
    problems: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"добавится {len(self.add)}, уже есть {len(self.same)}, отличаются по имени {len(self.conflicts)}"


class Library:
    """Файл библиотеки материалов пользователя."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._items: dict[str, Material] = {}
        self.load_note = ""
        self._stamp: tuple | None = None
        self.load()

    # --- чтение и запись ---
    def _file_stamp(self) -> tuple | None:
        try:
            found = self.path.stat()
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size

    def reload_if_changed(self) -> bool:
        """Перечитать, если файл переписали: мод открыт в двух местах (две вкладки, вкладка и окно)."""
        if self._file_stamp() == self._stamp:
            return False
        self.load()
        return True

    def load(self) -> None:
        self._items = {}
        self._stamp = self._file_stamp()
        if not self.path.is_file():
            return
        try:
            items, problems = parse_exchange(self.path.read_text(encoding="utf-8"))
        except (MaterialError, OSError) as e:
            backup = self.path.with_name(self.path.name + ".corrupt")
            with _suppress_os():
                os.replace(self.path, backup)
            self.load_note = f"Библиотека повреждена ({e}); сохранена как {backup.name}, начата пустая."
            return
        self._items = {m.key: m for m in items}
        if problems:
            self.load_note = "Часть записей пропущена: " + "; ".join(problems)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=self.path.name, suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(to_json(self.items()))
            os.replace(tmp, self.path)
            self._stamp = self._file_stamp()
        except BaseException:
            with _suppress_os():
                os.unlink(tmp)
            raise

    # --- доступ ---
    def items(self) -> list[Material]:
        return sorted(self._items.values(), key=lambda m: (m.group.casefold(), m.name.casefold()))

    def get(self, name: str) -> Material | None:
        return self._items.get(" ".join(name.split()).casefold())

    def search(self, text: str = "", group: str = "", favorites: bool = False) -> list[Material]:
        needle = text.strip().casefold()
        return [m for m in self.items()
                if (not needle or needle in m.name.casefold() or needle in m.note.casefold())
                and (not group or m.group == group) and (not favorites or m.favorite)]

    def groups(self) -> list[str]:
        return sorted({m.group for m in self._items.values()} | set(GROUPS))

    # --- правка ---
    def upsert(self, material: Material, *, replace_name: str | None = None) -> Material:
        """Добавить или заменить; `replace_name` задают при переименовании."""
        self.reload_if_changed()
        checked = validate(material)
        if replace_name is not None:
            old = replace_name.strip().casefold()
            if old != checked.key and checked.key in self._items:
                raise MaterialError(f"Материал «{checked.name}» уже есть в библиотеке")
            self._items.pop(old, None)
        self._items[checked.key] = checked
        self.save()
        return checked

    def remove(self, name: str) -> bool:
        self.reload_if_changed()
        removed = self._items.pop(name.strip().casefold(), None) is not None
        if removed:
            self.save()
        return removed

    # --- импорт ---
    def plan_import(self, incoming: Iterable[Material], problems: Iterable[str] = ()) -> ImportPlan:
        self.reload_if_changed()
        plan = ImportPlan(problems=list(problems))
        seen: set[str] = set()
        for m in incoming:
            if m.key in seen:
                plan.problems.append(f"«{m.name}» повторяется в файле: взята первая запись")
                continue
            seen.add(m.key)
            have = self._items.get(m.key)
            if have is None:
                plan.add.append(m)
            elif replace(have, favorite=False) == replace(m, favorite=False):
                plan.same.append(m)
            else:
                plan.conflicts.append((have, m))
        return plan

    def apply_import(self, plan: ImportPlan, *, overwrite: bool = False) -> int:
        """Добавить новые; спорные заменить только при `overwrite`. Возвращает число изменённых записей."""
        count = 0
        for m in plan.add:
            self._items[m.key] = m
            count += 1
        if overwrite:
            for _have, m in plan.conflicts:
                self._items[m.key] = m
                count += 1
        if count:
            self.save()
        return count


class _suppress_os:
    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        return et is not None and issubclass(et, OSError)


# --- открытая деталь ---------------------------------------------------------------------------------

def apply_to_open_part(kompas, doc, material: Material, printing=None) -> dict:
    """Материал открытой детали ТОЛЬКО в памяти КОМПАС (файл не пишется): массы до и после.

    С `printing` (:class:`mkga.core.printmass.PrintSettings`) в деталь пишется не плотность пластика, а эффективная
    плотность напечатанной детали, чтобы масса в свойствах, штампе и спецификации учитывала заполнение.
    В отчёте тогда есть `estimate`.

    Пользователь сам сохранит деталь, а отменит правку обычной отменой КОМПАС или закрытием без сохранения.
    """
    from . import printmass
    from .kompas import KompasError
    from .model3d import Part
    part = Part.existing(kompas, doc)
    before = part.mass_g
    old = str(getattr(part.top, "Material", "") or "")
    estimate = printmass.estimate_part(part, float(material.density), printing) if printing is not None else None
    density = estimate.effective_density if estimate else float(material.density)
    if not part.top.SetMaterial(material.name, density):
        raise KompasError(f"КОМПАС не принял материал «{material.name}»")
    try:
        part.top.Update()
    except Exception:  # noqa: BLE001 - обновление не обязательно для записи свойства
        pass
    return {"old_material": old, "mass_before_g": before, "mass_after_g": part.mass_g, "estimate": estimate}


# --- справочник плотностей КОМПАС (только разбор и сборка текста, файл не пишется) ----------------------

DNS_BEGIN = "{ MKGA materials begin }"
DNS_END = "{ MKGA materials end }"


def dns_line(m: Material) -> str:
    """Строка `Название = плотность | библиотека штриховок | номер стиля`: формат из справки КОМПАС v24."""
    density = f"{m.density:g}"
    hatch = m.hatch if m.hatch.isdigit() else ""
    return f"{m.name} = {density}" + (f" | | {hatch}" if hatch else "")


def dns_block(materials: Iterable[Material]) -> str:
    return "\n".join([DNS_BEGIN, *(dns_line(m) for m in materials), DNS_END]) + "\n"


def dns_remove_block(text: str) -> str:
    start, end = text.find(DNS_BEGIN), text.find(DNS_END)
    if start < 0 or end < start:
        return text
    tail = text[end + len(DNS_END):].lstrip("\r\n")
    return text[:start].rstrip("\r\n") + ("\n" if text[:start].strip() else "") + tail


def dns_insert_block(text: str, materials: Iterable[Material]) -> str:
    """Свой раздел в конец файла (старый раздел MKGA заменяется)."""
    base = dns_remove_block(text).rstrip("\r\n")
    return (base + "\n" if base else "") + dns_block(materials)


def dns_names(text: str) -> set[str]:
    """Имена материалов файла плотностей (для проверки, каких не хватает): строки вида `Имя = число ...`."""
    names = set()
    for line in text.splitlines():
        m = re.match(r"\s*([^={}|;][^=]*?)\s*=\s*[\d.,]+", line)
        if m:
            names.add(m.group(1).strip().casefold())
    return names


# --- стартовый набор: только плотности с источником --------------------------------------------------

def _seed(name: str, density: float, group: str, source: str, note: str = "") -> Material:
    return validate(Material(name=name, density=density, group=group, source=source, note=note))


_SHOPIFY = "https://cdn.shopify.com/s/files/1/"


def _polymaker(product: str, density, file: str) -> str:
    value = density if isinstance(density, str) else f"{density:.2f}".replace(".", ",")
    return f"Паспорт Polymaker {product}: {value} г/см³, ISO 1183 ({_SHOPIFY}0548/7299/7945/files/{file})"


SEED: tuple[Material, ...] = (
    _seed("PLA (Ingeo 3D850)", 1.24, "3D-печать",
          "Паспорт NatureWorks Ingeo 3D850: 1,24 г/см³, ASTM D792 "
          "(https://salesplastics.com/wp-content/uploads/2025/09/NatureWorks®-3D850.pdf)",
          "Смола; у цветной нити и у наполненных марок плотность другая"),
    _seed("PETG (Eastar 6763)", 1.27, "3D-печать",
          "Паспорт Eastman Eastar 6763: 1,27 г/см³, ISO 1183 / ASTM D792 "
          "(https://sushengpolymer.com/media/pdf/iTs23c_Eastar-6763.pdf)"),
    _seed("PLA (PolyLite PLA)", 1.17, "3D-печать", _polymaker("PolyLite PLA", 1.17, "PolyLite_PLA_TDS_EN_V5.4.pdf")),
    _seed("PLA+ (PolyLite PLA Pro)", 1.23, "3D-печать",
          _polymaker("PolyLite PLA Pro", 1.23, "Polylite_PLA_Pro_TDS_EN_V5.4.pdf")),
    _seed("PLA-CF (PolyLite PLA-CF)", 1.29, "3D-печать",
          _polymaker("PolyLite PLA-CF", 1.29, "PolyLite_PLA-CF_TDS_EN_V5.4.pdf"), "С углеродным волокном"),
    _seed("PETG (PolyLite PETG)", 1.25, "3D-печать",
          _polymaker("PolyLite PETG", 1.25, "PolyLite_PETG_TDS_EN_V5.4.pdf")),
    _seed("ABS (PolyLite ABS)", 1.04, "3D-печать", _polymaker("PolyLite ABS", 1.04, "PolyLite_ABS_TDS_EN_V5.4.pdf")),
    _seed("ABS-GF (Bambu ABS-GF)", 1.08, "3D-печать",
          f"Паспорт Bambu ABS-GF: 1,08 г/см³, ISO 1183 ({_SHOPIFY}0574/3116/2995/files/"
          "Bambu_ABS-GF_Technical_Data_Sheet.pdf)", "Со стекловолокном"),
    _seed("ASA (PolyLite ASA)", 1.13, "3D-печать", _polymaker("PolyLite ASA", 1.13, "PolyLite_ASA_TDS_EN_V5.4.pdf"),
          "Уличные детали; у других марок ASA плотность бывает около 1,07"),
    _seed("PC (PolyLite PC)", 1.19, "3D-печать", _polymaker("PolyLite PC", 1.19, "PolyLite_PC_TDS_EN_V5.4.pdf")),
    _seed("TPU 95A (PolyFlex TPU95)", 1.22, "3D-печать",
          _polymaker("PolyFlex TPU95", "1,20-1,24", "PolyFlex_TPU95_TDS_EN_V5.4.pdf"),
          "Гибкий; в паспорте диапазон 1,20-1,24, взята середина"),
    _seed("Нейлон CoPA (PolyMide CoPA)", 1.12, "3D-печать",
          _polymaker("PolyMide CoPA", 1.12, "PolyMide_CoPA_TDS_V5.4.pdf"), "Сополимер PA6 и PA66"),
    _seed("PA12-CF (Fiberon PA12-CF10)", 1.06, "3D-печать",
          _polymaker("Fiberon PA12-CF10", 1.06, "TDS_FIBERON_PA12-CF10_V1.1_EN.pdf"), "С углеродным волокном"),
    _seed("PA12-GF30 (Fibrex)", 1.23, "3D-печать",
          f"Паспорт FIBREX PA12 GF30: 1,23 г/см³, ISO 1183 ({_SHOPIFY}0625/4185/6821/files/"
          "FIBREX_PA12_GF30_TDS_v1.0.pdf)", "Со стекловолокном"),
    _seed("PVB (PolySmooth)", 1.10, "3D-печать", _polymaker("PolySmooth", 1.10, "PolySmooth_TDS_EN_V5.4.pdf")),
    _seed("PMMA (rigid.ink)", 1.19, "3D-печать",
          f"Паспорт rigid.ink PMMA: 1,19 г/см³, ISO 1183 ({_SHOPIFY}0714/6487/files/rigid.ink_PMMA.pdf)"),
    _seed("PEEK (Thermax PEEK)", 1.30, "3D-печать",
          f"Паспорт Thermax PEEK: 1,30 г/см³, ISO 1183 ({_SHOPIFY}0625/4185/6821/files/Themax_PEEK_TDS_v3.pdf)"),
    _seed("PP (сополимер, листовой)", 0.905, "Пластики",
          f"Паспорт Plastec Polypropylene: 905 кг/м³, ISO 1183 ({_SHOPIFY}0312/1912/2316/files/"
          "Polypropylene-Datasheet.pdf)"),
    _seed("PA12 (Vestamid LX9012)", 1.01, "Пластики",
          "Паспорт Evonik Vestamid LX9012 nc: 1010 кг/м³, ISO 1183 (база materialdatacenter.com)",
          "Нейлон PA12; плотность у наполненных марок выше"),
    _seed("Поликарбонат PC (Makrolon 2805)", 1.20, "Пластики",
          "Паспорт Covestro Makrolon 2805: 1,20 г/см³, ISO 1183 "
          "(https://salesplastics.com/wp-content/uploads/2025/08/Covestro-Makrolon®-2805.pdf)"),
    _seed("POM-H (Delrin 500P)", 1.42, "Пластики",
          "Паспорт DuPont Delrin 500P: 1,42 г/см³, ISO 1183 "
          "(https://salesplastics.com/wp-content/uploads/2025/09/DUPONT-Delrin®-500P.pdf)",
          "Гомополимер; у сополимера POM-C около 1,41"),
    _seed("Алюминий 6082-T6", 2.70, "Металлы",
          "Паспорт Aalco 6082-T6: 2,70 г/см³ (https://www.aalco.co.uk/datasheets/"
          "Aluminium-Alloy_6082-T6~T651_148.ashx)"),
    _seed("Алюминий 7075-T6", 2.81, "Металлы",
          "Паспорт Clinton Aluminum по данным Alcoa: 2,81 г/см³ "
          "(https://www.clintonaluminum.com/wp-content/uploads/2014/08/Grade-7075-Text-data.pdf)"),
    _seed("Оргстекло (Plexiglas GS)", 1.19, "Пластики",
          "Технические данные PLEXIGLAS GS/XT 211-1: 1,19 г/см³, ISO 1183 "
          "(https://www.plexiglas.de/files/plexiglas-content/pdf/technische-informationen/211-1-PLEXIGLAS-GS-XT-EN.pdf)",
          "Литой акрил PMMA"),
    _seed("Фанера берёзовая (Riga Wood)", 0.715, "Дерево",
          "Plywood Handbook, Latvijas Finieris: 670-760 кг/м³, EN 323 "
          "(https://www.finieris.com/wp-content/uploads/2026/05/RigaWood_PlywoodHandbook.pdf)",
          "Взята середина диапазона; зависит от влажности и толщины"),
    _seed("Резина EPDM/SBR, листовая 65 ShA", 1.35, "Резина",
          "Паспорт The Rubber Company RC0348: 1,35 (https://therubbercompany.com/wp-content/uploads/2022/10/"
          "RC0348-Commercial-Grade-EPDM-Rubber-Sheet-Datasheet.pdf)",
          "У разных смесей EPDM от 1,2 до 1,5: уточните у своей"),
    _seed("Алюминий 6061-T6", 2.70, "Металлы",
          "Типовое значение Aluminum Association, 2,7 г/см³ "
          "(https://www.aerospacemetals.com/wp-content/uploads/2023/06/Aluminum-6061-T6-6061-T651.pdf)"),
)
# Не добавлены (источник не найден или значения расходятся): Д16Т, AISI 304 и 316, ПЭ, ПВХ, фторопласт (PTFE), МДФ.
# Стали, латунь и бронзу по ГОСТ не дублируем: они есть в справочнике плотностей КОМПАС.
