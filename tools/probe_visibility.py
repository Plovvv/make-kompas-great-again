"""Проба API видимости компонентов (M07) на запущенном КОМПАС-3D.

    python tools/probe_visibility.py [число компонентов, по умолчанию 200]

Строит во временной папке свою сборку (плиты, «крепёж» с разделом 25, подсборка), открывает её, меняет
видимость и печатает факты: что отдаёт выделение компонента, читаются ли Hidden, InheritVisible, Parent,
Reference и раздел спецификации, становится ли документ изменённым, сколько времени занимает скрытие.
Чужие документы не трогает; свою сборку закрывает без сохранения и удаляет.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, selection  # noqa: E402
from mkga.core import constants as C  # noqa: E402
from mkga.core import visibility as V  # noqa: E402


def build_fixture(kompas, folder: Path, count: int):
    """Открытая сборка: `count` плит, два «крепежа» (раздел 25) и подсборка из двух плит. -> (документ, путь)."""
    from mkga.core.model3d import Part
    from mkga.core.safe_io import BackupStore

    store = BackupStore(folder / "backups", trash=lambda p: p.unlink())
    plate, bolt = folder / "plate.m3d", folder / "bolt.m3d"
    sub, top_path = folder / "sub.a3d", folder / "probe.a3d"
    with store.begin("live", "фикстура видимости") as session:
        for path, section in ((plate, None), (bolt, 25)):
            with Part.new(kompas) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-5, -5, 10, 10)
                part.extrude(sk, 4)
                if section:
                    part.set_spec_section(section)
                part.save_as(session, path)
        doc = kompas.app7.Documents.Add(C.ksDocumentAssembly, False)
        try:
            for n in range(2):
                add(doc, plate, (n * 20.0, 0.0, 30.0))
            kompas.save_as(session, doc, sub)
        finally:
            doc.Close(0)
        doc = kompas.app7.Documents.Add(C.ksDocumentAssembly, True)
        for n in range(count):
            add(doc, plate, ((n % 20) * 20.0, (n // 20) * 20.0, 0.0))
        add(doc, bolt, (-40.0, 0.0, 0.0))
        add(doc, bolt, (-40.0, 20.0, 0.0))
        add(doc, sub, (0.0, -60.0, 0.0))
        kompas.save_as(session, doc, top_path)
    return doc, top_path


def add(doc, path: Path, origin):
    comp = doc.TopPart.Parts.AddFromFile(str(path), True, False)
    comp.Placement.SetOrigin(*origin)
    comp.UpdatePlacement(True)
    return comp


def select(doc, objects) -> None:
    manager = com_iface.get(doc, "IKompasDocument3D", "SelectionManager")
    manager.UnselectAll()
    for obj in objects:
        manager.Select(obj)


def show(label: str, fn) -> None:
    try:
        print(f"{label}: {fn()!r}")
    except Exception as exc:  # noqa: BLE001 - проба печатает отказ и идёт дальше
        print(f"{label}: ОШИБКА {type(exc).__name__}: {exc}")


def main(argv: list[str]) -> int:
    ensure_utf8_output()
    from mkga.core.kompas import connect

    count = int(argv[0]) if argv else 200
    kompas = connect()
    folder = Path(tempfile.mkdtemp(prefix="mkga-probe-vis-"))
    before = kompas.app7.Documents.Count
    doc = None
    try:
        print("КОМПАС", ".".join(map(str, kompas.version)))
        doc, path = build_fixture(kompas, folder, count)
        stamp = path.read_bytes()
        top = doc.TopPart
        parts = top.Parts
        print("компонентов:", parts.Count)
        first, bolt, sub = parts.Part(0), parts.Part(count), parts.Part(count + 2)
        for name in ("Name", "FileName", "Marking", "Hidden", "InheritVisible", "Reference"):
            show(f"компонент.{name}", lambda n=name: getattr(first, n))
        show("Parent компонента is TopPart по Reference", lambda: first.Parent.Reference == top.Reference)
        show("раздел крепежа (IPropertyKeeper компонента)", lambda: V._section_of_component(bolt))
        show("крепёж по спецификации сборки", lambda: V.spec_fasteners(doc))
        show("подсборка: компонентов внутри", lambda: sub.Parts.Count)
        faces = com_iface.get(first, "IFeature7", "ModelObjects", C.o3d_face) or ()
        targets = [("компонент", first)] + [("грань", f) for f in faces[:1]]
        targets.append(("вложенный компонент", sub.Parts.Part(0)))
        for label, obj in targets:
            select(doc, [obj])
            for raw in selection.selected_raw(doc):
                show(f"выделен {label}: ModelObjectType", lambda: raw.ModelObjectType)
                show(f"выделен {label}: это компонент", lambda: V._is_component(raw))
                show(f"выделен {label}: Reference", lambda: getattr(raw, "Reference", None))
            show(f"выделен {label}: номер компонента верхнего уровня", lambda: V.read(kompas).selected)
        select(doc, [first])
        show("Changed до", lambda: doc.Changed)
        print("Update вложенного/верхнего:")
        show("  Hidden = True", lambda: setattr(first, "Hidden", True))
        show("  Update()", lambda: first.Update())
        show("  Hidden после", lambda: first.Hidden)
        show("Changed после", lambda: doc.Changed)
        show("  Hidden = False", lambda: (setattr(first, "Hidden", False), first.Update(), first.Hidden)[-1])
        store = V.Snapshots(folder / "data")
        for mode in (V.MODE_ONLY, None):
            view = V.read(kompas)
            start = time.perf_counter()
            result = V.apply(view, mode, store) if mode else V.restore(view, store)
            print(f"{mode or 'вернуть'}: скрыто {result.hidden}, показано {result.shown}, отказов "
                  f"{len(result.failed)}, {time.perf_counter() - start:.2f} с (чтение сборки отдельно)")
        start = time.perf_counter()
        V.read(kompas)
        print(f"чтение сборки: {time.perf_counter() - start:.2f} с")
        start = time.perf_counter()
        V.read(kompas, light=True)
        print(f"чтение для подсказки в окне: {time.perf_counter() - start:.2f} с")
        print("файл на диске не изменился:", path.read_bytes() == stamp)
    finally:
        if doc is not None:
            doc.Close(0)
        shutil.rmtree(folder, ignore_errors=True)
        print("документов до и после:", before, kompas.app7.Documents.Count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
