"""Ищет способ скрыть много компонентов одной командой КОМПАС (M07) и раскладывает время одного нажатия.

    python tools/probe_visibility_command.py [число плит, по умолчанию 200] [--try ИМЯ_КОМАНДЫ ...]

На своей временной сборке (как `probe_visibility.py`) печатает: сколько занимают чтение сборки и скрытие с записью
`Hidden` и `Update()` по отдельности; команды КОМПАС из библиотеки типов со словами «скрыть/показать»; и для
подходящих команд: выделить всё лишнее, выполнить команду, сколько секунд и сколько компонентов стали скрытыми.
Команды выполняются только когда активна своя временная сборка; чужие документы не трогаются.

Результат на v25 (28.12.2026, 202 компонента): команды, скрывающей выделенные компоненты, нет; `ksCMHideInComp*` прячут
объекты внутри компонентов (ответ False, скрыто 0). Запись чтения и замеров: docs/tasks/M07-show-only-selected.md.
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probe_visibility import build_fixture  # noqa: E402
from probe_visibility_speed import each, no_redraw  # noqa: E402

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface  # noqa: E402
from mkga.core import visibility as V  # noqa: E402
from mkga.core.api5 import document_path  # noqa: E402
from mkga.core.typelib import CONSTANTS_TYPELIB, describe_interface, read_enums  # noqa: E402

LISTED = re.compile(r"hid|show|visib", re.IGNORECASE)
# Сами по себе выполняем только «скрыть выделенное/компонент»: остальные печатаем и пробуем по --try.
TRIED = re.compile(r"hide\w*(select|comp|part|object)|(select|comp|part)\w*hide", re.IGNORECASE)
SKIPPED = re.compile(r"incomp|all|show|axi|plane|sketch|point|curve|surface|thread|dim|layer", re.IGNORECASE)


def commands() -> dict[str, int]:
    found: dict[str, int] = {}
    for enum, members in read_enums(CONSTANTS_TYPELIB).items():
        if "command" in enum.lower():
            found.update(members)
    return found


def timed(label: str, fn):
    start = time.perf_counter()
    value = fn()
    print(f"{label}: {time.perf_counter() - start:.2f} с")
    return value


def hidden_count(doc) -> int:
    parts = doc.TopPart.Parts
    return sum(bool(parts.Part(i).Hidden) for i in range(int(parts.Count)))


def try_command(kompas, path: Path, name: str, command: int, quiet: bool) -> None:
    doc = kompas.app7.Documents.Open(str(path), True, False)
    try:
        parts = doc.TopPart.Parts
        raws = [parts.Part(i) for i in range(1, int(parts.Count))]
        manager = com_iface.get(doc, "IKompasDocument3D", "SelectionManager")
        manager.UnselectAll()
        timed("  выделение", lambda: [manager.Select(p) for p in raws])
        active = document_path(kompas.app7.ActiveDocument)
        if active is None or active.resolve() != path.resolve():
            print("  активен другой документ, команду не выполняю")
            return
        enabled = kompas.app7.IsKompasCommandEnable(command)

        def run():
            if not quiet:
                return kompas.app7.ExecuteKompasCommand(command, False)
            with no_redraw():
                return kompas.app7.ExecuteKompasCommand(command, False)

        answer = timed("  команда", run)
        print(f"  {name} ({command}){' без перерисовки' if quiet else ''}: доступна {enabled!r}, ответ {answer!r}, "
              f"скрыто {hidden_count(doc)} из {len(raws)}, Changed {doc.Changed!r}")
    except Exception as exc:  # noqa: BLE001 - проба печатает отказ и идёт дальше
        print(f"  {name}: ОШИБКА {type(exc).__name__}: {exc}")
    finally:
        doc.Close(0)


def main(argv: list[str]) -> int:
    ensure_utf8_output()
    from mkga.core.kompas import connect

    extra = []
    if "--try" in argv:
        at = argv.index("--try")
        argv, extra = argv[:at], argv[at + 1:]
    count = int(argv[0]) if argv else 200
    for line in describe_interface("IApplication"):
        if "KompasCommand" in line:
            print(line)
    known = commands()
    listed = {n: v for n, v in known.items() if LISTED.search(n)}
    print(f"команд всего {len(known)}, про скрыть/показать {len(listed)}:")
    for name, value in sorted(listed.items()):
        print(f"  {name} = {value}")
    chosen = [n for n in listed if TRIED.search(n) and not SKIPPED.search(n)] + extra

    kompas = connect()
    before = kompas.app7.Documents.Count
    folder = Path(tempfile.mkdtemp(prefix="mkga-probe-cmd-"))
    try:
        doc, path = build_fixture(kompas, folder, count)
        view = timed("чтение сборки целиком", lambda: V.read(kompas))
        timed("чтение для подсказки", lambda: V.read(kompas, light=True))
        timed("крепёж (с открытием файлов)", lambda: V.fasteners(kompas, view, {}))
        timed("снимок на диск", lambda: V.Snapshots(folder / "data").remember(view))
        doc.Close(0)
        doc = kompas.app7.Documents.Open(str(path), True, False)
        try:
            parts = doc.TopPart.Parts
            raws = [parts.Part(i) for i in range(1, int(parts.Count))]
            with no_redraw():
                print("по одному, без перерисовки:", timed("  всего", lambda: each(raws, doc)))
        finally:
            doc.Close(0)
        for name in chosen:
            if name not in known:
                print(f"{name}: такой команды нет")
                continue
            for quiet in (False, True):
                try_command(kompas, path, name, known[name], quiet)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        print("документов до и после:", before, kompas.app7.Documents.Count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
