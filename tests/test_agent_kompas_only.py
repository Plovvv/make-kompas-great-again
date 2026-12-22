"""T17: ИИ-агент строит детали только в КОМПАС (сторонние CAD и импорт STEP запрещены)."""

import sys
import tempfile
import unittest
from pathlib import Path

from mkga.ai import acp, cad_guard, chat, knowledge
from mkga.core import inspect3d
from mkga.core.kompas import Kompas, KompasError
from mkga.mcp import server

FAKE_AGENT = Path(__file__).with_name("fake_acp_agent.py")
OPTIONS = [{"optionId": "allow_once", "kind": "allow_once"}, {"optionId": "reject_once", "kind": "reject_once"}]


def reason(kind, arguments=None, title="x"):
    return cad_guard.forbidden_reason({"title": title, "kind": kind, "arguments": arguments or {}})


class ForbiddenTests(unittest.TestCase):
    def test_commands(self):
        for command in ("freecadcmd make.py", 'python -c "import FreeCAD"', "pip install cadquery",
                        "openscad -o a.stl a.scad", "blender --background", 'start "" part.STEP',
                        "python -c \"from OCC.Core import gp\""):
            self.assertIsNotNone(reason("execute", {"command": command}), command)
            self.assertIsNotNone(reason("execute", title=command), command)
        self.assertIsNotNone(reason("execute", {"command": ["bash", "-lc", "freecadcmd a.py"]}))

    def test_writes_and_foreign_mcp(self):
        self.assertIsNotNone(reason("edit", {"file_path": "C:/w/part.step", "content": "ISO-10303-21;"}))
        self.assertIsNotNone(reason("edit", {"path": "a/b.STL"}))
        self.assertIsNotNone(reason("edit", {"file_path": "m.py", "content": "import cadquery as cq\n"}))
        self.assertIsNotNone(reason("other", title="mcp__freecad__create_body"))
        self.assertIsNotNone(reason("edit", {"locations": [{"path": "a.stp"}]}))
        self.assertIsNotNone(reason("edit", {"changes": {"a.iges": {}}}))

    def test_allowed(self):
        self.assertIsNone(reason("execute", {"command": "dir C:\\w"}))
        self.assertIsNone(reason("execute", {"command": 'python -c "a.step(1); print(self.objects)"'}))
        self.assertIsNone(reason("edit", {"file_path": "part.mkga.json", "content": "{}"}))
        self.assertIsNone(reason("edit", {"file_path": "notes.md", "content": "не FreeCAD"}))
        self.assertIsNone(reason("search", {"query": "freecad step"}))
        self.assertIsNone(reason("other", {"name": "blender"}, title="mcp__mkga__recipe_preview"))


class PromptTests(unittest.TestCase):
    def test_rule_in_prompts(self):
        rule = cad_guard.KOMPAS_ONLY_RULE
        self.assertIn(rule, server.INSTRUCTIONS)
        self.assertIn(rule, chat.SYSTEM_PROMPT)
        self.assertIn(rule, acp.CLAUDE_APPEND_PROMPT)
        self.assertIn("Операция без истории", knowledge.guide_short())

    def test_claude_deny_rules(self):
        meta = acp.session_meta(acp.agent_spec("claude-code"))
        rules = meta["claudeCode"]["options"]["disallowedTools"]
        for rule in ("Bash(*freecad*)", "PowerShell(*cadquery*)", "Edit(**/*.step)", "Bash(*.stp)"):
            self.assertIn(rule, rules)


class AcpRefusalTests(unittest.TestCase):
    def test_refused_without_asking(self):
        """Поддельный агент просит записать файл STEP: отказ без карточки, причина уходит в окно."""
        script = FAKE_AGENT.read_text(encoding="utf-8").replace("C:/x/a.txt", "C:/x/part.step")
        with tempfile.TemporaryDirectory() as tmp:
            agent = Path(tmp) / "agent.py"
            agent.write_text(script, encoding="utf-8")
            session = acp.AcpSession(acp.agent_spec("claude-code"), cwd=tmp,
                                     command=[sys.executable, str(agent), "permission"])
            asked, events = [], []
            try:
                session.start()
                messages = session.prompt("сделай", events.append,
                                          lambda tool, options: asked.append(tool) or "allow_once")
            finally:
                session.close()
        self.assertEqual(asked, [])
        self.assertIn("blocked", [event["type"] for event in events])
        self.assertIn("отклонено", str(messages))


class CoreTests(unittest.TestCase):
    def test_open_document_refuses_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.step"
            path.write_text("ISO-10303-21;", encoding="utf-8")
            with self.assertRaisesRegex(KompasError, "не документ КОМПАС"):
                Kompas.open_document(None, path)

    def test_history_warning(self):
        imported = [{"kind": "other", "name": "Open CASCADE STEP translator 7.8 1"},
                    {"kind": "other", "name": "Операция без истории:1"}]
        self.assertEqual(inspect3d.history_warning(imported), inspect3d.NO_HISTORY_WARNING)
        self.assertIsNone(inspect3d.history_warning([{"kind": "sketch", "name": "Эскиз:1"},
                                                     {"kind": "extrusion", "name": "Выдавливание:1"}]))


if __name__ == "__main__":
    unittest.main()
