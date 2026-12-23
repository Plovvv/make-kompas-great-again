import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from mkga import automations as A
from mkga.core.safe_io import BackupStore
from mkga.mcp import automation_tools as T
from mkga.mcp.tools import ToolEnv

GOOD = '''
def run(ctx, params):
    with ctx.session("Запись") as s:
        s.write_text(params["folder"] + "/out.txt", "n=%d" % params["n"])
    return "ok"
'''
PARAMS = [{"name": "folder", "label": "Папка", "type": "folder"},
          {"name": "n", "label": "Число", "type": "int", "default": 3}]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        os.environ["MKGA_HOME"] = str(self.root / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        self.store = BackupStore(self.root / "backups", trash=lambda p: p.unlink())


class CoreTests(Base):
    def test_build_rejects_unsafe_and_bad_code(self):
        with self.assertRaises(A.AutomationError):
            A.build("Плохо", "import os\ndef run(ctx, params):\n    os.remove('x')\n")
        with self.assertRaises(A.AutomationError):
            A.build("Нет run", "x = 1\n")
        with self.assertRaises(A.AutomationError):
            A.build("Синтаксис", "def run(ctx, params:\n")

    def test_params_coercion(self):
        auto = A.build("Тест", GOOD, params=PARAMS)
        self.assertEqual(A.resolve_params(auto, {"folder": "/a"}), {"folder": "/a", "n": 3})
        self.assertEqual(A.resolve_params(auto, {"folder": "/a", "n": "7"})["n"], 7)
        for bad in ({}, {"folder": "/a", "n": "x"}, {"folder": "/a", "z": 1}, {"folder": "/../b"}):
            with self.assertRaises(A.AutomationError):
                A.resolve_params(auto, bad)

    def test_save_load_run_undo_delete(self):
        auto = A.build("Чертежи в PDF", GOOD, description="d", category="Чертежи", params=PARAMS)
        self.assertEqual(auto.id, "chertezhi-v-pdf")
        A.save(auto, self.store)
        with self.assertRaises(A.AutomationError):
            A.save(auto, self.store)
        loaded = A.list_all()
        self.assertEqual([a.id for a in loaded], ["chertezhi-v-pdf"])
        self.assertEqual(len(A.search(loaded, "чертеж")), 1)
        self.assertEqual(A.search(loaded, "нет"), [])
        out = self.root / "out"
        out.mkdir()
        ctx = A.make_context(loaded[0], store=self.store)
        self.assertEqual(A.run(loaded[0], {"folder": str(out), "n": 5}, ctx), "ok")
        self.assertEqual((out / "out.txt").read_text(), "n=5")
        sid = self.store.sessions()[0].id            # последняя сессия: запись скрипта
        self.store.undo(sid)
        self.assertFalse((out / "out.txt").exists())
        A.delete(loaded[0], self.store)
        self.assertEqual(A.list_all(), [])

    def test_run_rechecks_guard_on_disk_change(self):
        auto = A.build("Тест", GOOD, params=PARAMS)
        folder = A.save(auto, self.store)
        (folder / A.SCRIPT).write_text("import os\ndef run(ctx, params):\n    os.remove('x')\n", encoding="utf-8")
        with self.assertRaises(A.AutomationError):
            A.run(A.load(folder), {"folder": "/a"}, None)

    def test_zip_roundtrip_and_rejects(self):
        auto = A.build("Обмен", GOOD, params=PARAMS)
        target = self.root / "x.zip"
        A.export_zip(auto, target, self.store)
        back = A.read_zip(target)
        self.assertEqual((back.name, back.code), (auto.name, auto.code))
        bad = self.root / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr(A.MANIFEST, json.dumps({"name": "x"}))
            z.writestr(A.SCRIPT, "import os\ndef run(ctx, params):\n    os.remove('x')\n")
        with self.assertRaises(A.AutomationError):
            A.read_zip(bad)
        extra = self.root / "extra.zip"
        with zipfile.ZipFile(extra, "w") as z:
            z.writestr(A.MANIFEST, "{}")
            z.writestr(A.SCRIPT, GOOD)
            z.writestr("../evil.py", "x")
        with self.assertRaises(A.AutomationError):
            A.read_zip(extra)


class ToolTests(Base):
    def env(self, allow=True):
        self.proposals = []

        def confirm(p):
            self.proposals.append(p)
            return allow
        return ToolEnv(kompas=lambda: None, confirm=confirm, store=self.store, work_dir=self.root / "w")

    def args(self):
        return {"name": "Тест", "code": GOOD, "params": PARAMS, "description": "d"}

    def test_save_denied_writes_nothing(self):
        r = T.automation_save(self.env(False), self.args())
        self.assertFalse(r.is_error if hasattr(r, "is_error") else False)
        self.assertEqual(A.list_all(), [])
        self.assertIn("def run", self.proposals[0]["note"])

    def test_save_list_run(self):
        env = self.env()
        T.automation_save(env, self.args())
        self.assertIn("test", T.automation_list(env, {}).text())
        out = self.root / "o"
        out.mkdir()
        r = T.automation_run(env, {"id": "test", "params": {"folder": str(out)}})
        self.assertIn("Готово", r.text())
        self.assertTrue((out / "out.txt").exists())

    def test_save_rejects_unsafe_before_confirm(self):
        env = self.env()
        r = T.automation_save(env, {"name": "x", "code": "import os\ndef run(ctx, params):\n    os.remove('a')\n"})
        self.assertIn("не принята", r.text())
        self.assertEqual(self.proposals, [])

    def test_no_confirm_window_means_refusal(self):
        env = self.env()
        env.confirm = None
        self.assertIn("недоступно", T.automation_save(env, self.args()).text())


if __name__ == "__main__":
    unittest.main()


class FakeKompasFlowTests(Base):
    def test_saved_script_runs_twice_with_other_sizes(self):
        from mkga.core.fake import make_fake_kompas
        from tests.automation_samples import PLATE_CODE, PLATE_NAME, PLATE_PARAMS
        kompas = make_fake_kompas()
        env = ToolEnv(kompas=lambda: kompas, confirm=lambda p: True, store=self.store, work_dir=self.root / "w")
        r = T.automation_save(env, {"name": PLATE_NAME, "code": PLATE_CODE, "params": PLATE_PARAMS})
        self.assertIn("сохранена", r.text())
        for size, vol in (((40, 30, 5), 6000.0), ((10, 10, 2), 200.0)):
            out = self.root / f"o{size[0]}"
            out.mkdir()
            r = T.automation_run(env, {"id": "plita-po-razmeram", "params": dict(
                w=size[0], h=size[1], t=size[2], folder=str(out))})
            self.assertIn(f"Результат: {vol}", r.text(), r.text())
            self.assertEqual(len(list(out.glob("*.m3d"))), 1)
