"""Фоновые задания (A36): очередь, отмена с откатом, исполнитель, инструменты. КОМПАС не нужен."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from mkga import jobs
from mkga.core.safe_io import BackupStore
from mkga.jobs import JobError, JobStore, StepResult
from mkga.mcp import job_tools
from mkga.mcp.tools import Tool, ToolEnv, call_tool, text_result

ROOT = Path(__file__).resolve().parent.parent


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.store = JobStore(self.root / "jobs")
        self.backups = BackupStore(self.root / "backups", trash=lambda p: Path(p).unlink())
        patch = mock.patch.dict(os.environ, {"MKGA_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)

    def writer(self, step_files: list[Path]):
        """Исполнитель шагов: каждый шаг пишет файл сессией отката."""
        def runner(tool, arguments, cancelled):
            target = self.root / arguments["name"]
            session = self.backups.begin("test", f"шаг {arguments['name']}")
            session.write_text(target, "x")
            session.commit()
            step_files.append(target)
            return StepResult(tool, True, f"записан {target.name}", [str(target)], [session.info.id])
        return runner


class RunJobTest(Base):
    def steps(self, n):
        return [{"tool": "write", "arguments": {"name": f"f{i}.txt"}} for i in range(n)]

    def test_done(self):
        job = self.store.submit("три файла", self.steps(3))
        made = []
        out = jobs.run_job(self.store, job.id, self.writer(made), self.backups.undo)
        self.assertEqual(out.status, jobs.DONE)
        self.assertEqual((out.step, len(out.sessions), len(out.files)), (3, 3, 3))
        self.assertTrue(all(p.exists() for p in made))
        self.assertIn("Конец: готово", "\n".join(self.store.read_log(job.id)))

    def test_cancel_in_the_middle_rolls_back(self):
        job = self.store.submit("пять файлов", self.steps(5))
        made = []
        inner = self.writer(made)

        def runner(tool, arguments, cancelled):
            result = inner(tool, arguments, cancelled)
            if len(made) == 2:
                self.store.request_cancel(job.id)       # человек нажал «Отменить» во время шага 2
            return result

        out = jobs.run_job(self.store, job.id, runner, self.backups.undo)
        self.assertEqual(out.status, jobs.CANCELLED)
        self.assertEqual(out.step, 2)
        self.assertTrue(out.rolled_back)
        self.assertFalse(any(p.exists() for p in made))

    def test_failed_step_rolls_back_and_stops(self):
        job = self.store.submit("упадёт", self.steps(3))
        made = []
        inner = self.writer(made)

        def runner(tool, arguments, cancelled):
            if len(made) == 1:
                return StepResult(tool, False, "КОМПАС не ответил")
            return inner(tool, arguments, cancelled)

        out = jobs.run_job(self.store, job.id, runner, self.backups.undo)
        self.assertEqual(out.status, jobs.FAILED)
        self.assertEqual(out.error, "КОМПАС не ответил")
        self.assertTrue(out.rolled_back)
        self.assertFalse(made[0].exists())

    def test_exception_in_step_is_a_failure(self):
        job = self.store.submit("исключение", self.steps(1))

        def runner(tool, arguments, cancelled):
            raise RuntimeError("boom")

        out = jobs.run_job(self.store, job.id, runner, self.backups.undo)
        self.assertEqual(out.status, jobs.FAILED)
        self.assertIn("boom", out.error)

    def test_cancel_queued_job_is_immediate(self):
        job = self.store.submit("ждёт", self.steps(1))
        self.store.request_cancel(job.id)
        self.assertEqual(self.store.load(job.id).status, jobs.CANCELLED)
        with self.assertRaises(JobError):
            self.store.request_cancel(job.id)

    def test_rollback_finished(self):
        job = self.store.submit("два", self.steps(2))
        made = []
        jobs.run_job(self.store, job.id, self.writer(made), self.backups.undo)
        self.assertEqual(jobs.rollback_finished(self.store, job.id, self.backups.undo), [])
        self.assertFalse(any(p.exists() for p in made))
        self.assertTrue(self.store.load(job.id).rolled_back)
        with self.assertRaises(JobError):
            jobs.rollback_finished(self.store, job.id, self.backups.undo)

    def test_bad_ids_and_empty_jobs(self):
        with self.assertRaises(JobError):
            self.store.load("../x")
        with self.assertRaises(JobError):
            self.store.submit("пусто", [])


class WorkerLoopTest(Base):
    def test_jobs_run_in_order_and_worker_exits_idle(self):
        a = self.store.submit("первое", [{"tool": "write", "arguments": {"name": "a"}}])
        time.sleep(0.01)
        b = self.store.submit("второе", [{"tool": "write", "arguments": {"name": "b"}}])
        order = []
        inner = self.writer([])

        def runner(tool, arguments, cancelled):
            order.append(arguments["name"])
            return inner(tool, arguments, cancelled)

        done = jobs.serve_worker(self.store, runner, self.backups.undo, idle_seconds=0.1, poll=0.02)
        self.assertEqual((done, order), (2, ["a", "b"]))
        self.assertEqual(self.store.load(b.id).status, jobs.DONE)
        self.assertIsNone(self.store.worker_info())       # после выхода метка исполнителя снята

    def test_running_job_without_worker_is_interrupted(self):
        job = self.store.submit("оборвано", [{"tool": "write", "arguments": {"name": "a"}}])
        job.status = jobs.RUNNING
        self.store.save(job)
        self.assertIsNone(self.store.running())            # исполнителя нет
        self.store.fail_interrupted()
        self.assertEqual(self.store.load(job.id).status, jobs.FAILED)

    def test_busy_message_while_worker_alive(self):
        job = self.store.submit("идёт", [{"tool": "write", "arguments": {"name": "a"}}])
        job.status = jobs.RUNNING
        self.store.save(job)
        self.store.beat()
        self.addCleanup(self.store.beat, True)
        self.assertIn("Идёт фоновое задание «идёт»", jobs.busy_message(self.store))


class ToolsTest(Base):
    def setUp(self):
        super().setUp()
        self.store = JobStore()                      # MKGA_HOME уже подменён
        self.calls = []
        self.confirmations = []
        self.answer = True

        def handler(env, arguments):
            self.calls.append(arguments)
            return text_result("ok")

        self.fake = Tool("fake_write", "тест", {"type": "object", "properties": {"n": {"type": "integer"}},
                         "additionalProperties": False}, handler, writes=True)
        patch = mock.patch.object(job_tools, "all_tools", lambda: [self.fake])
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(JobStore, "ensure_worker", lambda s, fake_kompas=False: True)
        patch.start()
        self.addCleanup(patch.stop)

    def env(self, **kw):
        def confirm(proposal):
            self.confirmations.append(proposal)
            return self.answer
        return ToolEnv(kompas=lambda: None, confirm=confirm, store=self.backups, work_dir=self.root / "work",
                       output_dir=self.root / "out", log=lambda t: None, **kw)

    def test_submit_asks_once_for_the_whole_job(self):
        env = self.env()
        res = job_tools.job_submit(env, {"title": "три шага", "steps": [{"tool": "fake_write", "arguments": {"n": i}}
                                                                        for i in range(3)]})
        self.assertFalse(res.is_error, res.text())
        self.assertEqual(len(self.confirmations), 1)
        self.assertEqual(len(self.confirmations[0]["changes"]), 3)
        self.assertEqual(len(self.store.list()), 1)

    def test_submit_refused_and_bad_steps(self):
        self.answer = False
        env = self.env()
        res = job_tools.job_submit(env, {"steps": [{"tool": "fake_write"}]})
        self.assertIn("отклонил", res.text())
        self.assertEqual(self.store.list(), [])
        self.assertTrue(job_tools.job_submit(env, {"steps": [{"tool": "job_submit"}]}).is_error)
        self.assertTrue(job_tools.job_submit(env, {"steps": [{"tool": "nope"}]}).is_error)
        self.assertTrue(job_tools.job_submit(env, {"steps": [{"tool": "fake_write", "arguments": {"n": "x"}}]}).is_error)
        self.assertTrue(job_tools.job_submit(ToolEnv(kompas=lambda: None, confirm=None),
                                             {"steps": [{"tool": "fake_write"}]}).is_error)

    def test_step_runner_collects_sessions_and_skips_windows(self):
        def handler(env, arguments):
            self.assertTrue(env.confirm({}))          # окна шагов автоматически «да»
            self.assertEqual(env.source, "job")
            s = env.backups().begin("t", "шаг")
            s.write_text(self.root / "z.txt", "z")
            s.commit()
            result = text_result("записан z")
            result.log.update(files=[str(self.root / "z.txt")])
            return result

        tool = Tool("fake_write", "тест", {"type": "object"}, handler, writes=True)
        from mkga.mcp.worker import ComWorker
        worker = ComWorker()
        self.addCleanup(worker.shutdown)
        env = self.env()
        runner = job_tools.make_step_runner(env, [tool], worker)
        result = runner("fake_write", {}, lambda: False)
        self.assertTrue(result.ok)
        self.assertEqual(len(result.sessions), 1)
        self.assertEqual(result.files, [str(self.root / "z.txt")])

    def test_writes_refused_while_a_job_runs(self):
        job = self.store.submit("идёт", [{"tool": "fake_write", "arguments": {}}])
        job.status = jobs.RUNNING
        self.store.save(job)
        self.store.beat()
        self.addCleanup(self.store.beat, True)
        env = self.env()
        res = call_tool(env, [self.fake], "fake_write", {})
        self.assertTrue(res.is_error)
        self.assertIn("Идёт фоновое задание", res.text())
        self.assertEqual(self.calls, [])
        job_env = self.env(source="job") if False else ToolEnv(kompas=lambda: None, source="job", work_dir=self.root / "w")
        self.assertFalse(call_tool(job_env, [self.fake], "fake_write", {}).is_error)

    def test_cancel_and_status_tools(self):
        job = self.store.submit("ждёт", [{"tool": "fake_write", "arguments": {}}])
        env = self.env()
        self.assertIn("ждёт", job_tools.job_list(env, {}).text())
        self.assertIn(job.id, job_tools.job_status(env, {"id": job.id}).text())
        self.assertIn("Отмена принята", job_tools.job_cancel(env, {"id": job.id}).text())
        self.assertEqual(self.store.load(job.id).status, jobs.CANCELLED)
        self.assertTrue(job_tools.job_status(env, {"id": "нет"}).is_error)


class WorkerProcessTest(Base):
    def test_real_worker_process_with_fake_kompas(self):
        """Настоящий процесс `mkga jobs worker --fake-kompas`: читающий шаг выполняется, исполнитель выходит."""
        store = JobStore(self.root / "home" / "jobs")
        job = store.submit("статус", [{"tool": "kompas_status", "arguments": {}}])
        env = dict(os.environ, MKGA_HOME=str(self.root / "home"), PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
        proc = subprocess.run([sys.executable, "-m", "mkga", "jobs", "worker", "--fake-kompas", "--idle", "0.5"],
                              cwd=ROOT, env=env, capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        done = store.load(job.id)
        self.assertEqual(done.status, jobs.DONE, done.error)
        self.assertEqual(done.step, 1)


class AtomicJsonRetryTests(unittest.TestCase):
    def test_replace_retries_on_permission_error(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "job.json"
            real = os.replace
            calls = []

            def flaky(src, dst):
                calls.append(1)
                if len(calls) < 3:
                    raise PermissionError("занят читателем")
                return real(src, dst)

            with mock.patch("mkga.jobs.os.replace", flaky):
                jobs._atomic_json(target, {"a": 1})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"a": 1})
            self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()


class NotifyWatchTest(Base):
    def test_unnotified_and_rows(self):
        from mkga.ai.notify_rules import message_for, should_notify
        job = self.store.submit("Чертежи", [{"tool": "write", "arguments": {"name": "a"}}])
        self.assertEqual(jobs.unnotified_final(self.store), [])
        jobs.run_job(self.store, job.id, self.writer([]), self.backups.undo)
        found = jobs.unnotified_final(self.store)
        self.assertEqual([j.id for j in found], [job.id])
        self.store.mark_notified(job.id)
        self.assertEqual(jobs.unnotified_final(self.store), [])
        self.assertEqual(jobs.summary_line(self.store.load(job.id)), "«Чертежи»: готово")
        self.assertEqual(message_for("job", "x")[0], "Фоновое задание")
        self.assertTrue(should_notify("job", None, window_active=False))
        self.assertFalse(should_notify("job", None, window_active=True))


try:
    import tkinter as _tk
    _DISPLAY = bool(os.environ.get("DISPLAY") or os.name == "nt")
except ImportError:  # нет tkinter
    _DISPLAY = False


@unittest.skipUnless(_DISPLAY, "нужен дисплей")
class JobsDialogTest(Base):
    def test_dialog_lists_and_cancels(self):
        import tkinter as tk
        sys.path.insert(0, str(ROOT / "mods" / "agent"))
        from mkga_agent.jobs_ui import JobsDialog, job_row
        from mkga.ui.theme import apply_theme
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("нет дисплея")
        self.addCleanup(root.destroy)
        theme = apply_theme(root)
        job = self.store.submit("Ждёт", [{"tool": "write", "arguments": {"name": "a"}}])
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            dlg = JobsDialog(root, theme, store=self.store, backups=self.backups)
            self.addCleanup(dlg.destroy)
            self.assertEqual(job_row(self.store.load(job.id)), ("Ждёт", "ждёт", "0/1"))
            self.assertEqual(dlg.selected().id, job.id)
            dlg.cancel_selected()
        self.assertEqual(self.store.load(job.id).status, jobs.CANCELLED)
