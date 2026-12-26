"""Проба «сохранить в формат старого КОМПАС» (M06) на живом КОМПАС v25.

    python tools/probe_old_version_api.py api     # только прочитать библиотеки типов (КОМПАС не нужен)
    python tools/probe_old_version_api.py         # то же и проба сохранения (нужен ЗАПУЩЕННЫЙ КОМПАС)

Скрипт строит СВОЙ образец во временной папке (плита в подпапке, штырь, подсборка, сборка, чертёж), копирует
его и пересохраняет КОПИИ в старый формат. Документы пользователя не открывает и не меняет. Главные вопросы:
какой вызов пишет старый формат, и на что после этого ссылаются сборка и чертёж. Для второго папка с
оригиналами временно переименовывается, а копия переносится в другое место и открывается оттуда.

За окнами КОМПАС следит отдельный поток: новое окно записывается в отчёт, а если оно не закрылось за 40 с,
ему посылается WM_CLOSE (это «Отмена», мышь и клавиатура не используются).

    python tools/probe_old_version_api.py check <папка пробы> api7_m1   # перенесённая копия, свежий КОМПАС
"""

from __future__ import annotations

import ctypes
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core.kompas import API5_TYPELIB, API7_TYPELIB, connect  # noqa: E402

WORDS = ("saveas", "savedocument", "previus", "previous", "version")


def step(name, action):
    print(f"\n=== {name} ===", flush=True)
    started = time.monotonic()
    try:
        result = action()
    except Exception as e:  # noqa: BLE001 - исследование: записать и идти дальше
        traceback.print_exc()
        print(f"ОШИБКА {type(e).__name__}: {e}", flush=True)
        return None
    print(f"ОК ({time.monotonic() - started:.1f} с)", flush=True)
    return result


def dump_typelib(title, guid):
    """Напечатать всё, что похоже на сохранение в другую версию. Вернуть перечисления."""
    import pythoncom

    lib = pythoncom.LoadRegTypeLib(guid, 1, 0, 0)
    enums = {}
    print(f"--- {title}")
    for i in range(lib.GetTypeInfoCount()):
        name = lib.GetDocumentation(i)[0]
        ti = lib.GetTypeInfo(i)
        attr = ti.GetTypeAttr()
        if attr.typekind == pythoncom.TKIND_ENUM:
            members = {}
            for j in range(attr.cVars):
                vd = ti.GetVarDesc(j)
                members[ti.GetNames(vd.memid)[0]] = vd.value
            if any(w in name.lower() for w in ("version", "previus", "save")) or any(
                    "previus" in m.lower() or "previous" in m.lower() for m in members):
                enums[name] = members
                print(f"enum {name}: {members}")
            continue
        interesting = "previus" in name.lower() or "previous" in name.lower()
        for j in range(attr.cFuncs):
            fd = ti.GetFuncDesc(j)
            names = ti.GetNames(fd.memid)
            low = names[0].lower()
            if interesting or "previus" in low or "saveas" in low or "savedocument" in low:
                print(f"{name}.{names[0]}({', '.join(names[1:])}) invkind={fd.invkind}")
    return enums


