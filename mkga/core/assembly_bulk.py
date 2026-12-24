"""Действия над всей сборкой (A32): обход состава, фильтр деталей, масса по материалам, материал всем сразу.

Только то, что можно сделать без модов M01, M05 и M10: обход состава `.a3d` (подсборки раскрываются, повторы
считаются), чтение материала, массы и раздела спецификации каждой детали, фильтр («весь крепёж» = раздел 25
«Стандартные изделия»), расчёт массы по материалам и подготовка правки материала на КОПИИ детали.
Файлы пользователя здесь не пишутся: запись делает инструмент MCP через сессию отката.
"""

from __future__ import annotations

import contextlib
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import assembly, inspect3d
from .kompas import KompasError, com_errors

MAX_DEPTH = 8
MAX_PARTS = 300
SECTION_NAMES = {"документация": 5, "комплексы": 10, "сборочные единицы": 15, "детали": 20,
                 "стандартные изделия": 25, "прочие изделия": 30, "материалы": 35, "комплекты": 40}


@dataclass
class PartInfo:
    """Деталь сборки: один файл, сколько раз стоит, свойства из файла."""

    path: Path
    name: str = ""
    quantity: int = 0
    material: str = ""
    density_g_cm3: float | None = None
    mass_g: float | None = None
    section: int | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return {"file": self.path.name, "path": str(self.path), "name": self.name, "quantity": self.quantity,
                "material": self.material, "density_g_cm3": self.density_g_cm3, "mass_g": self.mass_g,
                "section": self.section, "error": self.error}


@dataclass
class Walk:
    parts: dict[str, PartInfo] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _key(path: Path) -> str:
    return str(path).casefold()


def walk(kompas, path: str | Path, *, max_depth: int = MAX_DEPTH, read_props: bool = True) -> Walk:
    """Обойти сборку: детали `.m3d` с количеством (с учётом подсборок) и свойствами. Только чтение."""
    top = Path(path).expanduser().resolve()
    result = Walk()
    summaries: dict[str, dict] = {}

    def visit(asm: Path, multiplier: int, chain: tuple[str, ...], depth: int) -> None:
        if _key(asm) in chain:
            result.errors.append(f"Подсборка ссылается на себя: {asm.name}")
            return
        if depth > max_depth:
            result.errors.append(f"Слишком глубокая вложенность у {asm.name}: глубже {max_depth}")
            return
        try:
            summary = summaries.get(_key(asm)) or assembly.summarize_assembly(kompas, asm, use_open=True)
        except (KompasError, OSError) as e:
            result.errors.append(f"Не прочитана сборка {asm.name}: {e}")
            return
        summaries[_key(asm)] = summary
        for comp in summary.get("components") or []:
            file = comp.get("file") or ""
            if not file:
                continue
            item = Path(file)
            suffix = item.suffix.lower()
            if suffix == ".a3d":
                visit(item, multiplier, chain + (_key(asm),), depth + 1)
            elif suffix == ".m3d":
                info = result.parts.setdefault(_key(item), PartInfo(path=item, name=comp.get("name") or item.stem))
                info.quantity += multiplier
                if len(result.parts) > MAX_PARTS:
                    raise KompasError(f"В сборке больше {MAX_PARTS} разных деталей: уточните фильтр или сборку")

    visit(top, 1, (), 1)
    if read_props:
        for info in result.parts.values():
            _read_props(kompas, info)
    return result


def _read_props(kompas, info: PartInfo) -> None:
    if not info.path.is_file():
        info.error = "файл не найден"
        return
    try:
        summary = inspect3d.summarize(kompas, info.path)
    except (KompasError, OSError) as e:
        info.error = str(e)
        return
    props = summary.get("props") or {}
    info.material = props.get("material") or ""
    info.density_g_cm3 = props.get("density_g_cm3")
    info.mass_g = summary.get("mass_g")
    info.section = props.get("spec_section")
    if props.get("title"):
        info.name = props["title"]


def parse_section(value: Any) -> int | None:
    """Раздел спецификации: число (25) или имя («Стандартные изделия»)."""
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip().casefold()
    if text.isdigit():
        return int(text)
    if text in SECTION_NAMES:
        return SECTION_NAMES[text]
    raise ValueError(f"Неизвестный раздел спецификации «{value}»: число или одно из "
                     + ", ".join(f"«{n}»" for n in SECTION_NAMES))


def select(parts: Iterable[PartInfo], *, name: str | None = None, section: Any = None,
           material: str | None = None) -> list[PartInfo]:
    """Отфильтровать детали: `name` регулярное выражение по имени и файлу, `section` раздел, `material` подстрока."""
    pattern = re.compile(name, re.IGNORECASE) if name else None
    wanted = parse_section(section)
    found = []
    for info in parts:
        if info.error:
            continue
        if pattern and not (pattern.search(info.name) or pattern.search(info.path.stem)):
            continue
        if wanted is not None and info.section != wanted:
            continue
        if material and material.casefold() not in info.material.casefold():
            continue
        found.append(info)
    return found


def mass_report(parts: Iterable[PartInfo]) -> dict:
    """Масса сборки по материалам: сумма масса детали × количество. Детали без массы считаются отдельно."""
    by_material: dict[str, dict] = {}
    total = 0.0
    unknown = []
    for info in parts:
        if info.mass_g is None:
            unknown.append(info.path.name)
            continue
        mass = info.mass_g * info.quantity
        total += mass
        row = by_material.setdefault(info.material or "без материала", {"mass_g": 0.0, "count": 0})
        row["mass_g"] += mass
        row["count"] += info.quantity
    return {"total_g": total, "by_material": by_material, "unknown": unknown}


