"""Значки модов в поставке (T09): рисуются растеризатором MKGA (без Pillow) и сохраняются PNG 256x256 в папки модов.

    python tools/gen_mod_icons.py            # перерисовать mods/<id>/icon.png
    python tools/gen_mod_icons.py --check    # только сверить: файлы совпадают с тем, что рисует скрипт
    python tools/gen_mod_icons.py --preview out.png   # лист для просмотра: 256, 64, 32 и 16 (увеличены) на светлом и тёмном

Стиль «Графит»: скруглённый почти чёрный квадрат и белый линейный значок Lucide (mkga/ui/lucide.py). Тонкая
светлая кромка отделяет значок от тёмной панели задач и тёмной темы хаба.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mkga.ui import raster, vector  # noqa: E402

SIZE = 256
TILE, EDGE, INK = "#222228", "#4A4A55", "#FFFFFF"
GLYPHS = {"components": "bolt", "versions": "git-branch", "agent": "sparkles", "bom": "list-checks",
          "automations": "workflow", "materials": "layers", "visibility": "eye", "export": "upload", "explorer": "folder-open",
          "oldversion": "history"}


def draw(mod_id: str, size: int = SIZE) -> raster.Image:
    img = raster.Image(size, size)
    img.rrect(0, 0, size, size, size * 0.24, TILE, EDGE, max(1.0, size * 0.016))
    glyph = size * 0.62
    vector.draw_icon(img, GLYPHS[mod_id], (size - glyph) / 2, (size - glyph) / 2, glyph, INK, stroke=2.0)
    return img


ICONS = {mod_id: (lambda size=SIZE, m=mod_id: draw(m, size)) for mod_id in GLYPHS}


def icon_path(mod_id: str) -> Path:
    return ROOT / "mods" / mod_id / "icon.png"


def preview(out: Path) -> Path:
    """Лист для глаз (нужен Pillow): каждый значок 256, 64, 32, 16 и он же 32 и 16, увеличенные в 4 раза, на светлом и
    тёмном фоне, как в панели задач."""
    import io

    from PIL import Image

    from mkga.ui import mod_icon
    rows = [(mod_id, icon_path(mod_id).read_bytes()) for mod_id in ICONS]
    rows.append(("hub", None))
    cell = 270
    sheet = Image.new("RGBA", (cell * 6, cell * len(rows) * 2), (0, 0, 0, 0))
    for r, (mod_id, data) in enumerate(rows):
        choice = (mod_icon.IconChoice(mod_icon.FILE, mod_id, data=data) if data
                  else mod_icon.IconChoice(mod_icon.MKGA, mod_id))
        for half, bg in enumerate(((243, 243, 243, 255), (32, 32, 32, 255))):
            y = (2 * r + half) * cell
            sheet.paste(Image.new("RGBA", (cell * 6, cell), bg), (0, y))
            x = 7
            for size, zoom in ((256, 1), (64, 1), (32, 1), (16, 1), (32, 4), (16, 8)):
                im = Image.open(io.BytesIO(mod_icon.png_bytes(choice, size))).convert("RGBA")
                if zoom > 1:
                    im = im.resize((size * zoom, size * zoom), Image.NEAREST)
                sheet.alpha_composite(im, (x, y + 7))
                x += max(im.width, 40) + 7
    sheet.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="только сверить файлы с рисунком скрипта")
    ap.add_argument("--preview", type=Path, help="сохранить лист для просмотра (нужен Pillow)")
    args = ap.parse_args(argv)
    if args.preview:
        print(preview(args.preview))
        return 0
    bad = 0
    for mod_id, draw in ICONS.items():
        data = draw(SIZE).to_png()
        path = icon_path(mod_id)
        if args.check:
            same = path.is_file() and path.read_bytes() == data
            print(f"{'OK ' if same else 'ОТЛИЧАЕТСЯ'} {path.relative_to(ROOT)}")
            bad += not same
        else:
            path.write_bytes(data)
            print(f"{path.relative_to(ROOT)}: {len(data)} байт")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
