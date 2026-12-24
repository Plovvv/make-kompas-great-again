"""Окно не должно ждать само себя (зависание при удалении материала, 24.12.2026).

Ожидание без срока (`event.wait()`) в коде окна безопасно только в рабочем потоке, когда ответ приходит из
главного через очередь. Из обработчика кнопки такое ожидание вешает окно навсегда.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Файл: сколько проверенных ожиданий без срока в нём есть. Новое ожидание добавляется сюда только вместе
# с проверкой, что в главном потоке оно не выполняется (как в `WindowBase.ask`).
ALLOWED = {
    "mkga/ui/base.py": 1,       # ask: из главного потока диалог открывается сразу, без очереди
    "mkga/ui/browser.py": 1,    # _release_mod: зовётся только из рабочего потока удаления мода
}


def endless_waits(source: str) -> list[int]:
    """Строки с вызовом `.wait()` без аргументов."""
    return [node.lineno for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "wait" and not node.args and not node.keywords]


class UiWaitTests(unittest.TestCase):
    def test_no_new_endless_waits_in_window_code(self):
        found = {}
        for folder in ("mkga", "mods"):
            for path in (ROOT / folder).rglob("*.py"):
                source = path.read_text(encoding="utf-8-sig")
                if "tkinter" not in source:
                    continue
                lines = endless_waits(source)
                if lines:
                    found[path.relative_to(ROOT).as_posix()] = len(lines)
        self.assertEqual(found, ALLOWED, "ожидание без срока в коде окна: не повесит ли оно главный поток?")

    def test_detector_sees_endless_wait(self):
        self.assertEqual(endless_waits("event.wait()\nevent.wait(0.2)\nevent.wait(timeout=1)\n"), [1])


if __name__ == "__main__":
    unittest.main()