# --- окна КОМПАС ----------------------------------------------------------------------------------------
class Watcher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.seen: dict[int, tuple[float, str]] = {}
        self.base = set(self._windows())

    def _windows(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        found = {}

        def process_name(pid):
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return ""
            buf = ctypes.create_unicode_buffer(600)
            size = ctypes.c_ulong(600)
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            kernel32.CloseHandle(handle)
            return Path(buf.value).name.lower() if ok else ""

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if process_name(pid.value).startswith("kompas"):
                    cls = ctypes.create_unicode_buffer(128)
                    user32.GetClassNameW(hwnd, cls, 128)
                    texts = []

                    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                    def child(h, __):
                        t = ctypes.create_unicode_buffer(300)
                        user32.GetWindowTextW(h, t, 300)
                        if t.value and len(texts) < 12:
                            texts.append(t.value)
                        return True

                    title = ctypes.create_unicode_buffer(300)
                    user32.GetWindowTextW(hwnd, title, 300)
                    if cls.value == "#32770":
                        user32.EnumChildWindows(hwnd, child, 0)
                    found[int(hwnd or 0)] = f"{cls.value} | {title.value} | {texts}"
            return True

        user32.EnumWindows(each, 0)
        return found

    def run(self):
        while not self.stop.wait(0.3):
            now = time.monotonic()
            for hwnd, text in self._windows().items():
                if hwnd in self.base:
                    continue
                if hwnd not in self.seen:
                    self.seen[hwnd] = (now, text)
                    print(f"  [окно] {text}", flush=True)
                elif now - self.seen[hwnd][0] > 40 and "#32770" in text:
                    print(f"  [окно] не закрылось за 40 с, посылаю WM_CLOSE: {text}", flush=True)
                    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
                    self.seen[hwnd] = (now, text)


# --- разбор файлов ----------------------------------------------------------------------------------------
def describe_file(path: Path) -> None:
    if not path.is_file():
        print(f"  {path.name}: НЕТ ФАЙЛА")
        return
    head = path.read_bytes()[:8]
    print(f"  {path.name}: {path.stat().st_size} байт, начало {head!r}")
    if not zipfile.is_zipfile(path):
        return
    with zipfile.ZipFile(path) as zf:
        print("    записи:", ", ".join(zf.namelist()[:14]))
        refs = set()
        for entry in zf.namelist():
            data = zf.read(entry)
            if entry.lower() == "fileinfo":
                for enc in ("utf-16", "utf-8", "cp1251"):
                    try:
                        text = data.decode(enc)
                    except UnicodeError:
                        continue
                    if "=" in text:
                        print("    FileInfo:", " ; ".join(text.split())[:600])
                        break
            for enc in ("utf-16-le", "utf-16-be", "cp1251"):
                for offset in (0, 1):
                    text = data[offset:].decode(enc, errors="ignore")
                    refs.update(f"{entry}: {m}" for m in re.findall(r"[\w\\/:. -]{0,120}\.(?:m3d|a3d)\b", text))
        for ref in sorted(refs)[:30]:
            print("    ссылка", ref)


# --- образец и пересохранение ----------------------------------------------------------------------------
def build_sample(kompas, store, folder: Path) -> list[Path]:
    """Детали раньше сборок, сборки раньше чертежа."""
    import export_sample

    from mkga.core import drawing2d

    (folder / "parts").mkdir(parents=True)
    plate = export_sample._plate(kompas, store, folder / "parts")
    screw = export_sample._screw(kompas, store, folder)
    sub = export_sample._assembly(kompas, store, folder / "sub.a3d", "Узел", "МКГА.100", [(screw, 1)])
    top = export_sample._assembly(kompas, store, folder / "top.a3d", "Изделие", "МКГА.000",
                                  [(plate, 1), (screw, 2), (sub, 1)])
    drawing = folder / "plate.cdw"
    with drawing2d.build(kompas, plate, {"format": "A4"}) as (doc, _report):
        with store.begin("probe-old", "чертёж") as session:
            kompas.save_as(session, doc, drawing)
    return [plate, screw, sub, top, drawing]


def open_hidden(kompas, path: Path, read_only: bool = False):
    doc = kompas.app7.Documents.Open(str(path), False, read_only)
    if doc is None:
        raise RuntimeError(f"КОМПАС не открыл {path.name}")
    return doc


def components(doc) -> list[str]:
    parts = doc.TopPart.Parts
    out = []
    for i in range(int(parts.Count)):
        part = parts.Part(i)
        out.append(f"{part.Name} <- {part.FileName}")
    return out


def convert_api7(kompas, path: Path, target: Path, mode: int):
    from mkga.core import com_iface

    doc = open_hidden(kompas, path)
    try:
        result = com_iface.call(doc, "IKompasDocument1", "SaveAsEx", str(target), mode)
        print(f"    SaveAsEx({mode}) -> {result}; Path документа: {doc.PathName}")
    finally:
        doc.Close(0)


def convert_api5(kompas, path: Path, target: Path, mode: int):
    from mkga.core import api5

    api = api5.Api5()
    source = kompas.api5
    kobj = api.query(source, "KompasObject")
    if path.suffix.lower() == ".cdw":
        doc = api.query(api.call(kobj, "Document2D"), "ksDocument2D")
        if not api.call(doc, "ksOpenDocument", str(path), True):
            raise RuntimeError("ksOpenDocument вернул False")
        try:
            print("    ksSaveDocumentEx ->", api.call(doc, "ksSaveDocumentEx", str(target), mode))
        finally:
            api.call(doc, "ksCloseDocument")
    else:
        with api5._open_hidden(api, kobj, path) as doc:
            print("    SaveAsEx ->", api.call(doc, "SaveAsEx", str(target), mode))


def portability_check(kompas, src: Path, copy: Path, moved: Path, names: list[str]) -> None:
    """Открывает ли копия СВОИ файлы: оригиналы на время спрятаны, копия скопирована в другое место.

    Путь, напечатанный у компонента, должен вести в `moved`."""
    hidden = src.with_name(src.name + "_hidden")
    src.rename(hidden)
    try:
        shutil.copytree(copy, moved)       # саму copy КОМПАС может держать: переименовать нельзя
        for name in names:
            path = moved / name
            describe_file(path)
            if path.suffix.lower() == ".a3d" and path.is_file():
                doc = open_hidden(kompas, path, read_only=True)
                try:
                    for line in components(doc):
                        print(f"    компонент {line}")
                finally:
                    doc.Close(0)
    finally:
        hidden.rename(src)


def check(base: Path, label: str) -> int:
    """Отдельный запуск на СВЕЖЕМ КОМПАС: перенесённая копия без оригиналов (после пробы его надо перезапустить)."""
    from mkga.core import inspect3d
    from mkga.core.model3d import Part

    kompas = connect()
    docs = kompas.app7.Documents
    print("открыты до проверки:", [str(docs.Item(i).Name) for i in range(int(docs.Count))])
    src, copy = base / "src", base / f"copy_{label}"
    if label == "plain" and not copy.exists():        # сравнение: копия v25 без пересохранения
        shutil.copytree(src, copy)
    moved = Path(tempfile.mkdtemp(prefix="mkga-oldver-moved-")).resolve() / "set"
    shutil.copytree(copy, moved)
    hidden = [(d, d.with_name(d.name + "_hidden")) for d in (src, copy)]
    watcher = Watcher()
    watcher.start()
    try:
        for d, h in hidden:
            d.rename(h)
        for name in ("top.a3d", "sub.a3d", "parts/plate.m3d", "screw.m3d", "plate.cdw"):
            def one(name=name):
                path = moved / name
                if not path.is_file():                  # комплект в одной папке
                    path = moved / Path(name).name
                describe_file(path)
                if path.suffix == ".cdw":
                    doc = open_hidden(kompas, path, read_only=True)
                    try:
                        views = com_iface_views(doc)
                        print("    виды:", views)
                    finally:
                        doc.Close(0)
                    return
                if path.suffix == ".a3d":
                    doc = open_hidden(kompas, path, read_only=True)
                    try:
                        for line in components(doc):
                            found = Path(line.split(" <- ", 1)[1]).is_file()
                            print(f"    компонент {line} (файл есть: {found})")
                        print("    масса сборки, г:", Part(kompas, doc, owned=False).mass_g,
                              "(должно быть 104.93 у top, 3.55 у sub)")
                    finally:
                        doc.Close(0)
                    return
                print("    сводка:", json.dumps(inspect3d.summarize(kompas, path), ensure_ascii=False,
                                               default=str)[:1800])
            step(f"проверка {name}", one)
    finally:
        for d, h in hidden:
            if h.exists():
                h.rename(d)
        watcher.stop.set()
    time.sleep(0.5)
    print("новые окна:", [t for _, t in watcher.seen.values()] or "не было")
    print("открыты после проверки:", [str(docs.Item(i).Name) for i in range(int(docs.Count))])
    print("перенесённая копия:", moved)
    return 0


def com_iface_views(doc) -> list:
    """Виды чертежа и файл модели, на который ссылается ассоциативный вид."""
    from mkga.core import com_iface

    manager = com_iface.get(doc, "IKompasDocument2D", "ViewsAndLayersManager")
    views = manager.Views
    out = []
    for i in range(int(views.Count)):
        view = views.View(i)
        try:
            source = com_iface.get(view, "IAssociationView", "SourceFileName")
        except Exception as e:  # noqa: BLE001 - системный вид не ассоциативный
            source = f"нет ({type(e).__name__})"
        out.append(f"{view.Name}: {source}")
    return out


def probe_modes(base: Path | None) -> int:
    """Что пишет каждое значение версии: перечисления из библиотек констант и пробы на копии одной детали."""
    from mkga.core import typelib

    for title, guid in (("3D", typelib.CONSTANTS3D_TYPELIB), ("2D", typelib.CONSTANTS_TYPELIB)):
        def dump(guid=guid, title=title):
            for name, members in typelib.read_enums(guid).items():
                if ("ver" in name.lower() or "save" in name.lower() or
                        any("version" in m.lower() or "ver5" in m.lower() or "5_11" in m for m in members)):
                    print(f"  {title} enum {name}: {members}")
        step(f"перечисления {title}", dump)
    if base is None:                      # только библиотеки типов, КОМПАС не нужен
        return 0
    kompas = connect()
    out = Path(tempfile.mkdtemp(prefix="mkga-oldver-modes-")).resolve()
    watcher = Watcher()
    watcher.start()
    for mode in (-1, 19, 28, 29, 30):     # ksSaveDocumentVersionEnum: Prev, 16, 22, 23, 24
        def one(mode=mode):
            source = out / f"src_{mode}.m3d"
            shutil.copy2(base / "src" / "screw.m3d", source)
            target = out / f"mode_{mode}.m3d"
            convert_api7(kompas, source, target, mode)
            if target.is_file():
                with zipfile.ZipFile(target) as zf:
                    raw = zf.read("FileInfo")
                text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1251", errors="ignore")
                print("   ", [t for t in text.split() if "Version" in t])
            else:
                print("    файл не записан")
        step(f"версия {mode}", one)
    watcher.stop.set()
    print("новые окна:", [t for _, t in watcher.seen.values()] or "не было")
    print("файлы:", out)
    return 0


def flat(base: Path, mode: int) -> int:
    """Все файлы комплекта в ОДНОЙ папке, пересохранённые на месте (потом: check <папка> flat<версия>)."""
    kompas = connect()
    target = base / f"copy_flat{mode}"
    target.mkdir()
    names = ["parts/plate.m3d", "screw.m3d", "sub.a3d", "top.a3d", "plate.cdw"]
    for name in names:
        shutil.copy2(base / "src" / name, target / Path(name).name)
    watcher = Watcher()
    watcher.start()
    for name in names:
        path = target / Path(name).name
        step(f"flat: {path.name}", lambda path=path: convert_api7(kompas, path, path, mode))
    watcher.stop.set()
    print("новые окна:", [t for _, t in watcher.seen.values()] or "не было")
    return 0


def mod(base: Path) -> int:
    """Сам мод на живом КОМПАС: `oldversion.run` из base/src в base/copy_mod30 и copy_mod29."""
    from mkga.core import oldversion
    from mkga.core.oldversion_com import KompasBackend
    from mkga.core.safe_io import BackupStore

    kompas = connect()
    store = BackupStore(base / "backups", trash=lambda p: p.unlink())
    watcher = Watcher()
    watcher.start()
    for version, code in oldversion.VERSIONS.items():
        def one(version=version, code=code):
            plan = oldversion.collect(base / "src" / "top.a3d")
            print("    состав:", [p.name for p in plan.files])
            out = base / f"copy_mod{code}"
            if out.exists():
                shutil.rmtree(out)
            with store.begin("oldversion", f"проба v{version}") as session:
                report = oldversion.run(plan, out, version, KompasBackend(kompas), session,
                                        on_step=lambda n, total, name: print(f"    {n}/{total} {name}"))
            print("    замечания:", report.warnings or "нет")
            for path in sorted(out.iterdir()):
                describe_file(path)
        step(f"мод, версия v{version} ({code})", one)
    watcher.stop.set()
    print("новые окна:", [t for _, t in watcher.seen.values()] or "не было")
    docs = kompas.app7.Documents
    print("открыты после:", [str(docs.Item(i).Name) for i in range(int(docs.Count))])
    return 0


def main(argv: list[str]) -> int:
    ensure_utf8_output()
    if argv[:1] == ["check"]:
        return check(Path(argv[1]), argv[2])
    if argv[:1] == ["modes"]:
        return probe_modes(Path(argv[1]) if len(argv) > 1 else None)
    if argv[:1] == ["mod"]:
        return mod(Path(argv[1]))
    if argv[:1] == ["flat"]:
        return flat(Path(argv[1]), int(argv[2]))
    enums7 = step("библиотека типов API7", lambda: dump_typelib("API7", API7_TYPELIB)) or {}
    step("библиотека типов API5", lambda: dump_typelib("API5", API5_TYPELIB))
    if "api" in argv:
        return 0

    from mkga.core.safe_io import BackupStore

    kompas = connect()
    print("КОМПАС", kompas.version)
    docs = kompas.app7.Documents
    print("открыты до пробы:", [str(docs.Item(i).Name) for i in range(int(docs.Count))])

    base = Path(tempfile.mkdtemp(prefix="mkga-oldver-probe-")).resolve()
    print("папка пробы:", base)
    store = BackupStore(base / "backups", trash=lambda p: p.unlink())
    src = base / "src"
    watcher = Watcher()
    watcher.start()
    files = step("образец", lambda: build_sample(kompas, store, src))
    if files:
        names = [str(p.relative_to(src)) for p in files]
        for p in files:
            describe_file(p)

        modes = [-1]
        for name, members in enums7.items():
            if "version" in name.lower():
                modes = sorted({*members.values(), -1})
        print("проверяемые значения версии:", modes)

        for way, convert in (("api7", convert_api7), ("api5", convert_api5)):
            for mode in modes:
                if mode == 0:
                    continue

                def run(way=way, convert=convert, mode=mode):
                    label = f"{way}_{mode}".replace("-", "m")
                    copy = base / f"copy_{label}"
                    shutil.copytree(src, copy)        # байт в байт, имена и подпапки те же
                    for name in names:
                        def one(name=name):
                            before = (copy / name).read_bytes()
                            convert(kompas, copy / name, copy / name, mode)   # поверх КОПИИ
                            print(f"    {name}: изменён {before != (copy / name).read_bytes()}")
                        step(f"{label}: {name}", one)
                    portability_check(kompas, src, copy, base / f"moved_{label}", names)

                step(f"способ {way}, версия {mode}", run)

        def fresh_folder():
            # Без предварительной копии: оригинал открывается только для чтения и пишется в новую папку.
            out = base / "direct"
            (out / "parts").mkdir(parents=True)
            for name in names:
                step(f"direct: {name}", lambda name=name: convert_api7(kompas, src / name, out / name, modes[-1]
                                                                       if modes[-1] != 0 else -1))
            for name in names:
                describe_file(out / name)

        step("сохранение из оригинала в новую папку", fresh_folder)

    watcher.stop.set()
    time.sleep(0.5)
    print("\nновые окна за пробу:", [t for _, t in watcher.seen.values()] or "не было")
    docs = kompas.app7.Documents
    print("открыты после пробы:", [str(docs.Item(i).Name) for i in range(int(docs.Count))])
    print("папка пробы:", base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
