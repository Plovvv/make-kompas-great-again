"""Текст описания релиза из CHANGELOG.md (для workflow `release.yml` и для ручной публикации).

    python tools/release_notes.py 0.2.1            # раздел «## 0.2.1 Beta (...)» из CHANGELOG.md + шапка про установку и проверку
    python tools/release_notes.py 0.2.1 --out notes.md

Берёт раздел CHANGELOG, заголовок которого начинается с «## <версия>», до следующего «## ». Если раздела нет, завершается с ошибкой
(релиз без описания не выпускаем). Шапка: ссылка «Скачать» первой строкой, неофициальный проект, установка, обновление,
проверка контрольной суммы.

Файлы релиза GitHub всегда показывает ПОД описанием, поэтому (замечание владельца 12.12.2026, задача T11) ссылка на zip
стоит в самом начале, а длинный раздел (больше `MAX_BODY` знаков) сокращается до списка заголовков абзацев
(«**Хаб со вкладками** ...» → «- Хаб со вкладками») со ссылкой на полный текст в CHANGELOG.md. `--full` отключает сокращение.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mkga.console import ensure_utf8_output  # noqa: E402

REPO = "Plovvv/make-kompas-great-again"
MAX_BODY = 2500

HEADER = """### [Скачать MKGA {version} для Windows (zip)](https://github.com/{repo}/releases/download/v{version}/MKGA-{version}-windows.zip)

Неофициальный проект, с АСКОН не связан.

**Установка:** скачайте `MKGA-{version}-windows.zip`, распакуйте в папку, где у вас есть право записи, запустите `MKGA.exe` (Python не нужен). Подробно: [docs/INSTALL.md](https://github.com/{repo}/blob/v{version}/docs/INSTALL.md).
**Обновление:** хаб версии 0.2.1 и новее сам сообщает о новых релизах и обновляется после вашего согласия; до 0.2.1 обновляйте вручную (скачать zip и заменить папку, данные в `%APPDATA%\\MKGA` не затрагиваются).
**Контрольная сумма:** `SHA256SUMS.txt` в этом релизе; сравнить: `Get-FileHash MKGA-{version}-windows.zip`.
exe не подписан: Windows SmartScreen может показать предупреждение («Подробнее» → «Выполнить в любом случае»).

---

"""


def section(version: str, text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    start = next((i for i, line in enumerate(lines) if re.match(rf"^## {re.escape(version)}(\s|$)", line)), None)
    if start is None:
        raise SystemExit(f"В CHANGELOG.md нет раздела для версии {version}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    body = "\n".join(lines[start + 1:end]).strip()
    if not body:
        raise SystemExit(f"Раздел {version} в CHANGELOG.md пуст")
    return body


def short(version: str, body: str) -> str:
    """Длинный раздел: список заголовков абзацев (жирное начало абзаца) и ссылка на полный текст."""
    titles = []
    for para in re.split(r"\n\s*\n", body):
        m = re.match(r"\s*(?:[-*]\s+)?\*\*(.+?)\*\*", para)
        if m:
            titles.append(m.group(1).strip().rstrip(":."))
    link = f"https://github.com/{REPO}/blob/v{version}/CHANGELOG.md"
    if not titles:
        return body[:MAX_BODY].rsplit("\n", 1)[0] + f"\n\n…\n\nПолностью: [CHANGELOG.md]({link})"
    return "**Главное:**\n\n" + "\n".join(f"- {t}" for t in titles) + f"\n\nЧто изменилось подробно: [CHANGELOG.md]({link})"


def build(version: str, changelog: str, full: bool = False) -> str:
    body = section(version, changelog)
    if not full and len(body) > MAX_BODY:
        body = short(version, body)
    return HEADER.format(version=version, repo=REPO) + body + "\n"


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_output()  # в CI на Windows вывод идёт не в UTF-8
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("version", help="версия без «v», например 0.2.1")
    ap.add_argument("--out", type=Path, help="записать в файл (UTF-8), иначе в stdout")
    ap.add_argument("--full", action="store_true", help="не сокращать длинный раздел")
    ap.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    args = ap.parse_args(argv)
    text = build(args.version.lstrip("vV"), args.changelog.read_text(encoding="utf-8"), full=args.full)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
        print(f"Записано: {args.out}")
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
