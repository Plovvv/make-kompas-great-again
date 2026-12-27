"""Экспорт сборки (M05): STEP/STL деталей, DXF развёрток и PDF готовых чертежей одной пачкой.

Здесь всё, что не требует самих форматов: состав сборки (:func:`read_items`), поиск чертежей, имена файлов по
шаблону, план «что будет создано» и его выполнение. Сами файлы делает `exporter` (:mod:`mkga.core.export_com`):

    exporter.make(item, fmt, target)     # записать файл `target` во ВРЕМЕННОЙ папке

Правила: исходные файлы только читаются; готовый файл проверяется по содержимому (:func:`check_output`) и только
потом переносится в папку экспорта через сессию отката; существующий файл не перезаписывается без явного
разрешения. Отказ одного файла или целого формата не останавливает остальные.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

from . import assembly, com_iface, inspect3d, params3d
from .kompas import KompasError, com_errors

FORMATS = ("step", "stl", "dxf", "pdf")
FORMAT_LABELS = {"step": "STEP", "stl": "STL", "dxf": "DXF развёртки", "pdf": "PDF чертежа"}
SUFFIXES = {"step": ".stp", "stl": ".stl", "dxf": ".dxf", "pdf": ".pdf"}
DEFAULT_TEMPLATE = "{обозначение} {наименование} - {количество} шт"
TEMPLATE_FIELDS = ("обозначение", "наименование", "количество", "исполнение", "файл")
MAX_DEPTH = 8
ALL_EMBODIMENTS = "all"
MARKING_FULL = -1                    # IEmbodiment.GetMarking: обозначение целиком
MAX_NAME = 120                       # длина имени без расширения: запас до предела пути Windows
MAX_FILE_MB = 1024

_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_EXECUTION = re.compile(r"-(\d{2,3})$")


class ExportError(KompasError):
    """Экспорт отклонён или не удался; в папке пользователя при этом ничего лишнего не появилось."""


@dataclass
class Item:
    """Строка состава: деталь или сборка (один файл, сколько раз стоит)."""

    path: Path
    kind: str                        # "part" | "assembly"
    title: str = ""
    marking: str = ""
    quantity: int = 1
    level: int = 0
    sheet: bool = False              # листовая деталь (есть листовое тело)
    embodiments: int = 1
    current_embodiment: int = 0      # исполнение, которое сохранено в файле текущим
    embodiment_markings: list[str] = field(default_factory=list)
    embodiment: int | None = None    # что выгружать в этом задании; None: как сохранено в файле
    drawing: Path | None = None
    drawing_candidates: list[Path] = field(default_factory=list)
    error: str | None = None

    @property
    def label(self) -> str:
        return " ".join(p for p in (self.marking, self.title) if p) or self.path.stem

    def embodiment_label(self, index: int) -> str:
        """Как назвать исполнение человеку: обозначение, а без него номер."""
        marking = self.embodiment_markings[index] if index < len(self.embodiment_markings) else ""
        base = "основное" if index == 0 else f"исполнение {index}"
        return f"{base} ({marking})" if marking else base

    def variant(self, index: int) -> "Item":
        """Эта же деталь в исполнении `index`: со своим обозначением для имени файла."""
        marking = self.embodiment_markings[index] if index < len(self.embodiment_markings) else ""
        return replace(self, embodiment=index, marking=marking or self.marking)

    def available(self, fmt: str) -> bool:
        """Можно ли вообще получить этот формат из этой строки."""
        if self.error:
            return False
        if fmt == "pdf":
            return self.drawing is not None
        if self.kind != "part":
            return False
        return self.sheet if fmt == "dxf" else True


@dataclass
class Listing:
    top: Path
    items: list[Item] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _key(path: Path | str) -> str:
    return str(path).casefold()


# --- состав сборки ------------------------------------------------------------------------------
def _assembly_summary(kompas, path: Path, warnings: list[str]) -> dict:
    """Состав сборки: открытая у пользователя читается из его документа (не закрывается), иначе скрыто."""
    if not inspect3d.is_open(kompas, path):
        return assembly.summarize_assembly(kompas, path)
    for doc in inspect3d._documents(kompas):
        opened = inspect3d.document_path(doc)
        if opened is not None and _key(opened.resolve()) == _key(path.resolve()):
            with contextlib.suppress(Exception):
                if doc.Changed:
                    warnings.append(f"{path.name}: есть несохранённые изменения. Состав читается из открытой сборки, "
                                    "а файлы деталей и чертежей берутся сохранённые на диске.")
            return assembly._read_assembly(kompas, path, doc)
    raise KompasError(f"{path.name} открыта в КОМПАС, но её документ не найден")


def read_part_info(kompas, item: Item) -> None:
    """Наименование, обозначение, листовая ли деталь, число исполнений. Открывается КОПИЯ файла, только чтение."""
    with tempfile.TemporaryDirectory(prefix="mkga-export-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / item.path.name
        shutil.copy2(item.path, copy)
        with params3d._opened(kompas, copy, read_only=True) as doc:
            with com_errors("свойства детали"):
                top = doc.TopPart
                item.title = str(getattr(top, "Name", "") or "")
                item.marking = str(getattr(top, "Marking", "") or "")
            # Нет листовых интерфейсов или менеджера исполнений: считаем обычной деталью с одним исполнением.
            with contextlib.suppress(Exception):
                item.sheet = int(com_iface.get(top, "ISheetMetalContainer", "SheetMetalBodies").Count) > 0
            with contextlib.suppress(Exception):
                item.embodiments = max(1, int(com_iface.get(doc, "IEmbodimentsManager", "EmbodimentCount")))
            if item.embodiments > 1:
                _read_embodiments(doc, item)


def _read_embodiments(doc, item: Item) -> None:
    """Обозначения исполнений и номер текущего; что не прочиталось, остаётся пустым."""
    manager = "IEmbodimentsManager"
    with contextlib.suppress(Exception):
        item.current_embodiment = int(com_iface.get(doc, manager, "CurrentEmbodimentIndex"))
    markings = []
    for index in range(item.embodiments):
        marking = ""
        with contextlib.suppress(Exception):
            entry = com_iface.get(doc, manager, "Embodiment", index)
            marking = str(com_iface.call(entry, "IEmbodiment", "GetMarking", MARKING_FULL, False) or "").strip()
        markings.append(marking)
    item.embodiment_markings = markings


def find_drawings(model: Path, marking: str = "") -> list[Path]:
    """Чертежи `.cdw` рядом с моделью: сначала с тем же именем, затем по обозначению в начале имени.

    «АБВ.001» находит «АБВ.001 Плита.cdw» и «АБВ.001СБ.cdw», но не «АБВ.001-01.cdw» и не «АБВ.0015.cdw».
    """
    try:
        files = sorted(p for p in model.parent.iterdir() if p.suffix.lower() == ".cdw" and p.is_file())
    except OSError:
        return []
    found = [p for p in files if p.stem.casefold() == model.stem.casefold()]
    mark = marking.strip().casefold()
    if mark:
        tail = re.compile(re.escape(mark) + r"(?:$|[ _]|\s?сб)", re.IGNORECASE)
        found += [p for p in files if p not in found and tail.match(p.stem.casefold())]
    return found


def read_items(kompas, path: str | Path, *, on_step: Callable[[str], None] | None = None,
               cancelled: Callable[[], bool] = lambda: False, max_depth: int = MAX_DEPTH) -> Listing:
    """Обойти сборку: сама сборка, подсборки и детали с количеством (с учётом повторов подсборок)."""
    top = Path(path).expanduser()
    if not top.is_file():
        raise KompasError(f"файл не найден: {top}")
    if top.suffix.lower() != ".a3d":
        raise ExportError("нужна сборка КОМПАС (.a3d)")
    top = top.resolve()
    listing = Listing(top)
    items: dict[str, Item] = {}
    summaries: dict[str, dict] = {}

    def add(file: Path, kind: str, quantity: int, level: int) -> Item:
        item = items.get(_key(file))
        if item is None:
            item = items[_key(file)] = Item(file, kind, quantity=0, level=level)
        item.quantity += quantity
        return item

    def visit(asm: Path, multiplier: int, chain: tuple[str, ...], depth: int) -> None:
        if cancelled():
            raise ExportError("Чтение сборки отменено")
        node = add(asm, "assembly", multiplier, depth)
        if _key(asm) in chain:
            listing.warnings.append(f"Подсборка ссылается на себя: {asm.name}")
            return
        if depth > max_depth:
            listing.warnings.append(f"Слишком глубокая вложенность у {asm.name}: глубже {max_depth}")
            return
        try:
            summary = summaries.get(_key(asm))
            if summary is None:
                if on_step:
                    on_step(asm.name)
                summary = summaries[_key(asm)] = _assembly_summary(kompas, asm, listing.warnings)
        except (KompasError, OSError) as e:
            if depth == 0:
                raise
            node.error = str(e)
            listing.warnings.append(f"Не прочитана сборка {asm.name}: {e}")
            return
        props = summary.get("props") or {}
        node.title, node.marking = str(props.get("title") or ""), str(props.get("marking") or "")
        for comp in summary.get("components") or []:
            raw = str(comp.get("file") or "")
            if not raw:
                listing.warnings.append(f"{asm.name}: у компонента «{comp.get('name') or '?'}» нет файла, пропущен")
                continue
            child = Path(raw)
            if not child.is_absolute():
                child = asm.parent / child
            if child.suffix.lower() == ".a3d":
                visit(child, multiplier, chain + (_key(asm),), depth + 1)
            else:
                add(child, "part", multiplier, depth + 1)

    visit(top, 1, (), 0)
    listing.items = list(items.values())
    for item in listing.items:
        if cancelled():
            raise ExportError("Чтение сборки отменено")
        if not item.path.is_file():
            item.error = item.error or "файл не найден"
            listing.warnings.append(f"Файл не найден: {item.path}")
            continue
        if item.kind == "part" and not item.error:
            if on_step:
                on_step(item.path.name)
            try:
                read_part_info(kompas, item)
            except (KompasError, OSError) as e:
                item.error = str(e)
                listing.warnings.append(f"Не прочитана деталь {item.path.name}: {e}")
        item.drawing_candidates = find_drawings(item.path, item.marking)
        item.drawing = item.drawing_candidates[0] if item.drawing_candidates else None
        if len(item.drawing_candidates) > 1:
            listing.warnings.append(f"{item.label}: подходящих чертежей {len(item.drawing_candidates)}, "
                                    f"выбран {item.drawing.name}")
        if item.embodiments > 1:
            listing.warnings.append(f"{item.label}: исполнений {item.embodiments}. Если не выбрать другое, "
                                    "выгружается то, что сохранено в файле.")
    return listing


# --- имена файлов ------------------------------------------------------------------------------
def check_template(template: str) -> str | None:
    """Что не так с шаблоном имени; None, если всё в порядке."""
    if not template.strip():
        return "Шаблон имени пустой"
    unknown = sorted({m for m in re.findall(r"\{([^{}]*)\}", template) if m not in TEMPLATE_FIELDS})
    if unknown:
        return ("Неизвестные поля в шаблоне: " + ", ".join(f"{{{u}}}" for u in unknown)
                + ". Есть: " + ", ".join(f"{{{f}}}" for f in TEMPLATE_FIELDS))
    rest = re.sub(r"\{[^{}]*\}", "", template)
    if "{" in rest or "}" in rest:
        return "В шаблоне незакрытая фигурная скобка"
    bad = sorted(set(_BAD_CHARS.findall(rest)))
    if bad:
        return "В шаблоне недопустимые для имени файла символы: " + " ".join(bad)
    return None


def safe_name(text: str) -> str:
    """Имя файла без расширения, допустимое в Windows."""
    name = _BAD_CHARS.sub("_", text.replace("\xa0", " "))
    name = re.sub(r"\s+", " ", name).strip(" .")[:MAX_NAME].rstrip(" .")
    if name.split(".")[0].casefold() in _RESERVED:
        name = "_" + name
    return name or "без имени"


def file_name(item: Item, template: str = DEFAULT_TEMPLATE) -> str:
    """Имя файла по шаблону (без расширения). Без обозначения и наименования берётся имя файла модели."""
    execution = _EXECUTION.search(item.marking.strip())
    title = item.title.strip()
    if not title and not item.marking.strip():
        title = item.path.stem
    number = execution.group(1) if execution else ""
    if not number and item.embodiment:
        number = f"{item.embodiment:02d}"
    values = {"обозначение": item.marking.strip(), "наименование": title, "количество": str(item.quantity),
              "исполнение": number, "файл": item.path.stem}
    text = re.sub(r"\{([^{}]*)\}", lambda m: values.get(m.group(1), m.group(0)), template)
    text = re.sub(r"\(\s*\)|\[\s*\]", "", text)                       # пустые скобки от пустых полей
    return safe_name(text.strip(" -_,"))


# --- план ---------------------------------------------------------------------------------------
@dataclass
class Job:
    item: Item
    fmt: str
    target: Path
    status: str                      # "create" | "overwrite" | "skip"
    renamed: bool = False            # имя совпало с другим и получило номер


def _variants(item: Item, choice: int | str | None) -> list[Item]:
    if item.embodiments < 2 or choice is None:
        return [item]
    if choice == ALL_EMBODIMENTS:
        return [item.variant(i) for i in range(item.embodiments)]
    if not 0 <= int(choice) < item.embodiments:
        raise ExportError(f"{item.label}: нет исполнения {choice}")
    return [item.variant(int(choice))]


def _variant_name(item: Item, template: str) -> str:
    """Имя файла; исполнения различаются номером, если шаблон сам их не различает."""
    base = file_name(item, template)
    if not item.embodiment or "{исполнение}" in template:
        return base
    own = item.embodiment_markings[item.embodiment] if item.embodiment < len(item.embodiment_markings) else ""
    if own and own != item.embodiment_markings[0] and "{обозначение}" in template:
        return base
    return safe_name(f"{base[:MAX_NAME - 10]} исп. {item.embodiment}")


def make_plan(items: Iterable[Item], selection: Mapping[str, Sequence[str]], folder: str | Path,
              template: str = DEFAULT_TEMPLATE, *, subfolders: bool = False,
              overwrite: bool = False,
              executions: Mapping[str, int | str] | None = None) -> list[Job]:
    """Что будет создано. `selection`: ключ детали (`str(item.path)`) -> выбранные форматы.

    `executions`: ключ детали -> номер исполнения или `ALL_EMBODIMENTS`; без записи деталь выгружается как
    сохранена. PDF чертежа один на деталь, от исполнения не зависит.
    Совпавшие имена получают « (2)», « (3)»; существующий файл помечается «skip», если перезапись не разрешена.
    Диск не меняется.
    """
    problem = check_template(template)
    if problem:
        raise ExportError(problem)
    out = Path(folder).expanduser()
    if not str(folder).strip() or not out.is_absolute():
        raise ExportError("Выберите папку для экспорта (полный путь)")
    if out.exists() and not out.is_dir():
        raise ExportError(f"Это файл, а не папка: {out}")
    jobs: list[Job] = []
    taken: set[str] = set()
    sources: set[str] = set()
    items = list(items)
    for item in items:
        sources.add(_key(item.path.resolve()))
        if item.drawing:
            sources.add(_key(item.drawing.resolve()))
    for item in items:
        chosen = selection.get(str(item.path)) or ()
        variants = _variants(item, (executions or {}).get(str(item.path)))
        for fmt in FORMATS:
            if fmt not in chosen or not item.available(fmt):
                continue
            for variant in ([item] if fmt == "pdf" else variants):
                base = _variant_name(variant, template)
                where = out / fmt.upper() if subfolders else out
                target, number = where / (base + SUFFIXES[fmt]), 1
                while _key(target) in taken:
                    number += 1
                    target = where / f"{base} ({number}){SUFFIXES[fmt]}"
                taken.add(_key(target))
                if _key(target.resolve()) in sources:
                    raise ExportError(f"Экспорт затронул бы исходный файл: {target}")
                status = "create"
                if target.exists():
                    status = "overwrite" if overwrite else "skip"
                jobs.append(Job(variant, fmt, target, status, renamed=number > 1))
    return jobs


# --- проверка результата -----------------------------------------------------------------------
def check_output(path: Path, fmt: str) -> None:
    """Файл действительно того формата, а не «родной» КОМПАС с чужим расширением. Иначе `ExportError`."""
    if not path.is_file():
        raise ExportError("КОМПАС не создал файл")
    size = path.stat().st_size
    if not size:
        raise ExportError("КОМПАС создал пустой файл")
    if size > MAX_FILE_MB * 1024 * 1024:
        raise ExportError(f"файл больше {MAX_FILE_MB} МБ")
    with open(path, "rb") as f:
        head = f.read(4096)
    if head.startswith(b"PK\x03\x04"):
        raise ExportError("получился файл КОМПАС с чужим расширением, а не " + fmt.upper())
    ok = True
    if fmt == "step":
        ok = head.lstrip().startswith(b"ISO-10303-21")
    elif fmt == "pdf":
        ok = head.startswith(b"%PDF")
    elif fmt == "stl":
        binary = size >= 84 and size == 84 + 50 * int.from_bytes(head[80:84], "little")
        ascii_ = head.lstrip().startswith(b"solid") and b"facet" in head
        ok = binary or ascii_
        if binary and size == 84:
            raise ExportError("в STL нет ни одного треугольника")
    elif fmt == "dxf":
        ok = head.startswith(b"AutoCAD Binary DXF") or b"SECTION" in head
    if not ok:
        raise ExportError(f"содержимое файла не похоже на {fmt.upper()}")


# --- выполнение ----------------------------------------------------------------------------------
@dataclass
class Report:
    saved: list[Job] = field(default_factory=list)
    skipped: list[Job] = field(default_factory=list)
    failed: list[tuple[Job, str]] = field(default_factory=list)
    cancelled: bool = False

    def lines(self) -> list[str]:
        head = f"Сохранено файлов: {len(self.saved)}"
        if self.skipped:
            head += f", пропущено (уже есть): {len(self.skipped)}"
        if self.failed:
            head += f", не получилось: {len(self.failed)}"
        if self.cancelled:
            head += ". Экспорт отменён, остальное не делалось"
        return [head + "."] + [f"{job.target.name}: {why}" for job, why in self.failed]


def run_jobs(jobs: Sequence[Job], exporter, session, *, on_step: Callable[[int, int, Job], None] | None = None,
             cancelled: Callable[[], bool] = lambda: False) -> Report:
    """Выполнить план: каждый файл делается во временной папке, проверяется и переносится сессией отката."""
    report = Report()
    todo = [j for j in jobs if j.status != "skip"]
    report.skipped = [j for j in jobs if j.status == "skip"]
    with tempfile.TemporaryDirectory(prefix="mkga-export-", ignore_cleanup_errors=True) as tmp:
        for number, job in enumerate(todo):
            if cancelled():
                report.cancelled = True
                break
            if on_step:
                on_step(number + 1, len(todo), job)
            staged = Path(tmp) / str(number) / f"result{SUFFIXES[job.fmt]}"
            staged.parent.mkdir()
            try:
                exporter.make(job.item, job.fmt, staged)
                check_output(staged, job.fmt)
                if job.status == "create" and job.target.exists():     # появился после предпросмотра
                    report.skipped.append(job)
                    continue
                session.write_bytes(job.target, staged.read_bytes())
                report.saved.append(job)
            except Exception as e:  # noqa: BLE001 - один файл не должен останавливать остальные
                report.failed.append((job, str(e) or type(e).__name__))
    return report
