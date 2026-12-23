"""Проба двух запасных способов сменить ссылку на файл в сборке (M01). НЕ ВЫПОЛНЯЛАСЬ в КОМПАС: написана 23.12.2026.

Контекст: на v25 запись `IPart7.FileName` (API7) в сохранённую сборку не попадает (`docs/RENAME.md`). Здесь два других пути,
только на СВОИХ временных файлах:

  api5     старый интерфейс: ksPart.fileName (запись), ksPart.Update, перестроение и сохранение ksDocument3d;
  sources  правка пути в записи `Sources` внутри `.a3d` при ЗАКРЫТОЙ сборке (zip переписывается, остальные записи
           копируются байт в байт). По правилам проекта правка `.a3d` в обход КОМПАС запрещена (служебные суммы
           деталей): это только эксперимент, в мод такое попадёт лишь по решению владельца.

    python tools/probe_rename_relink.py scan      # без КОМПАС: где в архиве сборки встречается путь детали
    python tools/probe_rename_relink.py sources   # правка Sources на копии, открытие в КОМПАС, сверка
    python tools/probe_rename_relink.py api5      # ksPart.fileName
    python tools/probe_rename_relink.py all

Сверка после открытия (оба способа): ссылка новая, состав, положение, фиксация, масса прежние; у сборки есть
сопряжение (простое, по умолчанию для плоскостей), число сопряжений прежнее.
"""

from __future__ import annotations

import contextlib
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


# --- правка записи Sources (работает без КОМПАС, проверяется тестом) ----------------------------------------

def encodings_of(text: str) -> dict[str, bytes]:
    """Как путь может лежать в байтах: UTF-16 (LE и BE; на v25 у Sources метка BE) и UTF-8."""
    return {"utf-16le": text.encode("utf-16-le"), "utf-16be": text.encode("utf-16-be"), "utf-8": text.encode("utf-8")}


def find_path_everywhere(a3d: Path, path_text: str) -> dict[str, list[str]]:
    """В каких записях архива (и в какой кодировке) встречается путь, в том числе его имя файла без папок."""
    out: dict[str, list[str]] = {}
    with zipfile.ZipFile(a3d) as zf:
        for info in zf.infolist():
            data = zf.read(info.filename)
            found = [f"{label}:{needle_name}"
                     for needle_name, needle in (("путь", path_text), ("имя", Path(path_text.replace("\\", "/")).name))
                     for label, raw in encodings_of(needle).items() if raw in data]
            if found:
                out[info.filename] = found
    return out


def rewrite_sources(src: Path, dst: Path, old_path: str, new_path: str) -> int:
    """Копия `src` в `dst`, где в записи `Sources` путь `old_path` заменён на `new_path`.

    Все остальные записи копируются как есть: те же имена, порядок, метод сжатия, время и атрибуты, те же байты.
    Заменяется только текст между `<path>` и `</path>`. Возвращает число замен. Кодировка и метка порядка байт
    `Sources` сохраняются (UTF-16 с меткой на v25).
    """
    count = 0
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "Sources":
                bom = data[:2] if data[:2] in (b"\xff\xfe", b"\xfe\xff") else b""
                codec = {b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}.get(bom, "utf-8")
                text = data[len(bom):].decode(codec)
                needle = f"<path>{old_path}</path>"
                count = text.count(needle)
                text = text.replace(needle, f"<path>{new_path}</path>")
                data = bom + text.encode(codec)
            zout.writestr(info, data, compress_type=info.compress_type)
    return count


def contexts(a3d: Path, name: str, entry: str, width: int = 160) -> list[str]:
    """Текст вокруг каждого вхождения имени в записи архива (для разбора формата служебных записей)."""
    with zipfile.ZipFile(a3d) as zf:
        data = zf.read(entry)
    out = []
    for label, raw in encodings_of(name).items():
        start = 0
        while (i := data.find(raw, start)) >= 0:
            lo, hi = max(0, i - width), i + len(raw) + width
            codec = {"utf-16le": "utf-16-le", "utf-16be": "utf-16-be", "utf-8": "utf-8"}[label]
            chunk = data[lo - (lo % 2 if "16" in label else 0):hi]
            out.append(f"{entry} [{label}] @{i}: " + repr(chunk.decode(codec, errors="replace")))
            start = i + len(raw)
    return out


