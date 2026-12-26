"""Копия комплекта в формате старшего КОМПАС (M06).

Как это устроено (проверено на живом КОМПАС v25, `tools/probe_old_version_api.py`):

- всё копируется в ОДНУ новую папку и пересохраняется там на месте (`IKompasDocument1.SaveAsEx`). Если файлы
  оставить в подпапках, ссылки пересохранённых сборок и чертежей остаются привязаны к месту записи и ломаются
  после переноса; в одной папке КОМПАС находит соседей по имени;
- оригиналы только копируются: открываются и пересохраняются лишь копии;
- на компьютере отправителя КОМПАС может брать деталь из подпапки оригиналов (ссылка на старое место); там, где
  оригиналов нет, он находит одноимённый файл рядом со сборкой (проверено);
- открытие результата в самом старом КОМПАС здесь не проверяется (на машине разработки был только v25).

Всё, что пишет файлы, идёт через сессию отката: при любой неудаче созданное убирается.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from ..vcs.refs import RefFormatError, read_assembly_refs, resolve_ref
from .kompas import KompasError

MODEL_SUFFIXES = (".m3d", ".a3d")
DRAWING_SUFFIXES = (".cdw", ".spw")
SUFFIXES = MODEL_SUFFIXES + DRAWING_SUFFIXES

#: Подпись в окне -> значение `ksSaveDocumentVersionEnum` (из библиотеки типов КОМПАС v25).
VERSIONS = {"24": 30, "23": 29}
#: В какую версию можно сохранять из какой (старшая цифра версии запущенного КОМПАС). Только проверенное.
SOURCE_VERSIONS = (25,)

_META_PATH = re.compile(r'[^"<>\x00-\x1f]+\.(?:m3d|a3d)', re.IGNORECASE)


class OldVersionError(KompasError):
    """Копию сделать нельзя или не получилось; текст объясняет человеку, что делать."""


def _key(path: Path | str) -> str:
    return str(path).casefold()


def version_label(version: str) -> str:
    return f"КОМПАС-3D v{version}"


# --- состав комплекта ------------------------------------------------------------------------------------
def drawing_refs(path: Path) -> list[str]:
    """Модели, на которые ссылается чертёж или спецификация (из `MetaProductInfo` и `Sources`)."""
    refs: list[str] = []
    try:
        with zipfile.ZipFile(path) as zf:
            names = {n.lower(): n for n in zf.namelist()}
            for entry in ("metaproductinfo", "sources"):
                if entry not in names:
                    continue
                raw = zf.read(names[entry])
                for enc in ("utf-16-be", "utf-16-le", "utf-8"):
                    text = raw.decode(enc, errors="ignore")
                    refs += [m.strip() for m in re.findall(r"""(?:value=["']|>)""" + f"({_META_PATH.pattern})",
                                                           text, re.IGNORECASE)]
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        raise OldVersionError(f"не прочитан файл {path.name}: {e}") from None
    return list(dict.fromkeys(refs))


def file_refs(path: Path) -> list[str]:
    """Пути, которые записаны в файле как ссылки на другие файлы."""
    if not zipfile.is_zipfile(path):
        raise OldVersionError(f"{path.name}: формат файла не распознан (нужен файл КОМПАС v25)")
    suffix = path.suffix.lower()
    if suffix in DRAWING_SUFFIXES:
        return drawing_refs(path)
    try:
        return read_assembly_refs(path)
    except RefFormatError as e:
        with zipfile.ZipFile(path) as zf:
            has_sources = any(n.lower() == "sources" for n in zf.namelist())
        if suffix == ".m3d" or not has_sources or "не найдено ни одного пути" in str(e):
            return []                       # деталь без ссылок на другие файлы или пустая сборка
        raise OldVersionError(f"{path.name}: {e}") from None


