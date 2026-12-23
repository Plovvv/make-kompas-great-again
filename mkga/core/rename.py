"""Переименование детали или сборки без потери ссылок (задача M01).

Порядок (так КОМПАС ни разу не увидит «файл не найден», то есть блокирующих окон нет):

1. Проверка имени и открытых документов (несохранённые правки: отказ, документ не трогаем).
2. Копия файла под новым именем (старый файл пока на месте).
3. В каждой сборке, где файл вставлен напрямую, КОМПАС открывает сборку скрыто, у компонента меняется `FileName`
   на новый файл, сборка сохраняется на то же место. Косвенные пользователи (сборка → подсборка → файл) не
   правятся: они ссылаются на подсборку, а не на файл.
4. Проверка: у каждой сборки тот же состав, положения, фиксация и масса, ссылка на новый файл.
5. Старый файл уходит в корзину.

Всё внутри одной сессии `safe_io`: при любой ошибке файлы возвращаются, документы, открытые мод-ом, закрываются без
сохранения. Сами `.a3d` в обход КОМПАС не пишутся (`docs/GITCAD_AUDIT.md`). Что API КОМПАС разрешает менять
`FileName` компонента, ещё не проверено живьём: см. `tools/probe_rename_api.py` и `docs/RENAME.md`.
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
    open_unchanged: list[Path] = field(default_factory=list)  # открыты без правок: закроем и откроем обратно
    open_changed: list[Path] = field(default_factory=list)    # несохранённые правки: не трогаем

    @property
    def ok(self) -> bool:
        return not self.problems and not self.open_changed

    def lines(self) -> list[str]:
        """Что изменится, для показа перед подтверждением."""
        out = [f"Файл: {self.src.name} → {self.dst.name}"]
        out += [f"Сменить ссылку в сборке: {p}" for p in self.direct]
        out += [f"Без правок (ссылка через подсборку): {p}" for p in self.indirect]
        out += [f"Будет закрыт и открыт обратно: {p.name}" for p in self.open_unchanged]
        out += [f"НЕЛЬЗЯ: несохранённые правки в {p.name}" for p in self.open_changed]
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


def plan_rename(src: str | Path, new_name: str, folder: str | Path, kompas=None) -> RenamePlan:
    """Что будет изменено. Ничего не пишет и не открывает."""
    source = Path(src)
    plan = RenamePlan(src=source, dst=target_path(source, new_name))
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
    if kompas is not None:
        touched = {_path_key(p) for p in (source, *plan.direct)}
        for doc in _open_documents(kompas):
            path = document_path(doc)
            if path is None or _path_key(path) not in touched:
                continue
            (plan.open_changed if _changed(doc) else plan.open_unchanged).append(path)
    return plan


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


def apply_rename(plan: RenamePlan, kompas, session, *, log: Callable[[str], None] = lambda text: None,
                 title: str | None = None, marking: str | None = None) -> RenameResult:
    """Выполнить переименование внутри `session` (`BackupStore.begin(...)`).

    Предпросмотр (`session.dry_run`): ничего не открывается и не пишется. При ошибке бросается `RenameError`;
    откат файлов делает выход из `with` сессии, открытые здесь документы закрываются без сохранения.
    """
    if not plan.ok:
        raise RenameError("; ".join([*plan.problems, *(f"несохранённые правки: {p.name}" for p in plan.open_changed)]))
    if session.dry_run:
        session.track(plan.dst)
        for assembly in plan.direct:
            session.track(assembly)
        return RenameResult(plan.src, plan.dst, list(plan.direct), [])
    was_open = [p for p in plan.open_unchanged]
    opened: list = []
    checks: list[str] = []
    try:
        for doc in _open_documents(kompas):
            path = document_path(doc)
            if path is not None and _path_key(path) in {_path_key(p) for p in plan.open_unchanged}:
                if _changed(doc):
                    raise RenameError(f"в {path.name} появились несохранённые правки, переименование отменено")
                _close(doc)
                log(f"закрыт без правок: {path.name}")
        session.write_bytes(plan.dst, plan.src.read_bytes())
        log(f"создан файл {plan.dst.name}")
        for assembly in plan.direct:
            doc = kompas.open_document(assembly, visible=False)
            opened.append(doc)
            top = doc.TopPart
            before = _snapshot(top)
            count = 0
            for i in range(top.Parts.Count):
                comp = top.Parts.Part(i)
                if _path_key(str(comp.FileName)) == _path_key(plan.src):
                    try:
                        comp.FileName = str(plan.dst)
                    except Exception as e:  # noqa: BLE001
                        raise RenameError(f"КОМПАС не дал сменить файл компонента в {assembly.name}: {e}") from e
                    if _path_key(str(comp.FileName)) != _path_key(plan.dst):
                        raise RenameError(f"в {assembly.name} ссылка не сменилась: {comp.FileName}")
                    count += 1
            if not count:
                raise RenameError(f"в {assembly.name} не нашлось компонента {plan.src.name}")
            with contextlib.suppress(Exception):
                top.RebuildModel(True)
            diffs = _same(before, _snapshot(top))
            if diffs:
                raise RenameError(f"{assembly.name}: " + "; ".join(diffs))
            kompas.save_as(session, doc, assembly)
            opened.remove(doc)
            _close(doc)
            checks.append(f"{assembly.name}: ссылок сменено {count}, состав и масса прежние")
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
        session.delete(plan.src)
        log(f"старый файл {plan.src.name} в корзине")
    except BaseException:
        for doc in opened:
            _close(doc, save=False)
        raise
    for path in was_open:
        target = plan.dst if _path_key(path) == _path_key(plan.src) else path
        with contextlib.suppress(Exception):
            kompas.open_document(target, visible=True)
    return RenameResult(plan.src, plan.dst, list(plan.direct), checks)


__all__ = ["RenameError", "RenamePlan", "RenameResult", "check_new_name", "plan_rename", "apply_rename",
           "target_path"]