def rewrite_entries_bytes(src: Path, dst: Path, entries: tuple[str, ...], old_name: str, new_name: str) -> dict[str, int]:
    """Опыт: в перечисленных записях заменить байты имени файла (UTF-16 LE/BE и UTF-8), остальное копировать как есть.

    Если в записи перед текстом есть длина строки, такая замена её испортит: опыт покажет, откроется ли сборка."""
    counts: dict[str, int] = {}
    olds, news = encodings_of(old_name), encodings_of(new_name)
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in entries:
                n = 0
                for label in olds:
                    n += data.count(olds[label])
                    data = data.replace(olds[label], news[label])
                counts[info.filename] = n
            zout.writestr(info, data, compress_type=info.compress_type)
    return counts


def unchanged_entries(a: Path, b: Path) -> list[str]:
    """Имена записей, которые различаются между двумя архивами (кроме `Sources`): должно быть пусто."""
    diff = []
    with zipfile.ZipFile(a) as za, zipfile.ZipFile(b) as zb:
        names_a, names_b = [i.filename for i in za.infolist()], [i.filename for i in zb.infolist()]
        if names_a != names_b:
            diff.append(f"состав записей: {names_a} != {names_b}")
        for name in names_a:
            if name != "Sources" and name in names_b and za.read(name) != zb.read(name):
                diff.append(name)
    return diff


# --- живая часть ----------------------------------------------------------------------------------------

RESULTS: list[tuple[str, str, str]] = []


def step(name, func, *args):
    print(f"\n=== {name} ===")
    try:
        detail = func(*args) or ""
        RESULTS.append((name, "ОК", str(detail)))
        print("ОК", detail)
        return True
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        RESULTS.append((name, "ОШИБКА", f"{type(e).__name__}: {e}"))
        return False


def read_state(k, path: Path) -> dict:
    """Ссылки, положения, фиксация, масса, число сопряжений сохранённой сборки (скрытое открытие, закрытие без сохранения)."""
    from mkga.core import assembly
    doc = k.open_document(path, visible=False)
    try:
        top = doc.TopPart
        comps = []
        for i in range(top.Parts.Count):
            c = top.Parts.Part(i)
            comps.append({"file": Path(str(c.FileName)).name, "origin": tuple(round(v, 4) for v in assembly._origin(c)),
                          "fixed": bool(c.Fixed)})
        return {"comps": comps, "mass": float(top.Mass), "mates": int(top.MateConstraints.Count)}
    finally:
        with contextlib.suppress(Exception):
            doc.Close(0)


def build_sample(k, folder: Path, store):
    """Сборка: брусок (фиксирован) и цилиндр со смещением и простым сопряжением; рядом копия цилиндра под новым именем."""
    from mkga.core import constants as C
    from probe_assembly_api import sample_parts
    cyl, box = sample_parts(k, folder)
    twin = folder / "цилиндр переименованный.m3d"
    twin.write_bytes(cyl.read_bytes())
    asm = folder / "сборка.a3d"
    doc = k.new_document(C.ksDocumentAssembly, False)
    top = doc.TopPart
    a = top.Parts.AddFromFile(str(box), True, False)
    a.Fixed = True
    b = top.Parts.AddFromFile(str(cyl), True, False)
    from mkga.core import assembly
    consts = {kind: assembly._mate_constant(k, name) for kind, (_g, _v, name) in assembly.MATES.items()
              if kind in ("coaxial", "distance")}
    m1 = top.MateConstraints.Add(consts["coaxial"])               # как в tools/probe_assembly_api.py (v25)
    m1.BaseObject1 = b.DefaultObject(C.o3d_axisOZ)
    m1.BaseObject2 = a.DefaultObject(C.o3d_axisOZ)
    print("соосность Update:", m1.Update())
    m2 = top.MateConstraints.Add(consts["distance"])
    m2.BaseObject1 = b.DefaultObject(C.o3d_planeXOY)
    m2.BaseObject2 = a.DefaultObject(C.o3d_planeXOY)
    m2.ParamValue = 10.0
    print("расстояние Update:", m2.Update())
    with contextlib.suppress(Exception):
        top.RebuildModel(True)
    print("сопряжений в образце:", top.MateConstraints.Count)
    if top.MateConstraints.Count != 2:
        raise RuntimeError("сопряжения в образце не создались: вывод был бы неполным")
    with store.begin("probe-relink", "сборка") as s:
        k.save_as(s, doc, asm)
    k.close_document(doc)
    return cyl, twin, asm


