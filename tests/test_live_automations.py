"""Живая проверка автоматизаций (A34): нужен запущенный КОМПАС и `MKGA_LIVE_KOMPAS=1`.

Скрипт «Плита по размерам» сохраняется (окно подтверждения заменено на «да»), затем запускается без ИИ дважды
с разными размерами и папками; объём сверяется с расчётом, откат убирает файл. Всё во временной папке,
документы человека не трогаются.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.automation_samples import PLATE_CODE, PLATE_NAME, PLATE_PARAMS

LIVE = os.environ.get("MKGA_LIVE_KOMPAS") == "1"


@unittest.skipUnless(LIVE, "нужен живой КОМПАС (MKGA_LIVE_KOMPAS=1)")
class LiveAutomationsTests(unittest.TestCase):
    def test_save_and_run_twice_then_undo(self):
        from mkga.core.kompas import connect
        from mkga.core.safe_io import BackupStore
        from mkga.mcp import automation_tools as T
        from mkga.mcp.tools import ToolEnv

        tmp = Path(tempfile.mkdtemp(prefix="mkga-a34-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.environ["MKGA_HOME"] = str(tmp / "home")
        self.addCleanup(os.environ.pop, "MKGA_HOME", None)
        kompas = connect()
        store = BackupStore(tmp / "backups")
        env = ToolEnv(kompas=lambda: kompas, confirm=lambda p: True, store=store, work_dir=tmp / "w")
        self.assertIn("сохранена", T.automation_save(env, {"name": PLATE_NAME, "code": PLATE_CODE,
                                                           "params": PLATE_PARAMS}).text())
        for (w, h, t), volume in (((40, 30, 5), 6000.0), ((25, 20, 8), 4000.0)):
            out = tmp / f"o{w}"
            out.mkdir()
            r = T.automation_run(env, {"id": "plita-po-razmeram",
                                       "params": {"w": w, "h": h, "t": t, "folder": str(out)}})
            self.assertIn(f"Результат: {volume}", r.text())
            files = list(out.glob("*.m3d"))
            self.assertEqual(len(files), 1)
            sid = store.sessions()[0].id
            store.undo(sid)
            self.assertFalse(files[0].exists(), "откат должен убрать файл")


if __name__ == "__main__":
    unittest.main()
