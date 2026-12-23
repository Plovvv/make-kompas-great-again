"""Живая проверка чертежей пачкой (A29 + A36). Нужны запущенный КОМПАС и MKGA_LIVE_KOMPAS=1.

Свои детали во временной папке; пакет идёт настоящим процессом-исполнителем `mkga jobs worker`. Проверяется:
чертёж на каждую деталь, существующий чертёж не перезаписан, битый файл детали даёт ошибку в итоге и не
останавливает остальные, итог задания перечисляет готовое, пропущенное и ошибки. Чужие документы не трогаются.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mkga import jobs
from mkga.core.safe_io import BackupStore
from mkga.jobs import JobStore
from tests.test_live_jobs import wait_for

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.environ.get("MKGA_LIVE_KOMPAS"), "нужен запущенный КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveDrawingBatchTest(unittest.TestCase):
    def setUp(self):
        from mkga.core.kompas import connect
        from mkga.core.model3d import Part

        self.work = Path(tempfile.mkdtemp(prefix="mkga-a29b-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        os.environ["MKGA_HOME"] = str(self.work / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        kompas = connect()
        session = BackupStore(self.work / "backups").begin("test", "A29 batch")
        self.parts = []
        (self.work / "parts").mkdir()
        for i, (w, h) in enumerate(((80, 40), (60, 30), (100, 50))):
            path = self.work / "parts" / f"plate{i}.m3d"
            with Part.new(kompas) as part:
                with part.sketch("XOY") as sk:
                    sk.rect(-w / 2, -h / 2, w, h)
                part.extrude(sk, 8)
                part.set_title(f"Плита {i}")
                part.save_as(session, path)
            self.parts.append(path)
        session.commit()
        self.broken = self.work / "parts" / "broken.m3d"
        self.broken.write_bytes(b"not a kompas file")
        self.existing = self.parts[1].with_suffix(".cdw")
        self.existing.write_bytes(b"old drawing")
        self.worker = None

    def tearDown(self):
        if self.worker is not None and self.worker.poll() is None:
            self.worker.terminate()

    def run_step(self, **extra):
        store = JobStore()
        paths = [str(p) for p in (self.parts[0], self.broken, self.parts[1], self.parts[2])]
        job = store.submit("Чертежи пачкой", [{"tool": "drawing_batch", "arguments": dict(paths=paths, format="A4", **extra)}])
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", MKGA_JOBS_FAKE="")
        self.worker = subprocess.Popen([sys.executable, "-m", "mkga", "jobs", "worker", "--idle", "5"],
                                       cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        done = wait_for(lambda: (j := store.load(job.id)).is_final and j, 900)
        self.assertIsNotNone(done, "\n".join(store.read_log(job.id)))
        print("\n".join(store.read_log(job.id)))
        return done

    def test_batch_with_one_broken_and_one_existing(self):
        job = self.run_step()
        self.assertEqual(job.status, jobs.DONE, job.error)
        summary = job.results[0]["summary"]
        print(summary)
        self.assertIn("готово 2", summary)
        self.assertIn("Пропущено: plate1.m3d", summary)
        self.assertIn("Ошибка: broken.m3d", summary)
        self.assertTrue(self.parts[0].with_suffix(".cdw").stat().st_size > 1000)
        self.assertTrue(self.parts[2].with_suffix(".cdw").stat().st_size > 1000)
        self.assertEqual(self.existing.read_bytes(), b"old drawing")
        self.assertEqual(len(job.files), 2)

    def test_replace_overwrites_existing(self):
        job = self.run_step(replace=True)
        self.assertEqual(job.status, jobs.DONE, job.error)
        self.assertGreater(self.existing.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
