"""Добивка пробы окна «Не прочитан файл компонента»: сборка уже открыта КОМПАС с заменённой ссылкой (M01, проба).

    python tools/probe_rename_finish.py <часть пути папки пробы, например mkga-probe-uia>

Находит среди открытых документов сборку, путь которой содержит заданную часть, печатает ссылки, массу, Changed, число
сопряжений, сохраняет её через сессию отката (во временное хранилище), закрывает, открывает скрыто заново и печатает
состояние. Файлы пользователя не трогает: только документ, путь которого содержит заданную часть (папка пробы в Temp).
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


def main() -> int:
    from mkga.console import ensure_utf8_output
    ensure_utf8_output()
    import probe_rename_relink as relink
    from mkga.core.api5 import document_path
    from mkga.core.kompas import com_thread, connect
    from mkga.core.safe_io import BackupStore
    part = sys.argv[1] if len(sys.argv) > 1 else "mkga-probe-uia"
    with com_thread():
        k = connect()
        docs = []
        for i in range(k.app7.Documents.Count):
            d = k.app7.Documents.Item(i)
            path = document_path(d)
            print(i, path)
            if path is not None and part in str(path) and path.suffix.lower() == ".a3d":
                docs.append((d, path))
        if not docs:
            print("сборка пробы среди открытых документов не найдена")
            return 1
        doc, path = docs[0]
        top = doc.TopPart
        names = [Path(str(top.Parts.Part(i).FileName)).name for i in range(top.Parts.Count)]
        print("ссылки в открытой сборке:", names, "масса", top.Mass, "Changed", doc.Changed, "сопряжений", top.MateConstraints.Count)
        with tempfile.TemporaryDirectory(prefix="mkga-probe-finish-", ignore_cleanup_errors=True) as tmp:
            store = BackupStore(Path(tmp) / "backups", trash=lambda p: p.unlink())
            with store.begin("probe-finish", "сохранение") as session:
                k.save_as(session, doc, path)
            doc.Close(0)
            print("ПОСЛЕ повторного открытия:", relink.read_state(k, path))
        print("документов сейчас:", k.app7.Documents.Count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
