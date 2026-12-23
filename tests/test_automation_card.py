"""A34: карточка «Запустить / Код / Экспорт» после automation_save и запуск фоновым заданием. КОМПАС не нужен."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga import automations, jobs
from mkga.ai import automation_card
from mkga.core.safe_io import BackupStore
from mkga.mcp import automation_tools
from mkga.mcp.tools import DATA_MARKER, ToolEnv
from tests.automation_samples import PLATE_CODE, PLATE_NAME, PLATE_PARAMS
from tests.test_ui import display_available

ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = ROOT / "mods" / "agent"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"MKGA_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.backups = BackupStore(self.root / "backups", trash=lambda p: Path(p).unlink())
        self.auto = automations.build(PLATE_NAME, PLATE_CODE, params=PLATE_PARAMS)
        automations.save(self.auto, self.backups)

    def message(self, tool="automation_save", data=None, is_error=False):
        text = "Сохранена\n" + DATA_MARKER + "\n" + json.dumps(data if data is not None else
                                                              {"automation": {"id": self.auto.id, "name": self.auto.name}})
        return {"role": "tool", "tool_call_id": "a1", "name": tool, "is_error": is_error,
                "content": [{"type": "text", "text": text}]}


class FindSavedTests(Base):
    def test_save_result_gives_id(self):
        self.assertEqual(automation_card.find_saved("automation_save", self.message()), self.auto.id)
        self.assertEqual(automation_card.find_saved("mcp__mkga__automation_save", self.message()), self.auto.id)

    def test_other_tool_error_or_no_data(self):
        self.assertIsNone(automation_card.find_saved("recipe_create", self.message()))
        self.assertIsNone(automation_card.find_saved("automation_save", self.message(is_error=True)))
        self.assertIsNone(automation_card.find_saved("automation_save", self.message(data={})))

    def test_tool_returns_data(self):
        env = ToolEnv(kompas=lambda: None, confirm=lambda proposal: True, store=self.backups, work_dir=self.root / "w")
        result = automation_tools.automation_save(env, {"name": "Вторая", "code": "def run(ctx, params):\n    return 1\n"})
        self.assertFalse(result.is_error)
        self.assertEqual(automation_card.find_saved("automation_save", result), "vtoraya")


class BackgroundTests(Base):
    def test_steps_use_resolved_params(self):
        steps = automation_card.background_steps(self.auto, {"w": "50", "folder": str(self.root)})
        self.assertEqual(steps[0]["tool"], "automation_run")
        args = steps[0]["arguments"]
        self.assertEqual(args["id"], self.auto.id)
        self.assertEqual(args["params"]["w"], 50.0)
        self.assertEqual(args["params"]["h"], 30.0)

    def test_missing_field_is_error(self):
        with self.assertRaises(automations.AutomationError):
            automation_card.background_steps(self.auto, {})

    def test_submit_queues_job(self):
        store = jobs.JobStore(self.root / "jobs")
        job = automation_card.submit_background(self.auto, {"folder": str(self.root)}, store, start_worker=False)
        loaded = store.load(job.id)
        self.assertEqual(loaded.status, jobs.QUEUED)
        self.assertEqual(loaded.steps[0]["tool"], "automation_run")


@unittest.skipUnless(display_available(), "нужен дисплей для tkinter")
class CardWindowTests(Base):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from mkga.ui.theme import LIGHT
        from mkga.ui import theme
        from mkga_agent.automation_ui import AutomationCard
        self.root_tk = tk.Tk()
        self.addCleanup(self.root_tk.destroy)
        self.theme = theme.apply_theme(self.root_tk, LIGHT)
        self.Card = AutomationCard

    def test_card_run_submits(self):
        calls = []
        card = self.Card(self.root_tk, self.auto, self.theme, on_submit=lambda a, v: calls.append(v) or jobs.Job("j1", "t", []))
        card.run()
        dialog = card.dialog
        dialog.vars["folder"].set(str(self.root))
        self.assertTrue(dialog.submit())
        self.assertEqual(calls[0]["folder"], str(self.root))
        self.assertIn("j1", dialog.status.cget("text"))
        dialog.destroy()

    def test_dialog_shows_validation_error(self):
        def refuse(auto, values):
            raise automations.AutomationError("заполните поле")
        card = self.Card(self.root_tk, self.auto, self.theme, on_submit=refuse)
        card.run()
        self.assertFalse(card.dialog.submit())
        self.assertIn("заполните", card.dialog.status.cget("text"))
        card.dialog.destroy()


@unittest.skipUnless(display_available(), "нужен дисплей для tkinter")
class AgentRenderTests(Base):
    def test_save_result_adds_card_in_agent_window(self):
        from mkga.ai.config import Config, Provider
        from mkga.ai.credentials import MemoryKeyStore
        from mkga.ai.history import HistoryStore
        from mkga.runner import ModContext
        from mkga.ui.theme import LIGHT
        from mkga_agent.automation_ui import AutomationCard
        from mkga_agent.ui import AgentWindow
        config = Config(providers=[Provider(name="Тест", kind="openai_compatible", base_url="http://127.0.0.1:9",
                                            model="m1", models=["m1"])], active="Тест")
        config.path = self.root / "providers.json"
        config.save()
        ctx = ModContext(mod_dir=self.root, data_dir=self.root / "data", mod_id="agent", connect=lambda: None)
        window = AgentWindow(ctx, palette=LIGHT, config=config, history=HistoryStore(self.root / "conv"),
                             keys=MemoryKeyStore(), tools=[], auto_kompas=False)
        self.addCleanup(window.close)
        window.render.add_tool_result("a1", "automation_save", False, self.message())
        window.root.update()
        cards = [c for c in window.text.winfo_children() if isinstance(c, AutomationCard)]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].auto.id, self.auto.id)


if __name__ == "__main__":
    unittest.main()