def set_material_copy(kompas, session, src: Path, dst: Path, material: str, density) -> dict:
    """Задать материал детали-КОПИИ `src` и сохранить в `dst`; вернуть масса до и после.

    `src` должен быть копией во временной папке: исходный файл пользователя не открывается на запись.
    `density` это число или функция от открытой детали (своя плотность у каждой: 3D-печать с заполнением).
    """
    from . import params3d
    from .model3d import Part
    with params3d._opened(kompas, src, read_only=False) as doc:
        part = Part.existing(kompas, doc)
        before = part.mass_g
        old = str(getattr(part.top, "Material", "") or "")
        value = density(part) if callable(density) else density
        if not part.top.SetMaterial(material, float(value)):
            raise KompasError(f"КОМПАС не принял материал {material!r} для {src.name}")
        with contextlib.suppress(Exception):
            part.top.Update()
        after = part.mass_g
        kompas.save_as(session, doc, dst)
    return {"old_material": old, "mass_before_g": before, "mass_after_g": after}


def build_material_copies(kompas, work: Path, chosen: Iterable[PartInfo], material: str, density):
    """Материал на КОПИЯХ деталей во временной папке `work`: ([(информация, байты, отчёт, штамп файла)], пропущено).

    Файлы пользователя не меняются; запись готовых байтов делает вызывающий через сессию отката.
    Общее для инструмента MCP `assembly_material_apply` и мода «Свои материалы».
    """
    from .safe_io import BackupStore
    done, skipped = [], []
    try:
        store = BackupStore(work / "backups")      # служебное хранилище во временной папке
        session = store.begin("materials", "Предпросмотр материала")
        for number, info in enumerate(chosen):
            if not callable(density) and info.mass_g is not None and info.material == material and \
                    info.density_g_cm3 is not None and abs(info.density_g_cm3 - density) < 1e-9:
                skipped.append(f"{info.path.name}: материал уже такой")
                continue
            if inspect3d.is_open(kompas, info.path):
                skipped.append(f"{info.path.name}: открыта в КОМПАС, закройте её")
                continue
            source = work / f"{number}-in" / info.path.name
            result = work / f"{number}-out" / info.path.name
            source.parent.mkdir(parents=True)
            result.parent.mkdir(parents=True)
            shutil.copy2(info.path, source)
            report = set_material_copy(kompas, session, source, result, material, density)
            done.append((info, result.read_bytes(), report, info.path.stat()))
        session.commit()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return done, skipped


# --- сборки, открытые в КОМПАС, пока меняются файлы их деталей -------------------------------------------
# Открытая сборка держит старые детали в памяти: сохранив её после записи, пользователь вернул бы старое в файлы.
# Поэтому несохранённое сначала сохраняется (с согласия), сборка закрывается, файлы пишутся, сборка открывается снова.

@dataclass
class OpenAssembly:
    doc: Any
    path: Path
    changed: bool                 # есть несохранённые изменения (если узнать нельзя, считаем, что есть)


def open_assemblies_using(kompas, files: Iterable[Path]) -> list[OpenAssembly]:
    """Открытые в КОМПАС сборки, в составе которых (и в подсборках) есть хотя бы один из файлов `files`."""
    wanted = {_key(Path(f).resolve()) for f in files}
    found = []
    for doc in inspect3d._documents(kompas):
        path = inspect3d.document_path(doc)
        if path is None or path.suffix.lower() != ".a3d":
            continue
        walked = walk(kompas, path, read_props=False)
        if walked.errors:
            raise KompasError("Не прочитана открытая сборка: " + "; ".join(walked.errors[:3]))
        if wanted & {_key(info.path.resolve()) for info in walked.parts.values()}:
            found.append(OpenAssembly(doc, path, _changed(doc)))
    return found


def _changed(doc) -> bool:
    try:
        return bool(doc.Changed)
    except Exception:  # noqa: BLE001 - свойство не читается: безопаснее считать, что изменения есть
        return True


def save_open_assembly(session, item: OpenAssembly, files: Iterable[Path]) -> None:
    """Сохранить открытую сборку пользователя (по его согласию), со снимками её и файлов деталей для отката."""
    session.track(item.path)
    for path in files:
        session.track(path)
    with com_errors(f"сохранение {item.path.name}"):
        ok = item.doc.Save()
    if ok is False or _changed(item.doc):
        raise KompasError(f"КОМПАС не сохранил {item.path.name}: сохраните сборку сами и повторите")
    item.changed = False


@contextlib.contextmanager
def closed_while_writing(kompas, items: list[OpenAssembly]):
    """Закрыть сборки без несохранённых изменений на время записи файлов и открыть снова (и при ошибке тоже)."""
    if any(_changed(item.doc) for item in items):
        raise KompasError("В открытой сборке есть несохранённые изменения: ничего не записано, повторите")
    active = inspect3d._active_document(kompas)
    active_path = inspect3d.document_path(active) if active is not None else None
    closed: list[OpenAssembly] = []
    try:
        for item in items:
            with com_errors(f"закрытие {item.path.name}"):
                item.doc.Close(0)            # изменений нет: закрытие ничего не теряет
            closed.append(item)
        yield
    finally:
        reopened = {}
        for item in closed:
            reopened[_key(item.path)] = kompas.open_document(item.path)
        if active_path is not None and _key(active_path) in reopened:
            with contextlib.suppress(Exception):
                reopened[_key(active_path)].Active = True

