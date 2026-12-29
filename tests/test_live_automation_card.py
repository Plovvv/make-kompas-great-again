"""Живая проверка карточки автоматизации (A34): запуск фоновым заданием в настоящий КОМПАС и откат.

Нужны запущенный КОМПАС и MKGA_LIVE_KOMPAS=1. Автоматизация «Плита по размерам» строит свою деталь во временной
папке; задание ставит `automation_card.submit_background`, строит процесс-исполнитель `mkga jobs worker`.
Чужие документы не открываются. Проверяется: задание done, файл .m3d есть, объём совпал с расчётом, откат убирает файл.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from mkga import automations, jobs
from mkga.ai import automation_card
from mkga.core.safe_io import BackupStore
from mkga.jobs import JobStore
from tests.automation_samples import PLATE_CODE, PLATE_NAME, PLATE_PARAMS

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
class LiveAutomationCardTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="mkga-a34-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        os.environ["MKGA_HOME"] = str(self.work / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        self.backups = BackupStore(self.work / "backups")
        self.auto = automations.build(PLATE_NAME, PLATE_CODE, params=PLATE_PARAMS)
        automations.save(self.auto, self.backups)
        self.out = self.work / "out"
        self.out.mkdir()
        self.worker = None

    def tearDown(self):
        if self.worker is not None and self.worker.poll() is None:
            self.worker.terminate()

    def test_background_run_and_rollback(self):
        store = JobStore()
        job = automation_card.submit_background(self.auto, {"w": 40, "h": 30, "t": 5, "folder": str(self.out)},
                                                store, start_worker=False)
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", MKGA_JOBS_FAKE="")
        # журнал исполнителя в файл (MKGA_LIVE_WORKER_LOG), чтобы разобрать плавающий сбой по нему
        log_path = os.environ.get("MKGA_LIVE_WORKER_LOG")
        self.worker_log = open(log_path, "ab") if log_path else subprocess.DEVNULL
        self.addCleanup(lambda: self.worker_log.close() if log_path else None)
        self.worker = subprocess.Popen([sys.executable, "-m", "mkga", "jobs", "worker", "--idle", "5"],
                                       cwd=ROOT, env=env, stdout=self.worker_log, stderr=subprocess.STDOUT)
        done = wait_for(lambda: (j := store.load(job.id)).is_final and j, 300)
        log = "\n".join(store.read_log(job.id))
        print(log)
        self.assertIsNotNone(done, log)
        self.assertEqual(done.status, jobs.DONE, done.error or log)
        files = list(self.out.glob("*.m3d"))
        self.assertEqual(len(files), 1, log)
        self.assertIn("объём 6000", done.results[0]["summary"] + log)   # 40*30*5 мм3
        failed = jobs.rollback_finished(store, job.id, lambda sid: BackupStore().undo(sid))
        self.assertFalse(failed)
        self.assertEqual(list(self.out.glob("*.m3d")), [])

    def test_run_from_the_card_buttons(self):
        """Как у человека: «Запустить» на карточке, поля в форме, «Запустить в фоне»; исполнителя поднимает сама форма."""
        import tkinter as tk
        from mkga.ui.theme import LIGHT, apply_theme
        sys.path.insert(0, str(ROOT / "mods" / "agent"))
        self.addCleanup(sys.path.remove, str(ROOT / "mods" / "agent"))
        from mkga_agent.automation_ui import AutomationCard

        old = os.environ.get("PYTHONPATH")
        os.environ["PYTHONPATH"] = str(ROOT)
        self.addCleanup(lambda: os.environ.__setitem__("PYTHONPATH", old) if old is not None
                        else os.environ.pop("PYTHONPATH", None))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        card = AutomationCard(root, self.auto, apply_theme(root, LIGHT))
        card.pack()
        root.update()
        card.run_button.invoke()
        dialog = card.dialog
        for name, value in {"w": "40", "h": "30", "t": "5", "folder": str(self.out)}.items():
            dialog.vars[name].set(value)
        root.update()
        dialog.run_button.invoke()
        root.update()
        shown = dialog.status.cget("text")
        self.assertIn("Поставлено в очередь", shown)
        store = JobStore()
        job_id = shown.split("задание ", 1)[1].split(")", 1)[0]
        done = wait_for(lambda: (j := store.load(job_id)).is_final and j, 300)
        log = "\n".join(store.read_log(job_id))
        print(log)
        self.assertIsNotNone(done, log)
        self.assertEqual(done.status, jobs.DONE, done.error or log)
        self.assertEqual(len(list(self.out.glob("*.m3d"))), 1, log)
        failed = jobs.rollback_finished(store, job_id, lambda sid: BackupStore().undo(sid))
        self.assertFalse(failed)
        self.assertEqual(list(self.out.glob("*.m3d")), [])


if __name__ == "__main__":
    unittest.main()
