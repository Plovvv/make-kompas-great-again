"""Снимки деталей каталога из запущенного КОМПАС для ревизии (C09): по среднему типоразмеру каждого файла.

    python tools/catalog_snapshots.py КАТАЛОГ [--only id id=типоразмер ...]

Детали и картинки пишутся только во временную папку и в КАТАЛОГ; документы открываются скрытыми, чужие не трогаются.
Затем `python tools/catalog_audit.py --previews КАТАЛОГ` собирает листы-галереи.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = ROOT / "mods" / "components"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(MOD_DIR))


def middle(items):
    return items[len(items) // 2]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--dpi", type=int, default=150)
    args = ap.parse_args(argv)

    from mkga.core import api5
    from mkga.core.kompas import connect
    from mkga.core.safe_io import BackupStore
    from mkga.runner import ModContext
    from mkga_components.builder import Request, create_part
    from mkga_components.catalog import load_catalog

    args.out.mkdir(parents=True, exist_ok=True)
    kompas = connect()
    catalog = load_catalog(MOD_DIR / "data")
    failed = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        ctx = ModContext(mod_dir=MOD_DIR, data_dir=work / "data", connect=lambda: kompas, mod_id="components",
                         backups=BackupStore(work / "store"))
        for item in sorted(args.only or catalog.standards):
            std_id, _, wanted = item.partition("=")           # «id» (средний типоразмер) или «id=типоразмер»
            std = catalog.standards[std_id]
            name = item.replace("=", " ").replace("/", "-").replace('"', "")
            try:
                size = wanted or middle(std.size_labels)
                length = None
                if std.has_length:
                    lengths = std.lengths_for(size)
                    length = middle(lengths) if lengths else std.length_default
                    if std.length_free:
                        length = 60.0 if std.length_free[0] <= 60 <= std.length_free[1] else std.length_default
                folder = Path(tempfile.mkdtemp(dir=work))
                part = create_part(ctx, Request(std, size, length, folder, open_after=False))
                with ctx.session(f"Снимок {std_id}") as session:
                    api5.render_image(kompas, part.path, args.out / f"{name}.png", fmt="png", dpi=args.dpi, session=session)
                print(f"ok {std_id} {size}", flush=True)
            except Exception as exc:  # один неудачный файл не должен останавливать остальные
                failed.append(item)
                print(f"ОШИБКА {item}: {exc}", flush=True)
    print(f"готово, не получилось: {', '.join(failed) or 'нет'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