def probe_sources(k, folder: Path, store):
    cyl, twin, asm = build_sample(k, folder, store)
    before = read_state(k, asm)
    print("ДО:", before)
    print("где путь встречается в архиве:", find_path_everywhere(asm, cyl.name))
    patched = folder / "сборка-правка.a3d"
    old = next(t for t in _paths(asm) if Path(t.replace("\\", "/")).name == cyl.name)
    n = rewrite_sources(asm, patched, old, str(Path(old).with_name(twin.name)))
    print("замен:", n, "остальные записи изменены:", unchanged_entries(asm, patched))
    if n != 1 or unchanged_entries(asm, patched):
        raise RuntimeError("правка архива не прошла проверку, в КОМПАС не открываю")
    after = read_state(k, patched)
    print("ПОСЛЕ:", after)
    want = {**before, "comps": [{**c, "file": twin.name if c["file"] == cyl.name else c["file"]} for c in before["comps"]]}
    if after != want:
        raise RuntimeError(f"сборка после правки отличается: ждали {want}, получили {after}")
    return "ссылка новая, состав, положения, масса и сопряжения прежние"


def probe_sources2(k, folder: Path, store):
    """Второй заход: имя ещё и в MetaProductInfo. Сначала показать, как оно там лежит, затем заменить в обеих записях."""
    cyl, twin, asm = build_sample(k, folder, store)
    before = read_state(k, asm)
    print("ДО:", before)
    for entry in ("Sources", "MetaProductInfo"):
        for line in contexts(asm, cyl.name, entry):
            print(line)
    patched = folder / "сборка-правка2.a3d"
    counts = rewrite_entries_bytes(asm, patched, ("Sources", "MetaProductInfo"), cyl.name, twin.name)
    print("замен по записям:", counts, "прочие записи изменены:",
          [d for d in unchanged_entries(asm, patched)])
    after = read_state(k, patched)
    print("ПОСЛЕ:", after)
    want = {**before, "comps": [{**c, "file": twin.name if c["file"] == cyl.name else c["file"]} for c in before["comps"]]}
    if after != want:
        raise RuntimeError(f"сборка после правки отличается: ждали {want}, получили {after}")
    return "Sources и MetaProductInfo: ссылка новая, остальное прежнее"


def _paths(a3d: Path) -> list[str]:
    from mkga.vcs.refs import read_assembly_refs
    return read_assembly_refs(a3d)


def _try(label, func, *args):
    try:
        result = func(*args)
        print(f"  {label}: {result!r}")
        return result
    except Exception as e:  # noqa: BLE001
        print(f"  {label}: ОШИБКА {type(e).__name__}: {e}")
        return None