@dataclass
class Plan:
    top: Path
    files: list[Path] = field(default_factory=list)        # в порядке пересохранения
    missing: list[str] = field(default_factory=list)       # «кто: на что ссылается»

    def drawings(self) -> list[Path]:
        return [p for p in self.files if p.suffix.lower() in DRAWING_SUFFIXES]

    def check(self) -> None:
        """Что мешает сделать копию."""
        if self.missing:
            raise OldVersionError("Не найдены файлы, на которые есть ссылки. Откройте комплект в КОМПАС, "
                                  "исправьте ссылки, сохраните и повторите:\n" + "\n".join(self.missing))
        seen: dict[str, Path] = {}
        for path in self.files:
            other = seen.setdefault(path.name.casefold(), path)
            if other != path:
                raise OldVersionError(f"Два разных файла называются {path.name} ({other.parent} и {path.parent}). "
                                      "Копия складывается в одну папку: переименуйте один из них.")


def collect(start: str | Path) -> Plan:
    """Комплект: выбранный файл, всё, на что он ссылается, и чертежи из тех же папок об этих моделях."""
    top = Path(start).expanduser()
    if top.suffix.lower() not in SUFFIXES:
        raise OldVersionError("Выберите сборку (.a3d), деталь (.m3d), чертёж (.cdw) или спецификацию (.spw)")
    if not top.is_file():
        raise OldVersionError(f"Файл не найден: {top}")
    top = top.resolve()
    plan = Plan(top)
    order: list[Path] = []            # сначала то, на что ссылаются
    seen: set[str] = set()

    def visit(path: Path) -> None:
        if _key(path) in seen:
            return
        seen.add(_key(path))
        for raw in file_refs(path):
            local, text = resolve_ref(path, raw)
            if local is not None and local.suffix.lower() not in SUFFIXES:
                continue
            if local is None or not local.is_file():
                # Запасной путь, как у самого КОМПАС: файл с тем же именем рядом.
                near = path.parent / Path(text.replace("\\", "/")).name
                if not near.is_file():
                    plan.missing.append(f"{path.name}: {raw}")
                    continue
                local = near
            visit(local.resolve())
        order.append(path)

    visit(top)
    models = {_key(p) for p in order if p.suffix.lower() in MODEL_SUFFIXES}
    names = {p.name.casefold() for p in order}
    for folder in sorted({p.parent for p in order}):
        for drawing in sorted(folder.iterdir()):
            if drawing.suffix.lower() not in DRAWING_SUFFIXES or not drawing.is_file() or _key(drawing) in seen:
                continue
            try:
                refs = drawing_refs(drawing)
            except OldVersionError:
                continue                                    # чужой нечитаемый чертёж не мешает
            for raw in refs:
                local, _text = resolve_ref(drawing, raw)
                if local is not None and local.is_file() and _key(local.resolve()) in models \
                        and local.name.casefold() in names:
                    seen.add(_key(drawing))
                    order.append(drawing)
                    break
    plan.files = [p for p in order if p.suffix.lower() in MODEL_SUFFIXES] \
        + [p for p in order if p.suffix.lower() in DRAWING_SUFFIXES]
    return plan


def default_folder(plan: Plan, version: str) -> Path:
    return plan.top.parent / f"{plan.top.stem} для v{version}"


def check_folder(plan: Plan, folder: str | Path) -> Path:
    out = Path(folder).expanduser()
    if not str(folder).strip() or not out.is_absolute():
        raise OldVersionError("Укажите папку для копии (полный путь)")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise OldVersionError(f"Папка должна быть новой или пустой: {out}")
    if any(out.resolve() == p.parent for p in plan.files):
        raise OldVersionError("Копию нельзя класть в папку с оригиналами: выберите новую папку")
    return out.resolve()


