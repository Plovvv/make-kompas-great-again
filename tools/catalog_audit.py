"""Таблица ревизии каталога (C09): docs/catalog_audit.md по файлам стандартов и истории git.

    python tools/catalog_audit.py                        # перегенерировать таблицу, решения сохраняются
    python tools/catalog_audit.py --previews КАТАЛОГ     # ещё собрать листы-галереи из КАТАЛОГ/<id>.png

Колонки «Решение» и «Замечание» вписываются руками и при перегенерации не теряются. Снимки берутся из КОМПАС;
пока их нет, годятся картинки `tools/csg_preview.py` (для галереи нужен Pillow).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "mods" / "components" / "data" / "standards"
OUT = ROOT / "docs" / "catalog_audit.md"
GALLERY = ROOT / "docs" / "catalog_audit"


def added_in() -> dict[str, str]:
    """id -> номер PR (или короткий хеш) коммита, добавившего файл."""
    log = subprocess.run(["git", "log", "--reverse", "--diff-filter=A", "--name-only", "--format=@%h %s",
                          "--", str(DATA.relative_to(ROOT))], cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout
    out, ref = {}, ""
    for line in log.splitlines():
        if line.startswith("@"):
            number = re.search(r"\(#(\d+)\)\s*$", line)
            ref = f"#{number[1]}" if number else line[1:].split()[0]
        elif line.endswith(".json"):
            out.setdefault(Path(line).stem, ref)
    return out


def kept_columns() -> dict[str, tuple[str, str]]:
    if not OUT.exists():
        return {}
    rows = {}
    for line in OUT.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 9 and cells[0].startswith("`"):
            rows[cells[0].strip("`")] = (cells[7], cells[8])
    return rows


def source_link(source: str) -> str:
    url = re.search(r"https?://[^\s;,]+", source)
    if url:
        link = url[0].rstrip(".")
        while link.endswith(")") and link.count(")") > link.count("("):
            link = link[:-1].rstrip(".")
        return f"[ссылка]({link})"
    return source.split(":")[0].split("(")[0].strip().rstrip(".")[:40].replace("|", "/")


def gallery(items: list[dict], previews: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    cell, label = 220, 16
    font = ImageFont.load_default()
    GALLERY.mkdir(parents=True, exist_ok=True)
    for category in sorted({d["category"] for d in items}):
        group = [d for d in items if d["category"] == category]
        sheet = Image.new("RGB", (cell * 7, (cell + label) * ((len(group) + 6) // 7)), "white")
        draw = ImageDraw.Draw(sheet)
        for i, data in enumerate(group):
            x, y = i % 7 * cell, i // 7 * (cell + label)
            picture = previews / f"{data['id']}.png"
            if picture.exists():
                thumb = Image.open(picture).convert("RGB")
                thumb.thumbnail((cell - 2, cell - 2))
                sheet.paste(thumb, (x + 1, y + label))
            else:
                draw.text((x + 60, y + cell // 2), "no preview", fill=(120, 120, 120), font=font)
            draw.text((x + 3, y + 3), data["id"][:35], fill=(0, 0, 0), font=font)
            draw.rectangle((x, y, x + cell - 1, y + cell + label - 1), outline=(190, 190, 190))
        sheet.save(GALLERY / f"{category}.png")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--previews", type=Path)
    args = ap.parse_args(argv)
    items = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(DATA.glob("*.json"))]
    items.sort(key=lambda d: (d["category"], d.get("subcategory", ""), d["id"]))
    added, kept = added_in(), kept_columns()
    if args.previews:
        gallery(items, args.previews)
    lines = ["# Ревизия каталога (C09)", "",
             "Создано `python tools/catalog_audit.py`. Колонки «Решение» и «Замечание» правятся руками.",
             "Галереи сняты с деталей, построенных в КОМПАС-3D v25 (по одному типоразмеру на файл).",
             "Живая проверка 22.12.2026: падение КОМПАС на `festo-qsy-union-y` не повторилось (все Y-тройники и полный тест каталога прошли); объём шкивов GT2 расходится на величину до 1,2e-4 из-за расчёта массы в КОМПАС, модель верна.",
             "Решения: оставить, переименовано, форма исправлена, исправить форму, спорно (решает владелец).",
             "",
             "Новые детали 0.21.29 (КОМПАС v25, 28.12.2026): [сухари и заглушки](catalog_audit/c07-0.21.29-1.jpg).",
             "",
             "Новые детали 0.21.25 (КОМПАС v25, 27.12.2026): [плоские сухари](catalog_audit/c07-0.21.25-1.jpg), [алюминиевые заглушки](catalog_audit/c07-0.21.25-2.jpg).",
             "",
             "Новые детали 0.21.27 (КОМПАС v25, 27.12.2026): [угловые и радиусные заглушки](catalog_audit/c07-0.21.26-1.jpg).",
             "",
             "Новые детали 0.21.23 (КОМПАС v25, 27.12.2026): [заглушки сверху](catalog_audit/c07-0.21.23-1.jpg), [опоры](catalog_audit/c07-0.21.23-2.jpg); "
             "заглушки со стороны штырьков (рисунок из операций построения, не КОМПАС): [лист](catalog_audit/c07-0.21.23-3.jpg).",
             "",
             "Новые детали 0.21.22, построенные в КОМПАС v25 26.12.2026: [лист 1](catalog_audit/c07-0.21.22-1.jpg), [лист 2](catalog_audit/c07-0.21.22-2.jpg).",
             "",
             "**Итог на 23.12.2026 (каталог 0.21.17):** у всех файлов есть решение; «исправить форму» и «убрать» не осталось, ни одна деталь не удалена,",
             "поэтому миграция избранного и своих имён не нужна. PR №46 и №47 (уголок Р.С.И. 2029, уши KFL) слиты в main. Порядок в дереве: сначала СОБЕРИЗАВОД, потом остальные",
             "(`catalog.py`, сортировка по `vendor`); в 0.21.15 подкатегория «Уголки» разложена по исполнению (профиль L, крепёжные, литые и кубы, внутренние).",
             "Листы-галереи сняты до 0.21.7; детали, добавленные позже (пневматика SMC KJ/KK130/KM, изделия СОБЕРИЗАВОД из PR №75 и №83), в них отсутствуют: нужны снимки из КОМПАС.",
             "",
             "**Спорное для владельца:**",
             "1. Купол гаек DIN 986 и DIN 1587 и размеры вставок и Т-гаек типовые, не из стандарта; `verified` везде «нет» до сверки с оригиналами (C03, нужны PDF стандартов).",
             "2. Не получены источники: PISCO HVFF (PDF пустой), Festo QSM (403); эти детали не добавлены.",
             "3. На чертеже `bracket-sheet-50` (A606) паз не указан, в названии паза нет.",
             ""]
    category = None
    for data in items:
        if data["category"] != category:
            category = data["category"]
            lines += ["", f"## {category}", ""]
            if (GALLERY / f"{category}.png").exists():
                lines += [f"Галерея: [{category}.png](catalog_audit/{category}.png)", ""]
            lines += ["| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |",
                      "|---|---|---|---|---|---|---|---|---|"]
        tree = data.get("tree_name") or f"{data['number']} · {data['kind_name']}"
        decision, note = kept.get(data["id"], ("оставить", ""))
        lines.append(f"| `{data['id']}` | {data['shape']} | {tree} | {data.get('vendor', '')} | {source_link(data['source'])} "
                     f"| {added.get(data['id'], '')} | {'да' if data.get('verified') else 'нет'} | {decision} | {note} |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUT.relative_to(ROOT)}: {len(items)} файлов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
