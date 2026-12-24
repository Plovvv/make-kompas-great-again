"""Показ простого Markdown (README и about.md модов) в `tk.Text`: заголовки, списки, жирное, код, таблицы.

Картинки и адреса ссылок не показываются. Это не полный разбор Markdown, а только то, что есть в документах модов.
"""

from __future__ import annotations

import re
import tkinter as tk

_INLINE = re.compile(r"(\*\*.+?\*\*|`[^`]+`)")


def _clean(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)          # картинки
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)      # ссылки: только подпись


def blocks(markdown: str) -> list[tuple[str, str]]:
    """[(вид, текст)]: h1, h2, h3, li, quote, code, row, p. Строки одного абзаца склеены."""
    out: list[tuple[str, str]] = []
    paragraph: tuple[str, list[str]] | None = None
    in_code = False

    def flush() -> None:
        nonlocal paragraph
        if paragraph:
            out.append((paragraph[0], " ".join(paragraph[1])))
            paragraph = None

    for raw in str(markdown or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code:
            out.append(("code", line))
            continue
        line = _clean(line)
        stripped = line.strip()
        heading = re.match(r"(#{1,6})\s+(.*)", stripped)
        item = re.match(r"(?:[-*]|(\d+\.))\s+(.*)", stripped)
        if not stripped:
            flush()
        elif heading:
            flush()
            out.append((f"h{min(3, len(heading[1]))}", heading[2]))
        elif item:
            flush()
            paragraph = ("li", [f"{item[1] or '•'} {item[2]}"])
        elif stripped.startswith("|"):
            flush()
            if not set(stripped) <= set("|-: "):
                out.append(("row", "  ·  ".join(cell.strip() for cell in stripped.strip("|").split("|"))))
        elif stripped.startswith(">"):
            if paragraph and paragraph[0] != "quote":
                flush()
            paragraph = paragraph or ("quote", [])
            paragraph[1].append(stripped.lstrip("> ").strip())
        elif paragraph:
            paragraph[1].append(stripped)
        else:
            paragraph = ("p", [stripped])
    flush()
    return out


def configure_tags(text: tk.Text, theme) -> None:
    p, px = theme.palette, theme.px
    text.tag_configure("h1", font=theme.font_title, spacing1=px(14), spacing3=px(6))
    text.tag_configure("h2", font=theme.font_heading, spacing1=px(14), spacing3=px(4))
    text.tag_configure("h3", font=theme.font_heading, spacing1=px(8), spacing3=px(2))
    text.tag_configure("p", spacing3=px(8))
    text.tag_configure("lead", font=theme.font_heading, spacing3=px(10))
    text.tag_configure("row", spacing3=px(2))
    text.tag_configure("li", lmargin1=px(8), lmargin2=px(24), spacing3=px(4))
    text.tag_configure("quote", foreground=p.muted, lmargin1=px(12), lmargin2=px(12), spacing3=px(8))
    text.tag_configure("muted", foreground=p.muted, font=theme.font_small, spacing3=px(8))
    text.tag_configure("code", font=theme.font_mono, background=p.disabled_bg)
    text.tag_configure("bold", font=theme.font_heading)
    text.tag_raise("bold")


def insert(text: tk.Text, markdown: str) -> None:
    """Добавить Markdown в конец виджета (виджет должен быть в состоянии normal, теги настроены)."""
    for kind, line in blocks(markdown):
        if kind == "code":
            text.insert("end", line + "\n", ("code",))
            continue
        for part in _INLINE.split(line):
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                text.insert("end", part[2:-2].replace("`", ""), (kind, "bold"))
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                text.insert("end", part[1:-1], (kind, "code"))
            elif part:
                text.insert("end", part, (kind,))
        text.insert("end", "\n", (kind,))