# --- выполнение ------------------------------------------------------------------------------------------
class Backend(Protocol):
    """Что нужно от КОМПАС (настоящий: `oldversion_com.KompasBackend`)."""

    def open_names(self) -> list[str]:
        """Имена файлов открытых сейчас документов."""

    def convert(self, path: Path, code: int) -> dict:
        """Пересохранить КОПИЮ на месте. Вернуть сведения до и после: mass_g, features (или None)."""

    def missing_links(self, path: Path) -> list[str]:
        """Для сборки: компоненты пересохранённого файла, одноимённой копии которых в его папке нет."""


@dataclass
class Result:
    name: str
    notes: list[str] = field(default_factory=list)


@dataclass
class Report:
    folder: Path
    version: str
    files: list[Result] = field(default_factory=list)

    @property
    def warnings(self) -> list[str]:
        return [f"{r.name}: {note}" for r in self.files for note in r.notes]


def _format_of(path: Path) -> str:
    """`AppFullVersion` из `FileInfo`: в какой версии записан файл."""
    try:
        with zipfile.ZipFile(path) as zf:
            raw = zf.read("FileInfo")
    except (OSError, KeyError, zipfile.BadZipFile):
        return ""
    for enc in ("utf-16", "utf-8", "cp1251"):
        text = raw.decode(enc, errors="ignore")
        found = re.search(r"AppFullVersion=([\d.]+)", text)
        if found:
            return found.group(1)
    return ""


def _compare(info: dict) -> list[str]:
    notes = []
    before, after = info.get("before") or {}, info.get("after") or {}
    mass0, mass1 = before.get("mass_g"), after.get("mass_g")
    if mass0 is not None and mass1 is not None and abs(mass0 - mass1) > max(abs(mass0) * 1e-3, 0.01):
        notes.append(f"масса изменилась: было {mass0:.2f} г, стало {mass1:.2f} г")
    n0, n1 = before.get("features"), after.get("features")
    if n0 is not None and n1 is not None and n1 != n0:
        notes.append(f"дерево построения изменилось: было операций {n0}, стало {n1}")
    return notes


def run(plan: Plan, folder: str | Path, version: str, backend: Backend, session, *,
        on_step: Callable[[int, int, str], None] | None = None,
        cancelled: Callable[[], bool] = lambda: False) -> Report:
    """Сделать копию комплекта в `folder` в формате версии `version`. Всё или ничего."""
    if version not in VERSIONS:
        raise OldVersionError(f"Сохранение в версию {version} не поддерживается")
    plan.check()
    out = check_folder(plan, folder)
    opened = {n.casefold() for n in backend.open_names()}
    busy = sorted(p.name for p in plan.files if p.name.casefold() in opened)
    if busy:
        raise OldVersionError("Закройте в КОМПАС эти документы и повторите: " + ", ".join(busy))
    report = Report(out, version)
    if session.dry_run:
        report.files = [Result(p.name) for p in plan.files]
        return report
    out.mkdir(parents=True, exist_ok=True)
    targets = []
    for source in plan.files:
        target = out / source.name
        session.track(target)
        shutil.copy2(source, target)
        targets.append((source, target))
    for number, (source, target) in enumerate(targets, start=1):
        if cancelled():
            raise OldVersionError("Отменено: копия не сделана, созданные файлы убраны")
        if on_step:
            on_step(number, len(targets), target.name)
        try:
            info = backend.convert(target, VERSIONS[version])
        except KompasError as e:
            raise OldVersionError(f"{target.name}: не сохранено в старый формат. {e}") from e
        written, original = _format_of(target), _format_of(source)
        if not written or written == original:
            raise OldVersionError(f"{target.name}: КОМПАС не записал файл в старом формате")
        report.files.append(Result(target.name, _compare(info)))
    for backup in out.glob("*.bak"):          # КОМПАС делает их при пересохранении чертежей; папка была пустой
        backup.unlink()
    for result, (_source, target) in zip(report.files, targets):
        if target.suffix.lower() == ".a3d":
            for name in backend.missing_links(target):
                result.notes.append(f"компонент берётся не из копии: {name}")
    return report
