"""A34: версии автоматизации («Доработать») и объединение («Объединить») без КОМПАС."""

import os
import tempfile
import unittest
from pathlib import Path

from mkga import automations as A
from mkga.ai import automation_prompts as P
from mkga.core.safe_io import BackupStore
from mkga.mcp import automation_tools as T
from mkga.mcp.tools import ToolEnv

WRITE = '''
def run(ctx, params):
    with ctx.session("{title}") as s:
        s.write_text(params["folder"] + "/{file}", "n=%s" % params["n"])
    return "{ret}"
'''
FAIL = '''
def run(ctx, params):
    with ctx.session("Запись до сбоя") as s:
        s.write_text(params["folder"] + "/partial.txt", "x")
    raise RuntimeError("упал")
'''
P1 = [{"name": "folder", "label": "Папка", "type": "folder"},
      {"name": "n", "label": "Число", "type": "int", "default": 3}]
P2 = [{"name": "folder", "label": "Папка", "type": "folder"},
      {"name": "n", "label": "Число", "type": "float", "default": 1.5},
      {"name": "extra", "label": "Ещё", "type": "text", "default": "e"}]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        os.environ["MKGA_HOME"] = str(self.root / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        self.store = BackupStore(self.root / "backups", trash=lambda p: p.unlink())
        self.out = self.root / "out"
        self.out.mkdir()

    def make(self, name, code, params=P1):
        auto = A.build(name, code, params=params, needs_kompas=False)
        A.save(auto, self.store)
        return A.load(A.automations_dir() / auto.id)

    def env(self, allow=True):
        self.proposals = []

        def confirm(p):
            self.proposals.append(p)
            return allow
        return ToolEnv(kompas=lambda: None, confirm=confirm, store=self.store, work_dir=self.root / "w")


class VersionTests(Base):
    def test_replace_keeps_previous_and_restore_returns_it(self):
        first = self.make("Дело", WRITE.format(title="A", file="a.txt", ret="1"))
        self.assertEqual(first.version, 1)
        v2 = A.build("Дело", WRITE.format(title="B", file="b.txt", ret="2"), params=P1, needs_kompas=False)
        A.save(v2, self.store, replace=True)
        cur = A.load(first.path)
        self.assertEqual((cur.version, A.list_versions(cur)), (2, [1]))
        self.assertIn("a.txt", A.load_version(cur, 1).code)
        again = A.restore_version(cur, 1, self.store)
        self.assertEqual(again.version, 3)
        cur = A.load(first.path)
        self.assertIn("a.txt", cur.code)
        self.assertEqual(A.list_versions(cur), [1, 2])
        self.assertIn("b.txt", A.load_version(cur, 2).code)
        with self.assertRaises(A.AutomationError):
            A.load_version(cur, 9)

    def test_versions_not_listed_and_deleted_with_automation(self):
        auto = self.make("Дело", WRITE.format(title="A", file="a.txt", ret="1"))
        A.save(A.build("Дело", WRITE.format(title="B", file="b.txt", ret="2"), params=P1), self.store, replace=True)
        self.assertEqual([a.id for a in A.list_all()], ["delo"])
        A.delete(A.load(auto.path), self.store)
        self.assertEqual(A.list_all(), [])
        self.assertFalse((auto.path / A.VERSIONS / "1" / A.SCRIPT).exists())

    def test_tools_get_replace_restore(self):
        env = self.env()
        T.automation_save(env, {"name": "Дело", "code": WRITE.format(title="A", file="a.txt", ret="1"), "params": P1})
        r = T.automation_save(env, {"name": "Дело", "code": WRITE.format(title="B", file="b.txt", ret="2"),
                                    "params": P1, "replace": True})
        self.assertIn("версия 2", r.text())
        got = T.automation_get(env, {"id": "delo"}).text()
        self.assertIn("b.txt", got)
        self.assertIn("прежние версии: 1", got)
        self.assertIn("a.txt", T.automation_get(env, {"id": "delo", "version": 1}).text())
        denied = self.env(False)
        T.automation_restore(denied, {"id": "delo", "version": 1})
        self.assertEqual(A.load(A.automations_dir() / "delo").version, 2)
        r = T.automation_restore(env, {"id": "delo", "version": 1})
        self.assertIn("версия 3", r.text())
        self.assertIn("a.txt", A.load(A.automations_dir() / "delo").code)
        self.assertIn("нет версии", T.automation_restore(env, {"id": "delo", "version": 7}).text())

    def test_replace_note_mentions_versions(self):
        env = self.env()
        T.automation_save(env, {"name": "Дело", "code": WRITE.format(title="A", file="a.txt", ret="1"), "params": P1})
        T.automation_save(env, {"name": "Дело", "code": WRITE.format(title="B", file="b.txt", ret="2"),
                                "params": P1, "replace": True})
        self.assertIn("будет 2", self.proposals[-1]["note"])


class MergeTests(Base):
    def test_params_merge_same_and_conflicting(self):
        a = self.make("Один", WRITE.format(title="A", file="a.txt", ret="1"), P1)
        b = self.make("Два", WRITE.format(title="B", file="b.txt", ret="2"), P2)
        params, maps = A.merge_params([a, b])
        self.assertEqual([p.name for p in params], ["folder", "n", "s2_n", "extra"])
        self.assertEqual(maps, [{"folder": "folder", "n": "n"}, {"folder": "folder", "n": "s2_n", "extra": "extra"}])

    def test_merge_runs_in_order_with_shared_field(self):
        a = self.make("Один", WRITE.format(title="A", file="a.txt", ret="1"))
        b = self.make("Два", WRITE.format(title="B", file="b.txt", ret="2"))
        m = A.merge([a, b], "Оба")
        self.assertEqual([p.name for p in m.params], ["folder", "n"])
        self.assertFalse(m.needs_kompas)
        log: list[str] = []
        ctx = A.make_context(m, log=log.append, store=self.store)
        self.assertEqual(A.run(m, {"folder": str(self.out), "n": 4}, ctx), "1; 2")
        self.assertEqual((self.out / "a.txt").read_text(), "n=4")
        self.assertEqual((self.out / "b.txt").read_text(), "n=4")
        self.assertTrue(log[0].startswith("Шаг 1 из 2") and log[1].startswith("Шаг 2 из 2"))

    def test_failure_rolls_back_earlier_steps(self):
        a = self.make("Один", WRITE.format(title="A", file="a.txt", ret="1"))
        bad = self.make("Сбой", FAIL)
        m = A.merge([a, bad], "Оба со сбоем")
        ctx = A.make_context(m, log=lambda _t: None, store=self.store)
        with self.assertRaises(A.AutomationError) as cm:
            A.run(m, {"folder": str(self.out), "n": 1}, ctx)
        self.assertIn("Шаг 2 «Сбой»", str(cm.exception))
        self.assertIn("откачено", str(cm.exception))
        self.assertFalse((self.out / "a.txt").exists())
        self.assertFalse((self.out / "partial.txt").exists())

    def test_merge_rejects_bad_input_and_guard(self):
        a = self.make("Один", WRITE.format(title="A", file="a.txt", ret="1"))
        with self.assertRaises(A.AutomationError):
            A.merge([a], "Один")
        with self.assertRaises(A.AutomationError):
            A.merge([a, a], "Дважды")
        glob = A.build("Глоб", "X = 1\ndef run(ctx, params):\n    global X\n    X = 2\n")
        with self.assertRaises(A.AutomationError):
            A.merge([a, glob], "Глобальный")

    def test_tool_merge_confirm_and_save(self):
        self.make("Один", WRITE.format(title="A", file="a.txt", ret="1"))
        self.make("Два", WRITE.format(title="B", file="b.txt", ret="2"))
        denied = T.automation_merge(self.env(False), {"ids": ["odin", "dva"], "name": "Оба"})
        self.assertIn("отклонил", denied.text())
        self.assertEqual(len(A.list_all()), 2)
        env = self.env()
        r = T.automation_merge(env, {"ids": ["odin", "dva"], "name": "Оба"})
        self.assertIn("сохранена", r.text())
        self.assertIn("1. Один", self.proposals[0]["note"])
        self.assertEqual(len(A.list_all()), 3)
        self.assertIn("уже есть", T.automation_merge(env, {"ids": ["odin", "dva"], "name": "Оба"}).text())
        self.assertIn("нет", T.automation_merge(env, {"ids": ["odin", "net"], "name": "Х"}).text())


class PromptTests(Base):
    def test_prompts_point_to_new_tools(self):
        a = self.make("Один", WRITE.format(title="A", file="a.txt", ret="1"))
        b = self.make("Два", WRITE.format(title="B", file="b.txt", ret="2"))
        self.assertIn("automation_get", P.refine_prompt(a))
        self.assertIn("automation_merge", P.merge_prompt(a, b))
        self.assertIn("automation_restore", P.restore_prompt(a, 1))


if __name__ == "__main__":
    unittest.main()
