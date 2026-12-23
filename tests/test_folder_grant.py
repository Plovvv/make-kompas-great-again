"""A22 (часть 2): разрешение «работать в этой папке» для ИИ-агента, без окон."""

from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from pathlib import Path

from mkga.ai import folder_grant as fg
from mkga.ai.acp import ToolInfo

OPTIONS = [{"optionId": "once", "kind": "allow_once", "name": "Yes"},
           {"optionId": "no", "kind": "reject_once", "name": "No"}]
FOLDER = "C:\\Work\\Project"


def tool(kind, title="x", **arguments):
    return ToolInfo("1", title, kind, arguments)


class _Session:
    def __init__(self, log, title):
        self.log, self.title = log, title

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write_text(self, path, text):
        Path(path).write_text(text, encoding="utf-8")
        self.log.append(self.title)


class PathTests(unittest.TestCase):
    def test_inside_and_traversal(self):
        self.assertTrue(fg.is_inside(FOLDER + "\\a\\b.py", FOLDER))
        self.assertTrue(fg.is_inside("c:/work/project/a.py", FOLDER))
        self.assertFalse(fg.is_inside(FOLDER + "\\..\\Other\\a.py", FOLDER))
        self.assertFalse(fg.is_inside("C:\\Work\\Project2\\a.py", FOLDER))
        self.assertFalse(fg.is_inside("a.py", FOLDER))          # относительный путь: неизвестно откуда

    def test_too_broad(self):
        for bad in ("C:\\", "/", "C:\\Windows", "C:\\Windows\\System32", "relative"):
            self.assertIsNotNone(fg.too_broad(bad), bad)
        self.assertIsNone(fg.too_broad(FOLDER))


class DecideTests(unittest.TestCase):
    def decide(self, t):
        return fg.decide(t, OPTIONS, [FOLDER])[0]

    def test_edit_inside_allowed_outside_asked(self):
        self.assertEqual(self.decide(tool("edit", file_path=FOLDER + "\\a.py")), "once")
        self.assertIsNone(self.decide(tool("edit", file_path="C:\\Other\\a.py")))
        self.assertIsNone(self.decide(tool("edit", file_path=FOLDER + "\\..\\a.py")))
        self.assertIsNone(self.decide(tool("edit")))            # путь неизвестен: спрашиваем

    def test_all_paths_must_be_inside(self):
        t = ToolInfo("1", "Edit", "edit", {}, [{"path": FOLDER + "\\a"}, {"path": "C:\\Other\\b"}])
        self.assertIsNone(self.decide(t))

    def test_run_script_allowed(self):
        self.assertEqual(self.decide(tool("execute", command="python build.py")), "once")
        self.assertEqual(self.decide(tool("execute", command=f"python {FOLDER}\\build.py --n 3")), "once")

    def test_run_dangerous_asked(self):
        for command in ("del /q *.tmp", "rm -rf out", "curl https://x.y", "pip install foo", "git push",
                        "python -c \"import shutil; shutil.rmtree('a')\"", "Remove-Item a", "winget install x",
                        "python C:\\Other\\evil.py", "type ..\\secret.txt"):
            self.assertIsNone(self.decide(tool("execute", command=command)), command)

    def test_invisible_command_asked(self):
        self.assertIsNone(self.decide(tool("execute", "")))

    def test_delete_and_fetch_always_asked(self):
        self.assertIsNone(self.decide(tool("delete", file_path=FOLDER + "\\a")))
        self.assertIsNone(self.decide(tool("fetch", url="https://a.b")))

    def test_mkga_tools_not_decided_here(self):
        self.assertIsNone(self.decide(tool("other", "mcp__mkga__recipe_create")))
        self.assertFalse(fg.offered(tool("other", "mcp__mkga__recipe_create")))

    def test_no_folders_no_decision(self):
        self.assertIsNone(fg.decide(tool("execute", command="python a.py"), OPTIONS, [])[0])

    def test_needs_allow_option(self):
        self.assertIsNone(fg.decide(tool("execute", command="python a.py"), [OPTIONS[1]], [FOLDER])[0])

    def test_offer_and_proposal(self):
        self.assertTrue(fg.offered(tool("execute", command="python a.py")))
        self.assertFalse(fg.offered(tool("delete")))
        self.assertEqual(fg.proposed_folder(tool("edit", file_path=FOLDER + "\\a\\b.py"), "W"), FOLDER + "\\a")
        self.assertEqual(fg.proposed_folder(tool("execute", command="x"), "W"), "W")


class StoreTests(unittest.TestCase):
    def test_add_load_remove_and_session_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, log = Path(tmp) / "acp" / "folder_grants.json", []
            begin = lambda title: _Session(log, title)
            self.assertIsNotNone(fg.add_always("claude-code", FOLDER, begin, path))
            self.assertIsNone(fg.add_always("claude-code", "c:/work/project", begin, path))   # уже есть
            self.assertEqual(fg.load_always("claude-code", path), [FOLDER])
            self.assertEqual(fg.load_always("codex", path), [])
            with self.assertRaises(ValueError):
                fg.add_always("claude-code", "C:\\", begin, path)
            allow = {fg.session_key("D:\\Tmp\\x"), "mkga_read"}
            self.assertEqual(fg.active_folders(allow, [FOLDER, "d:/tmp/x"]), ["D:\\Tmp\\x", FOLDER])
            self.assertIsNotNone(fg.remove_always("claude-code", FOLDER, begin, path))
            self.assertEqual(fg.load_always("claude-code", path), [])
            self.assertIsNone(fg.remove_always("claude-code", FOLDER, begin, path))
            self.assertEqual(len(log), 2)

    def test_broken_store_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f.json"
            path.write_text("{oops", encoding="utf-8")
            self.assertEqual(fg.load_always("claude-code", path), [])


class BridgeTests(unittest.TestCase):
    """Мост окна: разрешённая папка снимает вопрос, остальное доходит до карточки."""

    class Window:
        def __init__(self):
            self.posts = []
            self.cards = []

        def post(self, *args):
            self.posts.append(args)
            if args[0] == "acp_permission":
                args[1]["reply"]("once")          # человек нажал «Разрешить»

    def setUp(self):
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mods" / "agent"))
        self.addCleanup(sys.path.remove, sys.path[0])
        from mkga_agent.acp_ui import AcpBridge

        self.window = self.Window()
        self.bridge = AcpBridge(self.window)
        self.bridge._key = ("conv", "claude-code")

    def ask(self, t):
        import threading

        return self.bridge._ask_permission(t, OPTIONS, threading.Event())

    def kinds(self):
        return [item[0] for item in self.window.posts]

    def test_card_without_grant_then_silent_with_grant_then_card_after_revoke(self):
        t = tool("execute", "python build.py", command="python build.py")
        self.assertEqual(self.ask(t), "once")
        self.assertIn("acp_permission", self.kinds())
        self.window.posts.clear()
        self.bridge.session_allow.add(fg.session_key(FOLDER))
        self.assertEqual(self.ask(t), "once")
        self.assertNotIn("acp_permission", self.kinds())
        self.assertTrue(any("Разрешено в папке" in str(item[1]) for item in self.window.posts))
        self.window.posts.clear()
        self.ask(tool("execute", "curl x", command="curl https://x.y"))
        self.assertIn("acp_permission", self.kinds())
        self.window.posts.clear()
        self.bridge.session_allow.discard(fg.session_key(FOLDER))     # отзыв
        self.ask(t)
        self.assertIn("acp_permission", self.kinds())


if __name__ == "__main__":
    unittest.main()
