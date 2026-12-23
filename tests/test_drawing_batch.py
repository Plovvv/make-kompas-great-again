"""Чертежи пачкой (A29 + A36) на фейках: КОМПАС не нужен."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mkga import jobs
from mkga.core import drawing2d
from mkga.core.safe_io import BackupStore
from mkga.mcp import drawing_batch_tools as db
from mkga.mcp import drawing_tools as dt
from mkga.mcp.tools import ToolEnv, call_tool


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="mkga-batch-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        os.environ["MKGA_HOME"] = str(self.root / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        self.store = BackupStore(self.root / "backups")
        self.parts = []
        for name in ("a", "b", "c"):
            p = self.root / "parts" / f"{name}.m3d"
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"x")
            self.parts.append(p)
        self.fail_on: set[str] = set()
        self.asked = []
        self.answer = True
        patch = mock.patch.object(dt, "_source", self._source)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(dt, "_build", self._build)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(jobs.JobStore, "ensure_worker", lambda s, fake_kompas=False: True)
        patch.start()
        self.addCleanup(patch.stop)

    def _source(self, env, arguments):
        return None, Path(arguments["path"])

    def _build(self, env, kompas, path, arguments, render=True):
        if path.stem in self.fail_on:
            raise dt._Refused(f"в детали {path.stem} нет геометрии")
        report = drawing2d.Report(sheet_format="A3", scale=1.0, views=["front"], dimensions=3,
                                  warnings=["мелкий размер"] if path.stem == "b" else [])
        return dt._Built(report, b"cdw:" + path.stem.encode(), b"")

    def env(self, source="mcp", cancelled=lambda: False):
        def confirm(proposal):
            self.asked.append(proposal)
            return self.answer
        return ToolEnv(kompas=lambda: None, confirm=confirm, store=self.store, work_dir=self.root / "work",
                       output_dir=self.root / "out", log=lambda t: None, source=source, cancelled=cancelled)

    def args(self, **kw):
        return dict(paths=[str(p) for p in self.parts], **kw)


class SubmitTest(Base):
    def test_one_confirmation_and_one_job_step(self):
        self.parts[1].with_suffix(".cdw").write_bytes(b"old")
        res = db.drawing_batch(self.env(), self.args(format="A4"))
        self.assertFalse(res.is_error, res.text())
        self.assertEqual(len(self.asked), 1)
        text = " ".join(c["path"] for c in self.asked[0]["changes"])
        self.assertIn("b.cdw: пропустить", text)
        self.assertIn("a.cdw: создать", text)
        (job,) = jobs.JobStore().list()
        self.assertEqual(len(job.steps), 1)
        self.assertEqual(job.steps[0]["tool"], "drawing_batch")
        self.assertEqual(job.steps[0]["arguments"]["format"], "A4")
        self.assertEqual(len(job.steps[0]["arguments"]["paths"]), 3)
        self.assertFalse(self.parts[0].with_suffix(".cdw").exists())     # в момент постановки ничего не записано

    def test_refused_and_bad_input(self):
        self.answer = False
        res = db.drawing_batch(self.env(), self.args())
        self.assertIn("отклонил", res.text())
        self.assertEqual(jobs.JobStore().list(), [])
        self.assertTrue(db.drawing_batch(self.env(), {}).is_error)
        self.assertTrue(db.drawing_batch(self.env(), {"paths": ["relative.m3d"]}).is_error)
        no_window = ToolEnv(kompas=lambda: None, confirm=None)
        self.assertTrue(db.drawing_batch(no_window, self.args()).is_error)

    def test_duplicates_collapse_and_limit(self):
        paths, _ = db._resolve(self.env(), {"paths": [str(self.parts[0]), str(self.parts[0]).upper() if os.name == "nt" else str(self.parts[0])]})
        self.assertEqual(len(paths), 1)
        with mock.patch.object(db, "MAX_PARTS", 2):
            with self.assertRaises(ValueError):
                db._resolve(self.env(), self.args())

    def test_assembly_gives_each_part_once(self):
        asm = self.root / "x.a3d"
        asm.write_bytes(b"x")
        walk = mock.Mock(parts={"1": mock.Mock(path=self.parts[0]), "2": mock.Mock(path=self.parts[2])}, errors=["w"])
        with mock.patch("mkga.core.assembly_bulk.walk", return_value=walk), \
                mock.patch.object(db, "_connect", return_value=(object(), "")):
            paths, notes = db._resolve(self.env(), {"assembly": str(asm)})
        self.assertEqual(paths, [self.parts[0], self.parts[2]])
        self.assertEqual(notes, ["w"])


class RunTest(Base):
    def run_batch(self, **kw):
        return db.drawing_batch(self.env("job", kw.pop("cancelled", lambda: False)), self.args(**kw))

    def test_all_written_with_own_sessions(self):
        res = self.run_batch()
        self.assertFalse(res.is_error, res.text())
        for p in self.parts:
            self.assertEqual(p.with_suffix(".cdw").read_bytes(), b"cdw:" + p.stem.encode())
        self.assertEqual(len(self.store.sessions()), 3)
        self.assertEqual(len(res.log["files"]), 3)
        self.assertIn("готово 3", res.text())
        self.assertIn("Внимание: b.m3d: мелкий размер", res.text())

    def test_failure_does_not_stop_others(self):
        self.fail_on = {"a"}
        res = self.run_batch()
        self.assertFalse(res.is_error)
        self.assertFalse(self.parts[0].with_suffix(".cdw").exists())
        self.assertTrue(self.parts[2].with_suffix(".cdw").exists())
        self.assertIn("Ошибка: a.m3d: в детали a нет геометрии", res.text())

    def test_unexpected_exception_is_a_failure_of_one_part(self):
        original = self._build

        def boom(env, kompas, path, arguments, render=True):
            if path.stem == "b":
                raise RuntimeError("COM")
            return original(env, kompas, path, arguments, render)
        with mock.patch.object(dt, "_build", boom):
            res = self.run_batch()
        self.assertIn("RuntimeError: COM", res.text())
        self.assertTrue(self.parts[2].with_suffix(".cdw").exists())

    def test_existing_is_never_overwritten_without_replace(self):
        old = self.parts[0].with_suffix(".cdw")
        old.write_bytes(b"old")
        res = self.run_batch()
        self.assertEqual(old.read_bytes(), b"old")
        self.assertIn("Пропущено: a.m3d", res.text())
        self.run_batch(replace=True)
        self.assertEqual(old.read_bytes(), b"cdw:a")

    def test_all_failed_is_an_error_step(self):
        self.fail_on = {"a", "b", "c"}
        self.assertTrue(self.run_batch().is_error)

    def test_cancel_stops_and_step_reports_error(self):
        calls = {"n": 0}

        def cancelled():
            calls["n"] += 1
            return calls["n"] > 1
        res = self.run_batch(cancelled=cancelled)
        self.assertTrue(res.is_error)
        self.assertIn("Отменено", res.text())
        self.assertTrue(self.parts[0].with_suffix(".cdw").exists())
        self.assertFalse(self.parts[2].with_suffix(".cdw").exists())

    def test_job_runner_cancel_rolls_back_drawings(self):
        """Через настоящий run_job: отмена посередине пакета даёт статус «отменено» и откат сделанных чертежей."""
        from mkga.mcp import job_tools
        from mkga.mcp.worker import ComWorker
        store = jobs.JobStore()
        job = store.submit("пакет", [{"tool": "drawing_batch", "arguments": dict(paths=[str(p) for p in self.parts])}])
        worker = ComWorker()
        self.addCleanup(worker.shutdown)
        env = self.env()
        runner = job_tools.make_step_runner(env, db.TOOLS, worker)
        count = {"n": 0}

        def cancelling(tool, arguments, cancelled):
            def flag():
                count["n"] += 1
                if count["n"] > 1:
                    store.request_cancel(job.id)
                return count["n"] > 1
            return runner(tool, arguments, flag)
        undone = []
        end = jobs.run_job(store, job.id, cancelling, undone.append)
        self.assertEqual(end.status, jobs.CANCELLED)
        self.assertTrue(end.rolled_back)
        self.assertEqual(len(undone), 1)             # откатывается сессия уже сделанного чертежа
        self.assertEqual(undone, end.sessions)

    def test_through_call_tool_in_job_mode_skips_busy_check(self):
        res = call_tool(self.env("job"), db.TOOLS, "drawing_batch", self.args())
        self.assertFalse(res.is_error, res.text())


if __name__ == "__main__":
    unittest.main()
