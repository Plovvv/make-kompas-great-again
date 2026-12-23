"""Автоматизации (A34): повторяемое задание как скрипт, который запускается без ИИ.

Агент один раз пишет маленький скрипт поверх `mkga.core`, человек сохраняет его, дальше он запускается из окна
«Мои автоматизации» на других файлах и папках. Автоматизация это папка `<MKGA>/automations/<id>/`:

    automation.json   имя, описание, категория, поля ввода (параметры)
    run.py            функция `run(ctx, params)`; файлы пользователя пишет только через `ctx.session(...)`

Правила безопасности (docs/PRINCIPLES.md): код проходит страж `mkga.guard` перед сохранением и перед каждым
запуском; сохранение и удаление автоматизации идут сессией отката; чужой скрипт (импорт из zip) показывается кодом
и результатом стража до первого запуска (`trusted` в манифесте не пишется из zip, его ставит только сохранение
человеком). Модуль не зависит от интерфейса и от КОМПАСа.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import sys
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import guard
from .core.safe_io import BackupStore

MANIFEST = "automation.json"
SCRIPT = "run.py"
MAX_CODE_BYTES = 200_000
MAX_PARAMS = 20
PARAM_TYPES = ("int", "float", "text", "bool", "choice", "folder", "file")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


class AutomationError(ValueError):
    """Автоматизация не принята или не может быть запущена (понятный текст по-русски)."""


def automations_dir() -> Path:
    """%APPDATA%\\MKGA\\automations (MKGA_HOME переопределяет корень)."""
    override = os.environ.get("MKGA_HOME")
    if override:
        return Path(override) / "automations"
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "MKGA" / "automations"


def make_id(name: str) -> str:
    """Короткий латинский идентификатор из имени («Чертежи в PDF» -> «cherteji-v-pdf»)."""
    text = "".join(_TRANSLIT.get(c, c) for c in name.lower())
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:48]
    return text or "automation"


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    type: str = "text"
    default: Any = None
    choices: tuple[str, ...] = ()
    help: str = ""

    def to_json(self) -> dict:
        data: dict[str, Any] = {"name": self.name, "label": self.label, "type": self.type}
        if self.default is not None:
            data["default"] = self.default
        if self.choices:
            data["choices"] = list(self.choices)
        if self.help:
            data["help"] = self.help
        return data


@dataclass
class Automation:
    id: str
    name: str
    description: str = ""
    category: str = "Прочее"
    params: list[Param] = field(default_factory=list)
    code: str = ""
    path: Path | None = None
    needs_kompas: bool = True
    version: int = 1

    def manifest(self) -> dict:
        return {
            "schema": 1, "id": self.id, "name": self.name, "description": self.description,
            "category": self.category, "needs_kompas": self.needs_kompas, "version": self.version,
            "params": [p.to_json() for p in self.params],
        }


# --- разбор и проверка --------------------------------------------------------------------------

def parse_params(raw: Any) -> list[Param]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AutomationError("params: ожидается список полей ввода")
    if len(raw) > MAX_PARAMS:
        raise AutomationError(f"params: не больше {MAX_PARAMS} полей")
    out: list[Param] = []
    seen: set[str] = set()
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise AutomationError(f"params[{i}]: ожидается объект")
        name = item.get("name")
        if not isinstance(name, str) or not name.isidentifier():
            raise AutomationError(f"params[{i}]: name должно быть именем переменной (латиница, цифры, _)")
        if name in seen:
            raise AutomationError(f"params[{i}]: имя «{name}» повторяется")
        seen.add(name)
        ptype = item.get("type", "text")
        if ptype not in PARAM_TYPES:
            raise AutomationError(f"params[{i}]: type «{ptype}» неизвестен, допустимо: {', '.join(PARAM_TYPES)}")
        choices = tuple(str(c) for c in item.get("choices") or ())
        if ptype == "choice" and not choices:
            raise AutomationError(f"params[{i}]: для choice нужен список choices")
        label = item.get("label") or name
        param = Param(name, str(label), ptype, item.get("default"), choices, str(item.get("help") or ""))
        if param.default is not None:
            coerce_value(param, param.default)          # значение по умолчанию тоже должно быть верным
        out.append(param)
    return out


def check_code(code: str) -> list[guard.Finding]:
    """Проверка кода: синтаксис, функция `run(ctx, params)`, страж. Нарушения стража в списке без allowed."""
    if not isinstance(code, str) or not code.strip():
        raise AutomationError("code: пустой скрипт")
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        raise AutomationError(f"code: скрипт больше {MAX_CODE_BYTES // 1000} КБ")
    try:
        tree = ast.parse(code, SCRIPT)
    except SyntaxError as e:
        raise AutomationError(f"code: синтаксическая ошибка в строке {e.lineno}: {e.msg}") from e
    runs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"]
    if not runs or len(runs[0].args.args) < 2:
        raise AutomationError("code: нужна функция run(ctx, params)")
    return guard.violations(guard.check_source(code, SCRIPT))


def build(name: str, code: str, *, description: str = "", category: str = "", params: Any = None,
          needs_kompas: bool = True, auto_id: str | None = None) -> Automation:
    """Собрать проверенную автоматизацию (на диск не пишет). Нарушение стража это отказ."""
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise AutomationError("name: нужно имя до 80 знаков")
    parsed = parse_params(params)
    bad = check_code(code)
    if bad:
        lines = "\n".join(f"  {f}" for f in bad[:8])
        raise AutomationError("Страж отклонил скрипт: запись файлов и запуск программ только через "
                              f"ctx.session.\n{lines}")
    aid = auto_id or make_id(name)
    if not _ID_RE.match(aid):
        raise AutomationError(f"id «{aid}» недопустим")
    return Automation(aid, name, str(description or ""), (category or "").strip() or "Прочее", parsed, code,
                      needs_kompas=bool(needs_kompas))


# --- значения полей ---------------------------------------------------------------------------

def coerce_value(param: Param, value: Any) -> Any:
    """Привести значение поля к типу; `AutomationError` с понятным текстом при ошибке."""
    t = param.type
    label = param.label
    try:
        if t == "int":
            if isinstance(value, bool):
                raise ValueError
            if isinstance(value, float) and value != int(value):
                raise ValueError
            return int(str(value).strip()) if isinstance(value, str) else int(value)
        if t == "float":
            if isinstance(value, bool):
                raise ValueError
            return float(str(value).strip().replace(",", ".")) if isinstance(value, str) else float(value)
    except (ValueError, TypeError):
        raise AutomationError(f"«{label}»: нужно число") from None
    if t == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "да")
        return bool(value)
    text = "" if value is None else str(value)
    if t == "choice" and text not in param.choices:
        raise AutomationError(f"«{label}»: выберите одно из {', '.join(param.choices)}")
    if t in ("folder", "file") and text and ".." in Path(text).parts:
        raise AutomationError(f"«{label}»: путь не должен содержать «..»")
    return text


def resolve_params(auto: Automation, values: dict | None) -> dict:
    """Значения для запуска: заданные, иначе по умолчанию; лишние ключи отвергаются."""
    values = dict(values or {})
    known = {p.name for p in auto.params}
    extra = sorted(set(values) - known)
    if extra:
        raise AutomationError(f"неизвестные поля: {', '.join(extra)}")
    out: dict[str, Any] = {}
    for p in auto.params:
        if p.name in values and values[p.name] not in (None, ""):
            out[p.name] = coerce_value(p, values[p.name])
        elif p.default is not None:
            out[p.name] = coerce_value(p, p.default)
        elif p.type == "bool":
            out[p.name] = False
        else:
            raise AutomationError(f"«{p.label}»: заполните поле")
    return out


# --- хранилище ---------------------------------------------------------------------------------

def _folder(root: Path, aid: str) -> Path:
    if not _ID_RE.match(aid):
        raise AutomationError(f"id «{aid}» недопустим")
    return root / aid


VERSIONS = "versions"


def _read_version(folder: Path) -> int:
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8-sig"))
        return max(1, int(data.get("version") or 1))
    except (OSError, ValueError, TypeError, AttributeError):
        return 1


def save(auto: Automation, store: BackupStore, *, root: Path | None = None, replace: bool = False) -> Path:
    """Записать автоматизацию одной сессией отката. Занятый id: `replace` или ошибка.

    Замена не стирает прежнюю версию: она уходит в `versions/<номер>/`, у новой номер на единицу больше
    (`restore_version` возвращает любую прежнюю тем же способом).
    """
    root = root or automations_dir()
    folder = _folder(root, auto.id)
    exists = (folder / MANIFEST).is_file()
    if folder.exists() and not replace:
        raise AutomationError(f"автоматизация «{auto.id}» уже есть; назовите иначе или замените")
    with store.begin("automations", f"Сохранить автоматизацию «{auto.name}»") as s:
        if exists:
            old_version = _read_version(folder)
            auto.version = old_version + 1
            keep = folder / VERSIONS / str(old_version)
            for name in (MANIFEST, SCRIPT):
                if (folder / name).is_file():
                    s.write_bytes(keep / name, (folder / name).read_bytes())
        s.write_text(folder / MANIFEST, json.dumps(auto.manifest(), ensure_ascii=False, indent=1) + "\n")
        s.write_text(folder / SCRIPT, auto.code)
    return folder


def list_versions(auto: Automation) -> list[int]:
    """Номера сохранённых прежних версий (по возрастанию); текущая в список не входит."""
    if auto.path is None or not (auto.path / VERSIONS).is_dir():
        return []
    return sorted(int(d.name) for d in (auto.path / VERSIONS).iterdir()
                  if d.name.isdigit() and (d / MANIFEST).is_file() and (d / SCRIPT).is_file())


def load_version(auto: Automation, number: int) -> Automation:
    """Прежняя версия как автоматизация (для показа и возврата); на диск не пишет."""
    if number not in list_versions(auto):
        raise AutomationError(f"у «{auto.name}» нет версии {number}")
    old = load(auto.path / VERSIONS / str(number))
    old.id, old.path = auto.id, auto.path
    old.version = number
    return old


def restore_version(auto: Automation, number: int, store: BackupStore, *, root: Path | None = None) -> Automation:
    """Вернуть прежнюю версию: её код становится новой версией (текущая тоже остаётся в `versions/`)."""
    old = load_version(auto, number)
    again = build(old.name, old.code, description=old.description, category=old.category,
                  params=[p.to_json() for p in old.params], needs_kompas=old.needs_kompas, auto_id=auto.id)
    save(again, store, root=root, replace=True)
    return again


def load(folder: Path) -> Automation:
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8-sig"))
        code = (folder / SCRIPT).read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        raise AutomationError(f"{folder.name}: не удалось прочитать ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise AutomationError(f"{folder.name}: в {MANIFEST} нет имени")
    return Automation(
        id=folder.name, name=data["name"], description=str(data.get("description") or ""),
        category=str(data.get("category") or "Прочее"), params=parse_params(data.get("params")),
        code=code, path=folder, needs_kompas=bool(data.get("needs_kompas", True)),
        version=max(1, int(data.get("version") or 1)) if str(data.get("version") or 1).isdigit() else 1,
    )


def list_all(root: Path | None = None, on_error: Callable[[str], None] | None = None) -> list[Automation]:
    root = root or automations_dir()
    out: list[Automation] = []
    if not root.is_dir():
        return out
    for folder in sorted(root.iterdir(), key=lambda p: p.name):
        if not (folder / MANIFEST).is_file():
            continue
        try:
            out.append(load(folder))
        except AutomationError as e:
            if on_error:
                on_error(str(e))
    return out


def search(items: list[Automation], text: str = "", category: str = "") -> list[Automation]:
    needle = text.strip().lower()
    return [a for a in items
            if (not category or a.category == category)
            and (not needle or needle in f"{a.name} {a.description} {a.category}".lower())]


def delete(auto: Automation, store: BackupStore) -> None:
    """Удалить автоматизацию (в корзину, с откатом сессии)."""
    if auto.path is None:
        raise AutomationError("автоматизация не сохранена")
    with store.begin("automations", f"Удалить автоматизацию «{auto.name}»") as s:
        for name in (MANIFEST, SCRIPT):
            if (auto.path / name).exists():
                s.delete(auto.path / name)
        for number in list_versions(auto):
            for name in (MANIFEST, SCRIPT):
                s.delete(auto.path / VERSIONS / str(number) / name)


# --- обмен: zip ----------------------------------------------------------------------------------

def export_zip(auto: Automation, target: Path, store: BackupStore) -> None:
    """Записать автоматизацию в zip (файл пользователя: сессия отката)."""
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST, json.dumps(auto.manifest(), ensure_ascii=False, indent=1))
        z.writestr(SCRIPT, auto.code)
    with store.begin("automations", f"Экспорт автоматизации «{auto.name}»") as s:
        s.write_bytes(target, buf.getvalue())


def read_zip(path: Path) -> Automation:
    """Прочитать автоматизацию из zip для ПОКАЗА (на диск ничего не пишет, код не исполняется).

    Принимает только два файла верхнего уровня; всё остальное и имена с «..» это отказ. Страж применяется
    так же, как при сохранении, поэтому нарушение видно до установки.
    """
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if names != {MANIFEST, SCRIPT}:
                raise AutomationError(f"в zip должны быть ровно {MANIFEST} и {SCRIPT}")
            for info in z.infolist():
                if info.file_size > MAX_CODE_BYTES:
                    raise AutomationError(f"{info.filename}: файл слишком большой")
            data = json.loads(z.read(MANIFEST).decode("utf-8-sig"))
            code = z.read(SCRIPT).decode("utf-8")
    except (zipfile.BadZipFile, OSError, ValueError) as e:
        raise AutomationError(f"не удалось прочитать zip: {e}") from e
    if not isinstance(data, dict):
        raise AutomationError("automation.json: ожидается объект")
    return build(str(data.get("name") or ""), code, description=data.get("description") or "",
                 category=data.get("category") or "", params=data.get("params"),
                 needs_kompas=data.get("needs_kompas", True), auto_id=str(data.get("id") or "") or None)


def unique_id(base: str, root: Path | None = None) -> str:
    root = root or automations_dir()
    aid, n = base, 2
    while (root / aid).exists():
        aid = f"{base}-{n}"
        n += 1
    return aid


# --- запуск ----------------------------------------------------------------------------------------

def run(auto: Automation, values: dict | None, ctx) -> Any:
    """Запустить автоматизацию с `ctx` (`mkga.runner.ModContext` или совместимый).

    Перед запуском код проверяется стражем ещё раз (файл мог измениться на диске). Скрипт получает
    `ctx` и словарь параметров; всё, что он пишет, должно идти через `ctx.session(...)`.
    """
    bad = check_code(auto.code)
    if bad:
        raise AutomationError("Страж отклонил скрипт при запуске: " + "; ".join(str(f) for f in bad[:3]))
    params = resolve_params(auto, values)
    name = f"mkga_automation_{auto.id.replace('-', '_')}_{uuid.uuid4().hex[:6]}"
    spec = importlib.util.spec_from_loader(name, loader=None)
    module = importlib.util.module_from_spec(spec)
    try:
        exec(compile(auto.code, str(auto.path / SCRIPT if auto.path else SCRIPT), "exec"), module.__dict__)  # noqa: S102
        func = module.__dict__["run"]
    finally:
        sys.modules.pop(name, None)
    return func(ctx, params)


def make_context(auto: Automation, *, log: Callable[[str], None] = print, store: BackupStore | None = None,
                 connect: Callable[[], Any] | None = None):
    """Контекст запуска для автоматизации: сессии идут от её имени (`automation:<id>`)."""
    from .runner import ModContext
    root = automations_dir()
    return ModContext(mod_dir=auto.path or root / auto.id, data_dir=root / ".data" / auto.id, log=log,
                      connect=connect, mod_id=f"automation-{auto.id}", backups=store)


# --- объединение --------------------------------------------------------------------------------

def merge_params(autos: list[Automation]) -> tuple[list[Param], list[dict[str, str]]]:
    """Поля общей формы и соответствие «поле шага -> поле формы» для каждого шага.

    Поле с тем же именем и тем же видом (тип и список выбора) у нескольких шагов становится одним полем формы:
    значение вводится один раз. Одинаковое имя с другим видом получает приставку `s<номер шага>_`.
    """
    merged: list[Param] = []
    maps: list[dict[str, str]] = []
    by_name: dict[str, Param] = {}
    for i, auto in enumerate(autos, 1):
        mapping: dict[str, str] = {}
        for p in auto.params:
            same = by_name.get(p.name)
            if same is None:
                by_name[p.name] = p
                merged.append(p)
                mapping[p.name] = p.name
            elif (same.type, same.choices) == (p.type, p.choices):
                mapping[p.name] = p.name
                if same.default is None and p.default is not None:      # общее поле берёт заданное значение
                    upd = Param(same.name, same.label, same.type, p.default, same.choices, same.help)
                    merged[merged.index(same)] = by_name[p.name] = upd
            else:
                alias = f"s{i}_{p.name}"
                merged.append(Param(alias, f"{p.label} (шаг {i})", p.type, p.default, p.choices, p.help))
                mapping[p.name] = alias
        maps.append(mapping)
    if len(merged) > MAX_PARAMS:
        raise AutomationError(f"в объединённой форме {len(merged)} полей, допустимо не больше {MAX_PARAMS}")
    return merged, maps


def _step_function(index: int, code: str) -> ast.FunctionDef:
    """Код шага как функция `_stepN()`, которая возвращает его `run` (имена шага не смешиваются с другими)."""
    tree = ast.parse(code, SCRIPT)
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            raise AutomationError(f"шаг {index}: «global» в коде мешает объединению, перепишите шаг без него")
    if any(isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in tree.body):
        tree.body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == "__future__")]
    func = ast.parse(f"def _step{index}():\n    pass\n").body[0]
    func.body = [*tree.body, ast.Return(ast.Name("run", ast.Load()))]
    return func


def merge(autos: list[Automation], name: str, *, description: str = "", category: str = "",
          auto_id: str | None = None) -> Automation:
    """Одна автоматизация из нескольких: шаги идут по порядку списка, общие поля вводятся один раз.

    Сбой любого шага откатывает записанное предыдущими шагами (`run_chain`). Код шагов копируется как есть,
    проверка стража идёт для объединённого кода, как при обычном сохранении.
    """
    if len(autos) < 2:
        raise AutomationError("для объединения нужно хотя бы две автоматизации")
    if len({a.id for a in autos}) != len(autos):
        raise AutomationError("одна и та же автоматизация указана дважды")
    params, maps = merge_params(autos)
    funcs = [_step_function(i, a.code) for i, a in enumerate(autos, 1)]
    steps = ",\n        ".join(f"({a.name!r}, _step{i}(), {maps[i - 1]!r})" for i, a in enumerate(autos, 1))
    tail = ast.parse(
        "from mkga.automations import run_chain\n\n\n"
        f"def run(ctx, params):\n    return run_chain(ctx, params, [\n        {steps},\n    ])\n")
    module = ast.Module(body=[tail.body[0], *funcs, tail.body[1]], type_ignores=[])
    code = ast.unparse(ast.fix_missing_locations(module)) + "\n"
    desc = description or "Шаги по порядку: " + "; ".join(f"{i}. {a.name}" for i, a in enumerate(autos, 1))
    return build(name, code, description=desc, category=category or autos[0].category,
                 params=[p.to_json() for p in params], needs_kompas=any(a.needs_kompas for a in autos),
                 auto_id=auto_id)


def run_chain(ctx, params: dict, steps: list[tuple]) -> Any:
    """Выполнить шаги объединённой автоматизации по порядку; при сбое откатить уже записанное.

    `steps`: список `(название, run, {поле шага: поле формы})`. Откат берёт сессии, которые открыли шаги
    от имени этого запуска, и откатывает их от новых к старым.
    """
    store = ctx.store()
    mine = getattr(ctx, "mod_id", None)
    before = {s.id for s in store.sessions()}
    results: list[Any] = []
    for number, (title, func, mapping) in enumerate(steps, 1):
        ctx.log(f"Шаг {number} из {len(steps)}: {title}")
        try:
            results.append(func(ctx, {local: params[merged] for local, merged in mapping.items()}))
        except Exception as e:  # noqa: BLE001 - любой сбой шага откатывает всю цепочку
            report = _rollback_since(store, before, mine)
            raise AutomationError(f"Шаг {number} «{title}» не выполнен: {type(e).__name__}: {e}. {report}") from e
    shown = [str(r) for r in results if r not in (None, "")]
    return "; ".join(shown) if shown else None


def _rollback_since(store: BackupStore, before: set[str], mod_id: str | None) -> str:
    done, conflicts = 0, []
    for info in store.sessions():                      # от новых к старым
        if info.id in before or info.status in ("undone", "rolled_back"):
            continue
        if mod_id is not None and info.mod_id != mod_id:
            continue
        try:
            report = store.undo(info.id)
        except Exception as e:  # noqa: BLE001
            conflicts.append(f"{info.title}: {e}")
            continue
        done += 1 if report.ok else 0
        conflicts += report.conflicts
    if conflicts:
        return f"Откат записанного неполный (файлы изменены после записи): {', '.join(conflicts[:3])}."
    return f"Записанное прежними шагами откачено ({done})." if done else "Прежние шаги ничего не записали."
