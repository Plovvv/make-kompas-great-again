"""Настоящие сведения о моде для главной хаба: манифест и README из папки или архива поставки, размер.

Ничего не выдумывается: чего нет ни в папке мода, ни в поставке, то остаётся пустым.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from .manifest import MANIFEST_NAME, Manifest, parse_manifest

README_NAME = "README.md"
ABOUT_NAME = "about.md"      # простыми словами: первый абзац для карточки, дальше для чего и как пользоваться
MAX_README = 200_000
MAX_MEDIA = 3_000_000


def _zip_text(path: Path, name: str, limit: int) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            if zf.getinfo(name).file_size > limit:
                return ""
            return zf.read(name).decode("utf-8-sig")
    except (OSError, KeyError, UnicodeDecodeError, zipfile.BadZipFile):
        return ""


def zip_manifest(path: str | Path) -> Manifest | None:
    """Манифест мода из архива поставки (мод ещё не установлен)."""
    text = _zip_text(Path(path), MANIFEST_NAME, MAX_README)
    try:
        return parse_manifest(json.loads(text)) if text else None
    except ValueError:
        return None


def _mod_text(name: str, mod_dir: str | Path | None, zip_path: str | Path | None) -> str:
    if mod_dir is not None:
        path = Path(mod_dir) / name
        try:
            if path.is_file() and path.stat().st_size <= MAX_README:
                return path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            pass
    return _zip_text(Path(zip_path), name, MAX_README) if zip_path else ""


def readme_text(mod_dir: str | Path | None, zip_path: str | Path | None = None) -> str:
    """README.md установленного мода, а если его нет, из архива поставки."""
    return _mod_text(README_NAME, mod_dir, zip_path)


def about_text(mod_dir: str | Path | None, zip_path: str | Path | None = None) -> tuple[str, str]:
    """(короткое «что это», остальной текст) из about.md мода; пустые строки, если файла нет."""
    text = _mod_text(ABOUT_NAME, mod_dir, zip_path).replace("\r\n", "\n").strip()
    head, _, rest = text.partition("\n\n")
    return " ".join(head.split()), rest.strip()


def media_bytes(mod_dir: str | Path | None, zip_path: str | Path | None, name: str) -> bytes:
    """Картинка или гифка мода (`media/...` из about.md); b"", если её нет или она слишком большая."""
    parts = name.split("/")
    if len(parts) != 2 or parts[0] != "media" or parts[1] in ("", ".", "..") or "\\" in name:
        return b""
    if mod_dir is not None:
        path = Path(mod_dir) / parts[0] / parts[1]
        try:
            if path.is_file() and path.stat().st_size <= MAX_MEDIA:
                return path.read_bytes()
        except OSError:
            pass
    if zip_path:
        try:
            with zipfile.ZipFile(zip_path) as zf:
                if zf.getinfo(name).file_size <= MAX_MEDIA:
                    return zf.read(name)
        except (OSError, KeyError, zipfile.BadZipFile):
            pass
    return b""


def folder_size(path: str | Path) -> int | None:
    """Сколько занимает установленный мод (без кэшей Python); None, если прочитать не вышло."""
    total = 0
    try:
        for item in Path(path).rglob("*"):
            if "__pycache__" not in item.parts and item.is_file():
                total += item.stat().st_size
    except OSError:
        return None
    return total or None


def zip_size(path: str | Path) -> int | None:
    """Сколько займёт мод из архива поставки после установки."""
    try:
        with zipfile.ZipFile(path) as zf:
            return sum(info.file_size for info in zf.infolist()) or None
    except (OSError, zipfile.BadZipFile):
        return None