def probe_api5(k, folder: Path, store):
    """API5 по номерам членов (`mkga.core.api5.Api5`): скрытый ksDocument3D, GetPart, ksPart.fileName, Update, сохранение."""
    from mkga.core.api5 import Api5
    from mkga.core.kompas import API5_TYPELIB
    from mkga.core.typelib import describe_interface
    api = Api5()
    for iface in ("ksDocument3D", "ksPart", "ksPartCollection"):
        with contextlib.suppress(Exception):
            print("\n".join(describe_interface(iface, API5_TYPELIB)))
    cyl, twin, asm = build_sample(k, folder, store)
    before = read_state(k, asm)
    print("ДО:", before)
    kobj = api.query(k.api5, "KompasObject")
    d3 = api.query(api.call(kobj, "Document3D"), "ksDocument3D")
    print("Open (скрыто):", api.call(d3, "Open", str(asm), True))
    ok = False
    try:
        top = api.query(api.call(d3, "GetPart", -1), "ksPart")       # pTop_Part
        coll = None
        for args in ((True,), (1,), (0,), ()):
            raw = _try(f"GetPartCollection{args}", api.call, top, "GetPartCollection", *args)
            if raw is not None:
                coll = api.query(raw, "ksPartCollection")
                break
        if coll is None:
            raise RuntimeError("не удалось получить коллекцию компонентов ksPart")
        count = api.call(coll, "GetCount")
        print("компонентов:", count)
        target = None
        for i in range(int(count)):
            item = api.query(api.call(coll, "GetByIndex", i), "ksPart")
            name = api.get(item, "fileName")
            print(" ", i, name)
            if Path(str(name)).name == cyl.name:
                target = item
        if target is None:
            raise RuntimeError("компонент не найден через API5")
        print("запись fileName:", _try("put", api.put, target, "fileName", str(twin)))
        print("fileName после:", _try("get", api.get, target, "fileName"))
        _try("ksPart.Update", api.call, target, "Update")
        _try("ksPart.Update у верхней", api.call, top, "Update")
        _try("RebuildDocument", api.call, d3, "RebuildDocument")
        print("SaveDocument:", _try("save", api.call, d3, "SaveDocument"))
        ok = True
    finally:
        _try("close", api.call, d3, "close")
    after = read_state(k, asm)
    print("ПОСЛЕ (старый файл на месте):", after)
    want = {**before, "comps": [{**c, "file": twin.name if c["file"] == cyl.name else c["file"]} for c in before["comps"]]}
    if after == want:
        cyl.rename(folder / "старый цилиндр.m3d")             # старого файла нет: сборка должна открыться как есть
        gone = read_state(k, asm)
        print("ПОСЛЕ (старого файла нет):", gone)
        return "ссылка новая, остальное прежнее" + ("; без старого файла так же" if gone == want else "; БЕЗ старого файла иначе")
    raise RuntimeError(f"ссылка не сменилась или сборка отличается: ждали {want}, получили {after}") if ok else RuntimeError("API5 не дошёл до записи")


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "all"
    if mode not in ("scan", "sources", "sources2", "api5", "all"):
        print(__doc__)
        return 2
    from mkga.console import ensure_utf8_output
    ensure_utf8_output()
    if mode in ("scan",):
        print("scan без КОМПАС: используйте find_path_everywhere(a3d, 'имя.m3d') из этого модуля на копии сборки")
        return 0
    from mkga.core.kompas import com_thread, connect
    from mkga.core.safe_io import BackupStore
    with com_thread():
        k = connect()
        print("КОМПАС", ".".join(map(str, k.version)))
        before = k.app7.Documents.Count
        with tempfile.TemporaryDirectory(prefix="mkga-probe-relink-", ignore_cleanup_errors=True) as tmp:
            for name, func in (("api5", probe_api5),):
                if mode in (name, "all"):
                    folder = Path(tmp) / name
                    folder.mkdir()
                    store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
                    step(name, func, k, folder, store)
        print("\nДокументов до и после:", before, k.app7.Documents.Count)
    print("\nИтог:")
    for name, status, detail in RESULTS:
        print(f"  {status:7} {name}: {detail}")
    return 0 if all(status == "ОК" for _n, status, _d in RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
