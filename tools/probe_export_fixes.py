"""Проба двух поправок экспорта (26.12.2026): значение `HideMessage` и почему не применилась строка исполнения.

    python tools/probe_export_fixes.py     (нужен запущенный КОМПАС; только временная папка)
"""

from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import export_sample  # noqa: E402

from mkga.console import ensure_utf8_output  # noqa: E402
from mkga.core import com_iface, embodiments, params3d  # noqa: E402
from mkga.core.kompas import connect  # noqa: E402
from mkga.core.model3d import Part  # noqa: E402
from mkga.core.safe_io import BackupStore  # noqa: E402
from mkga.core.typelib import read_enums  # noqa: E402


def show(title, fn):
    try:
        print(f"{title}: {fn()!r}", flush=True)
    except Exception:  # noqa: BLE001 - проба: записать и идти дальше
        print(f"{title}: ОШИБКА\n{traceback.format_exc()}", flush=True)


def main() -> int:
    ensure_utf8_output()
    kompas = connect()
    show("HideMessage сейчас", lambda: kompas.app7.HideMessage)
    show("значения HideMessage", lambda: {k: v for m in read_enums().values() for k, v in m.items()
                                          if "HideMessage" in k or "ShowMessage" in k})
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = BackupStore(Path(tmp) / "backups", trash=lambda p: p.unlink())
        path = export_sample.table_embodiments(kompas, store, Path(tmp))
        with params3d._opened(kompas, path, read_only=False) as doc:
            part = Part.existing(kompas, doc)
            table = com_iface.get(part.top, "IPart7", "VariableTable")
            show("исполнений", lambda: com_iface.get(doc, "IEmbodimentsManager", "EmbodimentCount"))
            show("текущее", lambda: com_iface.get(doc, "IEmbodimentsManager", "CurrentEmbodimentIndex"))
            show("строк таблицы", lambda: com_iface.get(table, "IVariableTable", "RowsCount"))
            show("колонки", lambda: com_iface.get(table, "IVariableTable", "VarNames"))
            for row in (0, 1):
                show(f"строка {row}", lambda row=row: com_iface.get(table, "IVariableTable", "TableRow", row))
            show("переменные детали", lambda: [(p.name, p.value) for p in params3d.read_params(part.top)
                                              if p.scope == "part"])
            show("row_follows_embodiments", lambda: embodiments.row_follows_embodiments(part, 0, 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
