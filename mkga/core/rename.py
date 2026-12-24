"""Переименование детали или сборки (задача M01).

Живые пробы на КОМПАС v25 (`docs/RENAME.md`): ссылку существующего компонента программно сменить нельзя (API7, API5,
правка `.a3d` не помогли), а ведение штатного окна «Не прочитан файл компонента» через UI Automation сработало лишь
в одном запуске из пяти, проверить результат не удалось. Поэтому по умолчанию (`relink=False`):

1. Проверка имени, поиск сборок папки, где файл вставлен (список и предупреждение показываются ДО переименования).
2. Копия файла под новым именем, старый в корзину (сессия `safe_io`, откат одним действием). Сборки не меняются:
   при следующем открытии КОМПАС сам спросит файл, пользователь нажимает «Для всех» и «Заменить...».

Режим `relink=True` (заготовка, в моде не включён): сборки проводятся через окно замены `opener(сборка, файл)`, с
проверкой состава, положений, сопряжений и массы, сохранением и повторным открытием; для него в КОМПАС не должно быть
открытых документов.

Правка `.a3d` в обход КОМПАС запрещена (`docs/GITCAD_AUDIT.md`).
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from mkga.core.api5 import document_path
from mkga.core.kompas import KompasError
from mkga.core.refs_scan import ScanResult, _path_key, find_users

SUPPORTED = (".m3d", ".a3d")
FORBIDDEN_CHARS = '<>:"/\\|?*'
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
MAX_PATH = 259
MASS_TOLERANCE = 1e-9


class RenameError(KompasError):
    """Переименование не выполнено; файлы пользователя не изменены (или возвращены откатом)."""


@dataclass
class RenamePlan:
    src: Path
    dst: Path
    problems: list[str] = field(default_factory=list)         # с ними выполнять нельзя
    warnings: list[str] = field(default_factory=list)
    direct: list[Path] = field(default_factory=list)          # сборки, где ссылку надо сменить
    indirect: list[Path] = field(default_factory=list)        # через подсборку: правки не нужны
    scan_errors: list[tuple[Path, str]] = field(default_factory=list)
    open_docs: list[Path] = field(default_factory=list)       # открытые в КОМПАС документы: с ними не работаем
    open_changed: list[Path] = field(default_factory=list)    # из них с несохранёнными правками (мод их не трогает)
    relink: bool = False                                      # True: ссылки меняет мод через окно замены (не включено в моде)

    @property
    def ok(self) -> bool:
        return not self.problems and not self.open_docs

    def lines(self) -> list[str]:
        """Что изменится, для показа перед подтверждением."""
        out = [f"Файл: {self.src.name} → {self.dst.name}"]
        if self.relink:
            out += [f"Сменить ссылку в сборке: {p}" for p in self.direct]
        else:
            out += [f"Ссылка в сборке потеряется, КОМПАС спросит файл при открытии: {p}" for p in self.direct]
        out += [f"Без правок (ссылка через подсборку): {p}" for p in self.indirect]
        out += [f"НЕЛЬЗЯ: в КОМПАС открыт документ {p.name}"
                + (" (несохранённые правки, мод его не трогает)" if p in self.open_changed else "; закройте его")
                for p in self.open_docs]
        out += [f"НЕЛЬЗЯ: {text}" for text in self.problems]
        out += [f"Внимание: {text}" for text in self.warnings]
        return out


@dataclass
class RenameResult:
    src: Path
    dst: Path
    repointed: list[Path]
    checks: list[str]


def check_new_name(src: Path, new_name: str) -> list[str]:
    """Проблемы нового имени (пусто: годится). Расширение берётся от старого файла, если его нет в новом имени."""
    problems: list[str] = []
    name = new_name.strip()
    if not name:
        return ["имя пустое"]
    bad = sorted({ch for ch in name if ch in FORBIDDEN_CHARS or ord(ch) < 32})
    if bad:
        problems.append("в имени нельзя символы: " + " ".join(repr(c)[1:-1] for c in bad))
    if name.endswith((" ", ".")):
        problems.append("имя не может оканчиваться пробелом или точкой")
    stem = name.rsplit(".", 1)[0] if "." in name else name
    if stem.lower() in RESERVED:
        problems.append(f"«{stem}» зарезервированное имя Windows")
    if "." in name and not name.lower().endswith(src.suffix.lower()):
        problems.append(f"расширение должно остаться {src.suffix}")
    return problems


def target_path(src: Path, new_name: str) -> Path:
    name = new_name.strip()
    if not name.lower().endswith(src.suffix.lower()):
        name += src.suffix
    try:
        return src.with_name(name)
    except ValueError:        # Windows: недопустимое имя; причину назовёт check_new_name
        return src


def _open_documents(kompas) -> list:
    docs = []
    with contextlib.suppress(Exception):
        count = kompas.app7.Documents.Count
        for i in range(count):
            docs.append(kompas.app7.Documents.Item(i))
    return docs


def _changed(doc) -> bool:
    try:
        return bool(doc.Changed)
    except Exception:  # noqa: BLE001 - не смогли узнать: считаем, что правки есть
        return True


def plan_rename(src: str | Path, new_name: str, folder: str | Path, kompas=None, *, relink: bool = False) -> RenamePlan:
    """Что будет изменено. Ничего не пишет и не открывает."""
    source = Path(src)
    plan = RenamePlan(src=source, dst=target_path(source, new_name), relink=relink)
    if source.suffix.lower() not in SUPPORTED:
        plan.problems.append("переименовываются только детали .m3d и сборки .a3d")
    if not source.is_file():
        plan.problems.append(f"файл не найден: {source}")
    plan.problems += check_new_name(source, new_name)
    if _path_key(plan.dst) == _path_key(source):
        plan.problems.append("новое имя совпадает со старым")
    elif len(str(plan.dst)) > MAX_PATH:
        plan.problems.append(f"путь длиннее {MAX_PATH} символов")
    else:
        try:
            exists = plan.dst.exists()
        except OSError:
            exists = False
        if exists:
            plan.problems.append(f"файл с таким именем уже есть: {plan.dst.name}")
    if plan.problems:
        return plan
    scan: ScanResult = find_users(source, folder)
    plan.scan_errors = list(scan.errors)
    for hit in scan.hits:
        (plan.direct if hit.direct else plan.indirect).append(hit.assembly)
    plan.warnings.append("сборки вне папки поиска не видны: ссылки в них придётся указать вручную")
    for path, reason in scan.errors:
        plan.warnings.append(f"сборка не прочитана ({path.name}): {reason}")
    if not relink and plan.direct:
        plan.warnings.append(
            "КОМПАС не позволяет менять ссылку компонента из программы (проверено на v25), поэтому ссылки в перечисленных "
            "сборках после переименования потеряются: при следующем открытии сборки КОМПАС покажет окно «Не прочитан файл "
            "компонента». Нажмите «Для всех» и «Заменить...», укажите новый файл и сохраните сборку. До этого сборки "
            "будут открываться без детали.")
    if relink:
        for assembly in plan.direct:
            for raw in _missing_refs(assembly, source):
                plan.problems.append(f"в сборке {assembly.name} уже есть потерянная деталь {raw}: окно замены коснулось бы и её")
    if kompas is not None:
        for doc in _open_documents(kompas):
            path = document_path(doc) or Path("(без имени)")
            if not relink and _path_key(path) != _path_key(source):
                continue                       # файлы сборок мы не трогаем: их открытость не мешает
            plan.open_docs.append(path)
            if _changed(doc):
                plan.open_changed.append(path)
    return plan


def _missing_refs(assembly: Path, src: Path) -> list[str]:
    """Ссылки сборки на несуществующие файлы, кроме переименовываемого (их быть не должно)."""
    from mkga.vcs.refs import read_assembly_refs, resolve_ref
    missing = []
    try:
        refs = read_assembly_refs(assembly)
    except Exception:  # noqa: BLE001 - нечитаемую сборку уже назвал поиск
        return missing
    for raw in refs:
        local, _text = resolve_ref(assembly, raw)
        if local is None or _path_key(local) == _path_key(src):
            continue
        if not Path(local).exists():
            missing.append(raw)
    return missing


def _snapshot(top) -> dict:
    """Состав и положение компонентов сборки для сверки до и после."""
    items = []
    for i in range(top.Parts.Count):
        comp = top.Parts.Part(i)
        origin = None
        with contextlib.suppress(Exception):
            from mkga.core.assembly import _origin
            origin = tuple(round(v, 6) for v in _origin(comp))
        item = {"name": str(getattr(comp, "Name", "")), "origin": origin}
        with contextlib.suppress(Exception):
            item["fixed"] = bool(comp.Fixed)
        items.append(item)
    mass = None
    with contextlib.suppress(Exception):
        mass = float(top.Mass)
    mates = None
    with contextlib.suppress(Exception):
        mates = int(top.MateConstraints.Count)
    return {"items": items, "mass": mass, "mates": mates}


def _same(before: dict, after: dict) -> list[str]:
    diffs = []
    if before["items"] != after["items"]:
        diffs.append("состав, положения или фиксация компонентов изменились")
    if before["mates"] != after["mates"]:
        diffs.append(f"число сопряжений {before['mates']} → {after['mates']}")
    b, a = before["mass"], after["mass"]
    if b is not None and a is not None and abs(a - b) > MASS_TOLERANCE * max(1.0, abs(b)):
        diffs.append(f"масса {b} → {a}")
    return diffs


def _close(doc, save: bool = False) -> None:
    with contextlib.suppress(Exception):
        doc.Close(1 if save else 0)


Opener = Callable[[Path, Path], object]


def apply_rename(plan: RenamePlan, kompas, session, *, opener: Opener | None = None,
                 log: Callable[[str], None] = lambda text: None,
                 title: str | None = None, marking: str | None = None) -> RenameResult:
    """Выполнить переименование внутри `session` (`BackupStore.begin(...)`).

    `opener(сборка, новый_файл)` открывает сборку и проводит через окно замены, возвращает открытый документ КОМПАС
    (в моде это `mkga_rename.dialog.DialogOpener`). Предпросмотр (`session.dry_run`): ничего не открывается и не
    пишется. При ошибке бросается `RenameError`; откат файлов делает выход из `with` сессии, открытые здесь документы
    закрываются без сохранения.
    """
    if not plan.ok:
        raise RenameError("; ".join([*plan.problems, *(f"в КОМПАС открыт {p.name}" for p in plan.open_docs)]))
    if session.dry_run:
        session.track(plan.dst)
        session.delete(plan.src)
        if plan.relink:
            for assembly in plan.direct:
                session.track(assembly)
        return RenameResult(plan.src, plan.dst, list(plan.direct), [])
    if not plan.relink:
        session.write_bytes(plan.dst, plan.src.read_bytes())
        log(f"создан файл {plan.dst.name}")
        if title is not None or marking is not None:
            log("название и обозначение при простом переименовании не меняются")
        session.delete(plan.src)
        log(f"старый файл {plan.src.name} в корзине")
        return RenameResult(plan.src, plan.dst, [], [])
    if opener is None:
        raise RenameError("не задан способ замены ссылки (opener)")
    opened: list = []
    checks: list[str] = []
    states: dict[Path, dict] = {}
    try:
        for assembly in plan.direct:                                  # состояние «до», пока старый файл на месте
            doc = kompas.open_document(assembly, visible=False)
            try:
                top = doc.TopPart
                states[assembly] = {"snap": _snapshot(top), "refs": _count_refs(top, plan.src)}
            finally:
                _close(doc)
            if not states[assembly]["refs"]:
                raise RenameError(f"в {assembly.name} не нашлось компонента {plan.src.name}")
        session.write_bytes(plan.dst, plan.src.read_bytes())
        log(f"создан файл {plan.dst.name}")
        session.delete(plan.src)
        log(f"старый файл {plan.src.name} в корзине")
        for assembly in plan.direct:
            doc = opener(assembly, plan.dst)
            opened.append(doc)
            top = doc.TopPart
            got = _count_refs(top, plan.dst)
            if got != states[assembly]["refs"]:
                raise RenameError(f"в {assembly.name} ссылка сменена у {got} из {states[assembly]['refs']} компонентов")
            diffs = _same(states[assembly]["snap"], _snapshot(top))
            if diffs:
                raise RenameError(f"{assembly.name}: " + "; ".join(diffs))
            kompas.save_as(session, doc, assembly)
            opened.remove(doc)
            _close(doc)
            check = kompas.open_document(assembly, visible=False)
            try:
                again = _count_refs(check.TopPart, plan.dst)
            finally:
                _close(check)
            if again != states[assembly]["refs"]:
                raise RenameError(f"{assembly.name}: после сохранения и повторного открытия ссылка новая у {again} компонентов")
            checks.append(f"{assembly.name}: ссылок сменено {again}, состав, положения, сопряжения и масса прежние")
            log(checks[-1])
        if title is not None or marking is not None:
            doc = kompas.open_document(plan.dst, visible=False)
            opened.append(doc)
            if title is not None:
                doc.TopPart.Name = title
            if marking is not None:
                doc.TopPart.Marking = marking
            with contextlib.suppress(Exception):
                doc.TopPart.Update()
            kompas.save_as(session, doc, plan.dst)
            opened.remove(doc)
            _close(doc)
    except BaseException:
        for doc in opened:
            _close(doc, save=False)
        raise
    return RenameResult(plan.src, plan.dst, list(plan.direct), checks)


def _count_refs(top, path: Path) -> int:
    """Сколько компонентов верхнего уровня сборки ссылаются на файл `path`."""
    return sum(1 for i in range(top.Parts.Count) if _path_key(str(top.Parts.Part(i).FileName)) == _path_key(path))


__all__ = ["RenameError", "RenamePlan", "RenameResult", "check_new_name", "plan_rename", "apply_rename",
           "target_path"]
