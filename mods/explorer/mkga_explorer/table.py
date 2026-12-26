"""Логика таблицы без окна: обход папки, поиск, сортировка, строки и CSV."""

from __future__ import annotations

import csv
import io
import os
import time
from pathlib import Path
from typing import Callable

from mkga.core.docinfo import KINDS, DocInfo, read_info

#: Больше стольких документов за раз не читаем: таблица перестаёт быть удобной.
LIMIT = 3000
ALL_KINDS = "Все"

COLUMNS = (
    ("file", "Файл"),
    ("designation", "Обозначение"),
    ("name", "Наименование"),
    ("kind", "Тип"),
    ("mass", "Масса, кг"),
    ("format", "Формат"),
    ("sheets", "Листов"),
    ("material", "Материал"),
    ("version", "КОМПАС"),
    ("modified", "Изменён"),
    ("folder", "Папка"),
    ("note", "Примечание"),
)


def find_documents(folder: Path, subfolders: bool, cancelled: Callable[[], bool] = lambda: False,
                   limit: int = LIMIT) -> tuple[list[Path], bool]:
    """Пути документов КОМПАС в папке и признак «показаны не все». Резервные копии и служебные файлы пропускаются."""
    found: list[Path] = []
    for directory, names, files in os.walk(folder):
        if cancelled():
            break
        names[:] = sorted(n for n in names if not n.startswith(".")) if subfolders else []
        for name in sorted(files):
            if name.startswith("~") or Path(name).suffix.lower() not in KINDS:
                continue
            if len(found) >= limit:
                return found, True
            found.append(Path(directory) / name)
    return found, False


def scan(folder: Path, subfolders: bool, cancelled: Callable[[], bool] = lambda: False,
         on_step: Callable[[int, int], None] = lambda done, total: None,
         limit: int = LIMIT) -> tuple[list[DocInfo], bool]:
    paths, truncated = find_documents(folder, subfolders, cancelled, limit)
    rows: list[DocInfo] = []
    for number, path in enumerate(paths, 1):
        if cancelled():
            break
        rows.append(read_info(path))
        if number % 25 == 0:
            on_step(number, len(paths))
    return rows, truncated


def mass_text(mass: float | None) -> str:
    """Масса по-русски: три значащих знака после запятой для мелочи, без хвостовых нулей."""
    if mass is None:
        return ""
    text = f"{mass:.3f}" if mass >= 0.1 else f"{mass:.6f}"
    return text.rstrip("0").rstrip(".").replace(".", ",")


def cells(info: DocInfo, root: Path) -> dict[str, str]:
    try:
        folder = str(info.path.parent.relative_to(root))
    except ValueError:
        folder = str(info.path.parent)
    modified = time.strftime("%d.%m.%Y %H:%M", time.localtime(info.mtime)) if info.mtime else ""
    return {
        "file": info.path.name, "kind": info.kind, "designation": info.designation, "name": info.name,
        "material": info.material, "mass": mass_text(info.mass_kg), "format": info.sheet_format,
        "sheets": "" if info.sheets is None else str(info.sheets), "version": info.version,
        "modified": modified, "folder": "" if folder == "." else folder, "note": info.problem,
    }


def matches(row: dict[str, str], query: str, kind: str = ALL_KINDS) -> bool:
    """Все слова запроса есть где-нибудь в строке (без учёта регистра и различия «е»/«ё»)."""
    if kind != ALL_KINDS and row["kind"] != kind:
        return False

    def norm(text: str) -> str:
        return text.casefold().replace("ё", "е")

    text = norm(" ".join(row.values()))
    return all(word in text for word in norm(query).split())


def sort_key(info: DocInfo, row: dict[str, str], column: str):
    """Ключ сортировки: числа и даты по значению, пустые всегда в конце (по возрастанию)."""
    value = {"mass": info.mass_kg, "sheets": info.sheets, "modified": info.mtime or None}.get(
        column, row[column].casefold() or None)
    return (value is None, value if value is not None else 0)


def csv_bytes(rows: list[dict[str, str]]) -> bytes:
    """CSV для русского Excel: UTF-8 с меткой, разделитель «;»."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([title for _key, title in COLUMNS])
    for row in rows:
        writer.writerow([_safe(row[key]) for key, _title in COLUMNS])
    return out.getvalue().encode("utf-8-sig")


def _safe(value: str) -> str:
    """Excel считает ячейку с «=», «+», «-», «@» формулой, а значения берутся из чужих файлов."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
