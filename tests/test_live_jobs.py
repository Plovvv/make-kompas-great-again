"""Живая проверка фоновых заданий (A36). Нужны запущенный КОМПАС и MKGA_LIVE_KOMPAS=1.

Четыре свои детали во временной папке; чертежи строит настоящий процесс-исполнитель `mkga jobs worker`.
Чужие документы не открываются и не меняются. Проверяется: задание идёт в фоне, пока оно идёт, запись отказывает,
по готовности есть чертежи, отмена посередине убирает уже сделанные чертежи.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from mkga import jobs
from mkga.core.safe_io import BackupStore
from mkga.jobs import JobStore

ROOT = Path(__file__).resolve().parent.parent


def wait_for(predicate, timeout, step=0.5):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return None


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS"), "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveJobsTest(unittest.TestCase):
    def setUp(self):
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part

        self.work = Path(tempfile.mkdtemp(prefix="mkga-a36-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.home = self.work / "home"
        os.environ["MKGA_HOME"] = str(self.home)
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        kompas = connect()
        session = BackupStore(self.work / "backups").begin("test", "A36")
        self.parts = []
        for i, (w, h) in enumerate(((80, 40), (60, 30), (100, 50), (50, 50))):
            path = self.work / "parts" / f"plate{i}.m3d"
            path.parent.mkdir(exist_ok=True)
            with Part.new(kompas) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-w / 2, -h / 2, w, h)
                part.extrude(sk, 8)
                part.set_title(f"Плита {i}")
                part.save_as(session, path)
            self.parts.append(path)
        session.commit()
        self.store = JobStore()
        self.worker = None

    def tearDown(self):
        if self.worker is not None and self.worker.poll() is None:
            self.worker.terminate()

    def start_worker(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", MKGA_JOBS_FAKE="")
        self.worker = subprocess.Popen([sys.executable, "-m", "mkga", "jobs", "worker", "--idle", "5"],
                                       cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def steps(self):
        return [{"tool": "drawing_create", "arguments": {"path": str(p), "format": "A4"}} for p in self.parts]

    def test_job_runs_in_background_and_finishes(self):
        job = self.store.submit("Чертежи всех деталей", self.steps())
        self.start_worker()
        busy = wait_for(lambda: jobs.busy_message(self.store), 120, 0.3)
        self.assertIn("Идёт фоновое задание", busy or "")
        from mkga.mcp.tools import ToolEnv, Tool, call_tool, text_result
        probe = Tool("probe_write", "t", {"type": "object"}, lambda e, a: text_result("ok"), writes=True)
        refused = call_tool(ToolEnv(kompas=lambda: None), [probe], "probe_write", {})
        self.assertTrue(refused.is_error)
        done = wait_for(lambda: (j := self.store.load(job.id)).is_final and j, 600)
        self.assertIsNotNone(done, "\n".join(self.store.read_log(job.id)))
        self.assertEqual(done.status, jobs.DONE, done.error)
        for p in self.parts:
            self.assertTrue(p.with_suffix(".cdw").is_file(), p.name)
        print("\n".join(self.store.read_log(job.id)))

    def test_cancel_in_the_middle_removes_made_drawings(self):
        job = self.store.submit("Чертежи, отменим", self.steps())
        self.start_worker()
        started = wait_for(lambda: self.store.load(job.id).step >= 1, 300)
        self.assertTrue(started, "\n".join(self.store.read_log(job.id)))
        self.store.request_cancel(job.id)
        end = wait_for(lambda: (j := self.store.load(job.id)).is_final and j, 300)
        self.assertIsNotNone(end)
        print("\n".join(self.store.read_log(job.id)))
        self.assertEqual(end.status, jobs.CANCELLED)
        self.assertTrue(end.rolled_back, end.error)
        self.assertLess(end.step, len(self.parts))
        for p in self.parts:
            self.assertFalse(p.with_suffix(".cdw").exists(), p.name)


if __name__ == "__main__":
    unittest.main()
